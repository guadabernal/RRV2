"""Dead-man inputs and actual persistent-client use; no hardware/visual claims."""
import asyncio
from dataclasses import replace
from pathlib import Path
import subprocess
import sys

import pytest

from rrv2.clients.teleop.input import Inputs, Intent, Keys, Robot
from rrv2.clients.teleop.controller import Controller, UI_TIMEOUT, OP_TIMEOUT
from rrv2.clients.teleop.window import Bridge
from rrv2.api.grants import ClientGrant
from rrv2.protocol.types import Code, Error, Grant, Identity, Ok, Revision, Velocity

ROBOT = Robot(1, 'one', 1, (('boot_id', 1),), (('config_epoch', 1),), True)
IDENTITY = Identity(1, 1, 1)
GRANT = ClientGrant(1, Grant(IDENTITY, 3, 1, 999999, Revision(1, 1, b'a'*32)))


def armed():
    inputs = Inputs(); inputs.select(ROBOT); inputs.focus(True); inputs.arm()
    return inputs


@pytest.mark.parametrize('keys,expected', [
    (('Up',), (.03, 0)), (('Down',), (-.03, 0)),
    (('Left',), (0, .3)), (('Right',), (0, -.3)),
    (('Up', 'Left'), (.03, .3)), (('Up', 'Right'), (.03, -.3)),
    (('Up', 'Down'), (0, 0)), (('Left', 'Right'), (0, 0)),
    (('Up', 'Down', 'Left', 'Right'), (0, 0)),
])
def test_held_arrow_combinations_and_repeated_press(keys, expected):
    inputs = armed()
    for key in keys:
        inputs.press(key); inputs.press(key)
    assert inputs.snapshot(1).velocity == Velocity(*expected)
    inputs.release(keys[0])
    assert not inputs.armed and inputs.snapshot(2).velocity == Velocity(0, 0)
    inputs.press('Up')
    assert not inputs.keys


@pytest.mark.parametrize('event', ['focus', 'close', 'switch', 'limit'])
def test_latching_input_events_require_new_explicit_arm(event):
    inputs = armed(); inputs.press('Up'); serial = inputs.serial
    if event == 'focus':inputs.focus(False); inputs.focus(True)
    if event == 'close':inputs.close()
    if event == 'switch':inputs.select(replace(ROBOT, robot_id=2))
    if event == 'limit':inputs.limits(.05, .3)
    inputs.press('Up')
    assert inputs.serial > serial and not inputs.armed and not inputs.keys


def test_x11_repeat_pair_and_real_release_are_distinct():
    inputs = armed(); pending = {}; serial = 0
    def schedule(ms, callback):
        nonlocal serial
        assert ms == 1
        serial += 1; pending[serial] = callback; return serial
    keys = Keys(inputs, schedule, lambda token: pending.pop(token), lambda: None)
    keys.press('Up', 1); keys.release('Up', 10); keys.press('Up', 10)
    assert not pending and inputs.keys == {'Up'} and inputs.armed
    keys.release('Up', 11)
    list(pending.values())[0]()
    assert not inputs.armed and not inputs.keys
    inputs.arm();keys.press('Up', 20);keys.release('Up', 21);keys.press('Up', 22)
    assert not inputs.armed and not inputs.keys  # genuine new press cannot cancel release
    inputs.arm();keys.press('Up', 30);keys.release('Up', 31);keys.clear()
    assert not keys.pending and not inputs.armed


@pytest.mark.parametrize('value', [-.1, .151, float('inf'), float('nan'), True])
def test_speed_bounds_reject_invalid_without_mutation(value):
    inputs = armed(); before = inputs.snapshot(0)
    with pytest.raises(ValueError):inputs.limits(value, .3)
    assert inputs.snapshot(0) == before


class Client:
    def __init__(self):
        self.closed = False; self.calls = []; self.gates = {}; self.active = 0; self.maximum = 0
        self.robots = [ROBOT]; self.next_grant = GRANT; self.results = {}
    async def call(self, kind, *args):
        self.calls.append((kind, args));self.active += 1;self.maximum = max(self.maximum, self.active)
        try:
            if kind in self.gates:await self.gates[kind].wait()
            if kind in self.results:return self.results[kind]
            if kind == 'inventory':
                return Ok([dict(robot_id=r.robot_id, name=r.name, generation=r.generation,
                                identity=dict(r.identity), revision=dict(r.revision), connected=r.available,
                                configuration='active') for r in self.robots])
            if kind in ('acquire','renew'):return Ok(self.next_grant)
            return Ok(None)
        finally:self.active -= 1
    async def list_robots(self):return await self.call('inventory')
    async def acquire(self, robot):return await self.call('acquire', robot)
    async def renew(self, robot, grant):return await self.call('renew', robot, grant)
    async def drive(self, robot, grant, velocity):return await self.call('drive', robot, grant, velocity)
    async def release(self, robot, grant):return await self.call('release', robot, grant)
    async def close(self):self.closed = True


