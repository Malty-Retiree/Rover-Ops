import SwiftUI
import AppKit

struct MissionIncident: Codable, Identifiable {
    var id = UUID()
    var time: Date
    var host: String
    var title: String
    var report: String
}

/// Historical snapshots are separate from live evidence and never authorize motion.
struct MissionJournal {
    let url: URL?
    private(set) var records: [MissionIncident] = []
    var error: String?
    static var defaultURL: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Rover Ops/mission-incidents.json")
    }
    init(url: URL?) {
        self.url = url
        guard let url, FileManager.default.fileExists(atPath: url.path) else { return }
        do { records = Array(try JSONDecoder().decode([MissionIncident].self, from: Data(contentsOf: url)).prefix(50)) }
        catch { self.error = "Saved diagnostics could not be read: " + error.localizedDescription }
    }
    mutating func append(_ incident: MissionIncident) {
        // Preserve an unreadable archive for recovery instead of overwriting it.
        guard error == nil else { return }
        records.insert(incident, at: 0)
        records = Array(records.prefix(50))
        guard let url else { return }
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try JSONEncoder().encode(records).write(to: url, options: .atomic)
        } catch { self.error = "Diagnostics could not be saved: " + error.localizedDescription }
    }
}

struct MissionFinding {
    var title:String
    var explanation:String
    var nextStep:String
    var evidence:String
    var attention:Bool = false
}
struct MissionNotice:Identifiable {
    var id:String
    var title:String
    var explanation:String
    var nextStep:String
    var raw:String
    var source:String
    var time:Date
    var count:Int = 1
}

struct NavigationProgress {
    enum Phase:Int {
        case unknown=0,accepted=1,executing=2,canceling=3,reached=4,canceled=5,failed=6
        var title:String {switch self {case .unknown:return "No goal reported";case .accepted:return "Accepted · waiting to execute";case .executing:return "Executing";case .canceling:return "Canceling";case .reached:return "Reached";case .canceled:return "Canceled";case .failed:return "Failed"}}
        var inFlight:Bool {[1,2,3].contains(rawValue)}
    }
    struct Feedback {
        var received:Date
        var distance:Double?,elapsed:Double?,eta:Double?,recoveries:Int?
    }
    var phase=Phase.unknown
    var goalID:String?
    var goalCreated:Double = -1
    var statusTime:Date?
    var sourceTime:Double?
    var feedback:Feedback?
    var distances:[(Date,Double)] = []
    static func number(_ value:Any?)->Double? {
        guard let n=value as? NSNumber,CFGetTypeID(n) != CFBooleanGetTypeID(),n.doubleValue.isFinite,n.doubleValue>=0 else{return nil}
        return n.doubleValue
    }
    static func stamp(_ value:Any?)->Double? {
        guard let d=value as? [String:Any],let sec=number(d["sec"]),let nano=number(d["nanosec"]),sec.rounded()==sec,nano.rounded()==nano,nano<1e9 else{return nil}
        return sec+nano/1e9
    }
    static func id(_ value:Any?)->String? {
        guard let d=value as? [String:Any],let uuid=d["uuid"] as? [Int],!uuid.isEmpty,uuid.allSatisfy({(0...255).contains($0)}) else{return nil}
        return uuid.map{String(format:"%02x",$0)}.joined()
    }
    func fresh(now:Date=Date())->Bool {
        guard phase.inFlight else{return false}
        let latest=max(statusTime ?? .distantPast,feedback?.received ?? .distantPast)
        return now.timeIntervalSince(latest)>=0 && now.timeIntervalSince(latest)<5
    }
    func feedbackFresh(now:Date=Date())->Bool {
        guard phase.inFlight,let feedback else{return false}
        return now.timeIntervalSince(feedback.received)>=0 && now.timeIntervalSince(feedback.received)<5
    }
    var title:String {
        if phase.inFlight && !fresh(){return "Goal state stale · last report: "+phase.title}
        if phase == .executing && !feedbackFresh(){return "Executing reported · awaiting feedback"}
        return phase.title
    }
    @discardableResult mutating func status(_ latest:[String:Any],reportStamp:Any?=nil,now:Date=Date())->Bool {
        guard let info=latest["goal_info"] as? [String:Any],let created=Self.stamp(info["stamp"]),let id=Self.id(info["goal_id"]) else{return false}
        guard let raw=Self.number(latest["status"]),raw.rounded()==raw,raw<=6,let state=Phase(rawValue:Int(raw)),created>=goalCreated else{return false}
        let source=Self.stamp(reportStamp)
        if reportStamp != nil && source == nil{return false}
        if let source,source>now.timeIntervalSince1970+2{return false}
        if let source,let previous=sourceTime,source<previous{return false}
        if id==goalID && !phase.inFlight && phase != .unknown && state.inFlight{return false}
        if id != goalID {feedback=nil;distances=[]}
        goalID=id;goalCreated=created;phase=state;sourceTime=source
        statusTime=source.map{Date(timeIntervalSince1970:min($0,now.timeIntervalSince1970))} ?? now
        if !state.inFlight {feedback=nil;distances=[]}
        return true
    }
    mutating func ingestFeedback(_ envelope:[String:Any],now:Date=Date()) {
        guard phase.inFlight,let id=Self.id(envelope["goal_id"]),id==goalID,
              let data=envelope["feedback"] as? [String:Any] else{return}
        let distance=Self.number(data["distance_remaining"]),elapsed=Self.stamp(data["navigation_time"])
        let eta=Self.stamp(data["estimated_time_remaining"]),recovery=Self.number(data["number_of_recoveries"])
        guard distance != nil || elapsed != nil else{return}
        if let previous=feedback?.elapsed,let elapsed,elapsed<=previous{return}
        feedback=Feedback(received:now,distance:distance,elapsed:elapsed,eta:eta,
            recoveries:recovery.flatMap{$0.rounded()==$0 && $0<=32767 ? Int($0):nil})
        if let distance {distances.append((now,distance));distances=Array(distances.filter{now.timeIntervalSince($0.0)<=15}.suffix(20))}
    }
    var distanceChange:String? {
        guard feedbackFresh(),let first=distances.first,let last=distances.last,last.0.timeIntervalSince(first.0)>=5 else{return nil}
        return String(format:"Route distance change %+.2f m over %.0f s",last.1-first.1,last.0.timeIntervalSince(first.0))
    }
    static func duration(_ value:Double?)->String {
        guard let value,value.isFinite,value>=0,value<604800 else{return "—"}
        let seconds=Int(value);return String(format:"%d:%02d",seconds/60,seconds%60)
    }
}

