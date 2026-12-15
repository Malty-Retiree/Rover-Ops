import json
from pathlib import Path
import tempfile
import unittest

from profiles import all_profiles, get_profile


class ProfileTests(unittest.TestCase):
    def test_reviewed_profiles_load(self):
        profiles = all_profiles()
        self.assertEqual([item["id"] for item in profiles], ["waveshare.ugv-rover.pi-ai", "waveshare.ugv-rover.pi-ros2"])
        self.assertEqual(get_profile("waveshare.ugv-rover.pi-ros2")["support"], "supported")

    def test_unknown_fields_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            path.write_text(json.dumps({"id":"x","version":1,"manufacturer":"x","product":"x","support":"supported","capabilities":[],"onboarding":{},"notes":"x","unreviewed":True}))
            with self.assertRaises(ValueError): all_profiles(directory)
