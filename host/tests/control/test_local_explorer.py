"""Replay the unchanged host Explorer against actual native behavior source."""
import math
from pathlib import Path
import random
import shutil
import subprocess

import pytest
from rrv2.config import ExploreConfig
from rrv2.control.exploration import Explorer, sector_ranges_mm

ROOT=Path(__file__).resolve().parents[3]
FIELDS=('cruise_mps','stop_mm','side_stop_mm','clear_mm','backup_m','backup_mps',
        'turn_outer_mps','turn_inner_ratio','turn_deg_min','turn_deg_max','turn_deg_limit',
        'steer_gain','steer_max_rads')
PHASES=('forward','backing','turning','stopped')


class Draws:
    """Explicit portable replay draws; this is not Python Random seed equivalence."""
    def __init__(self,seed):self.value=seed or 0x6d2b79f5
    def next(self):
        x=self.value;x^=(x<<13)&0xffffffff;x^=x>>17;x^=(x<<5)&0xffffffff
        self.value=x;return x
    def choice(self,values):
        assert values==(-1,1)
        return values[self.next()&1]
    def uniform(self,a,b):return a+(b-a)*self.next()/4294967296.


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    binary=tmp_path_factory.mktemp('local-explorer')/'explorer'
    result=subprocess.run([shutil.which('clang++') or shutil.which('g++'),'-std=c++11','-Wall','-Wextra','-Werror',
        '-fsanitize=address,undefined','-I',str(ROOT/'include'),str(ROOT/'src/control/explorer.cpp'),
        str(ROOT/'host/tests/control/explorer_harness.cpp'),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    return binary


def restart(cfg,seed,track=.12,now=0):
    return 'R '+' '.join(map(str,(seed,track,now,*(getattr(cfg,k) for k in FIELDS),round(cfg.stale_s*1e6),int(cfg.safe_backup))))


def row(ex,cfg,ranges,ages,heading,position,us,frames=None):
    velocity=ex.step(ranges,ages,heading,position,us/1e6,frames)
    c=ex.cliff.verdict() if ex.cliff and frames else None
    values=[us,*position,heading,len(ages),*(round(a*1e6) for a in ages),*([0]*(3-len(ages)))]
    for k in Explorer.KEYS:
        v=ranges.get(k);values.extend((int(v is not None),0 if v is None else v))
    values.extend((1,*(int(c[k]) for k in ('learning','active','left','front','right','floor_ok'))) if c else (0,0,0,0,0,0,1))
    expected=(PHASES.index(ex.state),*velocity,ex.turns,ex.backups,ex.cliffs,ex.turn_dir,
              ex.turn_target,ex.turned,ex.forward_since_turn_m,ex.backup_target_m,int(ex.pivot))
    return 'S '+' '.join(map(str,values)),expected


def compare(native,commands,expected):
    result=subprocess.run([str(native)],input='\n'.join(commands)+'\n',capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
    actual=[tuple(map(float,line.split())) for line in result.stdout.splitlines()]
    assert len(actual)==len(expected)
    for i,(a,e) in enumerate(zip(actual,expected)):
        assert a==pytest.approx(e,abs=2e-11,rel=2e-11),f'replay step {i}'
    return actual


@pytest.mark.parametrize('seed',[0,1,2,77,0xffffffff])
@pytest.mark.parametrize('scenario',['obstacle','boxed','reverse_timeout','random','stale'])
def test_seeded_replay_transitions_and_limits(native,seed,scenario):
    cfg=ExploreConfig(seed=seed,cliff_detect=False);ex=Explorer(cfg,.12);ex.rng=Draws(seed)
    commands=[restart(cfg,seed)];expected=[];position=[0.,0.];heading=0.;velocity=(0.,0.)
    inputs=random.Random(seed)
    for i in range(400):
        position[0]+=velocity[0]*math.cos(heading)*.05 if scenario!='reverse_timeout' else 0
        position[1]+=velocity[0]*math.sin(heading)*.05 if scenario!='reverse_timeout' else 0
        heading+=velocity[1]*.05
        ranges=dict.fromkeys(Explorer.KEYS,500)
        if scenario=='boxed':ranges=dict.fromkeys(Explorer.KEYS,40)
        elif scenario=='random':ranges={k:inputs.choice((None,40,60,150,500,900)) for k in Explorer.KEYS}
        elif scenario in ('obstacle','reverse_timeout') and i<100:ranges.update(front=60,left=100,right=500)
        ages=(.500001 if scenario=='stale' and i==40 else .05,)*3
        line,state=row(ex,cfg,ranges,ages,heading,tuple(position),i*50000)
        commands.append(line);expected.append(state);velocity=state[1:3]
        assert -cfg.backup_mps<=velocity[0]<=cfg.cruise_mps
        assert abs(velocity[1])<=max(cfg.steer_max_rads,cfg.turn_outer_mps*2/.12)
    compare(native,commands,expected)
    if scenario=='boxed':assert ex.backups>2 and ex.turns>2
    if scenario=='obstacle':assert ex.backups>=1 and ex.turns>=1 and ex.state=='forward'
    if scenario=='reverse_timeout':assert expected[80][0]!=PHASES.index('backing')
    if scenario=='stale':assert all(e[1:3]==(0.,0.) for e in expected[40:])


def frame(seq,cliff=False):
    # Existing host detector learns actual floor zones, then sees their loss.
    return dict(seq=seq,dist=[[700 if cliff and z%8==7 else 150 if z%8==7 else 500] for z in range(64)],
                status=[[5] for _ in range(64)])


@pytest.mark.parametrize('travel',[False,True])
def test_actual_host_cliff_verdict_bounds_reverse_and_pivot(native,travel):
    cfg=ExploreConfig(seed=7,cliff_detect=True);ex=Explorer(cfg,.12);ex.rng=Draws(7)
    commands=[restart(cfg,7)];expected=[]
    for i in range(80):
        frames={role:frame(i,cliff=i>=40) for role in ('left','center','right')}
        sectors={role:sector_ranges_mm(f,cfg) for role,f in frames.items()}
        ranges=dict(front=sectors['center'][1],front_left=sectors['left'][1],front_right=sectors['right'][1],
                    left=sectors['left'][0],right=sectors['right'][2])
        # A small admitted forward history, then stationary for cliff response.
        position=(min(max(i-22,0),15)*.001 if travel else 0.,0.)
        line,state=row(ex,cfg,ranges,(.05,)*3,0.,position,i*50000,frames)
        commands.append(line);expected.append(state)
    compare(native,commands,expected)
    assert ex.cliff.active and ex.cliffs>0
    if travel:assert any(0<e[10]<=.015 for e in expected[40:])
    else:assert any(e[11] and e[1]==0 for e in expected[40:])
    assert all(e[1:3]==(0.,0.) for e in expected[:20])


def test_restart_replays_same_seed_and_resets_all_history(native):
    cfg=ExploreConfig(seed=17,cliff_detect=False);commands=[];expected=[]
    for _ in range(3):
        commands.append(restart(cfg,17));ex=Explorer(cfg,.12);ex.rng=Draws(17)
        for i in range(200):
            ranges=dict.fromkeys(Explorer.KEYS,40 if i%40<20 else None)
            line,state=row(ex,cfg,ranges,(.05,)*2,i*.15,(i*.01,0),i*50000)
            commands.append(line);expected.append(state)
    actual=compare(native,commands,expected)
    assert actual[:200]==actual[200:400]==actual[400:]


def test_native_invalid_input_clock_limits_and_stopped_latch(native):
    result=subprocess.run([str(native),'bounds'],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr


def test_actual_host_floor_loss_hold_eventually_latches_stopped(native):
    # Eight learned floor zones per sensor but fewer than eight per sector:
    # complete loss has no qualified edge sector and produces floor_ok=False.
    cfg=ExploreConfig(seed=9,cliff_detect=True,cliff_min_zones=8)
    ex=Explorer(cfg,.12);ex.rng=Draws(9);commands=[restart(cfg,9)];expected=[]
    for i in range(110):
        frames={role:frame(i,cliff=i>=30) for role in ('left','center','right')}
        line,state=row(ex,cfg,dict.fromkeys(Explorer.KEYS,500),(.05,)*3,0.,(0.,0.),i*50000,frames)
        commands.append(line);expected.append(state)
    compare(native,commands,expected)
    assert ex.state=='stopped' and ex.reason=='no floor seen ahead for 2 s'
    assert not ex.cliffs and all(e[1:3]==(0.,0.) for e in expected[30:])


def test_thresholds_zero_backup_and_explicit_stop(native):
    cfg=ExploreConfig(seed=42,cliff_detect=False,backup_m=0,turn_deg_min=5,turn_deg_max=5)
    ex=Explorer(cfg,.12);ex.rng=Draws(42);commands=[restart(cfg,42)];expected=[]
    samples=[(dict.fromkeys(Explorer.KEYS,70),(.5,),0.,0),
             (dict(front=69,front_left=500,front_right=500,left=50,right=50),(.5,),0.,1),
             (dict.fromkeys(Explorer.KEYS,500),(.5,),-math.pi,2)]
    for ranges,ages,heading,us in samples:
        line,state=row(ex,cfg,ranges,ages,heading,(0.,0.),us)
        commands.append(line);expected.append(state)
    compare(native,commands,expected)
    assert expected[0][0]==0 and expected[1][0]==2 and expected[1][1]>=0
    commands.append('X');commands.append(commands[-2])
    result=subprocess.run([str(native)],input='\n'.join(commands)+'\n',capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
    last=tuple(map(float,result.stdout.splitlines()[-1].split()))
    assert last[0]==3 and last[1:3]==(0.,0.)
