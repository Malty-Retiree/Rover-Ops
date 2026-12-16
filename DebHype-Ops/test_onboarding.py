from pathlib import Path
import tempfile
import unittest

from onboarding import Onboarding, connection_plan


class OnboardingTests(unittest.TestCase):
    def test_selection_and_safe_readiness_transitions(self):
        with tempfile.TemporaryDirectory() as directory:
            flow = Onboarding(Path(directory) / "onboarding.json")
            self.assertEqual(flow.read()["state"], "unidentified")
            self.assertEqual(flow.select_profile("waveshare.ugv-rover.pi-ros2")["state"], "identified")
            with self.assertRaises(ValueError): flow.advance("trusted")
            self.assertEqual(flow.advance("trusted", host_key_pinned=True)["state"], "trusted")
            self.assertEqual(flow.advance("inspected", rover_connected=True)["state"], "inspected")
            with self.assertRaises(ValueError): flow.advance("commissioned")

    def test_profile_selection_resets_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            flow = Onboarding(Path(directory) / "onboarding.json")
            flow.select_profile("waveshare.ugv-rover.pi-ros2")
            flow.advance("trusted", host_key_pinned=True)
            state = flow.select_profile("waveshare.ugv-rover.pi-ai")
            self.assertEqual((state["state"], state["profile_id"]), ("identified", "waveshare.ugv-rover.pi-ai"))

    def test_incompatible_probe_is_persisted_as_needs_review(self):
        with tempfile.TemporaryDirectory() as directory:
            flow = Onboarding(Path(directory) / "onboarding.json")
            flow.select_profile("waveshare.ugv-rover.pi-ros2")
            state = flow.record_probe({"profile_id":"waveshare.ugv-rover.pi-ros2", "compatible":False, "findings":[]})
            self.assertEqual(state["state"], "needs_review")
            self.assertFalse(state["probe"]["compatible"])

    def test_connection_plan_is_local_and_does_not_claim_vendor_setup(self):
        profile = {"id": "waveshare.test", "support": "supported", "onboarding": {
            "vendor_network_setup_required": True, "requires_pinned_ssh_host_key": True,
            "requires_read_only_inspection": True}}
        plan = connection_plan(profile, {"rover_host": "", "rover_user": "ws",
                                         "ssh_key_path": "/does/not/exist", "known_hosts_path": "/does/not/exist"})
        self.assertFalse(next(step for step in plan["steps"] if step["id"] == "vendor_network")["complete"])
        self.assertIn("does not contact", plan["note"])