class Harness:
    def __init__(self):
        self.time = 10.; self.input = armed();self.input.press('Up')
        self.client = Client();self.views = []
        self.intent = self.input.snapshot(self.time)
        self.controller = Controller(self.client, lambda:self.intent, self.views.append, now=lambda:self.time)
    async def step(self, dt=.011, pulse=True):
        self.time += dt
        if pulse:self.intent = self.input.snapshot(self.time)
        done = await self.controller.tick()
        await asyncio.sleep(0)
        return done
    async def drive(self):
        for _ in range(20):
            await self.step()
            if any(k == 'drive' for k,_ in self.client.calls):return
        pytest.fail(str(self.client.calls))
    async def close(self):
        for gate in self.client.gates.values():gate.set()
        self.input.close()
        for _ in range(20):
            if await self.step():break
        assert self.controller.op is None
        await self.client.close()


@pytest.mark.parametrize('reason', ['release','focus','switch','close','pulse'])
def test_cleanup_fences_input_and_never_rearms(reason):
    async def run():
        h=Harness()
        try:
            await h.drive()
            before=sum(k=='drive' for k,_ in h.client.calls)
            if reason=='release':h.input.release('Up')
            if reason=='focus':h.input.focus(False)
            if reason=='switch':h.input.select(replace(ROBOT,robot_id=2))
            if reason=='close':h.input.close()
            for _ in range(20):await h.step(pulse=reason!='pulse')
            assert any(k=='release' and args[1]==GRANT for k,args in h.client.calls)
            after=sum(k=='drive' for k,_ in h.client.calls)
            assert after<=before+(4 if reason=='pulse' else 0)
            assert h.client.maximum==1 and h.controller.grant is None
            h.input.focus(True);h.input.press('Up')
            for _ in range(10):await h.step()
            assert sum(k=='drive' for k,_ in h.client.calls)==after
        finally:await h.close()
    asyncio.run(run())


@pytest.mark.parametrize('kind', ['acquire', 'renew', 'drive'])
def test_delayed_operations_settle_then_release_without_backlog(kind):
    async def run():
        h=Harness();gate=asyncio.Event();h.client.gates[kind]=gate
        try:
            for _ in range(40):
                await h.step()
                if any(k==kind for k,_ in h.client.calls):break
            assert h.controller.kind==kind
            h.input.focus(False)
            for _ in range(30):await h.step()
            assert h.client.active==h.client.maximum==1
            assert sum(k==kind for k,_ in h.client.calls)==1
            gate.set()
            for _ in range(10):await h.step()
            assert h.client.calls[-1][0] in ('release','inventory')
            assert any(k=='release' for k,_ in h.client.calls)
            assert h.controller.grant is None
        finally:await h.close()
    asyncio.run(run())


def test_inventory_changed_during_acquire_prevents_first_drive():
    async def run():
        h=Harness();h.client.gates['acquire']=asyncio.Event()
        try:
            for _ in range(10):
                await h.step()
                if h.controller.kind=='acquire':break
            h.client.robots=[replace(ROBOT,generation=2)]
            h.client.gates['acquire'].set()
            for _ in range(15):await h.step()
            assert not any(k=='drive' for k,_ in h.client.calls)
            assert any(k=='release' for k,_ in h.client.calls)
        finally:await h.close()
    asyncio.run(run())


def test_stale_scheduled_acquire_checks_latest_input_before_api_call():
    async def run():
        h=Harness();h.controller.robots=(ROBOT,)
        await h.controller.tick()  # create task, deliberately do not yield
        h.input.focus(False);h.intent=h.input.snapshot(h.time)
        await asyncio.sleep(0)
        await h.step()
        assert not any(k=='acquire' for k,_ in h.client.calls)
        await h.close()
    asyncio.run(run())


def test_failed_cleanup_closes_instead_of_arming_successor():
    async def run():
        h=Harness()
        try:
            await h.drive();h.client.results['release']=Error(Code.TIMEOUT)
            h.input.select(replace(ROBOT,robot_id=2));h.input.arm();h.input.press('Up')
            for _ in range(10):await h.step()
            assert h.controller.closing and h.controller.grant is None
            assert not any(k=='acquire' and args[0]==2 for k,args in h.client.calls)
        finally:await h.close()
    asyncio.run(run())