/// Observations only: this model never sends a robot command.
struct MissionEvidence {
    var navigation=NavigationProgress()
    var notices:[MissionNotice] = []
    var explorerState = "unknown"
    var explorerTime:Date?
    var actionFailure:MissionNotice?
    var lastGoalOutcome:String?
    var lastGoalTime:Date?
    var lastGoalID:String?
    var targetHistory:[String] = []
    var targetChanges = 0
    var routeUpdates = 0
    var commandTimedOut = true
    var output:[Double] = []
    var owner = "NONE"
    var lastStop:MissionNotice?
    var stopRequestedAt:Date?

    static func failure(action:String,raw:String,now:Date=Date())->MissionNotice {
        let lower=raw.lowercased()
        let title:String, explanation:String, next:String
        if lower.contains("timed out") || lower.contains("timeout") {
            title="The rover did not confirm the request"
            explanation="A software reply did not arrive in time. This does not mean mapping finished or prove that the requested action happened."
            next="Check the live motor state below. If it is armed or unknown, request Stop and wait for a fresh disarmed report before retrying."
        } else if lower.contains("manual owner") {
            title="The joystick owns motor control"
            explanation="Explore cannot take control while a manual connection owns the rover."
            next="Stop and disconnect the joystick link, then choose Explore when ready."
        } else if lower.contains("speed") && (lower.contains("agree") || lower.contains("mismatch")) {
            title="The speed checks disagree"
            explanation="The navigation settings and motor guard did not confirm the same forward limit."
            next="Keep motors disarmed. Check the installed speed profile and navigation parameters using the operator guide."
        } else if lower.contains("healthy") || lower.contains("stale") {
            title="Sensors have not passed the readiness check"
            explanation="Explore needs ten continuous seconds of healthy laser, camera, odometry and mapping data."
            next="Check the sensor cards below. Correct the named source and allow ten healthy seconds before retrying."
        } else if lower.contains("charging") {
            title="The charging hold blocks movement"
            explanation="The rover still has a software charging hold."
            next="Disconnect the supply and clear its lead, then confirm that in Safety."
        } else if lower.contains("permission denied") || lower.contains("authentication") {
            title="The rover login was not accepted"
            explanation="The app could not authorize this operation over SSH."
            next="Open Connection & access and reconnect using the rover login."
        } else {
            title="The request did not complete"
            explanation="The rover or connection reported an error. The original response is preserved in Technical evidence."
            next="Check the live motor state and the named service in Technical evidence before retrying."
        }
        return MissionNotice(id:"action",title:title,explanation:explanation,nextStep:next,raw:raw,source:"App request: "+action,time:now)
    }
    mutating func ingestLog(_ data:[String:Any],now:Date=Date()) {
        let source=data["name"] as? String ?? "ROS"
        let raw=String((data["msg"] as? String ?? "").prefix(2000))
        let lower=raw.lowercased(),node=source.lowercased()
        // Do not attach historical logs to the new live mission.
        if let stamp=data["stamp"] as? [String:Any],let sec=stamp["sec"] as? Double {
            let age=now.timeIntervalSince1970-sec-(stamp["nanosec"] as? Double ?? 0)/1e9
            if age>30 || age < -5 {return}
        }
        if node.contains("explore") {
            if lower.contains("exploration resuming") {explorerState="running";explorerTime=now}
            if lower.contains("all frontiers") || lower.contains("no frontiers found") {
                explorerState="no_targets";explorerTime=now
                add("targets","No remaining exploration targets","The explorer says it has visited or tried all candidate edges of the known map. This does not establish complete room coverage.","Inspect the map for missing areas and blocked routes. Save this run before deciding whether to start a fresh map.",raw,source,now)
            } else if lower.contains("exploration stopped") {
                // The disarmed guard repeats this message every second. It gives no cause.
                if explorerState != "no_targets" {explorerState="paused";explorerTime=now}
            }
        }
        if lower.contains("tick rate") && lower.contains("exceeded") {
            add("timing","Navigation is missing some timing targets","The navigation loop reported scheduling delays. This warning alone does not prove movement has stopped.","Watch actual movement and map updates. If it hesitates or repeatedly stalls, Stop and export a diagnostic report.",raw,source,now)
        } else if lower.contains("did not receive data") || lower.contains("not appear to be synchronized") {
            add("mapping_data","Mapping reported missing or unsynchronized data","The mapper or camera pipeline could not use some incoming sensor data.","Check current sensor health and map updates. If this persists, Stop and inspect the camera and mapping pipeline using the guide.",raw,source,now)
        } else if lower.contains("failed to make progress") || lower.contains("no valid trajectories") || lower.contains("failed to find a valid plan") {
            add("route","Navigation could not make a usable route","The planner or controller reported a route or progress failure.","Check for obstacles, narrow passages and map errors. Stop before repositioning or inspecting the rover.",raw,source,now)
        } else if lower.contains("failed to send response") || lower.contains("client will not receive response") {
            add("reply","A software reply could not be delivered","A rover service reported that a client may not receive its response.","Check the result of your request and the live guard state. Preserve the report if startup or Stop confirmation fails.",raw,source,now)
        } else if (data["level"] as? Int ?? 0)>=40 {
            add("error:"+source,"A rover component reported an error","An error arrived from "+source+". Read the preserved response for the specific cause.","Check current motor and sensor state. Stop if behavior is unexpected, then export the evidence for diagnosis.",raw,source,now)
        } else if (data["level"] as? Int ?? 0)>=30 && !node.contains("explore") {
            add("warning:"+source,"A rover component reported a warning","A warning arrived from "+source+". Its specific cause has not been translated; the original message is in Technical evidence.","Check current sensor and movement reports. Export the evidence if the warning repeats or behavior changes.",raw,source,now)
        }
    }
    mutating func add(_ id:String,_ title:String,_ explanation:String,_ next:String,_ raw:String,_ source:String,_ time:Date) {
        let count=(notices.first(where:{$0.id==id})?.count ?? 0)+1
        notices.removeAll{$0.id==id}
        notices.insert(MissionNotice(id:id,title:title,explanation:explanation,nextStep:next,raw:raw,source:source,time:time,count:count),at:0)
        if notices.count>30 {notices.removeLast()}
    }
    mutating func ingestGoals(_ entries:[[String:Any]],reportStamp:Any?=nil,now:Date=Date()) {
        func stamp(_ e:[String:Any])->Double {
            let info=e["goal_info"] as? [String:Any] ?? [:]
            return NavigationProgress.stamp(info["stamp"]) ?? 0
        }
        guard let latest=entries.max(by:{stamp($0)<stamp($1)}) else{navigation=NavigationProgress();lastGoalID=nil;return}
        guard navigation.status(latest,reportStamp:reportStamp,now:now) else{return}
        let id=navigation.goalID ?? "unknown"
        let status=latest["status"] as? Int ?? 0
        if [1,2,3].contains(status) {
            if lastGoalID != id {
                targetChanges += 1
                targetHistory.append(now.formatted()+" · "+id);targetHistory=Array(targetHistory.suffix(30))
                add("target_change", "Navigation target changed", "A different navigation goal was observed.", "", "Target \(targetChanges): \(id)", "Nav2 goal status", now)
            }
            lastGoalOutcome=nil;lastGoalTime=nil;lastGoalID=id;return
        }
        // Retained terminal statuses from before this connection are history, not a new stop.
        guard lastGoalID==id else{return}
        if [4,5,6].contains(status),lastGoalOutcome==nil {
            lastGoalOutcome=status==4 ? "The last navigation target was reached":status==5 ? "The last navigation target was canceled":"The last navigation target failed"
            lastGoalTime=now
        }
    }
}

