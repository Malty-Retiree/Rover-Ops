"""Shared, validated next-session forward speed for navigation and motor guard."""
import json
import math
from pathlib import Path

MIN_SPEED = 0.10
MAX_SPEED = 1.30  # Waveshare UGV Rover published chassis maximum, not an autonomy guarantee.
DEFAULT_SPEED = 0.25


def validate_speed(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise ValueError('Forward speed must be a number in m/s')
    speed = float(value)
    if not math.isfinite(speed) or not MIN_SPEED <= speed <= MAX_SPEED:
        raise ValueError('Forward speed must be between 0.10 and 1.30 m/s')
    return speed


def load_profile(root=Path('/home/ws/ugv_ws')):
    path = root / 'rover-ops-speed.json'
    if not path.exists():
        return DEFAULT_SPEED
    # Invalid profiles fail startup instead of silently raising the speed.
    return validate_speed(json.loads(path.read_text())['forward_mps'])