def test_latest_bridge_and_cli_do_not_import_or_start_fleet_runtime():
    bridge=Bridge()
    for serial in range(1000):bridge.input(Intent(serial=serial))
    assert bridge.read().serial==999
    root=Path(__file__).resolve().parents[3]
    result=subprocess.run([sys.executable,'-m','rrv2.clients.teleop','--help'],cwd=root,capture_output=True,text=True)
    assert result.returncode==0 and '--port' in result.stdout
    source='\n'.join(p.read_text() for p in (root/'host/rrv2/clients/teleop').glob('*.py'))
    assert 'rrv2.runtime' not in source and 'FleetServer' not in source


def test_window_arm_moves_focus_off_combobox_before_armed_arrows():
    from types import SimpleNamespace
    from rrv2.clients.teleop.window import Window
    from rrv2.clients.teleop.controller import View
    class Root:
        def __init__(self):self.focused='dropdown';self.order=[];self.dropdown_changes=0
        def focus_set(self):self.order.append('focus root');self.focused=self
        def focus_displayof(self):return self.focused
        def arrow(self, window):
            # Tk invokes the focused widget's class binding before toplevel.
            if self.focused=='dropdown':self.dropdown_changes+=1
            return window.press(SimpleNamespace(keysym='Up',time=1))
    window=Window.__new__(Window);window.root=Root();window.bridge=Bridge()
    window.bridge.publish(View(busy=False));window.inputs=Inputs();window.inputs.select(ROBOT)
    window.keys=Keys(window.inputs,lambda *_:None,lambda _:None,window.pulse)
    window.arm()
    assert window.root.order==['focus root'] and window.inputs.armed
    assert window.root.arrow(window)=='break'
    assert window.root.dropdown_changes==0 and window.inputs.keys=={'Up'}
    window.root.focused=None;window.focus()
    assert not window.inputs.armed and not window.inputs.keys


# Reuse accepted synthetic wire drivers, but run our actual Controller through
# real authenticated API sockets and the same persistent runtime's domain owners.
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'host/tests/control'))
sys.path.insert(0,str(ROOT/'host/tests/network'))
from test_client_api import Rig, TOKEN, candidate_for, configured_env
from test_session_replacement import active
from peers import Peer, until
from rrv2.protocol import feature_wire
from rrv2.protocol.features import SampleStamp
import fleet_protocol as wire


class ExtraRobot(Rig):
    def __init__(self, rig, robot):
        # Initialize only the synthetic robot driver; never another fleet server.
        self.server=rig.server;self.peer=replace(Peer(robot_id=robot),version=2)
        self.candidate=candidate_for(robot);self.active=Revision(1,1,self.candidate.revision.active_hash)
        self.seq=7;self.acquisition=self.event=self.epoch=self.owner=0
        self.revision=Revision(0,0,bytes(32));self.commit_code=0
        self.hold_result=self.hold_state=self.hold_authority=self.closed=False
        self.commands=[];self.transactions=[];self.rig=rig
    async def start(self):
        link,self.session=await active(self.server,replace(self.peer,version=1),features=271)
        self.r,self.w,_=link;self.rig.links.append(link);self.index=len(self.w.frames)
        self.tasks=[asyncio.create_task(self.pump()),asyncio.create_task(self.states())]
        self.rig.tasks.extend(self.tasks)
        await until(lambda:self.server.control.configurations.raw_state(self.peer.identity) is not None)
        return self


async def configure_robot(client, robot, transaction):
    result=await client.configure(robot.peer.robot_id,robot.candidate.canonical,
                                  robot.candidate.revision.active_hash,transaction=transaction)
    assert isinstance(result,Ok), result
    for _ in range(100):
        result=await client.configuration_result(transaction)
        if isinstance(result,Ok) and result.value:return
        await asyncio.sleep(.005)
    pytest.fail(f'config unavailable: {result}')


async def tof(robot, number):
    import numpy as np
    import protocol
    zones=np.zeros(64,dtype=protocol.ZONE_DTYPE);targets=np.zeros(64,dtype=protocol.TARGET_DTYPE)
    zones['ntgt']=1;targets['dist'],targets['status']=500,5
    payload=(bytes([0])+protocol.HEADER_STRUCT.pack(1,1,number,0xffffffff,20,64,1,0,0,0,0,0,0,5,15,0)
             +zones.tobytes()+targets.tobytes())
    robot.feed(3,feature_wire.encode_measurement(3,payload,SampleStamp(number,robot.device_us()-10000,robot.revision)))
    await until(lambda:robot.session.rx_seq==robot.seq or robot.w.closed)
    assert not robot.w.closed