@MainActor extension Rover {
    var savedIncidents:[MissionIncident] {journal.records.filter{$0.host == host}}
    func captureIncident(_ title:String,cooldown:TimeInterval=0,now:Date=Date()) {
        guard diagnosticHost == host else {return}
        if let last=savedIncidents.first(where:{$0.title == title}),now.timeIntervalSince(last.time)<cooldown {return}
        journal.append(MissionIncident(time:now,host:host,title:title,report:String(diagnosticText(includeArchive:false).prefix(24000))))
    }
    func checkMissionIdle(now:Date=Date()) {
        // Odometry provides observed motion; guard commands alone do not prove travel.
        guard !busy,!mapTransition,freshGuard,guardMode == "ARMED",evidence.owner != "DEBHYPE_MANUAL",fresh("/odom"),let speed else {idleSince=nil;idleCaptured=false;return}
        let turning=evidence.output.count>1 && abs(evidence.output[1])>0.01 && !evidence.commandTimedOut
        if abs(speed)>0.02 || turning {idleSince=nil;idleCaptured=false;return}
        if idleSince == nil {idleSince=now}
        if !idleCaptured,now.timeIntervalSince(idleSince!)>=30 {
            idleCaptured=true
            captureIncident(goalActive ? "No forward progress observed for 30 seconds with a target":"No forward progress observed for 30 seconds without a target",now:now)
        }
    }
    var liveFinding:MissionFinding {
        let state="Motor guard: "+guardMode+". "+guardReason
        if controlMode=="factory" && !freshGuard {return MissionFinding(title:"Standard control mode",explanation:"ROS exploration is not controlling this session.",nextStep:"Use the standard controls for driving and stopping. Prepare mapping when you want a ROS mapping session.",evidence:"Current controller check: Standard mode.")}
        if !connected || !freshGuard {return MissionFinding(title:"Rover state is unconfirmed",explanation:"Fresh motor-guard telemetry is unavailable. The app cannot confirm whether the rover has stopped.",nextStep:"Check the rover directly. Use Stop if connected; confirm a fresh disarmed report. Reconnect after checking power and network.",evidence:"Last motor report: "+(seen["/sensor_guard/status"].map{$0.formatted()} ?? "none this connection"),attention:true)}
        if charging {return MissionFinding(title:"Stopped for the charging hold",explanation:"The software hold prevents the motor guard from arming.",nextStep:"Disconnect the supply, clear the lead, and confirm this in Safety. Explore is a separate action.",evidence:state,attention:true)}
        if guardMode=="FAULT" {
            let voltageFault=guardReason.lowercased().contains("voltage")
            let serialFault=guardReason.lowercased().contains("serial")
            let sensorFault=["scan:","camera:","odom:","mapping:"].contains(where:guardReason.contains)
            let reason=guardReason.replacingOccurrences(of:"scan:",with:"Laser scanner:").replacingOccurrences(of:"odom:",with:"Position estimate:").replacingOccurrences(of:"mapping:",with:"Map updates:").replacingOccurrences(of:"stale/invalid frame",with:"data became too old or invalid")
            if serialFault {return MissionFinding(title:"Motor communication failed",explanation:"The motor driver reported a serial write failure. Software output is not a confirmation of physical stopping.",nextStep:"Check the rover directly and stop it safely before inspecting the base connection. Export this report.",evidence:state,attention:true)}
            if !voltageFault && !sensorFault {return MissionFinding(title:"Stopped by the motor guard",explanation:"The guard latched a fault: "+reason,nextStep:"Keep the rover stopped. Review the reported cause before attempting another arm request.",evidence:state,attention:true)}
            return MissionFinding(title:voltageFault ? "Stopped for low battery":"Stopped by a sensor interlock",explanation:voltageFault ? "The base reported voltage below the configured 9 V cutoff.":reason+". The stop stays latched even after data returns.",nextStep:voltageFault ? "Save the map if the connection allows, then shut down and charge the rover.":"Check the named sensor below. After it recovers, wait ten healthy seconds and explicitly choose Explore.",evidence:state,attention:true)
        }
        if let requested=evidence.stopRequestedAt {
            let delayed=Date().timeIntervalSince(requested)>5
            return MissionFinding(title:delayed ? "Stop has not been confirmed":"Stop requested · awaiting confirmation",explanation:"A fresh disarmed motor report has not arrived since your Stop request.",nextStep:delayed ? "Check the rover directly and use the available stop control. A sent request does not confirm physical stopping.":"Watch the rover and wait for a fresh disarmed report. Do not approach until it is safe.",evidence:state,attention:true)
        }
        if busy {return MissionFinding(title:operation=="explore" ? "Checking readiness before Explore":"Working on your request",explanation:operation=="explore" ? "Checking navigation and matching speed limits, resuming mapping, and waiting for ten healthy sensor seconds before arming.":"The requested operation is still in progress: "+operation+".",nextStep:"Wait for the result. Stop remains available. A request is complete only after the rover confirms it.",evidence:state)}
        if evidence.owner=="DEBHYPE_MANUAL" || evidence.owner=="MANUAL" {return MissionFinding(title:"Joystick control owns the rover",explanation:"Autonomous exploration cannot take over this connection.",nextStep:"Use the joystick's status and Stop. Stop and disconnect its link before requesting Explore.",evidence:state)}
        if guardMode=="DISARMED" {
            if let failure=evidence.actionFailure {return MissionFinding(title:failure.title,explanation:failure.explanation+" Motors are currently confirmed disarmed.",nextStep:failure.nextStep,evidence:failure.source+" at "+failure.time.formatted(),attention:true)}
            return MissionFinding(title:"Stopped · motors disarmed",explanation:!bad.isEmpty ? "Movement is off, and some required sensor data is unhealthy.":"The motor guard confirms movement is disabled. Mapping may continue while stationary.",nextStep:!bad.isEmpty ? "Resolve the named sensor below, then allow ten healthy seconds before Explore.":!authenticated ? "Connect your rover login in Connection & access before requesting Explore.":!leadClear ? "Confirm the supply is disconnected and the lead is clear in Safety.":"Choose Explore when the area is ready. Starting the app or a map does not arm the motors.",evidence:state,attention:!bad.isEmpty)
        }
        if guardMode=="ARMED" {
            if evidence.explorerState=="no_targets" && !evidence.navigation.phase.inFlight {return MissionFinding(title:"Explorer has no remaining targets",explanation:"It has visited or tried the candidate edges it found. Motors are still armed; complete coverage is not confirmed.",nextStep:"Press Stop and confirm disarmed, then inspect and save the map. Missing space may be unreachable or absent from the map.",evidence:"Explorer report at "+(evidence.explorerTime?.formatted() ?? "unknown time"),attention:true)}
            let nav=evidence.navigation
            if nav.phase.inFlight && (!nav.fresh() || nav.phase != .executing) {
                return MissionFinding(title:nav.title,explanation:nav.fresh() ? (nav.phase == .accepted ? "Nav2 accepted the destination and has not reported execution yet.":"Nav2 is processing cancellation; cancellation is not yet complete."):"No recent status or matching feedback confirms the current goal state.",nextStep:"Movement and motor state are reported separately. Use Stop if the behavior is unexpected.",evidence:"Latest Nav2 goal: "+(nav.goalID ?? "unknown"),attention:!nav.fresh())
            }
            let moving=evidence.output.count>=2 && (abs(evidence.output[0])>0.005 || abs(evidence.output[1])>0.005)
            if !evidence.commandTimedOut && moving {return MissionFinding(title:abs(evidence.output[0])>0.005 ? "Exploring · travel command active":"Exploring · turn command active",explanation:"The motor guard is accepting autonomous movement commands. Fresh sensor data is reaching the guard.",nextStep:"Monitor the rover and map. Stop before approaching or repositioning it; save the run when finished.",evidence:String(format:"Guard command: %.2f m/s forward, %.2f rad/s turn. Commands are not measured wheel motion.",evidence.output[0],evidence.output[1]))}
            return MissionFinding(title:goalActive ? "Armed · waiting for movement commands":"Armed · no navigation target confirmed",explanation:evidence.commandTimedOut ? "No recent velocity command is reaching the guard, so it is requesting zero output. The guard remains armed.":"The latest guard command is zero. A pause can occur while planning or changing targets.",nextStep:"Watch for the next target. If it remains idle or behaves unexpectedly, Stop, inspect Attention and save a diagnostic report.",evidence:state,attention:true)
        }
        return MissionFinding(title:"Motor state is not recognized",explanation:"The app cannot interpret the reported guard mode.",nextStep:"Check the rover directly and request Stop. Export a diagnostic report.",evidence:state,attention:true)
    }
    var currentAttention:[MissionNotice] {
        let now=Date()
        var items=evidence.notices.filter{now.timeIntervalSince($0.time)<30 && $0.id != "targets"}
        if let failure=evidence.actionFailure,liveFinding.title != failure.title {items.insert(failure,at:0)}
        return items
    }
    func diagnosticText(includeArchive:Bool=true)->String {
        let f=liveFinding
        let version=Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "development"
        var lines=["ROVER OPS DIAGNOSTIC REPORT", "Captured: "+Date().formatted(),"App: "+version,"Rover: "+host,"Controller: "+controlMode,"", "WHAT IT IS DOING",f.title,f.explanation,"NEXT STEP",f.nextStep,"EVIDENCE",f.evidence,"", "LIVE GUARD", "Fresh: \(freshGuard); mode: \(guardMode); reason: \(guardReason)","Control owner: "+evidence.owner,"Charging hold: \(charging); bad sources: \(bad)","Reported source ages (seconds): \(ages)","Guard command: \(evidence.output); command stream timed out: \(evidence.commandTimedOut)","Active forward limit: "+activeSpeedText,"Battery voltage: "+(fresh("/voltage") ? voltage.map{String(format:"%.2f V",$0)} ?? "unavailable":"stale/unavailable"),"Measured odometry forward speed: "+(fresh("/odom") ? speed.map{String(format:"%.3f m/s",$0)} ?? "unavailable":"stale/unavailable"),"Mapping update fresh: \(fresh("/info",6)); reference ID: \(slamID)","Navigation target reported active: \(goalActive)","Last observed navigation outcome: "+(evidence.lastGoalOutcome ?? "none observed this connection"),"Last observed stop: "+(evidence.lastStop.map{$0.time.formatted()+" · "+$0.raw} ?? "none observed this connection"),"Explorer state observed: "+evidence.explorerState,"Current database: "+(currentDatabase ?? "not confirmed this connection"),"", "RECENT COMPONENT MESSAGES (history; not current health)"]
        lines.append("Navigation state: "+evidence.navigation.title)
        if let f=evidence.navigation.feedback {lines.append("Nav2 feedback: distance=\(String(describing:f.distance)), elapsed=\(String(describing:f.elapsed)), ETA=\(String(describing:f.eta)), recoveries=\(String(describing:f.recoveries)), received=\(f.received.formatted())")}
        lines.append("Navigation targets observed: \(evidence.targetChanges); route publications observed: \(evidence.routeUpdates). Route publications do not establish a changed destination.")
        lines += ["RECENT TARGET IDENTITIES"]+evidence.targetHistory
        lines.append("Last route: \(plan.count) points; endpoint: \(plan.last.map{String(describing:$0)} ?? "none")")
        for notice in evidence.notices {lines.append(notice.time.formatted()+" · "+notice.source+" · count \(notice.count) · "+notice.title+"\n"+notice.raw)}
        if let failure=evidence.actionFailure {lines.append("LAST FAILED REQUEST\n"+failure.raw)}
        lines += ["", "APP OPERATIONS HISTORY"]+log+["", "This report describes observed software state. Sensor freshness does not establish map accuracy, lighting quality, obstacle clearance or physical stopping. No credentials or camera images are included."]
        if includeArchive {
            lines += ["", "SAVED INCIDENTS FOR THIS ROVER (historical snapshots; not live state)"]
            for incident in savedIncidents {lines.append(incident.time.formatted()+" · "+incident.title+"\n"+incident.report)}
            if let error=journal.error {lines.append(error)}
        }
        return lines.joined(separator:"\n")
    }
    func exportDiagnostics() {
        let panel=NSSavePanel();panel.nameFieldStringValue="Rover-Ops-Diagnostics-"+ISO8601DateFormatter().string(from:Date()).replacingOccurrences(of:":",with:"-")+".txt"
        guard panel.runModal() == .OK,let url=panel.url else{return}
        do {try diagnosticText().write(to:url,atomically:true,encoding:.utf8);event("Diagnostic report saved on this Mac.")}catch{event("Could not save diagnostic report: "+error.localizedDescription)}
    }
}

