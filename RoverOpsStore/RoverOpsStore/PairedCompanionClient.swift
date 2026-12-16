import CryptoKit
import Foundation
import Security

struct PairedReadiness: Decodable {
    struct Onboarding: Decodable { let state: String }
    struct Platform: Decodable { let prettyName: String; let architecture: String
        enum CodingKeys: String, CodingKey { case prettyName = "pretty_name", architecture } }
    let onboarding: Onboarding; let platform: Platform; let readOnly: Bool
}

private final class PinnedTrustDelegate: NSObject, URLSessionDelegate {
    let fingerprint: String
    init(fingerprint: String) { self.fingerprint = fingerprint }
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge, completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust,
              let certificate = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first else { completionHandler(.performDefaultHandling, nil); return }
        let actual = "SHA256:" + Data(SHA256.hash(data: SecCertificateCopyData(certificate) as Data)).base64EncodedString().replacingOccurrences(of: "=", with: "")
        guard actual == fingerprint else { completionHandler(.cancelAuthenticationChallenge, nil); return }
        // The Linux Companion has an operator-created self-signed identity.
        // Trust only this exact pinned certificate, then retain normal hostname
        // and validity checks before accepting the TLS session.
        SecTrustSetAnchorCertificates(trust, [certificate] as CFArray)
        SecTrustSetAnchorCertificatesOnly(trust, true)
        guard SecTrustEvaluateWithError(trust, nil) else { completionHandler(.cancelAuthenticationChallenge, nil); return }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}

@MainActor final class PairedCompanionClient: ObservableObject {
    @Published var endpoint = "https://companion.local:9476"
    @Published var fingerprint = ""
    @Published var code = ""
    @Published var state: PairedReadiness?
    @Published var message = "Pair with a Linux Companion to view read-only readiness."
    @Published var busy = false
    @Published var demoMode = true
    private let keyService = "com.andrewtucker.roverops.store.pairing"
    private var deviceID: String? { UserDefaults.standard.string(forKey: "pairedCompanionDeviceID") }

    func useOfflineDemo() {
        demoMode = true
        state = PairedReadiness.demo
        message = "Offline demo active. No Companion or rover connection is attempted."
    }

    private func key() throws -> Curve25519.Signing.PrivateKey {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: keyService, kSecReturnData as String: true]
        var value: CFTypeRef?
        if SecItemCopyMatching(query as CFDictionary, &value) == errSecSuccess, let data = value as? Data { return try Curve25519.Signing.PrivateKey(rawRepresentation: data) }
        let key = Curve25519.Signing.PrivateKey(); let add: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: keyService, kSecValueData as String: key.rawRepresentation, kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlock]
        guard SecItemAdd(add as CFDictionary, nil) == errSecSuccess else { throw NSError(domain: "RoverOps", code: 1) }
        return key
    }
    private func base() throws -> URL { try CompanionEndpoint(endpoint).url }
    private func request(_ path: String, method: String = "GET", body: Data = Data()) throws -> URLRequest { var request = URLRequest(url: try base().appendingPathComponent(path)); request.httpMethod = method; request.httpBody = body; request.setValue("application/json", forHTTPHeaderField: "Content-Type"); return request }
    private func session() throws -> URLSession { URLSession(configuration: .ephemeral, delegate: PinnedTrustDelegate(fingerprint: try TLSFingerprint(fingerprint).value), delegateQueue: nil) }

    func enroll() {
        demoMode = false
        busy = true; message = "Pairing with Companion…"
        Task { defer { busy = false }; do {
            let key = try key()
            let handoff = try PairingHandoff(code)
            let enrolledBody = try JSONSerialization.data(withJSONObject: ["pairing_id": handoff.pairingID, "code": handoff.code, "client_name": Host.current().localizedName ?? "Rover Ops", "client_public_key": key.publicKey.rawRepresentation.base64EncodedString().replacingOccurrences(of: "=", with: "")])
            let (data, response) = try await session().data(for: request("api/v1/paired/enroll", method: "POST", body: enrolledBody)); guard (response as? HTTPURLResponse)?.statusCode == 200, let object = try JSONSerialization.jsonObject(with: data) as? [String: Any], let device = object["device"] as? [String: Any], let id = device["id"] as? String else { throw URLError(.userAuthenticationRequired) }
            UserDefaults.standard.set(id, forKey: "pairedCompanionDeviceID"); message = "Paired. Loading read-only readiness…"; await refresh()
        } catch let error as PairingError {
            message = error.errorDescription ?? "Check the Companion pairing details and try again."
        } catch let error as URLError {
            switch error.code {
            case .cancelled, .secureConnectionFailed, .serverCertificateUntrusted:
                message = "The Companion certificate was refused. Verify its SHA-256 fingerprint and station address."
            default:
                message = "The Companion could not be reached. Confirm it is running and reachable on the local network."
            }
        } catch {
            message = "Pairing was refused by the Companion. Generate a fresh one-time code and try again."
        } }
    }
    func refresh() async {
        if demoMode { useOfflineDemo(); return }
        busy = true; defer { busy = false }; do {
            guard let id = deviceID else { throw URLError(.userAuthenticationRequired) }; let key = try key(); let timestamp = Int(Date().timeIntervalSince1970); var bytes = [UInt8](repeating: 0, count: 16); guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else { throw URLError(.cannotCreateFile) }; let nonce = Data(bytes).base64EncodedString().replacingOccurrences(of: "=", with: ""); let path = "/api/v1/paired/readiness"; let digest = Data(SHA256.hash(data: Data())).map { String(format: "%02x", $0) }.joined(); let canonical = "\(timestamp)\n\(nonce)\nGET\n\(path)\n\(digest)"; var request = try request("api/v1/paired/readiness"); request.setValue(id, forHTTPHeaderField: "X-Rover-Device"); request.setValue(String(timestamp), forHTTPHeaderField: "X-Rover-Timestamp"); request.setValue(nonce, forHTTPHeaderField: "X-Rover-Nonce"); request.setValue(try key.signature(for: Data(canonical.utf8)).base64EncodedString().replacingOccurrences(of: "=", with: ""), forHTTPHeaderField: "X-Rover-Signature"); let (data, response) = try await session().data(for: request); guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.userAuthenticationRequired) }; state = try JSONDecoder().decode(PairedReadiness.self, from: data); message = "Read-only Companion readiness refreshed."
        } catch { state = nil; message = "Paired Companion unavailable or refused the request." }
    }
}

extension PairedReadiness {
    static let demo = PairedReadiness(onboarding: .init(state: "demo_ready"), platform: .init(prettyName: "Offline demo station", architecture: "ARM64 reference"), readOnly: true)
}
