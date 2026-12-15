"""Reviewed rover profiles; profile selection never grants control authority."""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
PROFILE_DIRECTORY = ROOT / "profiles"
REQUIRED = {"id", "version", "manufacturer", "product", "support", "capabilities", "onboarding", "notes"}
SUPPORT = {"supported", "detect_only", "unsupported"}


def _profile(path):
    try:
        value = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("Invalid rover profile: " + path.name) from error
    if not isinstance(value, dict) or set(value) != REQUIRED | {"hosts", "operating_system", "ros_distribution", "optional_capabilities"}:
        # Optional keys are normalized below; unknown profile fields must be reviewed.
        allowed = REQUIRED | {"hosts", "operating_system", "ros_distribution", "optional_capabilities", "probe"}
        if not isinstance(value, dict) or not REQUIRED <= set(value) or set(value) - allowed:
            raise ValueError("Invalid rover profile fields: " + path.name)
    if not isinstance(value["id"], str) or not value["id"] or value["support"] not in SUPPORT:
        raise ValueError("Invalid rover profile identity: " + path.name)
    if isinstance(value["version"], bool) or not isinstance(value["version"], int) or value["version"] < 1:
        raise ValueError("Invalid rover profile version: " + path.name)
    for field in ("capabilities", "optional_capabilities", "hosts"):
        value.setdefault(field, [])
        if not isinstance(value[field], list) or not all(isinstance(item, str) and item for item in value[field]):
            raise ValueError("Invalid rover profile " + field + ": " + path.name)
    if not isinstance(value["onboarding"], dict) or not all(isinstance(flag, bool) for flag in value["onboarding"].values()):
        raise ValueError("Invalid rover profile onboarding: " + path.name)
    value.setdefault("probe", {})
    if not isinstance(value["probe"], dict):
        raise ValueError("Invalid rover profile probe: " + path.name)
    return value


def all_profiles(directory=PROFILE_DIRECTORY):
    profiles = [_profile(path) for path in sorted(Path(directory).glob("*.json"))]
    ids = [profile["id"] for profile in profiles]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate rover profile id")
    return profiles


def get_profile(profile_id, directory=PROFILE_DIRECTORY):
    if not isinstance(profile_id, str) or not profile_id:
        raise ValueError("A rover profile is required")
    for profile in all_profiles(directory):
        if profile["id"] == profile_id:
            return profile
    raise ValueError("Unknown rover profile")


def public_profile(profile):
    """Return reviewed metadata only; profiles contain no connection data."""
    return dict(profile)
