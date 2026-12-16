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
    case invalidHandoff, invalidEndpoint, invalidFingerprint
    var errorDescription: String? {
        switch self {
        case .invalidHandoff: return "Enter the pairing ID and 8-character code exactly as shown by the local Companion."
        case .invalidEndpoint: return "Enter an HTTPS Companion address without a path, account name, query, or fragment."
        case .invalidFingerprint: return "Enter the SHA-256 certificate fingerprint exactly as shown by the local Companion."
        }
    }
}

/// Limits the Store client to an explicit HTTPS Companion origin.  Validation
/// completes before a URLSession is constructed, so pasted credentials or a
/// misleading API path cannot alter the paired-client request destination.
struct CompanionEndpoint: Equatable {
    let url: URL

    init(_ value: String) throws {
        guard let url = URL(string: value.trimmingCharacters(in: .whitespacesAndNewlines)),
              url.scheme?.lowercased() == "https",
              let host = url.host, !host.isEmpty,
              url.user == nil, url.password == nil,
              url.query == nil, url.fragment == nil,
              url.path.isEmpty || url.path == "/"
        else { throw PairingError.invalidEndpoint }
        self.url = url
    }
}

/// The Companion displays an unpadded, standard-base64 SHA-256 certificate
/// digest.  Keep the accepted form narrow to avoid silently weakening pinning.
struct TLSFingerprint: Equatable {
    let value: String

    init(_ value: String) throws {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.range(of: "^SHA256:[A-Za-z0-9+/]{43}$", options: .regularExpression) != nil
        else { throw PairingError.invalidFingerprint }
        self.value = trimmed
    }
}
