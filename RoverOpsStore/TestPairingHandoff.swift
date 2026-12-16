import Foundation

@main struct TestPairingHandoff {
    static func main() {
        let handoff = try! PairingHandoff("Abcd_12345678:2RU7Q8MW")
        precondition(handoff.pairingID == "Abcd_12345678")
        precondition(handoff.code == "2RU7Q8MW")
        for value in ["", "missing-colon", "short:2RU7Q8MW", "Abcd_12345678:O0O0O0O0", "Abcd_12345678:TOO-LONG"] {
            do { _ = try PairingHandoff(value); preconditionFailure("Invalid handoff accepted") } catch { }
        }
        print("PASS: pairing handoff validation refuses malformed values before networking")
    }
}
