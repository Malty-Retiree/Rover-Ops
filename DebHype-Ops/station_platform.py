"""Classify the local Linux station without changing it.

This is intentionally a policy statement for Rover Ops' portable core, not a
claim that every controller, audio device, or board peripheral is supported.
"""
from pathlib import Path
import platform


def read_os_release(path="/etc/os-release"):
    """Return the small, shell-escaped key/value format used by os-release."""
    values = {}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key] = value.strip().strip('"').strip("'")
    return values


def normalize_architecture(machine):
    aliases = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "x86_64", "amd64": "x86_64"}
    return aliases.get(machine.lower(), machine.lower() or "unknown")


def classify_station(os_release=None, machine=None):
    """Return a stable, informational compatibility classification.

    `supported` means the Python/browser station core has a test path. It never
    means a particular SBC's radios, audio, or controller stack is approved.
    """
    os_release = os_release if os_release is not None else read_os_release()
    architecture = normalize_architecture(machine or platform.machine())
    distro = os_release.get("ID", "unknown").lower()
    version = os_release.get("VERSION_ID", "unknown")
    armbian = distro == "armbian" or "armbian" in os_release.get("PRETTY_NAME", "").lower()
    debian_bookworm = distro == "debian" and version == "12"

    if architecture == "arm64" and armbian:
        tier = "supported_core"
        detail = "ARM64 Armbian station core; verify this board is currently Armbian Standard Support."
    elif architecture == "arm64" and debian_bookworm:
        tier = "supported_core"
        detail = "ARM64 Debian 12 station core."
    elif architecture == "x86_64" and debian_bookworm:
        tier = "supported_core"
        detail = "x86_64 Debian 12 station core."
    elif architecture == "arm64":
        tier = "review_required"
        detail = "ARM64 is portable-core eligible; validate this distribution and board before field use."
    else:
        tier = "review_required"
        detail = "This distribution or architecture has not completed the Rover Ops station acceptance path."

    return {
        "architecture": architecture,
        "distro": distro,
        "version": version,
        "pretty_name": os_release.get("PRETTY_NAME", "unknown"),
        "tier": tier,
        "detail": detail,
        "peripherals": "Controller, Bluetooth, audio, camera, and GPIO paths require local hardware validation.",
        "read_only": True,
    }
