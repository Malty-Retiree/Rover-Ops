import SwiftUI

// Shared read-only contract for the local Companion station. It deliberately
// contains no operation, SSH credential, or motion-control API.
struct CompanionProfile: Codable, Equatable {
    let id: String
    let version: Int
    let manufacturer: String
    let product: String
    let support: String
    let capabilities: [String]
    let probe: CompanionProbeRules?

    enum CodingKeys: String, CodingKey { case id, version, manufacturer, product, support, capabilities, probe }
}

struct CompanionProbeRules: Codable, Equatable {
    let architectures: [String]?
    let osID: String?
    let osCodename: String?
    let rosDistribution: String?
    let requiredFiles: [String]?

    enum CodingKeys: String, CodingKey {
        case architectures
        case osID = "os_id"
        case osCodename = "os_codename"
        case rosDistribution = "ros_distribution"
        case requiredFiles = "required_files"
    }
}

enum CompanionProfileCatalog {
    static let piROS2 = CompanionProfile(id: "waveshare.ugv-rover.pi-ros2", version: 1, manufacturer: "Waveshare", product: "UGV Rover Pi ROS 2", support: "supported", capabilities: ["camera", "lidar", "mapping", "manual_control", "lights", "telemetry"], probe: CompanionProbeRules(architectures: ["aarch64", "armv7l"], osID: "debian", osCodename: "bookworm", rosDistribution: "humble", requiredFiles: ["rover_mapping.launch.py", "rover_sensor_guard.py"]))

    static func reviewedPiROS2() -> CompanionProfile {
        guard let url = Bundle.main.url(forResource: "waveshare.ugv-rover.pi-ros2", withExtension: "json", subdirectory: "profiles"),
              let data = try? Data(contentsOf: url),
              let profile = try? JSONDecoder().decode(CompanionProfile.self, from: data),
              profile.id == piROS2.id else { return piROS2 }
        return profile
    }
}

struct CompanionProbeFinding: Codable, Equatable {
    let name: String
    let expected: JSONValue
    let observed: JSONValue
    let ok: Bool
}

struct CompanionProbe: Codable, Equatable {
    let profileID: String
    let profileVersion: Int
    let compatible: Bool
    let readOnly: Bool
    let checkedAt: Double
    let findings: [CompanionProbeFinding]

    enum CodingKeys: String, CodingKey {
        case profileID = "profile_id", profileVersion = "profile_version"
        case compatible, readOnly = "read_only", checkedAt = "checked_at", findings
    }
}

struct CompanionState: Codable, Equatable {
    let state: String
    let profileID: String?
    let profileVersion: Int?
    let updatedAt: Double?
    let profile: CompanionProfile?
    let probe: CompanionProbe?

    enum CodingKeys: String, CodingKey {
        case state, profileID = "profile_id", profileVersion = "profile_version"
        case updatedAt = "updated_at", profile, probe
    }

    var needsReview: Bool { state == "needs_review" || probe?.compatible == false }
    var mayRecordInspection: Bool { state == "trusted" && probe?.compatible == true }
}

enum JSONValue: Codable, Equatable {
    case string(String), strings([String]), null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() { self = .null }
        else if let value = try? container.decode(String.self) { self = .string(value) }
        else if let value = try? container.decode([String].self) { self = .strings(value) }
        else { throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unsupported Companion probe value") }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .string(let value): try container.encode(value)
        case .strings(let value): try container.encode(value)
        case .null: try container.encodeNil()
        }
    }
}

@MainActor final class CompanionStore: ObservableObject {
    @Published var endpoint: String
    @Published var state: CompanionState?
    @Published var loading = false
    @Published var message = "Read-only local station status has not been loaded."

    init(endpoint: String = UserDefaults.standard.string(forKey: "companionStationURL") ?? "http://127.0.0.1:9475") {
        self.endpoint = endpoint
    }

    func refresh() {
        guard let base = URL(string: endpoint), ["http", "https"].contains(base.scheme?.lowercased() ?? "") else {
            message = "Enter a valid local Companion station URL."
            return
        }
        let url = base.appendingPathComponent("api/v1/onboarding")
        loading = true
        message = "Loading read-only Companion state…"
        UserDefaults.standard.set(endpoint, forKey: "companionStationURL")
        Task {
            defer { loading = false }
            do {
                let (data, response) = try await URLSession.shared.data(from: url)
                guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
                state = try JSONDecoder().decode(CompanionState.self, from: data)
                message = state?.needsReview == true ? "Compatibility needs review; no rover authority changed." : "Read-only Companion status refreshed."
            } catch {
                state = nil
                message = "Companion station unavailable. Check its local address and service."
            }
        }
    }
}

