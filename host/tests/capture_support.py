"""Read captures only after the writer has issued durable receipts."""
import uuid
from rrv2.protocol.types import Ok
from rrv2.storage.store import HistoryReader


def exported_text(recorder):
    destination = recorder.path / ('export-' + uuid.uuid4().hex + '.jsonl')
    with HistoryReader(recorder.path) as reader:
        reader.export_jsonl(destination)
    return destination.read_text()


async def capture_text(recorder):
    result = await recorder.flush()
    assert type(result) is Ok, (result, recorder.last_error, recorder.dropped,
                               len(recorder.pending), recorder.count, recorder.durable_count)
    return exported_text(recorder)
