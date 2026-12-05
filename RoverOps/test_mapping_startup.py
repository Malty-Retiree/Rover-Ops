"""Drive the shared launch routine with a fake monotonic clock and Docker CLI."""
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import rover_control as control


def state(status, stamp="first", exit_code=0):
    return dict(Status=status, Running=status == "running", StartedAt=stamp,
                ExitCode=exit_code, OOMKilled=False)


class Startup(unittest.TestCase):
    def simulate(self, states, launch_error=None):
        self.seconds = 0
        self.commands = []
        self.probes = []
        replies = iter(states)
        current = None

        def sleep(delay):
            self.seconds += delay

        def run(args, **kwargs):
            nonlocal current
            command = args[3]
            self.commands.append(command)
            if command == "inspect":
                self.probes.append(self.seconds)
                self.assertGreater(kwargs["timeout"], 0)
                current = next(replies, current)
                return subprocess.CompletedProcess(args, 0, json.dumps(current), "")
            if command == "exec":
                self.assertIn("ros2 launch", args[-1])
                if launch_error:
                    raise launch_error
            else:
                self.assertEqual(command, "start")

        root = Path(__file__).resolve().parents[1]
        with patch.object(control, "ROOT", root), patch.object(control, "stop_factory_app"), \
             patch.object(control, "run", side_effect=run), patch.object(control.time, "sleep", sleep), \
             patch.object(control.time, "monotonic", lambda: self.seconds):
            return control.start_mapping(root / "session.launch.py")

    def test_delayed_start_requires_full_stability_window(self):
        self.simulate([state("created")] * 4 + [state("running")])
        self.assertEqual(self.commands.count("start"), 1)
        self.assertEqual(self.commands.count("exec"), 1)
        self.assertGreaterEqual(self.seconds - self.probes[4], 3)

    def test_container_exits_before_launch(self):
        with self.assertRaisesRegex(RuntimeError, "exit=137, OOMKilled=False"):
            self.simulate([state("exited"), state("running"), state("exited", exit_code=137)])
        self.assertNotIn("exec", self.commands)
        self.assertEqual(self.commands.count("start"), 1)

    def test_restart_between_running_samples(self):
        with self.assertRaisesRegex(RuntimeError, "restarted"):
            self.simulate([state("running"), state("running", "second")])
        self.assertNotIn("exec", self.commands)

    def test_never_ready_has_deadline(self):
        with self.assertRaisesRegex(RuntimeError, "Timed out"):
            self.simulate([state("created")])
        self.assertLessEqual(self.seconds, 15)
        self.assertNotIn("exec", self.commands)

    def test_lost_launch_ack_is_never_replayed(self):
        with self.assertRaisesRegex(RuntimeError, "launch unconfirmed"):
            self.simulate([state("running")], subprocess.TimeoutExpired("docker exec", 60))
        self.assertEqual(self.commands.count("exec"), 1)
        self.assertNotIn("start", self.commands)


if __name__ == "__main__":
    unittest.main()
