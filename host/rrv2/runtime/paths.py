"""Repository-relative runtime defaults, independent of the launcher location."""
from pathlib import Path

DEMO_TOKEN = "0" * 32
ROOT = Path(__file__).resolve().parents[3]
