from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parent


class StorePolicyTests(unittest.TestCase):
    def test_store_target_has_minimal_sandbox_entitlements(self):
        entitlements = (ROOT / "RoverOpsStore" / "RoverOpsStore.entitlements").read_text()
        self.assertIn("com.apple.security.app-sandbox", entitlements)
        self.assertIn("com.apple.security.network.client", entitlements)
        self.assertNotIn("network.server", entitlements)

    def test_store_metadata_has_no_broad_transport_bypass(self):
        info = (ROOT / "RoverOpsStore" / "Info.plist").read_text()
        self.assertNotIn("NSAllowsArbitraryLoads", info)
        self.assertIn("NSLocalNetworkUsageDescription", info)

    def test_store_target_has_a_compiled_app_icon_catalog(self):
        project = (ROOT / "RoverOpsStore.xcodeproj" / "project.pbxproj").read_text()
        icon_set = ROOT / "RoverOpsStore" / "Assets.xcassets" / "AppIcon.appiconset"
        self.assertIn("ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon", project)
        self.assertIn("Assets.xcassets in Resources", project)
        self.assertTrue((icon_set / "Contents.json").is_file())
        self.assertTrue((icon_set / "RoverOpsIcon-1024.png").is_file())

    def test_store_sources_do_not_embed_legacy_transport_or_rtabmap(self):
        sources = "\n".join(path.read_text() for path in (ROOT / "RoverOpsStore").glob("*.swift"))
        for forbidden in ("/usr/bin/ssh", "SSH_ASKPASS", "Process(", "RTABMap.app", "RTAB-Map"):
            self.assertNotIn(forbidden, sources)

    def test_store_client_uses_pinned_pairing_boundary(self):
        source = (ROOT / "RoverOpsStore" / "PairedCompanionClient.swift").read_text()
        self.assertIn("PinnedTrustDelegate", source)
        self.assertIn("X-Rover-Signature", source)
        self.assertIn("PairingHandoff", source)
        self.assertIn("CompanionEndpoint", source)
        self.assertIn("TLSFingerprint", source)
        self.assertIn("SecTrustSetAnchorCertificatesOnly", source)

    def test_offline_demo_is_explicit_and_connection_free(self):
        source = (ROOT / "RoverOpsStore" / "PairedCompanionClient.swift").read_text()
        guide = (ROOT / "APP_REVIEW_DEMO.md").read_text()
        self.assertIn("Offline demo active", source)
        self.assertIn("if demoMode { useOfflineDemo(); return }", source)
        self.assertIn("does not require a Linux Companion", guide)

    def test_submission_handoff_describes_the_store_boundary(self):
        metadata = (ROOT / "APP_STORE_METADATA.md").read_text()
        privacy = (ROOT / "PRIVACY_POLICY.md").read_text()
        review = (ROOT / "APP_REVIEW_NOTES.md").read_text()
        export = (ROOT / "EXPORT_COMPLIANCE.md").read_text()
        inventory = (ROOT.parent / "docs" / "STORE_SOURCE_AND_LICENSE_INVENTORY.md").read_text()
        self.assertIn("read-only", metadata)
        self.assertIn("does not provide accounts", privacy)
        self.assertIn("offline", review)
        self.assertIn("App Store Connect", export)
        self.assertIn("RTAB-Map / RTABMap.app | No", inventory)


if __name__ == "__main__":
    unittest.main()
