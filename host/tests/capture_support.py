"""Read captures only after the writer has issued durable receipts."""
import uuid
import json
from rrv2.protocol.types import Ok
from rrv2.storage.store import HistoryReader, _json_value
from rrv2.storage.codec import decode
from rrv2.mapping.values import STATE_BYTES


def exported_text(recorder):
    destination = recorder.path / ('export-' + uuid.uuid4().hex + '.jsonl')
    with HistoryReader(recorder.path) as reader:
        reader.export_jsonl(destination)
    rows = []
    for line in destination.read_text().splitlines():
        row = json.loads(line)
        if 'value_hex' not in row:
            continue
        value = decode(bytes.fromhex(row['value_hex']), STATE_BYTES, 32768)
        value = value['record'] if value['kind'] == 'event' else dict(ordinal=int(row['ordinal']), **value)
        rows.append(json.dumps(_json_value(value)))
    return '\n'.join(rows) + '\n'


async def capture_text(recorder):
    result = await recorder.flush()
    assert type(result) is Ok, (result, recorder.last_error, recorder.dropped,
                               len(recorder.pending), recorder.count, recorder.durable_count)
    return exported_text(recorder)
