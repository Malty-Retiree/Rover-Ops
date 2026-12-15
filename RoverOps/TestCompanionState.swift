import Foundation

#if ROVER_TEST
@main struct TestCompanionState {
    static func main() throws {
        let json = """
        {"state":"trusted","profile_id":"waveshare.ugv-rover.pi-ros2","profile_version":1,"updated_at":1,"profile":{"id":"waveshare.ugv-rover.pi-ros2","version":1,"manufacturer":"Waveshare","product":"UGV Rover Pi ROS 2","support":"supported","capabilities":["camera"]},"probe":{"profile_id":"waveshare.ugv-rover.pi-ros2","profile_version":1,"compatible":true,"read_only":true,"checked_at":2,"findings":[{"name":"host architecture","expected":["aarch64"],"observed":"aarch64","ok":true}]}}
        """
        let state = try JSONDecoder().decode(CompanionState.self, from: Data(json.utf8))
        precondition(state.mayRecordInspection)
        precondition(!state.needsReview)
        precondition(state.probe?.findings.first?.expected == .strings(["aarch64"]))
        precondition(CompanionProfileCatalog.piROS2.probe?.rosDistribution == "humble")
    }
}
#endif
