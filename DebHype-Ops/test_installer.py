"""Exercise the published shell entry point with a temporary home and fake pip/systemd."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

STATION = Path(__file__).resolve().parent


class Installer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        tools = self.home / "tools"
        tools.mkdir()
        self.env = dict(PATH=str(tools) + os.pathsep + os.defpath, HOME=str(self.home),
                        REAL_PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE="1")
        def tool(name, body):
            path = tools / name
            path.write_text("#!/bin/sh\nset -eu\n" + body)
            path.chmod(0o755)
        tool("systemctl", 'echo "$*" >> "$HOME/systemctl.calls"\n')
        tool("python3", """
if [ "$1" = -m ] && [ "$2" = venv ]; then
  mkdir -p "$3/bin"
  cp "$HOME/tools/venv-python" "$3/bin/python"
  exit 0
fi
exec "$REAL_PYTHON" "$@"
""")
        tool("venv-python", """
if [ "$1" = -m ] && [ "$2" = pip ]; then
  echo "$5" >> "$HOME/pip.calls"
  case "$5" in *communications.txt) exit 1 ;; esac
  exit 0
fi
if [ "$1" = -m ] && [ "$2" = py_compile ]; then
  exec "$REAL_PYTHON" "$@"
fi
exec "$REAL_PYTHON" -c 'import json,sys; print(json.dumps(sys.argv[1:]))' "$0" "$@"
""")

    def install(self, cwd, script, *flags):
        return subprocess.run(["sh", str(script), "--yes", *flags], cwd=cwd, env=self.env,
                              capture_output=True, text=True, check=True).stdout

    def check_install(self, dest):
        for name in ("cli", "rover_control", "server"):
            self.assertTrue(list((dest / "__pycache__").glob(name + ".*.pyc")), name)
        launcher = self.home / ".local/bin/rover-ops"
        args = ["messages", "two words", "$literal"]
        out = subprocess.check_output([launcher, *args], cwd=self.home, env=self.env, text=True)
        self.assertEqual(json.loads(out), [str(dest / ".venv/bin/python"), str(dest / "cli.py"), *args])
        unit = (self.home / ".config/systemd/user/rover-ops.service").read_text().splitlines()
        self.assertIn("WorkingDirectory=" + str(dest).replace("%", "%%") + "/.", unit)
        self.assertIn("ExecStart=/usr/bin/env ./.venv/bin/python ./server.py", unit)

    def test_published_command_and_optional_failure(self):
        output = self.install(STATION.parent, "DebHype-Ops/install.sh", "--communications")
        dest = self.home / ".local/share/rover-ops"
        self.check_install(dest)
        self.assertIn("unavailable", output)
        self.assertIn("communications=unavailable", (dest / "install-manifest").read_text())
        self.assertEqual((self.home / "systemctl.calls").read_text().splitlines(),
                         ["--user daemon-reload", "--user enable --now rover-ops.service"])

    def test_custom_destination_preserves_config_without_service(self):
        relative = "operator's $station %h"
        dest = self.home / relative
        dest.mkdir()
        config = b'{"operator":"custom"}\n'
        (dest / "config.json").write_bytes(config)
        self.env["ROVER_OPS_INSTALL_DIR"] = relative
        self.install(self.home, STATION / "install.sh", "--no-service", "--developer", "--no-communications")
        self.check_install(dest)
        self.assertTrue(list((dest / "__pycache__").glob("joystick_inspect.*.pyc")))
        self.assertEqual((dest / "config.json").read_bytes(), config)
        self.assertFalse((self.home / "systemctl.calls").exists())
        self.assertEqual((self.home / "pip.calls").read_text().splitlines(), [str(dest / "requirements-core.txt")])


if __name__ == "__main__":
    unittest.main()
