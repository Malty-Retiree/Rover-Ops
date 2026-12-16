import SwiftUI

/// Store-safe contract: no SSH configuration, shell execution, credentials, or rover control.
struct StoreCompanionState: Equatable {
    let stationName: String; let connection: String; let profile: String; let platform: String; let readiness: String; let safetyNote: String
    static let demo = StoreCompanionState(stationName: "Demo Companion", connection: "Offline demonstration", profile: "Waveshare UGV Rover Pi ROS 2 · reviewed profile", platform: "ARM64 Linux Companion", readiness: "Needs a paired Companion", safetyNote: "Demo mode is read-only. It cannot contact, deploy to, arm, or move a rover.")
}

struct StoreReadinessView: View {
    let model: StoreCompanionState
    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            VStack(alignment: .leading, spacing: 8) { Text("Rover Ops").font(.largeTitle.weight(.semibold)); Text("Companion readiness").font(.title3).foregroundStyle(.secondary) }
            Divider()
            Grid(alignment: .leading, horizontalSpacing: 28, verticalSpacing: 16) { row("Station", model.stationName); row("Connection", model.connection); row("Profile", model.profile); row("Platform", model.platform); row("Status", model.readiness) }
            Spacer()
            Label(model.safetyNote, systemImage: "shield.lefthalf.filled").font(.callout).foregroundStyle(.secondary)
            HStack { Spacer(); Button("Pair with Companion") {}.disabled(true).help("Pairing becomes available after the Linux Companion pairing service is implemented.") }
        }.padding(32).accessibilityElement(children: .contain)
    }
    @ViewBuilder private func row(_ label: String, _ value: String) -> some View { GridRow { Text(label).foregroundStyle(.secondary); Text(value) } }
}
