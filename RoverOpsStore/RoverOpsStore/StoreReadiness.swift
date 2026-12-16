import SwiftUI

/// Store-safe contract: no SSH configuration, shell execution, credentials, or rover control.
struct StoreCompanionState: Equatable {
    let stationName: String; let connection: String; let profile: String; let platform: String; let readiness: String; let safetyNote: String
    static let demo = StoreCompanionState(stationName: "Demo Companion", connection: "Offline demonstration", profile: "Waveshare UGV Rover Pi ROS 2 · reviewed profile", platform: "ARM64 Linux Companion", readiness: "Needs a paired Companion", safetyNote: "Demo mode is read-only. It cannot contact, deploy to, arm, or move a rover.")
}

struct StoreReadinessView: View {
    let model: StoreCompanionState
    @StateObject private var client = PairedCompanionClient()
    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            VStack(alignment: .leading, spacing: 8) { Text("Rover Ops").font(.largeTitle.weight(.semibold)); Text("Companion readiness").font(.title3).foregroundStyle(.secondary) }
            Divider()
            Grid(alignment: .leading, horizontalSpacing: 28, verticalSpacing: 16) { row("Station", model.stationName); row("Connection", model.connection); row("Profile", model.profile); row("Platform", model.platform); row("Status", model.readiness) }
            TextField("Companion URL", text: $client.endpoint).textFieldStyle(.roundedBorder)
            TextField("TLS fingerprint", text: $client.fingerprint).textFieldStyle(.roundedBorder)
            TextField("Pairing ID:code", text: $client.code).textFieldStyle(.roundedBorder)
            if let state = client.state { Text("Companion state: \(state.onboarding.state) · \(state.platform.prettyName) · \(state.platform.architecture)").font(.callout) }
            Spacer()
            Label(model.safetyNote, systemImage: "shield.lefthalf.filled").font(.callout).foregroundStyle(.secondary)
            HStack { Button("Use offline demonstration") { client.useOfflineDemo() }.disabled(client.busy); Spacer(); Button("Pair with Companion") { client.enroll() }.disabled(client.busy); Button("Refresh") { Task { await client.refresh() } }.disabled(client.busy) }
            Text(client.message).font(.caption).foregroundStyle(.secondary)
        }.padding(32).accessibilityElement(children: .contain).task { client.useOfflineDemo() }
    }
    @ViewBuilder private func row(_ label: String, _ value: String) -> some View { GridRow { Text(label).foregroundStyle(.secondary); Text(value) } }
}
