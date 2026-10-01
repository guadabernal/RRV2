"""Independent actual runtime/transport providers, with synthetic peers only."""
import asyncio
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import shutil
import subprocess
import pytest
from test_negotiated_runtime import (FleetServer, DEMO_TOKEN, PolicyOptions, connect,
    finish_upgrade, V, until, Writer, Session, Profile)
from rrv2.protocol.types import Grant, Identity, LegacyIdentity, Revision, Ok, Error, Code
from rrv2.protocol.features import AuthorityRequest, RequestMeta, Event, Metric
from rrv2.protocol.feature_wire import encode_event
from rrv2.protocol.contracts import Offer
from rrv2.protocol.negotiation import select_offer

ROOT = Path(__file__).resolve().parents[3]
REVISION = Revision(1, 2, bytes([3])*32)

def request():
    return AuthorityRequest(RequestMeta(V.identity, 12345), 'acquire', 55, 0, 1, 300, REVISION.active_hash)

async def opened(tmp_path, features=15):
    server = FleetServer(DEMO_TOKEN, capture_dir=tmp_path,
                         protocol_options=PolicyOptions('prefer_v2', features))
    reader, writer, task = await connect(server)
    session = await finish_upgrade(server, reader, writer, features=features)
    return server, reader, writer, task, session

async def close(server, reader, writer, task):
    if writer.gate: writer.gate.set()
    reader.feed_eof()
    await task
    await server.close()


def test_grant_inert_validation_and_native_parity(tmp_path):
    grant = Grant(V.identity, 1, 2**64-1, 2**64-1, REVISION)
    assert grant.identity is V.identity or grant.identity == V.identity
    with pytest.raises(FrozenInstanceError): grant.epoch = 4
    for changes in ({'identity':LegacyIdentity(1,10)}, {'owner_id':0}, {'epoch':True},
                    {'expires_us':-1}, {'epoch':2**64}, {'revision':Revision(0,2,bytes([1])*32)},
                    {'revision':Revision(1,0,bytes([1])*32)}, {'revision':Revision(1,2,bytes(32))}):
        with pytest.raises(ValueError): replace(grant, **changes)
    binary = tmp_path/'authority-provider'
    result = subprocess.run([shutil.which('clang++') or shutil.which('g++'), '-std=c++11',
        '-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-I',str(ROOT/'include'),
        str(ROOT/'host/tests/fixtures/wire/authority_provider.cpp'),'-o',str(binary)],capture_output=True,text=True)
    assert result.returncode == 0, result.stderr
    subprocess.run([str(binary)],check=True,capture_output=True,text=True)


def test_health_required_for_authority_selection():
    for mask in (7, 71, 199):
        with pytest.raises(ValueError): PolicyOptions('prefer_v2', mask)
    opts = PolicyOptions('prefer_v2',15)
    assert select_offer(opts,Offer(2,2,7),3).supported == 3
    assert select_offer(opts,Offer(2,2,15),3).supported == 15
    with pytest.raises(ValueError): select_offer(opts,Offer(2,2,7,4),3)
    assert PolicyOptions('prefer_v2',3).supported == 3
    assert PolicyOptions().supported == 0


def test_assignment_matches_wire_and_early_grant_during_drain(tmp_path):
    async def run():
        server,r,w,t,s = await opened(tmp_path)
        assigned, received = [], []
        try:
            w.gate = asyncio.Event()
            async def observe(event):
                received.append(event)
                assert assigned and next(m.value for m in event.metrics if m.id == 14) == assigned[0].command_seq
                return Ok(None)
            server.control.receive_feature = observe
            operation = asyncio.create_task(server.control.feature_sender(V.identity)(request(),
                assigned=lambda meta: assigned.append(meta) or Ok(None)))
            await until(lambda:len(assigned)==1 and w.frames[-1].kind==10)
            assert not operation.done()
            assert assigned[0] == RequestMeta(V.identity,w.frames[-1].seq)
            assert assigned[0].command_seq != request().meta.command_seq
            event = Event(V.identity,1,100,None,None,5,9,0,None,0,
                tuple(Metric(i,value) for i,value in ((11,55),(12,1),(13,300100),(14,assigned[0].command_seq),(15,1),(16,0))))
            kind,payload = encode_event(event)
            r.feed_data(V.frame(kind,8,payload).encode())
            await until(lambda:received)
            assert not operation.done() and not w.closed
            w.gate.set(); assert await operation == Ok(None)
            assert not s.ready  # neither receipt nor this fake owner grants readiness
        finally: await close(server,r,w,t)
    asyncio.run(run())


@pytest.mark.parametrize('case',['error','exception','awaitable','malformed','stale','reused'])
def test_callback_rejection_consumes_sequence_without_writing(tmp_path,case):
    async def run():
        server,r,w,t,s = await opened(tmp_path)
        seen=[];before=len(w.frames)
        try:
            def assigned(meta):
                seen.append(meta)
                if case=='error':return Error(Code.BUSY)
                if case=='exception':raise ValueError('private details')
                if case=='awaitable':
                    async def invalid():return Ok(None)
                    return invalid()
                if case in ('stale','reused'):
                    replacement=Session(1,10 if case=='reused' else 11,Writer(),Profile(),3,'replacement','fake',1,0)
                    server.registry.register(replacement)
                    return Ok(None)
                return None
            result=await server.control.feature_sender(V.identity)(request(),assigned=assigned)
            assert result==Error(Code.BUSY if case=='error' else Code.STALE if case in ('stale','reused') else Code.FAILED)
            assert len(w.frames)==before and len(seen)==1 and not w.closed
            if case not in ('stale','reused'):
                assert await server.control.feature_sender(V.identity)(request())==Ok(None)
                assert w.frames[-1].seq==seen[0].command_seq+1
            else:
                assert not server.sessions[s.key].writer.closed
        finally:await close(server,r,w,t)
    asyncio.run(run())


