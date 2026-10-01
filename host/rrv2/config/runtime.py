"""Owner-local candidate lookup, called before session owners initialize."""
from .profiles import Profile
from .snapshot import ConfigSnapshot


def snapshot_for(profile: Profile) -> ConfigSnapshot | None:
    resolution = getattr(profile, '_resolution', None)
    return None if resolution is None else resolution.snapshot