@MainActor struct MissionStatusPanel:View {
    @ObservedObject var r:Rover
    var body:some View {
        let finding=r.liveFinding
        VStack(alignment:.leading,spacing:12) {
            HStack{Label("ROVER STATUS",systemImage:"waveform.path.ecg").font(.system(size:11,weight:.semibold,design:.monospaced));Spacer();Button("Operator guide"){r.showOperatorGuide=true};Button("Save diagnostic report…"){r.exportDiagnostics()}}.controlSize(.small)
            Text(finding.title).font(.system(size:22,weight:.semibold)).foregroundStyle(finding.attention ? Color.orange:mint)
            Text(finding.explanation).font(.system(size:13)).fixedSize(horizontal:false,vertical:true)
            Text("Next: "+finding.nextStep).font(.system(size:12)).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            if let result=r.evidence.lastGoalOutcome,let time=r.evidence.lastGoalTime {Text("Last navigation result · \(time.formatted(date:.omitted,time:.standard)) · \(result). This describes one target.").font(.caption).foregroundStyle(.secondary)}
            if let stop=r.evidence.lastStop {Text("Last observed stop · \(stop.time.formatted(date:.omitted,time:.standard)) · \(stop.explanation)").font(.caption).foregroundStyle(.secondary)}
            if let incident=r.savedIncidents.first {
                Text("Saved incident · \(incident.time.formatted()) · \(incident.title)").font(.caption).foregroundStyle(.orange)
                DisclosureGroup("Saved stop diagnostics · \(r.savedIncidents.count) incidents") {
                    ScrollView{VStack(alignment:.leading,spacing:12){ForEach(r.savedIncidents){item in
                        DisclosureGroup(item.time.formatted()+" · "+item.title){Text(item.report).font(.system(size:10,design:.monospaced)).textSelection(.enabled)}
                    }}}.frame(maxHeight:240)
                    Text("Historical evidence from this Mac. Kept across reconnects and app restarts; up to 50 incidents across rovers. Capture requires this app to be connected.").font(.caption2).foregroundStyle(.secondary)
                }.font(.system(size:11))
            }
            if let error=r.journal.error {Text(error).font(.caption).foregroundStyle(.orange)}
            HStack(alignment:.top,spacing:18){ForEach([("scan","Laser scanner"),("camera","Camera data"),("odom","Position estimate"),("mapping","Map updates")],id:\.0){key,label in
                VStack(alignment:.leading,spacing:3){Text(label).font(.system(size:11,weight:.semibold));Text(!r.freshGuard ? "Unconfirmed":r.bad.contains(where:{$0.hasPrefix(key+":")}) ? "Needs attention":r.ages[key] == nil ? "Not reported":"Fresh · "+String(format:"%.1fs",r.ages[key]!)).font(.system(size:11)).foregroundStyle(!r.freshGuard || r.ages[key] == nil || r.bad.contains(where:{$0.hasPrefix(key+":")}) ? Color.orange:mint)}.frame(maxWidth:.infinity,alignment:.leading)
            }}.padding(.vertical,5)
            if !r.bad.isEmpty {Text("Needs attention: "+r.bad.map{source in source.replacingOccurrences(of:"scan:",with:"Laser scanner:").replacingOccurrences(of:"odom:",with:"Position estimate:").replacingOccurrences(of:"mapping:",with:"Map updates:").replacingOccurrences(of:"stale/invalid frame",with:"data is too old or invalid")}.joined(separator:"; ")).font(.caption).foregroundStyle(.orange)}
            ForEach(r.currentAttention.prefix(3)){notice in VStack(alignment:.leading,spacing:4){Text("Attention · "+notice.title).font(.system(size:12,weight:.semibold)).foregroundStyle(.orange);Text(notice.explanation+" "+notice.nextStep).font(.system(size:11)).fixedSize(horizontal:false,vertical:true);Text("Last reported "+notice.time.formatted(date:.omitted,time:.standard)+" · \(notice.count) report(s)").font(.caption2).foregroundStyle(.secondary)}}
            DisclosureGroup("Technical evidence & recent history"){ScrollView{Text(r.diagnosticText(includeArchive:false)).font(.system(size:11,design:.monospaced)).frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)}.frame(height:220)}.font(.system(size:11))
            Text("Fresh data means the sensor pipeline is reporting; it does not certify lighting, map accuracy or room coverage. Component warnings are observed from this app connection onward.").font(.caption2).foregroundStyle(.secondary)
        }.padding(18).frame(maxWidth:.infinity,alignment:.leading).foregroundStyle(.white).background(panel).clipShape(RoundedRectangle(cornerRadius:14))
    }
}