@pytest.mark.parametrize('ending', ['switch','focus','close','ui_stall','api_heartbeat'])
def test_real_api_runtime_cleanup_keeps_mapping_recording_and_other_robot(tmp_path,configured_env,monkeypatch,ending):
    async def run():
        rig=await Rig(tmp_path).start();inputs=Inputs();views=[];loop_task=pulse=None
        try:
            from rrv2.config import runtime as config_runtime
            monkeypatch.setattr(config_runtime,'snapshot_for',lambda _:None)
            two=await ExtraRobot(rig,2).start();three=await ExtraRobot(rig,3).start()
            provision=await rig.client()
            await rig.configure(provision);await configure_robot(provision,two,2);await configure_robot(provision,three,3)
            observer=await rig.client();assert isinstance(await observer.subscribe(1,('health','config')),Ok)
            assert await observer.demand(1,1000)==Ok(None)
            client=await rig.client();latest=Intent()
            async def pulses():
                nonlocal latest
                while True:
                    latest=inputs.snapshot(asyncio.get_running_loop().time());await asyncio.sleep(.01)
            pulse=asyncio.create_task(pulses())
            controller=Controller(client,lambda:latest,views.append)
            loop_task=asyncio.create_task(controller.run())
            await until(lambda:len(controller.robots)==3)
            inputs.select(next(r for r in controller.robots if r.robot_id==1));inputs.focus(True);inputs.arm();inputs.press('Up')
            await until(lambda:any(getattr(c,'opcode',None)=='drive_speed' for c in rig.commands))
            mapping,estimation=rig.session.mapping,rig.session.estimation
            await tof(rig,1);await until(lambda:mapping.map.frames>0)
            frames=mapping.map.frames;record_count=rig.server.recorder.count
            state_id=three.acquisition;other_commands=len(three.commands)
            stop_before=sum(getattr(c,'opcode',None)=='stop' for c in rig.commands)
            if ending=='switch':inputs.select(next(r for r in controller.robots if r.robot_id==2))
            elif ending=='focus':inputs.focus(False)
            elif ending=='close':inputs.close()
            elif ending=='ui_stall':pulse.cancel();await asyncio.gather(pulse,return_exceptions=True)
            else:
                client.heartbeat_task.cancel();await asyncio.gather(client.heartbeat_task,return_exceptions=True)
            await until(lambda:sum(getattr(c,'opcode',None)=='stop' for c in rig.commands)>stop_before)
            await until(lambda:controller.grant is None and controller.op is None)
            assert rig.server.control.authority.snapshot(rig.peer.identity)==Ok(('idle',None))
            assert not any(getattr(c,'action',None)=='acquire' for c in two.commands)
            if ending=='switch':
                inputs.arm();inputs.press('Up')
                await until(lambda:any(getattr(c,'opcode',None)=='drive_speed' for c in two.commands))
                assert sum(getattr(c,'opcode',None)=='stop' for c in rig.commands)>stop_before
            await asyncio.sleep(.04);await tof(rig,2)
            await until(lambda:mapping.map.frames>frames and three.acquisition>state_id)
            assert rig.session.mapping is mapping and rig.session.estimation is estimation
            assert rig.server.recorder.count>record_count and not rig.server.recorder.file.closed
            assert len(three.commands)==other_commands and all(not driver.w.closed for driver in (rig,two,three))
            assert len(rig.server.control.demands.peers[rig.session.key].entries)==1
            assert isinstance(await observer.diagnostic_usage(),Ok)
            assert rig.api.listener.is_serving()
        finally:
            inputs.close()
            if pulse and not pulse.done():pulse.cancel();await asyncio.gather(pulse,return_exceptions=True)
            latest=inputs.snapshot(asyncio.get_running_loop().time())
            if loop_task:await asyncio.wait_for(loop_task,4)
            await rig.close()
    asyncio.run(run())


def test_late_renewal_cleanup_uses_new_complete_evidence():
    async def run():
        h=Harness()
        try:
            await h.drive()
            gate=asyncio.Event();h.client.gates['renew']=gate
            renewed=replace(GRANT,grant=replace(GRANT.grant,expires_us=1999999))
            h.client.next_grant=renewed
            for _ in range(30):
                await h.step()
                if h.controller.kind=='renew':break
            h.input.focus(False);await h.step();gate.set()
            for _ in range(8):await h.step()
            release=next(args for kind,args in h.client.calls if kind=='release')
            assert release==(1,renewed)
        finally:await h.close()
    asyncio.run(run())


