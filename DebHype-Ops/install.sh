#!/bin/sh
# Guided installer for the local Linux operations station.
# It never connects to, configures, arms, or moves a rover.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
DEST=${ROVER_OPS_INSTALL_DIR:-"$HOME/.local/share/rover-ops"}
COMMUNICATIONS=""
DEVELOPER=0
START_SERVICE=1
ASSUME_YES=0

usage() {
  cat <<'EOF'
Usage: ./install.sh [options]

Options:
  --communications       Install the optional GGWave communications add-on
  --no-communications    Install the operator station without GGWave
  --developer            Include controller/audio inspection tools
  --no-service           Install files but do not enable the user service
  --yes                  Accept defaults without prompts
  -h, --help             Show this help

The default interactive install includes communications and starts the local
service. In non-interactive use, communications are included unless disabled.
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --communications) COMMUNICATIONS=1 ;;
    --no-communications) COMMUNICATIONS=0 ;;
    --developer) DEVELOPER=1 ;;
    --no-service) START_SERVICE=0 ;;
    --yes) ASSUME_YES=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

ask() {
  question=$1
  default=$2
  if [ "$ASSUME_YES" -eq 1 ] || [ ! -t 0 ]; then
    return "$default"
  fi
  printf '%s ' "$question"
  IFS= read -r answer || answer=''
  case "$answer" in
    y|Y|yes|YES) return 0 ;;
    n|N|no|NO) return 1 ;;
    '') return "$default" ;;
    *) echo "Please answer y or n." >&2; ask "$question" "$default" ;;
  esac
}

if [ -z "$COMMUNICATIONS" ]; then
  if ask "Install optional GGWave communications? [Y/n]" 0; then COMMUNICATIONS=1; else COMMUNICATIONS=0; fi
fi
if [ "$ASSUME_YES" -eq 0 ] && [ -t 0 ] && [ "$DEVELOPER" -eq 0 ]; then
  if ask "Include controller and audio inspection tools? [y/N]" 1; then DEVELOPER=1; fi
fi

# Resolve relative destinations in the caller's directory. Unit directives
# are line-oriented, including when a symlink resolves to the actual target.
DEST=$(python3 - "$DEST" <<'PYTHON'
import sys
from pathlib import Path
dest = str(Path(sys.argv[1]).resolve())
if any(ord(ch) < 32 or ord(ch) == 127 for ch in dest):
    sys.exit("Install directory contains a control character")
print(dest)
PYTHON
)
echo "Installing Rover Ops into $DEST"
mkdir -p "$DEST"
VENV="$DEST/.venv"

# Core station: dashboard, guarded manual link, configuration, and read-only
# readiness checks. Communications and developer tools are added below.
CORE_FILES="app.js audio_service.py cli.py companion.html companion.js companion_tls.py config.example.json ggwave_store.py index.html joystick_service.py manual_link.py onboarding.py paired_server.py pairing.py preflight.py probe.py profiles.py requirements-core.txt requirements-communications.txt requirements.txt rover-ops.service rover_control.py server.py settings.py station_platform.py style.css VERSION"
for file in $CORE_FILES; do
  install -m 0644 "$ROOT/$file" "$DEST/$file"
done
mkdir -p "$DEST/profiles"
for file in "$ROOT"/profiles/*.json; do
  install -m 0644 "$file" "$DEST/profiles/$(basename "$file")"
done

if [ "$DEVELOPER" -eq 1 ]; then
  for file in audio_probe.py controller_profile.py joystick_inspect.py; do
    install -m 0644 "$ROOT/$file" "$DEST/$file"
  done
fi

if [ ! -f "$DEST/config.json" ]; then
  install -m 0600 "$ROOT/config.example.json" "$DEST/config.json"
fi

if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install --requirement "$DEST/requirements-core.txt"

COMMUNICATIONS_STATUS="not selected"
if [ "$COMMUNICATIONS" -eq 1 ]; then
  # GGWave is intentionally optional: a legacy package warning or unavailable
  # wheel must not prevent the core mapping station from coming online.
  if "$VENV/bin/python" -m pip install --requirement "$DEST/requirements-communications.txt"; then
    COMMUNICATIONS_STATUS="installed"
  else
    COMMUNICATIONS_STATUS="unavailable; core station will continue without it"
    echo "Warning: GGWave could not be installed. Rover Ops will run without communications." >&2
  fi
fi

PY_FILES="cli.py rover_control.py server.py paired_server.py companion_tls.py settings.py joystick_service.py manual_link.py onboarding.py pairing.py probe.py profiles.py ggwave_store.py audio_service.py preflight.py station_platform.py"
if [ "$DEVELOPER" -eq 1 ]; then PY_FILES="$PY_FILES audio_probe.py controller_profile.py joystick_inspect.py"; fi
(cd "$DEST" && "$VENV/bin/python" -m py_compile $PY_FILES)

mkdir -p "$HOME/.config/systemd/user" "$HOME/.local/bin"
python3 - "$DEST" <<'PY'
import shlex
import sys
from pathlib import Path

dest = Path(sys.argv[1])
home = Path.home()
# WorkingDirectory takes a single path. Escape specifiers and keep any
# trailing spaces inside the path by ending it with a slash and dot.
unit = (dest / "rover-ops.service").read_text()
service = home / ".config/systemd/user/rover-ops.service"
working_dir = "WorkingDirectory=" + str(dest).replace("%", "%%") + "/."
unit = unit.replace("WorkingDirectory=%h/.local/share/rover-ops", working_dir)
service.write_text(unit)
launcher = home / ".local/bin/rover-ops"
args = [str(dest / ".venv/bin/python"), str(dest / "cli.py")]
launcher.write_text('#!/bin/sh\nexec ' + ' '.join(map(shlex.quote, args)) + ' "$@"\n')
PY
chmod 0700 "$HOME/.local/bin/rover-ops"
printf 'version=%s\ncommunications=%s\ndeveloper_tools=%s\n' "$(cat "$DEST/VERSION")" "$COMMUNICATIONS_STATUS" "$DEVELOPER" > "$DEST/install-manifest"
chmod 0600 "$DEST/install-manifest"

if [ "$START_SERVICE" -eq 1 ] && command -v systemctl >/dev/null 2>&1 && systemctl --user daemon-reload >/dev/null 2>&1; then
  systemctl --user enable --now rover-ops.service
  echo "Rover Ops is running at http://127.0.0.1:9475/"
elif [ "$START_SERVICE" -eq 1 ]; then
  echo "Files installed. Start the user service with: systemctl --user enable --now rover-ops.service"
else
  echo "Files installed without starting the service (--no-service)."
fi

echo "Communications: $COMMUNICATIONS_STATUS"
echo "Next: edit $DEST/config.json, then run: $VENV/bin/python $DEST/preflight.py"