def test_preassignment_rejection_and_cancel(tmp_path):
    async def run():
        server,r,w,t,s=await opened(tmp_path,3)
        seen=[]
        try:
            send=server.control.feature_sender(V.identity)
            assert await send(request(),assigned=lambda m:seen.append(m))==Error(Code.UNSUPPORTED)
            assert await send(request(),completion=True,assigned=lambda m:None)==Error(Code.INVALID)
            assert not seen
            operation=asyncio.create_task(send(request(),assigned=lambda m:seen.append(m)))
            operation.cancel()
            with pytest.raises(asyncio.CancelledError):await operation
            assert not seen and not w.closed
        finally:await close(server,r,w,t)
    asyncio.run(run())


@pytest.mark.parametrize('case',['failed','cancel','replacement','replacement_failure'])
def test_assigned_write_failure_or_cancellation_fences_captured_connection(tmp_path,case):
    async def run():
        server,r,w,t,s=await opened(tmp_path)
        assigned=[]
        try:
            w.gate=asyncio.Event()
            operation=asyncio.create_task(server.control.feature_sender(V.identity)(request(),
                assigned=lambda m:assigned.append(m) or Ok(None)))
            await until(lambda:assigned)
            if case=='replacement_failure':
                replacement=Session(1,10,Writer(),Profile(),3,'replacement','fake',1,0)
                server.registry.register(replacement)
                assert await operation==Error(Code.STALE)
                assert not replacement.writer.closed
            elif case=='failed':
                assert await operation==Error(Code.FAILED)
            else:
                if case=='replacement':
                    replacement=Session(1,10,Writer(),Profile(),3,'replacement','fake',1,0)
                    server.registry.register(replacement)
                operation.cancel()
                with pytest.raises(asyncio.CancelledError):await operation
                if case=='replacement':assert not replacement.writer.closed
            assert w.closed
        finally:await close(server,r,w,t)
    asyncio.run(run())


def test_concurrent_assigned_requests_get_actual_distinct_sequences(tmp_path):
    from test_host_transport_migration import host_deadlines_version, assert_blocked_assignments
    version = host_deadlines_version()
    async def run():
        server,r,w,t,s=await opened(tmp_path)
        seen=[]
        tasks=[]
        initial_seq, first_frame = s.tx_seq, len(w.frames)
        try:
            send=server.control.feature_sender(V.identity)
            w.gate=asyncio.Event()
            tasks=[asyncio.create_task(send(request(),assigned=lambda m:seen.append(m) or Ok(None))) for _ in range(3)]
            await until(lambda:len(seen)==(3 if version==0 else 1))
            await asyncio.sleep(0)  # all contenders get a turn while the first drain stays blocked
            assert_blocked_assignments(version, seen, w.frames[first_frame:], tasks,
                initial_seq=initial_seq, tx_seq=s.tx_seq, identity=V.identity)
            assert not w.closed
            w.gate.set()
            assert await asyncio.wait_for(asyncio.gather(*tasks),3)==[Ok(None)]*3
            assert [m.command_seq for m in seen]==[f.seq for f in w.frames[first_frame:]]
            assert [m.command_seq for m in seen]==list(range(initial_seq+1,initial_seq+4))
            assert all(m.identity==V.identity for m in seen)
            assert all((f.robot_id,f.boot_id,f.session_id)==(V.robot_id,V.boot_id,V.session_id)
                       for f in w.frames[first_frame:])
        finally:
            w.gate.set()
            for operation in tasks:
                if not operation.done():operation.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            await close(server,r,w,t)
    asyncio.run(run())


@pytest.mark.parametrize("use_receipt", [False, True])
def test_cancel_during_async_policy_seal_has_no_late_receipt_or_write(tmp_path,monkeypatch,use_receipt):
    async def run():
        server,r,w,t,s=await opened(tmp_path)
        seen=[]; entered=asyncio.Event(); release=asyncio.Event()
        policy=server.transport._policies[id(s)][0]
        encode=policy.encode
        async def suspended(frame):
            entered.set()
            await release.wait()
            return encode(frame)
        monkeypatch.setattr(policy,'encode',suspended)
        before=len(w.frames)
        try:
            operation=asyncio.create_task(server.control.feature_sender(V.identity)(request(),
                assigned=(lambda meta:seen.append(meta) or Ok(None)) if use_receipt else None))
            await entered.wait()
            operation.cancel()
            with pytest.raises(asyncio.CancelledError):await operation
            release.set();await asyncio.sleep(0)
            assert not seen and len(w.frames)==before and w.closed==use_receipt
            if use_receipt:
                assert await server.control.feature_sender(V.identity)(request())==Error(Code.STALE)
            else:
                assert server.transport.current(s,V.identity)  # omitted callback retains legacy cancellation
        finally:
            release.set();monkeypatch.undo();await close(server,r,w,t)
    asyncio.run(run())
