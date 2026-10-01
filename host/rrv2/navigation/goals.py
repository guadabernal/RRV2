"""Navigation-owned immutable goal catalog; explicit offline persistence only."""
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import tempfile

from rrv2.protocol.types import Code, Error, Ok, Pose2, finite, identifier, require, uint

MAX_GOALS = 64
MAX_ZONES = 32
MAX_BYTES = 131072
MAX_COORDINATE = 1_000_000


def coordinate(value):
    finite(value)
    require(abs(value) <= MAX_COORDINATE)


def cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def intersects(a, b, c, d):
    def on(a, b, p):
        return cross(a,b,p)==0 and min(a[0],b[0])<=p[0]<=max(a[0],b[0]) and min(a[1],b[1])<=p[1]<=max(a[1],b[1])
    x,y,z,w=cross(a,b,c),cross(a,b,d),cross(c,d,a),cross(c,d,b)
    return (x*y<0 and z*w<0) or on(a,b,c) or on(a,b,d) or on(c,d,a) or on(c,d,b)


@dataclass(frozen=True, slots=True)
class Goal:
    id: str
    revision: int
    robot_id: int
    frame: str
    target: Pose2
    tolerance_m: float
    reset_epoch: int

    def __post_init__(self):
        identifier(self.id);identifier(self.frame)
        uint(self.revision,64);uint(self.robot_id,64);uint(self.reset_epoch,64)
        require(self.revision>0 and self.robot_id>0 and type(self.target) is Pose2)
        coordinate(self.target.x_m);coordinate(self.target.y_m);finite(self.target.yaw_rad)
        finite(self.tolerance_m);require(0<self.tolerance_m<=1)


@dataclass(frozen=True, slots=True)
class Zone:
    id: str
    revision: int
    priority: int
    critical: bool
    frame: str
    polygon: tuple[tuple[float,float], ...]

    def __post_init__(self):
        identifier(self.id);identifier(self.frame);uint(self.revision,64);uint(self.priority,8)
        require(self.revision>0 and type(self.critical) is bool and type(self.polygon) is tuple and 3<=len(self.polygon)<=32)
        for point in self.polygon:
            require(type(point) is tuple and len(point)==2)
            for value in point:coordinate(value)
        require(len(set(self.polygon))==len(self.polygon))
        p=self.polygon;n=len(p)
        require(math.fsum(p[i][0]*p[(i+1)%n][1]-p[(i+1)%n][0]*p[i][1] for i in range(n))!=0)
        for i in range(n):
            # Adjacent collinear reversal also overlaps an edge.
            a,b,c=p[i-1],p[i],p[(i+1)%n]
            require(cross(a,b,c)!=0 or (b[0]-a[0])*(c[0]-b[0])+(b[1]-a[1])*(c[1]-b[1])>0)
            for j in range(i+1,n):
                if j==i+1 or (i==0 and j==n-1):continue
                require(not intersects(p[i],p[(i+1)%n],p[j],p[(j+1)%n]))

    def contains(self, x, y):
        inside=False;p=self.polygon
        for a,b in zip(p,p[1:]+p[:1]):
            if cross(a,b,(x,y))==0 and min(a[0],b[0])<=x<=max(a[0],b[0]) and min(a[1],b[1])<=y<=max(a[1],b[1]):return True
            if (a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:inside=not inside
        return inside


def ordered_goals(goals, zones):
    """Scheduling preference only; never readiness or reservation permission."""
    require(type(goals) is tuple and len(goals)<=MAX_GOALS and all(type(g) is Goal for g in goals))
    require(type(zones) is tuple and len(zones)<=MAX_ZONES and all(type(z) is Zone for z in zones))
    def key(goal):
        priority=max((z.priority for z in zones if z.critical and z.frame==goal.frame and z.contains(goal.target.x_m,goal.target.y_m)),default=-1)
        return -priority,goal.robot_id,goal.id
    return tuple(sorted(goals,key=key))


class GoalCatalog:
    """Single-owner, bounded, non-evicting current revisions. No automatic I/O."""
    def __init__(self, path):
        self.path=Path(path)
        self._goals={};self._zones={};self._failed=False
        if self.path.exists():
            # Validate the complete bounded document before publishing any row.
            with self.path.open('rb') as stream:raw=stream.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES:raise ValueError('catalog exceeds byte budget')
            def pairs(items):
                result={}
                for key,value in items:
                    if key in result:raise ValueError('duplicate catalog key')
                    result[key]=value
                return result
            try:
                data=json.loads(raw,object_pairs_hook=pairs)
                require(type(data) is dict and set(data)=={'format','goals','zones'} and type(data['format']) is int and data['format']==1)
                require(type(data['goals']) is list and type(data['zones']) is list)
                require(len(data['goals'])<=MAX_GOALS and len(data['zones'])<=MAX_ZONES)
                for row in data['goals']:
                    goal=Goal(**(row|{'target':Pose2(**row['target'])}))
                    require(goal.id not in self._goals);self._goals[goal.id]=goal
                for row in data['zones']:
                    zone=Zone(**(row|{'polygon':tuple(tuple(p) for p in row['polygon'])}))
                    require(zone.id not in self._zones);self._zones[zone.id]=zone
            except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):raise ValueError('invalid goal catalog') from None

    def snapshot(self):
        if self._failed:return Error(Code.FAILED)
        return Ok((tuple(self._goals[k] for k in sorted(self._goals)),tuple(self._zones[k] for k in sorted(self._zones))))

    def put(self, value):
        if self._failed:return Error(Code.FAILED)
        if type(value) not in (Goal,Zone):return Error(Code.INVALID)
        rows=self._goals if type(value) is Goal else self._zones
        limit=MAX_GOALS if type(value) is Goal else MAX_ZONES
        prior=rows.get(value.id)
        if prior is not None:
            if value==prior:return Ok(None)
            if value.revision<=prior.revision:return Error(Code.STALE if value.revision<prior.revision else Code.CONFLICT)
        elif len(rows)>=limit:return Error(Code.FULL)
        goals=dict(self._goals);zones=dict(self._zones)
        (goals if type(value) is Goal else zones)[value.id]=value
        raw=json.dumps(dict(format=1,goals=[asdict(goals[k]) for k in sorted(goals)],zones=[asdict(zones[k]) for k in sorted(zones)]),
                       sort_keys=True,separators=(',',':'),allow_nan=False).encode()
        if len(raw)>MAX_BYTES:return Error(Code.FULL)
        temporary=None;replaced=False
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent,prefix='.'+self.path.name+'.',delete=False) as stream:
                temporary=stream.name;stream.write(raw);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,self.path);replaced=True
            directory=os.open(self.path.parent,os.O_RDONLY)
            try:os.fsync(directory)
            finally:os.close(directory)
        except OSError:
            # A post-rename durability failure has an ambiguous commit outcome.
            # Fence this instance until explicit reopen, never claim rollback.
            if replaced:self._failed=True
            return Error(Code.FAILED)
        finally:
            if temporary is not None:
                try:os.unlink(temporary)
                except FileNotFoundError:pass
                except OSError:self._failed=True
        self._goals,self._zones=goals,zones
        return Ok(None)
