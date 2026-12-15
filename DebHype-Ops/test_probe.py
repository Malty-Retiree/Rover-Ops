import unittest

from probe import assess
from profiles import get_profile


class ProbeTests(unittest.TestCase):
    def test_supported_pi_profile_requires_reviewed_platform(self):
        profile = get_profile("waveshare.ugv-rover.pi-ros2")
        result = assess(profile, {"read_only": True, "machine": "aarch64", "os_id": "debian",
                                  "os_codename": "bookworm", "ros_distribution": "humble",
                                  "reviewed_files": {"rover_mapping.launch.py": True, "rover_sensor_guard.py": True}})
        self.assertTrue(result["compatible"])

    def test_unknown_platform_is_not_compatible(self):
        profile = get_profile("waveshare.ugv-rover.pi-ros2")
        result = assess(profile, {"read_only": True, "machine": "x86_64", "os_id": "ubuntu",
                                  "os_codename": "noble", "ros_distribution": "jazzy", "reviewed_files": {}})
        self.assertFalse(result["compatible"])
