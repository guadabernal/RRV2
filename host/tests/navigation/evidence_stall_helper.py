import os
from pathlib import Path
import pickle
import stat
import sys
import time

from rrv2.navigation.evidence_io import prepare

request = pickle.loads(sys.stdin.buffer.read(16385))
assert stat.S_ISREG(os.stat(request.path).st_mode)
Path(os.environ['RRV2_EVIDENCE_WITNESS']).write_text(str(os.getpid()))
time.sleep(float(os.environ.get('RRV2_EVIDENCE_DELAY', '5')))
sys.stdout.buffer.write(pickle.dumps(prepare(request)))
