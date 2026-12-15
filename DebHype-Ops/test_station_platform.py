import unittest

from station_platform import classify_station, normalize_architecture, read_os_release


class StationPlatformTests(unittest.TestCase):
    def test_armbian_arm64_is_supported_core(self):
        report = classify_station({"ID": "armbian", "VERSION_ID": "24.11", "PRETTY_NAME": "Armbian 24.11"}, "aarch64")
        self.assertEqual("arm64", report["architecture"])
        self.assertEqual("supported_core", report["tier"])
        self.assertIn("Standard Support", report["detail"])

    def test_debian_arm64_is_supported_core(self):
        report = classify_station({"ID": "debian", "VERSION_ID": "12", "PRETTY_NAME": "Debian GNU/Linux 12"}, "arm64")
        self.assertEqual("supported_core", report["tier"])

    def test_other_arm64_is_review_required(self):
        report = classify_station({"ID": "ubuntu", "VERSION_ID": "24.04"}, "aarch64")
        self.assertEqual("review_required", report["tier"])
        self.assertTrue(report["read_only"])

    def test_os_release_parser_and_arch_alias(self):
        self.assertEqual("x86_64", normalize_architecture("AMD64"))
        self.assertEqual({}, read_os_release("/does/not/exist"))


if __name__ == "__main__":
    unittest.main()
