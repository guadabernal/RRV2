from dataclasses import replace

from rrv2.mapping.fusion import Eligibility
from rrv2.mapping.shared_values import Source
from rrv2.mapping.values import Observation, ObservationId
from rrv2.storage.store import DurableStore
from test_shared_maps import build, event, workspace
from test_shared_membership_eligibility import finish


def native_observation():
    raw = bytearray(22 + 16*19)
    raw[:2] = b'\1\1'
    raw[11:13] = bytes((16, 1))
    return Observation(ObservationId(1, 2, 'tof:0', 1), None, None, 'odom/r1', 100,
                       None, None, (0., 0., 0.), b'\0'+raw, 'tof')


def test_enrichment_retracts_selected_prefix_without_expanding_it(tmp_path):
    path = tmp_path/'source'
    store = DurableStore(path)
    original = native_observation()
    receipt = store.commit(event(original))
    selected = Source('source', str(path), store.source, receipt['ordinal'])
    selection = workspace(tmp_path, [selected])
    first = build(selection)
    check = Eligibility(selection, first)
    try:
        assert finish(check) is True
    finally:
        check.close()
    updated = replace(original, native_epoch=3, sensor_generation=4, serialized_ms=0)
    receipt = store.commit(event(updated))
    assert receipt['changed'] and not receipt['inserted'] and receipt['ordinal'] == selected.watermark
    store.commit(event(replace(updated, id=replace(updated.id, sequence=2), acquired_us=200)))
    check = Eligibility(selection, first)
    try:
        assert finish(check) is False
    finally:
        check.close()
    second = build(selection, 2)
    assert second.sources[0][2] == selected.watermark
    check = Eligibility(selection, second)
    try:
        assert finish(check) is True
    finally:
        check.close()
    store.close()


def test_selected_sources_merge_compatible_unknown_source_fields(tmp_path):
    original = native_observation()
    sources = []
    for name, value in (('a', original), ('b', replace(original, sensor_generation=4))):
        store = DurableStore(tmp_path/name)
        receipt = store.commit(event(value))
        sources.append(Source(name, str(store.directory), store.source, receipt['ordinal']))
        store.close()
    selection = workspace(tmp_path, sources)
    revision = build(selection)
    check = Eligibility(selection, revision)
    try:
        assert finish(check) is True
    finally:
        check.close()
