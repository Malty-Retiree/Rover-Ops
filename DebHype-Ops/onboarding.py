"""Persisted, explicit onboarding progress for one local Rover Ops station."""
import json
import os
import time
from pathlib import Path

from profiles import get_profile


STATES = ("unidentified", "identified", "trusted", "inspected", "commissioned", "operational", "needs_review")
DEFAULT = {"state": "unidentified", "profile_id": None, "profile_version": None, "updated_at": None, "probe": None}


def connection_plan(profile, config):
    """Describe prerequisites without probing or changing a rover.

    Values are deliberately limited to station-local configuration facts. This
    makes the first-use path useful while a Waveshare rover is powered off.
    """
    onboarding = profile["onboarding"]
    host = config.get("rover_host", "")
    user = config.get("rover_user", "")
    key = Path(config.get("ssh_key_path", "")).expanduser()
    known_hosts = Path(config.get("known_hosts_path", "")).expanduser()
    steps = []
    if onboarding.get("vendor_network_setup_required"):
        steps.append({"id": "vendor_network", "complete": False,
                      "detail": "Complete the vendor's first-use network setup and record a stable rover address."})
    steps.extend([
        {"id": "rover_address", "complete": bool(host),
         "detail": "Station rover address: " + (host or "not configured")},
        {"id": "rover_account", "complete": bool(user),
         "detail": "Station Linux account: " + (user or "not configured")},
        {"id": "operator_key", "complete": key.is_file(),
         "detail": "Operator SSH key: " + (str(key) if key.is_file() else "not found")},
    ])
    if onboarding.get("requires_pinned_ssh_host_key"):
        steps.append({"id": "pinned_host_key", "complete": known_hosts.is_file() and known_hosts.stat().st_size > 0,
                      "detail": "Pinned SSH host-key record: " + ("present" if known_hosts.is_file() and known_hosts.stat().st_size > 0 else "not found")})
    if onboarding.get("requires_read_only_inspection"):
        steps.append({"id": "read_only_probe", "complete": False,
                      "detail": "After the above is verified, run the read-only compatibility probe."})
    return {"profile_id": profile["id"], "support": profile["support"], "steps": steps,
            "note": "This plan is local evidence only. It does not contact, trust, arm, deploy, or move a rover."}


class Onboarding:
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        if not self.path.exists():
            return dict(DEFAULT)
        try:
            value = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("Onboarding record is invalid") from error
        # Records written before read-only probe evidence existed remain safe:
        # they are migrated in memory and written on the next explicit update.
        if set(value) == set(DEFAULT) - {"probe"}:
            value["probe"] = None
        if set(value) != set(DEFAULT) or value["state"] not in STATES or (value["probe"] is not None and not isinstance(value["probe"], dict)):
            raise ValueError("Onboarding record is invalid")
        if value["state"] == "unidentified":
            if value["profile_id"] is not None or value["profile_version"] is not None:
                raise ValueError("Onboarding record is invalid")
        else:
            profile = get_profile(value["profile_id"])
            if value["profile_version"] != profile["version"]:
                value["state"] = "needs_review"
        return value

    def _write(self, value):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".new")
        temporary.write_text(json.dumps(value, sort_keys=True) + "\n")
        temporary.chmod(0o600)
        os.replace(temporary, self.path)
        return value

    def select_profile(self, profile_id):
        profile = get_profile(profile_id)
        return self._write({"state": "identified", "profile_id": profile["id"],
                            "profile_version": profile["version"], "updated_at": time.time()})

    def advance(self, target, *, host_key_pinned=False, rover_connected=False):
        current = self.read()
        transitions = {
            ("identified", "trusted"): host_key_pinned,
            ("trusted", "inspected"): rover_connected,
            ("inspected", "commissioned"): False,
            ("commissioned", "operational"): False,
        }
        if (current["state"], target) not in transitions:
            raise ValueError("This onboarding transition is not available")
        if not transitions[(current["state"], target)]:
            raise ValueError("This onboarding transition needs an external, explicit safety check")
        current["state"], current["updated_at"] = target, time.time()
        return self._write(current)

    def mark_needs_review(self):
        current = self.read()
        if current["state"] == "unidentified":
            return current
        current["state"], current["updated_at"] = "needs_review", time.time()
        return self._write(current)

    def record_probe(self, assessment):
        """Store sanitized read-only evidence; a mismatch cannot be ignored."""
        current = self.read()
        if current["profile_id"] is None or assessment.get("profile_id") != current["profile_id"]:
            raise ValueError("Probe does not match the selected rover profile")
        current["probe"] = assessment
        current["updated_at"] = time.time()
        if assessment.get("compatible") is not True:
            current["state"] = "needs_review"
        return self._write(current)
