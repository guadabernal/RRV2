"""Goal readiness only. Path search/tracking and transport remain other owners."""
from dataclasses import dataclass
import inspect
import math
import time

from rrv2.config.snapshot import ConfigSnapshot
from rrv2.protocol.features import Estimate
from rrv2.protocol.map_query import MapQueryPort, Query, Occupancy, Readiness
from rrv2.protocol.types import Code, Error, Ok, finite, require, uint
from .goals import Goal, GoalCatalog, coordinate


@dataclass(frozen=True, slots=True)
class ReadinessPolicy:
    unknown_space: str = 'deny'
    resolution_m: float = .05
    max_map_age_ms: int = 1000
    max_position_std_m: float = .05
    max_yaw_std_rad: float = .2
    occupied_percent: int = 50
    max_cells: int = 65536

    def __post_init__(self):
        require(type(self.unknown_space) is str and self.unknown_space in ('deny','allow'))
        for value in (self.resolution_m,self.max_position_std_m,self.max_yaw_std_rad):finite(value);require(value>0)
        require(.005<=self.resolution_m<=1)
        uint(self.max_map_age_ms,32);require(0<self.max_map_age_ms<=60000)
        uint(self.occupied_percent,8);require(1<=self.occupied_percent<=100)
        uint(self.max_cells,32);require(1<=self.max_cells<=65536)


