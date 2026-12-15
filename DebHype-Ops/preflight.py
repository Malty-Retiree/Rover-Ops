#!/usr/bin/env python3
"""Read-only Rover Ops station readiness report.

Use this before the first field session and after changing a controller,
network, or local configuration.  It never connects a manual lease, starts a
mapping session, arms, or sends a motor command.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

from settings import camera_url, load_config, ssh_options, target
from station_platform import classify_station


def check(name, ok, detail):
    return {"name": name, "ok": bool(ok), "detail": detail}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit the report as JSON")
    parser.add_argument("--network", action="store_true", help="also make one read-only SSH identity check")
    args = parser.parse_args()
    report = []
    try:
        config = load_config()
        report.append(check("Station configuration", True, "config.json is valid"))
    except ValueError as error:
        report.append(check("Station configuration", False, str(error)))
        config = None
    report.append(check("Python", sys.version_info >= (3, 9), sys.version.split()[0]))
    platform_report = classify_station()
    report.append(check("Station platform", platform_report["tier"] == "supported_core",
                        platform_report["detail"] + " " + platform_report["peripherals"]))
    station_root = Path.home() / ".local/share/rover-ops"
    installed = (station_root / "server.py").is_file() and (station_root / ".venv/bin/python").exists()
    report.append(check("Rover Ops service", installed,
                        str(station_root) if installed else "Install the station before running preflight"))
    devices = [p.read_text().strip() for p in Path("/sys/class/input").glob("js*/device/name")
               if p.is_file()]
    report.append(check("Controller", bool(devices), ", ".join(devices) if devices else "No USB/Bluetooth joystick detected"))
    if config:
        key = Path(config["ssh_key_path"])
        known_hosts = Path(config["known_hosts_path"])
        report.append(check("Rover SSH key", key.is_file(), str(key)))
        report.append(check("Pinned rover host key", known_hosts.is_file(), str(known_hosts)))
        report.append(check("Camera address", True, camera_url(config)))
        if args.network:
            command = ["ssh", "-T", "-i", str(key), *ssh_options(config), target(config), "true"]
            try:
                result = subprocess.run(command, capture_output=True, text=True, timeout=12)
                detail = "Read-only SSH identity check passed" if result.returncode == 0 else (result.stderr.strip() or "SSH refused")[-240:]
                report.append(check("Rover read-only link", result.returncode == 0, detail))
            except (OSError, subprocess.TimeoutExpired) as error:
                report.append(check("Rover read-only link", False, str(error)))
    else:
        report.append(check("Rover SSH", False, "Fix station configuration first"))
    result = {"ready": all(item["ok"] for item in report), "checks": report,
              "platform": platform_report,
              "note": "This check never arms, moves, maps, or changes rover state."}
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("ROVER OPS · READINESS CHECK")
        for item in report:
            print(("PASS" if item["ok"] else "CHECK") + "  " + item["name"] + " — " + item["detail"])
        print("\n" + result["note"])
        if not result["ready"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
