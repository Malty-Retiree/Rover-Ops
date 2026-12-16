import Foundation

@main struct TestPairingHandoff {
    static func main() {
        let handoff = try! PairingHandoff("Abcd_12345678:2RU7Q8MW")
        precondition(handoff.pairingID == "Abcd_12345678")
        precondition(handoff.code == "2RU7Q8MW")
        let mixedCaseID = try! PairingHandoff("o0o9TDI2iMWxQWkEcqCPc5hk:MCNXKPH5")
        precondition(mixedCaseID.pairingID == "o0o9TDI2iMWxQWkEcqCPc5hk")
        for value in ["", "missing-colon", "short:2RU7Q8MW", "Abcd_12345678:O0O0O0O0", "Abcd_12345678:TOO-LONG"] {
            do { _ = try PairingHandoff(value); preconditionFailure("Invalid handoff accepted") } catch { }
        }
        let endpoint = try! CompanionEndpoint("https://companion.local:9476")
        precondition(endpoint.url.host == "companion.local")
        for value in ["http://companion.local", "https://user@companion.local", "https://companion.local/api", "https://companion.local?redirect=elsewhere"] {
            do { _ = try CompanionEndpoint(value); preconditionFailure("Invalid endpoint accepted") } catch { }
        }
        let fingerprint = "SHA256:" + String(repeating: "A", count: 43)
        precondition((try! TLSFingerprint(fingerprint)).value == fingerprint)
        for value in ["", "SHA256:short", "SHA1:" + String(repeating: "A", count: 43), "SHA256:" + String(repeating: "=", count: 43)] {
            do { _ = try TLSFingerprint(value); preconditionFailure("Invalid fingerprint accepted") } catch { }
        }
        print("PASS: pairing inputs refuse malformed values before networking")
    }
}
