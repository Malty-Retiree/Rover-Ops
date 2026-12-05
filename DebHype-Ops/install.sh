#!/bin/sh
# Install the local Linux operations station without touching rover state.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
DEST=${ROVER_OPS_INSTALL_DIR:-"$HOME/.local/share/rover-ops"}
VENV="$DEST/.venv"

mkdir -p "$DEST"
for file in app.js audio_probe.py audio_service.py cli.py config.example.json controller_profile.py deploy.py ggwave_store.py \
  index.html joystick_inspect.py joystick_service.py manual_link.py preflight.py requirements.txt rover-ops.service \
  rover_control.py server.py settings.py style.css VERSION; do
  install -m 0644 "$ROOT/$file" "$DEST/$file"
done

if [ ! -f "$DEST/config.json" ]; then
  install -m 0600 "$ROOT/config.example.json" "$DEST/config.json"
fi

if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install --requirement "$DEST/requirements.txt"

mkdir -p "$HOME/.config/systemd/user" "$HOME/.local/bin"
install -m 0644 "$DEST/rover-ops.service" "$HOME/.config/systemd/user/rover-ops.service"
printf '%s\n' '#!/bin/sh' 'exec "$HOME/.local/share/rover-ops/.venv/bin/python" "$HOME/.local/share/rover-ops/cli.py" "$@"' > "$HOME/.local/bin/rover-ops"
chmod 0700 "$HOME/.local/bin/rover-ops"

if command -v systemctl >/dev/null 2>&1 && systemctl --user daemon-reload >/dev/null 2>&1; then
  systemctl --user enable --now rover-ops.service
  echo "Rover Ops is running at http://127.0.0.1:9475/"
else
  echo "Files installed. Start the user service with: systemctl --user enable --now rover-ops.service"
fi

echo "Next: edit $DEST/config.json, then run: python3 $DEST/preflight.py"
