"""Source runs retain repository defaults; installed runs use the working directory."""
from pathlib import Path

DEMO_TOKEN = "0" * 32
_SOURCE_ROOT = Path(__file__).resolve().parents[3]
ROOT = _SOURCE_ROOT if (_SOURCE_ROOT / "contracts" / "config").is_dir() else Path.cwd()
