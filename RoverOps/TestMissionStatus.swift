import SwiftUI
import Foundation
import AppKit

@main struct TestMissionStatus {
    @MainActor static func main() throws {
        let r=Rover(connectLive:false)
        func guardState(_ mode:String="DISARMED",_ extra:[String:Any]=[:]) {
            var d:[String:Any] = ["mode":mode,"reason":"Operator disarmed","bad_sources":[],"charging_hold":false,"receive_age":["scan":0.1,"camera":0.1,"odom":0.1,"mapping":0.2],"last_output":[0.0,0.0],"command_timeout":true,"control_owner":"NONE"]
            d.merge(extra){_,new in new}
            r.receive(["op":"publish","topic":"/sensor_guard/status","msg":["data":String(data:try! JSONSerialization.data(withJSONObject:d),encoding:.utf8)!]])
        }
        func log(_ msg:String,_ source:String="ExploreNode",_ level:Int=20) {
            r.receive(["op":"publish","topic":"/rosout","msg":["name":source,"msg":msg,"level":level]])
        }
        assert(r.liveFinding.title=="Rover state is unconfirmed")
        guardState();assert(r.liveFinding.title=="Stopped · motors disarmed")
        r.evidence.actionFailure=MissionEvidence.failure(action:"explore",raw:"/controller_server/get_parameters timed out")
        assert(r.liveFinding.title=="The rover did not confirm the request")
        assert(r.liveFinding.explanation.contains("currently confirmed disarmed"))
        guardState("ARMED",["control_owner":"AUTONOMY","last_output":[0.12,0.0],"command_timeout":false])
        assert(r.liveFinding.title=="Exploring · travel command active")
        // An old failed request must not replace fresh live armed evidence.
        assert(!r.liveFinding.explanation.contains("currently confirmed disarmed"))
        guardState("ARMED",["control_owner":"AUTONOMY","last_output":[0.0,-0.2],"command_timeout":false])
        assert(r.liveFinding.title=="Exploring · turn command active")
        guardState("ARMED",["control_owner":"AUTONOMY"])
        assert(r.liveFinding.title=="Armed · no navigation target confirmed")
        assert(r.liveFinding.explanation.contains("requesting zero"))
        log("All frontiers traversed/tried out, stopping.")
        assert(r.liveFinding.title=="Explorer has no remaining targets")
        assert(r.liveFinding.explanation.contains("complete coverage is not confirmed"))
        log("Exploration stopped.")
        assert(r.evidence.explorerState=="no_targets")
        log("Exploration resuming.")
        assert(r.evidence.explorerState=="running")
        log("Behavior Tree tick rate 100.00 was exceeded!","bt_navigator",30)
        log("Behavior Tree tick rate 100.00 was exceeded!","bt_navigator",30)
        assert(r.currentAttention.first(where:{$0.id=="timing"})?.count==2)
        r.evidence.notices[0].time=Date().addingTimeInterval(-31)
        assert(!r.currentAttention.contains(where:{$0.id=="timing"}))
        assert(r.diagnosticText().contains("Behavior Tree tick rate"))
        let count=r.evidence.notices.count
        r.evidence.ingestLog(["name":"rtabmap","level":40,"msg":"old error","stamp":["sec":Date().timeIntervalSince1970-120]])
        assert(r.evidence.notices.count==count)
        guardState("FAULT",["reason":"camera: stale/invalid frame","bad_sources":["camera: stale/invalid frame"]])
        assert(r.liveFinding.title=="Stopped by a sensor interlock")
        assert(r.liveFinding.explanation.contains("camera: data became too old or invalid"))
        guardState("FAULT",["reason":"Serial write failed: transport disconnected"])
        assert(r.liveFinding.title=="Motor communication failed")
        guardState("FAULT",["reason":"Non-finite velocity command"])
        assert(r.liveFinding.title=="Stopped by the motor guard")
        guardState("FAULT",["reason":"Base voltage below 9 V"])
        assert(r.liveFinding.title=="Stopped for low battery")
        guardState("DISARMED",["charging_hold":true]);assert(r.liveFinding.title=="Stopped for the charging hold")
        guardState("DISARMED",["control_owner":"DEBHYPE_MANUAL"])
        assert(r.liveFinding.title=="Joystick control owns the rover")
        guardState("ARMED");r.evidence.stopRequestedAt=Date().addingTimeInterval(-7)
        assert(r.liveFinding.title=="Stop has not been confirmed")
        guardState();assert(r.evidence.stopRequestedAt==nil)
        r.connected=false
        assert(r.liveFinding.title=="Rover state is unconfirmed")
        assert(!r.liveFinding.explanation.contains("confirmed disarmed"))
        var e=MissionEvidence()
        func goal(_ status:Int,_ sec:Int,_ id:Int)->[String:Any] {
            ["status":status,"goal_info":["stamp":["sec":sec,"nanosec":0],"goal_id":["uuid":[id]]]]
        }
        e.ingestGoals([goal(6,1,1)])
        assert(e.lastGoalOutcome==nil) // Retained abort on reconnect isn't a new stop.
        e.ingestGoals([goal(2,2,2),goal(6,1,1)])
        assert(e.lastGoalOutcome==nil)
        e.ingestGoals([goal(6,2,2),goal(4,1,1)])
        assert(e.lastGoalOutcome=="The last navigation target failed")
        e.ingestGoals([goal(2,3,3)])
        assert(e.lastGoalOutcome==nil)
        print("PASS: live command evidence, timeout ambiguity, stop confirmation, sensor/voltage/ownership priority, frontier exhaustion, warning expiry/history, retained goal ordering")
        // Persistent snapshots survive a fresh model without becoming live state.
        let directory=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer {try? FileManager.default.removeItem(at:directory)}
        let archive=directory.appendingPathComponent("incidents.json")
        let persistent=Rover(connectLive:false,diagnosticURL:archive)
        persistent.receive(["op":"publish","topic":"/rosout","msg":["name":"explore_node","msg":"No frontiers found, stopping.","level":30]])
        assert(persistent.savedIncidents.count==1)
        assert(persistent.journal.error==nil)
        let restored=Rover(connectLive:false,diagnosticURL:archive)
        assert(restored.savedIncidents.count==1)
        assert(!restored.connected && restored.evidence.explorerState=="unknown")
        assert(restored.liveFinding.title=="Rover state is unconfirmed")
        assert(restored.diagnosticText().contains("No frontiers found"))
        restored.host="another-rover";assert(restored.savedIncidents.isEmpty)
        var journal=MissionJournal(url:archive)
        for i in 0..<60 {journal.append(MissionIncident(time:Date(),host:"test",title:"Incident \(i)",report:"snapshot"))}
        assert(MissionJournal(url:archive).records.count==50)
        try Data("corrupt archive".utf8).write(to:archive)
        var corrupt=MissionJournal(url:archive)
        corrupt.append(MissionIncident(time:Date(),host:"test",title:"new",report:"snapshot"))
        let retainedArchive=try Data(contentsOf:archive)
        assert(corrupt.error != nil && String(data:retainedArchive,encoding:.utf8)=="corrupt archive")
        assert(!Rover.requiresLocalAuthorization("explore"))
        assert(!Rover.requiresLocalAuthorization("test_map"))
        assert(!Rover.requiresLocalAuthorization("clear_hold"))
        assert(Rover.requiresLocalAuthorization("control"))
        assert(e.targetChanges==2 && e.targetHistory.count==2)
        assert(r.savedIncidents.contains(where:{$0.title.contains("FAULT")}))
        // Idle snapshots are bounded and don't repeat every telemetry tick.
        let idle=Rover(connectLive:false)
        idle.connected=true
        idle.receive(["op":"publish","topic":"/sensor_guard/status","msg":["data":"{\"mode\":\"ARMED\",\"control_owner\":\"AUTONOMY\",\"command_timeout\":true}"]])
        idle.receive(["op":"publish","topic":"/odom","msg":["twist":["twist":["linear":["x":0.0]]]]])
        let start=Date()
        idle.checkMissionIdle(now:start)
        idle.checkMissionIdle(now:start.addingTimeInterval(31))
        idle.checkMissionIdle(now:start.addingTimeInterval(32))
        assert(idle.savedIncidents.count==1 && idle.savedIncidents[0].title.contains("without a target"))
        idle.speed=0.1;idle.checkMissionIdle(now:start.addingTimeInterval(33))
        assert(idle.idleSince==nil && !idle.idleCaptured)
        let incidentCount=r.savedIncidents.count
        r.receive(["op":"publish","topic":"/navigate_to_pose/_action/status","msg":["status_list":[goal(6,100,90)]]])
        assert(r.savedIncidents.count==incidentCount) // A retained terminal goal is not a new failure.
        print("PASS: saved incidents survive restart, remain historical and host-specific, cap at 50, preserve corrupt archive; one-click Explore/Test mapping")
        // Exact states, current-goal matching, expiry and replay protection.
        let now=Date()
        func feedback(_ id:Int,_ elapsed:Int,_ distance:Double)->[String:Any] {
            ["goal_id":["uuid":[id]],"feedback":["distance_remaining":distance,"navigation_time":["sec":elapsed,"nanosec":0],"estimated_time_remaining":["sec":12,"nanosec":0],"number_of_recoveries":2]]
        }
        var nav=NavigationProgress()
        assert(nav.status(goal(1,10,1),now:now))
        assert(nav.phase == .accepted && nav.fresh(now:now))
        nav.ingestFeedback(feedback(2,1,3),now:now)
        assert(nav.feedback==nil)
        assert(nav.status(goal(2,10,1),now:now))
        nav.ingestFeedback(feedback(1,10,2),now:now.addingTimeInterval(-6))
        nav.ingestFeedback(feedback(1,16,3),now:now)
        assert(nav.feedback?.distance==3 && nav.feedback?.recoveries==2)
        assert(nav.distanceChange?.contains("+1.00")==true) // Rerouting is not called a failure.
        nav.ingestFeedback(feedback(1,15,99),now:now.addingTimeInterval(1))
        assert(nav.feedback?.distance==3) // An old feedback packet cannot refresh the display.
        assert(!nav.feedbackFresh(now:now.addingTimeInterval(6)))
        assert(!nav.fresh(now:now.addingTimeInterval(6)))
        assert(nav.status(goal(3,10,1),now:now))
        assert(nav.phase == .canceling)
        assert(nav.status(goal(4,10,1),now:now))
        assert(nav.phase == .reached && nav.feedback==nil)
        nav.ingestFeedback(feedback(1,20,0),now:now)
        assert(nav.feedback==nil && !nav.status(goal(2,10,1),now:now))
        assert(nav.status(goal(2,20,2),now:now))
        assert(!nav.status(goal(6,10,1),now:now))
        assert(nav.phase == .executing && nav.goalID=="02")
        assert(nav.status(goal(5,20,2),now:now));assert(nav.phase == .canceled)
        assert(nav.status(goal(2,30,3),now:now))
        assert(nav.status(goal(6,30,3),now:now));assert(nav.phase == .failed)
        assert(NavigationProgress.number(true)==nil && NavigationProgress.number(Double.nan)==nil)
        assert(NavigationProgress.stamp(["sec":0,"nanosec":1e9])==nil)
        assert(NavigationProgress.duration(65)=="1:05")
        var stale=NavigationProgress()
        stale.status(goal(2,10,1),now:now.addingTimeInterval(-8))
        assert(stale.title.contains("stale"))
        var ordered=NavigationProgress()
        ordered.status(goal(2,10,1),reportStamp:["sec":100,"nanosec":0],now:now)
        assert(!ordered.status(goal(3,10,1),reportStamp:["sec":99,"nanosec":0],now:now))
        let model=Rover(connectLive:false)
        model.receive(["op":"publish","topic":"/sensor_guard/status","msg":["data":"{\"mode\":\"ARMED\",\"bad_sources\":[],\"charging_hold\":false}"]])
        model.receive(["op":"publish","topic":"/navigate_to_pose/_action/status","msg":["status_list":[goal(1,10,1)]]])
        assert(!model.goalActive && model.missionTitle.contains("Accepted"))
        model.receive(["op":"publish","topic":"/navigate_to_pose/_action/status","msg":["status_list":[goal(2,10,1)]]])
        assert(model.goalActive)
        model.receive(["op":"publish","topic":"/rover/navigation/feedback","msg":["data":String(data:try JSONSerialization.data(withJSONObject:feedback(1,10,3)),encoding:.utf8)!]])
        assert(model.evidence.navigation.feedback?.distance==3)
        model.receive(["op":"publish","topic":"/navigate_to_pose/_action/status","msg":["status_list":[goal(3,10,1)]]])
        assert(!model.goalActive && model.missionTitle.contains("Canceling"))
        model.receive(["op":"publish","topic":"/navigate_to_pose/_action/status","msg":["status_list":[]]])
        assert(model.evidence.navigation.phase == .unknown)
        var reversed=MissionEvidence()
        reversed.ingestGoals([goal(6,10,1),goal(2,30,3),goal(4,20,2)])
        assert(reversed.navigation.goalID=="03" && reversed.navigation.phase == .executing)
        assert(!reversed.navigation.status(["status":true,"goal_info":["stamp":["sec":40,"nanosec":0],"goal_id":["uuid":[4]]]]))
        assert(!reversed.navigation.status(["status":2]))
        print("PASS: accepted/executing/canceling/terminal states, latest goal ordering, feedback matching, expiry, replay and malformed values")
        // Render a representative failure for visual inspection without a connection.
        guardState();r.evidence.actionFailure=MissionEvidence.failure(action:"explore",raw:"/controller_server/get_parameters timed out; request was not confirmed")
        let renderer=ImageRenderer(content:MissionStatusPanel(r:r).frame(width:1000).padding(20).background(base).preferredColorScheme(.dark))
        if let cg=renderer.cgImage {let bitmap=NSBitmapImageRep(cgImage:cg);try bitmap.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:"/tmp/roverops-status-preview.png"))}
    }
}
