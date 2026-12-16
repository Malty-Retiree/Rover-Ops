import SwiftUI

@main
struct RoverOpsStoreApp: App {
    var body: some Scene {
        WindowGroup { StoreReadinessView(model: .demo) }
            .defaultSize(width: 760, height: 520)
    }
}
