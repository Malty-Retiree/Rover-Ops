"""Evaluate read-only rover inventory against a reviewed profile."""
import time


def _finding(name, expected, observed, ok):
    return {"name": name, "expected": expected, "observed": observed, "ok": bool(ok)}


def assess(profile, inventory):
    """Return evidence only. This function cannot change rover or onboarding state."""
    if not isinstance(inventory, dict):
        raise ValueError("Invalid rover inventory")
    rules = profile.get("probe", {})
    findings = []
    architectures = rules.get("architectures")
    if architectures:
        observed = inventory.get("machine")
        findings.append(_finding("host architecture", architectures, observed, observed in architectures))
    for field, label in (("os_id", "operating-system id"), ("os_codename", "operating-system codename"),
                         ("ros_distribution", "ROS distribution")):
        if field in rules:
            observed = inventory.get(field)
            findings.append(_finding(label, rules[field], observed, observed == rules[field]))
    for filename in rules.get("required_files", []):
        present = inventory.get("reviewed_files", {}).get(filename) is True
        findings.append(_finding("reviewed resource " + filename, "present", "present" if present else "missing", present))
    compatible = bool(inventory.get("read_only") is True) and all(item["ok"] for item in findings)
    return {"profile_id": profile["id"], "profile_version": profile["version"], "compatible": compatible,
            "read_only": inventory.get("read_only") is True, "checked_at": time.time(), "findings": findings,
            "inventory": inventory}
