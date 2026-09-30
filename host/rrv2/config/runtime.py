"""Owner-local lookup seam; T03b supplies resolution, never composition."""
from .profiles import Profile
from .snapshot import ConfigSnapshot


def snapshot_for(profile: Profile) -> ConfigSnapshot | None:
    return None
