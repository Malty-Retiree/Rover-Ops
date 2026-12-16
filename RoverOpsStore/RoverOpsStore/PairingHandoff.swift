import Foundation

/// A local operator transfers this short-lived value from the Linux Companion
/// UI to the Store client. Parsing happens before any network request.
struct PairingHandoff: Equatable {
    let pairingID: String
    let code: String

    init(_ value: String) throws {
        let parts = value.split(separator: ":", maxSplits: 1).map(String.init)
        guard parts.count == 2,
              parts[0].range(of: "^[A-Za-z0-9_-]{12,80}$", options: .regularExpression) != nil,
              parts[1].range(of: "^[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{8}$", options: .regularExpression) != nil
        else { throw PairingError.invalidHandoff }
        pairingID = parts[0]; code = parts[1]
    }
}

enum PairingError: LocalizedError {
    case invalidHandoff
    var errorDescription: String? { "Enter the pairing ID and 8-character code exactly as shown by the local Companion." }
}
