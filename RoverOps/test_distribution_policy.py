from pathlib import Path
import unittest


class DistributionPolicyTests(unittest.TestCase):
    def test_macos_build_does_not_bundle_rtabmap(self):
        build = (Path(__file__).resolve().parent / 'build.sh').read_text().lower()
        self.assertNotIn('rtabmap.app', build)
        self.assertNotIn('rtabmap-export', build)

    def test_policy_declares_external_optional_processor(self):
        policy = (Path(__file__).resolve().parents[1] / 'THIRD_PARTY_POLICY.md').read_text()
        self.assertIn('does not distribute, embed, download, sign, or install RTAB-Map', policy)
        self.assertIn('future iOS product bundle', policy)

    def test_macos_build_copies_reviewed_profiles(self):
        build = (Path(__file__).resolve().parent / 'build.sh').read_text()
        self.assertIn('DebHype-Ops/profiles', build)
