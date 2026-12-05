"""Local Rover Ops station settings.

Only ``config.json`` is machine-specific and it is intentionally excluded from
Git.  Copy ``config.example.json`` on a new station, then adjust it for that
station.  Nothing in this module opens a network connection or commands a
rover.
"""
import json
import os
from pathlib import Path
import re


DEFAULTS = {
    # A public-safe placeholder. The station owner supplies the address from
    # the Waveshare setup page or a local DNS/Tailscale name.
    "rover_host": "rover.local",
    "rover_user": "ws",
    "ssh_key_path": "~/.ssh/id_ed25519_rover_ops",
    "known_hosts_path": "~/.ssh/rover_ops_known_hosts",
    "factory_camera_port": 5000,
    "capture_device": "default",
    "playback_device": "default",
}


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _host(value):
    value = _text(value, "rover_host")
    if len(value) > 253 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]*", value):
        raise ValueError("rover_host must be an IP address or simple host name")
    return value


def _user(value):
    value = _text(value, "rover_user")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,31}", value):
        raise ValueError("rover_user must be a simple Linux account name")
    return value


def load_config(root=None):
    """Return validated station settings, with safe documented defaults."""
    root = Path(root) if root else Path(__file__).resolve().parent
    path = root / "config.json"
    values = dict(DEFAULTS)
    if path.exists():
        try:
            supplied = json.loads(path.read_text())
        except json.JSONDecodeError as error:
            raise ValueError("config.json is not valid JSON") from error
        if not isinstance(supplied, dict):
            raise ValueError("config.json must contain an object")
        unknown = set(supplied) - set(DEFAULTS)
        if unknown:
            raise ValueError("config.json has unknown setting(s): " + ", ".join(sorted(unknown)))
        values.update(supplied)
    values["rover_host"] = _host(values["rover_host"])
    values["rover_user"] = _user(values["rover_user"])
    for name in ("ssh_key_path", "known_hosts_path", "capture_device", "playback_device"):
        values[name] = _text(values[name], name)
    port = values["factory_camera_port"]
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("factory_camera_port must be a whole number from 1 to 65535")
    values["ssh_key_path"] = str(Path(os.path.expanduser(values["ssh_key_path"])))
    values["known_hosts_path"] = str(Path(os.path.expanduser(values["known_hosts_path"])))
    return values


def save_connection(root, rover_host, rover_user):
    """Atomically retain a new owner-selected rover address for this station."""
    root = Path(root)
    current = load_config(root)
    current["rover_host"] = _host(rover_host)
    current["rover_user"] = _user(rover_user)
    # Keep a local config understandable and editable by its owner.  The key
    # remains a path, never key material, and the file is owner-readable only.
    path = root / "config.json"
    temporary = path.with_suffix(".new")
    temporary.write_text(json.dumps(current, indent=2) + "\n")
    temporary.chmod(0o600)
    temporary.replace(path)
    return load_config(root)


def ssh_options(config):
    return [
        "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "UserKnownHostsFile=" + config["known_hosts_path"],
        "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=5",
        "-o", "ServerAliveCountMax=2",
    ]


def target(config):
    return config["rover_user"] + "@" + config["rover_host"]


def camera_url(config):
    return "http://" + config["rover_host"] + ":" + str(config["factory_camera_port"]) + "/video_feed"