@MainActor final class DirectRoverProbeStore: ObservableObject {
    @Published var probe: CompanionProbe?
    @Published var running = false
    @Published var message = "No direct Mac-to-rover probe has run."
    func inspect(connection: SSH, authenticated: Bool) {
        guard authenticated else { message = "Connect the rover SSH login before running a direct probe."; return }
        running = true; message = "Collecting read-only rover inventory…"
        Task {
            defer { running = false }
            do {
                let raw = try await Task.detached { try connection.perform(action: "inspect") }.value
                probe = Self.assess(raw, profile: CompanionProfileCatalog.reviewedPiROS2())
                message = probe?.compatible == true ? "Direct Mac probe matched the Waveshare Pi ROS 2 profile." : "Direct Mac probe needs review; no rover authority changed."
            } catch { probe = nil; message = "Direct probe unavailable. Check the existing rover SSH connection." }
        }
    }
    private static func assess(_ raw: [String: Any], profile: CompanionProfile) -> CompanionProbe {
        let rules = profile.probe ?? CompanionProfileCatalog.piROS2.probe!
        let files = raw["reviewed_files"] as? [String: Bool] ?? [:]
        let machine = raw["machine"] as? String
        let osID = raw["os_id"] as? String
        let codename = raw["os_codename"] as? String
        let ros = raw["ros_distribution"] as? String
        var findings = [
            CompanionProbeFinding(name: "host architecture", expected: .strings(rules.architectures ?? []), observed: machine.map(JSONValue.string) ?? .null, ok: rules.architectures?.contains(machine ?? "") ?? true),
            CompanionProbeFinding(name: "operating-system id", expected: rules.osID.map(JSONValue.string) ?? .null, observed: osID.map(JSONValue.string) ?? .null, ok: rules.osID == nil || osID == rules.osID),
            CompanionProbeFinding(name: "operating-system codename", expected: rules.osCodename.map(JSONValue.string) ?? .null, observed: codename.map(JSONValue.string) ?? .null, ok: rules.osCodename == nil || codename == rules.osCodename),
            CompanionProbeFinding(name: "ROS distribution", expected: rules.rosDistribution.map(JSONValue.string) ?? .null, observed: ros.map(JSONValue.string) ?? .null, ok: rules.rosDistribution == nil || ros == rules.rosDistribution)
        ]
        for filename in rules.requiredFiles ?? [] { findings.append(CompanionProbeFinding(name: "reviewed resource "+filename, expected: .string("present"), observed: .string(files[filename] == true ? "present" : "missing"), ok: files[filename] == true)) }
        return CompanionProbe(profileID: profile.id, profileVersion: profile.version, compatible: raw["read_only"] as? Bool == true && findings.allSatisfy(\.ok), readOnly: raw["read_only"] as? Bool == true, checkedAt: Date().timeIntervalSince1970, findings: findings)
    }
}

@MainActor struct CompanionStatusPanel: View {
    @ObservedObject var store: CompanionStore
    @ObservedObject var direct: DirectRoverProbeStore
    let connection: SSH
    let authenticated: Bool
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack { Text("Rover identity & readiness").font(.title2.bold()); Spacer(); Button("Refresh") { store.refresh() }.disabled(store.loading) }
            Text("Both views are read-only. Neither can deploy, arm, move, or change a rover.").font(.callout).foregroundStyle(.secondary)
            Divider().opacity(0.3)
            HStack { Text("Mac direct rover check").font(.headline); Spacer(); Button(direct.running ? "Checking…" : "Run direct probe") { direct.inspect(connection: connection, authenticated: authenticated) }.disabled(direct.running || !authenticated) }
            if let probe = direct.probe { Text(probe.compatible ? "Direct probe matched the reviewed Waveshare Pi ROS 2 profile." : "Direct probe needs review.").foregroundStyle(probe.compatible ? mint : .orange) }
            Text(direct.message).font(.caption).foregroundStyle(.secondary)
            Divider().opacity(0.3)
            Text("Local Companion station").font(.headline)
            TextField("Local Companion station URL", text: $store.endpoint).textFieldStyle(.roundedBorder)
            if let state = store.state {
                HStack { Badge(text: state.state.replacingOccurrences(of: "_", with: " ").uppercased(), color: state.needsReview ? .orange : mint); Spacer() }
                if let profile = state.profile {
                    VStack(alignment: .leading, spacing: 8) {
                        detail("Profile", profile.product)
                        detail("Support", profile.support.replacingOccurrences(of: "_", with: " "))
                        detail("Version", "v\(profile.version)")
                    }.font(.system(size: 13))
                } else { OpsNote("No reviewed rover profile has been selected on this station.") }
                if let probe = state.probe {
                    Divider().opacity(0.3)
                    Text(probe.compatible ? "Read-only probe matched this profile." : "Probe needs review.").font(.headline).foregroundStyle(probe.compatible ? mint : .orange)
                    ForEach(Array(probe.findings.enumerated()), id: \.offset) { _, finding in
                        HStack(alignment: .top) { Image(systemName: finding.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill").foregroundStyle(finding.ok ? mint : .orange); VStack(alignment: .leading, spacing: 2) { Text(finding.name); Text("Expected: \(display(finding.expected)) · Observed: \(display(finding.observed))").font(.caption).foregroundStyle(.secondary) }; Spacer() }
                    }
                } else { OpsNote("No compatibility probe has been recorded yet.") }
            }
            Text(store.message).font(.caption).foregroundStyle(.secondary)
        }.padding(24).frame(width: 620).background(base).foregroundStyle(.white).preferredColorScheme(.dark).task { if store.state == nil { store.refresh() } }
    }
    private func display(_ value: JSONValue) -> String {
        switch value { case .string(let text): return text; case .strings(let texts): return texts.joined(separator: ", "); case .null: return "unavailable" }
    }
    private func detail(_ label: String, _ value: String) -> some View {
        HStack { Text(label).foregroundStyle(.secondary).frame(width: 70, alignment: .leading); Text(value); Spacer() }
    }
}