class Planner:
    def __init__(self, config, query, *, policy=ReadinessPolicy(), catalog=None, now_ns=time.monotonic_ns, acquisition_age_ns=None):
        require(type(config) is ConfigSnapshot and type(query) is MapQueryPort and type(policy) is ReadinessPolicy)
        require(catalog is None or type(catalog) is GoalCatalog)
        require(callable(now_ns) and (acquisition_age_ns is None or callable(acquisition_age_ns)))
        self.config=config;self.query=query;self.policy=policy;self.catalog=catalog;self._now=now_ns;self._acquisition_age=acquisition_age_ns
        self._goal=None;self._estimate=None;self._busy=False;self._identity=None;self._last=None;self._retired=False
        self._streams={};self._epoch=None

    def set_goal(self, goal):
        if self._busy:return Error(Code.BUSY)
        if type(goal) is not Goal or goal.robot_id!=self.config.robot_id:return Error(Code.INVALID)
        if self.catalog is None:return Error(Code.NOT_READY)
        result=self.catalog.put(goal)
        if isinstance(result,Ok):self._goal=goal
        return result

    def observe(self, estimate):
        if self._retired:return Error(Code.STALE)
        if self._busy:return Error(Code.BUSY)
        if type(estimate) is not Estimate or estimate.stamp.identity.robot_id!=self.config.robot_id:return Error(Code.INVALID)
        try:coordinate(estimate.pose.x_m);coordinate(estimate.pose.y_m)
        except ValueError:return Error(Code.INVALID)
        stamp=estimate.stamp
        if stamp.stream not in ('state','imu'):return Error(Code.UNSUPPORTED)
        if self._identity is not None and stamp.identity!=self._identity:
            self._estimate=None;self._retired=True
            return Error(Code.STALE)  # explicit new planner binding after session replacement
        self._identity=stamp.identity
        if self._epoch is not None and estimate.odom_epoch<self._epoch:return Error(Code.STALE)
        if self._epoch is None or estimate.odom_epoch>self._epoch:
            # Even unknown/ambiguous time in a newer origin must invalidate the
            # prior origin. Preserve boot-scoped time/replay floors across reset.
            self._epoch=estimate.odom_epoch;self._estimate=None
        if stamp.acquired_us is None:
            self._estimate=None
            return Error(Code.NOT_READY)  # receipt time cannot order acquisitions
        previous=self._streams.get(stamp.stream)
        if previous is not None:
            if stamp.acquisition_id==previous.stamp.acquisition_id:
                return Ok(None) if estimate==previous else Error(Code.CONFLICT)
            if (stamp.acquisition_id<previous.stamp.acquisition_id or
                    stamp.acquired_us<=previous.stamp.acquired_us):return Error(Code.STALE)
        # Stream IDs are unrelated. Device acquisition time orders publication
        # only within this retained identity/boot; cross-stream ties are rejected
        # conservatively because the records do not establish a total order.
        if self._last is not None and stamp.acquired_us<=self._last.stamp.acquired_us:return Error(Code.STALE)
        self._identity=stamp.identity;self._streams[stamp.stream]=estimate
        self._last=estimate;self._estimate=estimate
        return Ok(None)

    def plan(self, goal, estimate):
        return Error(Code.UNSUPPORTED)  # T16b owns paths; readiness is not a route

    def readiness(self, robot_id):
        frame=self._goal.frame if self._goal else 'world'
        def denied(code,revision=0,age=0):return Readiness(False,code,revision,frame,min(age,2**32-1))
        if type(robot_id) is not int or robot_id!=self.config.robot_id:return denied(Code.INVALID)
        if self._busy:return denied(Code.BUSY)
        goal,estimate=self._goal,self._estimate
        if goal is None or estimate is None or self.catalog is None:return denied(Code.NOT_READY)
        saved=self.catalog.snapshot()
        if isinstance(saved,Error):return denied(saved.code)
        goals,zones=saved.value
        if goal not in goals:return denied(Code.STALE)
        stamp=estimate.stamp
        calibrated=self.config.resolved['calibration']['evidence']['status']=='validated'
        if (not calibrated or self.config.readiness!='active' or stamp.revision!=self.config.revision or
                estimate.status!='ready' or stamp.received_ns is None or stamp.acquired_us is None or self._acquisition_age is None):return denied(Code.NOT_READY)
        try:now=self._now();uint(now,64)
        except Exception:return denied(Code.FAILED)
        age_ns=now-stamp.received_ns
        budget_ms=min(350,self.config.resolved['policy']['motion']['state_freshness_ms'])
        if age_ns<0 or age_ns>budget_ms*1_000_000:return denied(Code.STALE)
        expected=f'odom/{robot_id:012x}/{estimate.odom_epoch}'
        if frame!=expected:return denied(Code.NOT_READY)
        if goal.reset_epoch!=estimate.odom_epoch:return denied(Code.STALE)
        covariance=estimate.covariance
        # Largest XY eigenvalue accounts for correlated position uncertainty.
        variance=(covariance[0]+covariance[4]+math.hypot(covariance[0]-covariance[4],2*covariance[1]))/2
        uncertainty=math.sqrt(variance)
        if uncertainty>self.policy.max_position_std_m or math.sqrt(covariance[8])>self.policy.max_yaw_std_rad:return denied(Code.NOT_READY)
        key=f'{robot_id:012x}';self._busy=True
        def call(callback,*args):
            try:
                value=callback(*args)
                if inspect.isawaitable(value):
                    if inspect.iscoroutine(value):value.close()
                    return Error(Code.FAILED)
                return value
            except Exception:return Error(Code.FAILED)
        def acquisition_fresh(now):
            result=call(self._acquisition_age,stamp,now)
            if type(result) is Error:return result.code
            if type(result) is not Ok:return Code.FAILED
            try:uint(result.value,64)
            except ValueError:return Code.FAILED
            # This is a trusted provider's conservative age bound, not a
            # conversion invented from receipt time or Stamp.uncertainty_us.
            if result.value<now-stamp.received_ns:return Code.FAILED
            return Code.STALE if result.value>budget_ms*1_000_000 else None
        try:
            age_error=acquisition_fresh(now)
            if age_error is not None:return denied(age_error)
            result=call(self.query.readiness,key)
            if type(result) is Error:return denied(result.code)
            if type(result) is not Ok or type(result.value) is not Readiness:return denied(Code.FAILED)
            ready=result.value
            if not ready.ready:return denied(ready.reason,ready.revision,ready.age_ms)
            if ready.frame!=frame:return denied(Code.NOT_READY,ready.revision,ready.age_ms)
            if ready.age_ms>self.policy.max_map_age_ms:return denied(Code.STALE,ready.revision,ready.age_ms)
            radius=self.config.resolved['calibration']['footprint']['radius_m']+self.config.resolved['policy']['motion']['stop_margin_m']+uncertainty
            regions=[]
            for zone in sorted((z for z in zones if z.critical),key=lambda z:(-z.priority,z.id)):
                if zone.frame!=frame:return denied(Code.NOT_READY,ready.revision,ready.age_ms)
                xs,ys=zip(*zone.polygon)
                regions.append((min(xs)-radius,min(ys)-radius,max(xs)+radius,max(ys)+radius,True))
            for pose,margin in ((estimate.pose,radius),(goal.target,radius+goal.tolerance_m)):
                regions.append((pose.x_m-margin,pose.y_m-margin,pose.x_m+margin,pose.y_m+margin,False))
            used=0;transform=None
            for x0,y0,x1,y1,critical in regions:
                width=math.ceil((x1-x0)/self.policy.resolution_m);height=math.ceil((y1-y0)/self.policy.resolution_m)
                used+=width*height
                if not 1<=width<=256 or not 1<=height<=256 or used>self.policy.max_cells:return denied(Code.FULL,ready.revision,ready.age_ms)
                request=Query(frame,ready.revision,x0,y0,width,height,self.policy.resolution_m)
                result=call(self.query.occupancy,key,request)
                if type(result) is Error:return denied(result.code,ready.revision,ready.age_ms)
                if type(result) is not Ok or type(result.value) is not Occupancy or result.value.query!=request:return denied(Code.FAILED,ready.revision,ready.age_ms)
                grid=result.value
                if transform is not None and grid.transform_revision!=transform:return denied(Code.STALE,ready.revision,ready.age_ms)
                transform=grid.transform_revision
                if any(c!=255 and c>=self.policy.occupied_percent for c in grid.cells):return denied(Code.NOT_READY,ready.revision,ready.age_ms)
                if (critical or self.policy.unknown_space=='deny') and 255 in grid.cells:return denied(Code.NOT_READY,ready.revision,ready.age_ms)
            after=call(self.query.readiness,key)
            try:finished=self._now();uint(finished,64)
            except Exception:return denied(Code.FAILED,ready.revision,ready.age_ms)
            if type(finished) is not int or finished<now or finished-stamp.received_ns>budget_ms*1_000_000:
                return denied(Code.STALE,ready.revision,ready.age_ms)
            age_error=acquisition_fresh(finished)
            if age_error is not None:return denied(age_error,ready.revision,ready.age_ms)
            # A callback may trigger map/catalog changes. Never publish stale
            # success across the bounded sequence of synchronous queries.
            if (type(after) is not Ok or type(after.value) is not Readiness or not after.value.ready or
                    after.value.frame!=frame or after.value.revision!=ready.revision or after.value.age_ms>self.policy.max_map_age_ms or
                    self.catalog.snapshot()!=saved):return denied(Code.STALE,ready.revision,ready.age_ms)
            return Readiness(True,None,ready.revision,frame,max(ready.age_ms,after.value.age_ms))
        finally:self._busy=False


def create_planner(config, query, **options):
    return Planner(config,query,**options)