struct OperatorGuideView:View {
    @Environment(\.dismiss) var dismiss
    var body:some View {
        VStack(alignment:.leading,spacing:15){HStack{Text("Rover Ops · Operator & troubleshooting guide").font(.title2);Spacer();Button("Close"){dismiss()}};ScrollView{Text((Bundle.main.url(forResource:"Operator-Guide",withExtension:"txt").flatMap{try? String(contentsOf:$0,encoding:.utf8)}) ?? "Operator guide is missing from this installation.").font(.system(size:13)).lineSpacing(4).frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)}}.padding(26).frame(width:940,height:730).preferredColorScheme(.dark)
    }
}

@MainActor struct NavigationProgressPanel:View {
    @ObservedObject var r:Rover
    var body:some View {
        let nav=r.evidence.navigation
        VStack(alignment:.leading,spacing:7){
            HStack{Text("NAVIGATION GOAL").font(.system(size:10,weight:.semibold,design:.monospaced));Spacer();Text(!r.connected ? "Unconfirmed":nav.phase.inFlight ? nav.title:nav.phase == .unknown ? nav.title:"Last reported · "+nav.title).font(.system(size:12,weight:.semibold)).foregroundStyle(nav.phase.inFlight && !nav.fresh() ? Color.orange:mint)}
            if r.connected && nav.feedbackFresh(),let f=nav.feedback {
                HStack(spacing:18){
                    item("Remaining",f.distance.map{String(format:"%.2f m",$0)} ?? "—")
                    item("Elapsed",NavigationProgress.duration(f.elapsed))
                    item("Est. time left",(f.eta ?? 0)>0 ? NavigationProgress.duration(f.eta):"—")
                    item("Recoveries",f.recoveries.map{String($0)} ?? "—")
                    item("Odometry speed",r.fresh("/odom") ? r.speed.map{String(format:"%.2f m/s",abs($0))} ?? "—":"—")
                }
                Text((nav.distanceChange.map{$0+". "} ?? "")+"Route distance is an estimate and can increase after replanning.").font(.system(size:10)).foregroundStyle(.secondary).lineLimit(1)
            }else{Text(nav.phase.inFlight ? "Waiting for fresh feedback for this goal; old progress values are hidden.":"Distance, elapsed time and recoveries appear when Nav2 reports progress.").font(.system(size:11)).foregroundStyle(.secondary)}
        }.padding(14).background(panel).clipShape(RoundedRectangle(cornerRadius:12))
    }
    func item(_ label:String,_ value:String)->some View {VStack(alignment:.leading,spacing:3){Text(label).font(.system(size:10)).foregroundStyle(.secondary);Text(value).font(.system(size:14,weight:.medium,design:.monospaced)).monospacedDigit()}.frame(maxWidth:.infinity,alignment:.leading)}
}

@MainActor struct CompactMissionStatus:View {
    @ObservedObject var r:Rover
    var body:some View {
        let finding=r.liveFinding
        HStack(alignment:.top,spacing:12){
            Image(systemName:finding.attention ? "exclamationmark.triangle.fill":"shield.checkered").foregroundStyle(finding.attention ? Color.orange:mint)
            VStack(alignment:.leading,spacing:4){
                Text(finding.title).font(.system(size:16,weight:.semibold))
                Text(finding.explanation).font(.system(size:11)).foregroundStyle(.secondary).lineLimit(2)
                if finding.attention {Text("Next: "+finding.nextStep.replacingOccurrences(of:"Check the named sensor below.",with:"Open Details to inspect the named sensor.")).font(.system(size:11)).foregroundStyle(.orange).lineLimit(2)}
            }
            Spacer(minLength:0)
            Button("Details\(r.currentAttention.isEmpty ? "":" · "+String(r.currentAttention.count))"){r.showDiagnostics=true}.controlSize(.small)
        }.padding(14).frame(maxWidth:.infinity,alignment:.leading).background(panel).clipShape(RoundedRectangle(cornerRadius:12))
    }
}
