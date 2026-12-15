import Foundation

#if ROVER_TEST
@MainActor @main struct TestCompanionState {
    static func main() throws {
        let json = """
        {"state":"trusted","profile_id":"waveshare.ugv-rover.pi-ros2","profile_version":1,"updated_at":1,"profile":{"id":"waveshare.ugv-rover.pi-ros2","version":1,"manufacturer":"Waveshare","product":"UGV Rover Pi ROS 2","support":"supported","capabilities":["camera"]},"probe":{"profile_id":"waveshare.ugv-rover.pi-ros2","profile_version":1,"compatible":true,"read_only":true,"checked_at":2,"findings":[{"name":"host architecture","expected":["aarch64"],"observed":"aarch64","ok":true}]}}
        """
        let state = try JSONDecoder().decode(CompanionState.self, from: Data(json.utf8))
        precondition(state.mayRecordInspection)
        precondition(!state.needsReview)
        precondition(state.probe?.findings.first?.expected == .strings(["aarch64"]))
        precondition(CompanionProfileCatalog.piROS2.probe?.rosDistribution == "humble")
        let inventory:[String:Any] = ["read_only":true,"machine":"aarch64","os_id":"debian","os_codename":"bookworm","ros_distribution":"humble","reviewed_files":["rover_mapping.launch.py":true,"rover_sensor_guard.py":true]]
        precondition(DirectRoverProbeStore.assess(inventory,profile:CompanionProfileCatalog.piROS2).compatible)
        var mismatch=inventory;mismatch["machine"]="x86_64"
        precondition(!DirectRoverProbeStore.assess(mismatch,profile:CompanionProfileCatalog.piROS2).compatible)
    }
}
#endif