def test_arm_during_cleanup_is_discarded_and_cadence_has_no_catchup():
    async def run():
        h=Harness();two=replace(ROBOT,robot_id=2);h.client.robots.append(two)
        try:
            await h.drive();h.client.gates['release']=asyncio.Event()
            h.input.select(two);await h.step();await h.step()
            h.input.arm();h.input.press('Up')
            for _ in range(50):await h.step()
            h.client.gates['release'].set()
            for _ in range(8):await h.step()
            assert sum(kind=='acquire' for kind,_ in h.client.calls)==1
            h.input.stop();h.input.arm();h.input.press('Up')
            for _ in range(20):await h.step()
            assert any(kind=='acquire' and args==(2,) for kind,args in h.client.calls)
            before=len(h.client.calls)
            await h.step(dt=1.)  # a stalled worker cannot issue a burst to catch up
            assert len(h.client.calls)<=before+1 and h.client.maximum==1
        finally:await h.close()
    asyncio.run(run())


def test_real_background_io_thread_detects_frozen_ui_without_api_heartbeat_loss(tmp_path,configured_env):
    import threading
    from rrv2.clients.teleop.window import worker
    async def run():
        rig=await Rig(tmp_path).start();bridge=Bridge();inputs=Inputs();thread=None;pulse=None
        try:
            provision=await rig.client();await rig.configure(provision)
            thread=threading.Thread(target=worker,args=(bridge,rig.api.endpoint,TOKEN))
            thread.start()
            async def pulses():
                import time
                while True:
                    bridge.input(inputs.snapshot(time.monotonic()));await asyncio.sleep(.01)
            pulse=asyncio.create_task(pulses())
            await until(lambda:len(bridge.output().robots)==1)
            inputs.select(bridge.output().robots[0]);inputs.focus(True);inputs.arm();inputs.press('Up')
            await until(lambda:any(getattr(c,'opcode',None)=='drive_speed' for c in rig.commands))
            before=sum(getattr(c,'opcode',None)=='stop' for c in rig.commands)
            pulse.cancel();await asyncio.gather(pulse,return_exceptions=True)
            await until(lambda:sum(getattr(c,'opcode',None)=='stop' for c in rig.commands)>before)
            # Wait longer than the API heartbeat expiry; frozen UI alone stopped
            # control, while the independent client I/O heartbeat remains alive.
            await asyncio.sleep(.7)
            assert thread.is_alive() and len(rig.api.clients)==2 and not bridge.output().closed
            after=len(rig.commands);await asyncio.sleep(.05);assert len(rig.commands)==after
        finally:
            if pulse:pulse.cancel();await asyncio.gather(pulse,return_exceptions=True)
            inputs.close();bridge.input(inputs.snapshot(asyncio.get_running_loop().time()))
            if thread:
                await until(lambda:not thread.is_alive());thread.join()
            await rig.close()
    asyncio.run(run())


def test_cli_invalid_options_fail_without_opening_ui(monkeypatch):
    monkeypatch.delenv('RRV2_CLIENT_TOKEN',raising=False)
    for args,message in [(('--port','0'),'port must'),((),'RRV2_CLIENT_TOKEN')]:
        result=subprocess.run([sys.executable,'-m','rrv2.clients.teleop',*args],capture_output=True,text=True)
        assert result.returncode==2 and message in result.stderr


def test_root_focus_loss_latches_before_immediate_focus_return():
    from types import SimpleNamespace
    from rrv2.clients.teleop.window import Window
    class Root:
        def __init__(self):self.pending=[]
        def after_idle(self,callback):self.pending.append(callback)
        def focus_displayof(self):return self  # focus has already returned
    window=Window.__new__(Window);window.root=Root();window.bridge=Bridge();window.inputs=armed()
    window.inputs.press('Up')
    window.keys=Keys(window.inputs,lambda *_:None,lambda _:None,window.pulse)
    window.focus_out(SimpleNamespace(widget=window.root))
    assert not window.inputs.armed and not window.inputs.keys
    for callback in window.root.pending:callback()
    assert window.inputs.focused and not window.inputs.armed
    # Arm's child-to-root transfer must not cancel the newly armed interval.
    window.inputs.arm();window.inputs.press('Up');window.root.pending.clear()
    window.focus_out(SimpleNamespace(widget=object()))
    for callback in window.root.pending:callback()
    assert window.inputs.armed and window.inputs.keys=={'Up'}
