import SwiftUI
import AppKit
import Security
import LocalAuthentication
import Darwin

let mint = Color(red:0.35, green:0.90, blue:0.73)
let base = Color(red:0.055, green:0.075, blue:0.10)
let panel = Color(red:0.09, green:0.115, blue:0.15)
let credentialsService = "com.andrewtucker.roverops.ssh"

struct SSH: Sendable {
    let host:String;let user:String;var sessionPassword:String? = nil
    var account:String {user+"@"+host}
    /// An SSH child may close stdin on timeout while its script is still being
    /// written. Suppress SIGPIPE on this descriptor so the caller gets an error.
    static func writeScript(_ code:Data,to handle:FileHandle)throws {
        guard fcntl(handle.fileDescriptor,F_SETNOSIGPIPE,1) != -1 else{throw failure("Could not prepare the rover connection input.")}
        try handle.write(contentsOf:code)
    }
    func perform(action:String? = nil, payload:[String:Double] = [:], messagePayload:[String:String]? = nil, download:String? = nil, destination:URL? = nil, processControl:ReviewProcessControl? = nil) throws -> [String:Any] {
        guard host.range(of:"^[A-Za-z0-9.-]+$",options:.regularExpression) != nil,
              user.range(of:"^[A-Za-z_][A-Za-z0-9_-]*$",options:.regularExpression) != nil else {throw failure("Check the rover address and username.")}
        let p=Process();p.executableURL=URL(fileURLWithPath:"/usr/bin/ssh")
        var args=["-T","-o","ConnectTimeout=8","-o","ServerAliveInterval=5","-o","ServerAliveCountMax=2","-o","StrictHostKeyChecking=accept-new","-o","NumberOfPasswordPrompts=1",account]
        if let download=download {
            guard download.range(of:"^/home/ws/ugv_ws/[A-Za-z0-9_.-]+$",options:.regularExpression) != nil else {throw failure("Unexpected export path; transfer refused.")}
            args += ["cat -- '"+download+"'"]
        } else {
            guard let action=action,["status","inspect","prepare","explore","stop","save","control","clear_hold","new_map","test_map","accessory_status","lights","gimbal","gimbal_stop","camera_start","capability_status","ggwave_send"].contains(action) else {throw failure("Unknown operation")}
            let encoded=try JSONSerialization.data(withJSONObject:messagePayload != nil ? messagePayload! as Any : payload as Any).base64EncodedString()
            args += ["python3 - "+action+" "+encoded]
        }
        let login=try sessionPassword.map{try LoginPipe(password:$0)}
        defer{login?.close()}
        if login == nil {args.insert(contentsOf:["-o","BatchMode=yes"],at:0)}
        p.arguments=args
        var env=ProcessInfo.processInfo.environment
        env["SSH_ASKPASS"]=Bundle.main.path(forResource:"askpass",ofType:nil)!
        env["SSH_ASKPASS_REQUIRE"]="force";env["DISPLAY"]=":0"
        if let login {env["ROVER_AUTH_SOCKET"]=login.path}
        p.environment=env
        let input=Pipe(),output=Pipe(),error=Pipe();p.standardInput=input;p.standardError=error
        var file:FileHandle?
        if let destination=destination {
            FileManager.default.createFile(atPath:destination.path,contents:nil)
            file=try FileHandle(forWritingTo:destination);p.standardOutput=file
        } else {p.standardOutput=output}
        // Drain stderr concurrently; neither a lengthy save nor SSH diagnostics can fill a pipe.
        let errorBox=DataBox()
        try processControl?.check()
        try p.run()
        processControl?.attach(p)
        defer{processControl?.detach()}
        error.fileHandleForReading.readabilityHandler={ h in let d=h.availableData;if !d.isEmpty {errorBox.append(d)} }
        var inputError:Error?
        do {
            if download == nil {
                let code=try Data(contentsOf:Bundle.main.url(forResource:"rover_control",withExtension:"py")!)
                try SSH.writeScript(code,to:input.fileHandleForWriting)
            }
        }catch{inputError=error}
        // Always close and reap the SSH child, even when it stops reading early.
        try? input.fileHandleForWriting.close()
        let data = destination == nil ? output.fileHandleForReading.readDataToEndOfFile() : Data()
        p.waitUntilExit();error.fileHandleForReading.readabilityHandler=nil
        try? file?.close()
        if p.terminationStatus != 0 {
            if let d=try? JSONSerialization.jsonObject(with:data) as? [String:Any],let m=d["message"] as? String {throw failure(m)}
            throw failure(String(data:errorBox.value,encoding:.utf8) ?? "SSH connection failed. Check Settings.")
        }
        if let inputError {throw failure("Rover connection closed before the request was sent: "+inputError.localizedDescription)}
        if destination != nil {return ["message":"Database exported to your Mac."]}
        guard let d=try JSONSerialization.jsonObject(with:data) as? [String:Any],d["ok"] as? Bool == true else {throw failure("The rover returned an incomplete response.")}
        return d
    }
}
final class DataBox: @unchecked Sendable {private let lock=NSLock();private var bytes=Data();func append(_ d:Data){lock.lock();bytes.append(d);lock.unlock()};var value:Data{lock.lock();defer{lock.unlock()};return bytes}}
func failure(_ text:String)->NSError {NSError(domain:"RoverOps",code:1,userInfo:[NSLocalizedDescriptionKey:text])}

struct Grid {
    var image:NSImage;var width:Double;var height:Double;var resolution:Double;var x:Double;var y:Double;var yaw:Double
    func point(_ x:Double,_ y:Double,_ size:CGSize)->CGPoint {
        let scale=min(size.width/width,size.height/height),dx=x-self.x,dy=y-self.y
        return CGPoint(x:(size.width-width*scale)/2+(cos(yaw)*dx+sin(yaw)*dy)/resolution*scale,
            y:(size.height-height*scale)/2+(height-(-sin(yaw)*dx+cos(yaw)*dy)/resolution)*scale)
    }
}

@MainActor final class Rover: ObservableObject {
    @Published var host=UserDefaults.standard.string(forKey:"roverHost") ?? "rover.local"
    @Published var user=UserDefaults.standard.string(forKey:"roverUser") ?? "ws"
    @Published var evidence=MissionEvidence()
    @Published var journal=MissionJournal(url:nil)
    var idleSince:Date?
    var idleCaptured=false
    var diagnosticHost=""
    @Published var showOperatorGuide=false
    @Published var missionClock=Date()
    @Published var showVideo=false
    @Published var showTools=false
    @Published var showDiagnostics=false
    var goalActive:Bool {connected && guardMode=="ARMED" && evidence.navigation.phase == .executing && evidence.navigation.fresh()}
    @Published var explorationRequested=false
    @Published var operation=""
    @Published var connected=false
    @Published var authenticated=false
    @Published var busy=false
    @Published var settings=false
    @Published var message="Connecting to live telemetry…"
    @Published var guardMode="UNKNOWN"
    @Published var guardReason="Waiting for the sensor guard"
    @Published var voltage:Double?
    @Published var speed:Double?
    @Published var nextRunSpeed:Double = {
        let value=UserDefaults.standard.object(forKey:"mappingForwardSpeed") as? Double ?? 0.5
        return value.isFinite && (0.10...1.30).contains(value) ? value:0.5
    }() {didSet{if nextRunSpeed.isFinite && (0.10...1.30).contains(nextRunSpeed){UserDefaults.standard.set(nextRunSpeed,forKey:"mappingForwardSpeed")}}}
    @Published var activeSpeedLimit:Double?
    var activeSpeedText:String {freshGuard ? activeSpeedLimit.map{String(format:"%.2f m/s",$0)} ?? "Not reported by this session":"Waiting for rover"}
    @Published var area:Double?
    @Published var grid:Grid?
    @Published var plan:[CGPoint]=[]
    @Published var charging=false
    @Published var bad:[String]=[]
    @Published var ages:[String:Double]=[:]
    @Published var seen:[String:Date]=[:]
    @Published var log:[String]=[]
    @Published var groundFiles:[String]=[]
    @Published var lastSaved:String?
    @Published var lastSavedBytes:Int64?
    @Published var showMapReviews=false
    @Published var showCapabilities=false
    @Published var showCompanion=false
    let reviews=MapReviewStore()
    let companion=CompanionStore()
    let directProbe=DirectRoverProbeStore()
    @Published var loops=0
    @Published var slamID=0
    @Published var leadClear=false
    @Published var confirmation:String?
    @Published var password=""
    @Published var mapTransition=false
    @Published var newMapNotice=""
    @Published var currentDatabase:String?
    private var connectionGeneration=UUID()
    let camera=CameraFeed()
    let capabilities=RoverCapabilities()
    @Published var controlMode="unknown"
    @Published var accessoryBusy=false
    @Published var gimbalStopBusy=false
    @Published var accessoryChecked=Date.distantPast
    @Published var lightsAvailable=false
    @Published var gimbalAvailable=false
    @Published var gimbalReason="Waiting for the rover hardware check"
    @Published var chassisBrightness=0.0
    @Published var headBrightness=0.0
    @Published var lightRequest="Brightness not yet requested"
    @Published var targetPan=0.0
    @Published var targetTilt=0.0
    @Published var gimbalRequest="Targets only · position not measured"
    @Published var pose:[Double] = []
    @Published var poseFrame=""
    private var lastAccessoryAttempt=Date.distantPast
    var accessoriesFresh:Bool {authenticated && Date().timeIntervalSince(accessoryChecked)<25}
    var canUseLights:Bool {accessoriesFresh && lightsAvailable && !busy && !accessoryBusy}
    var canStopGimbal:Bool {accessoriesFresh && controlMode == "factory" && gimbalAvailable && !gimbalStopBusy}
    var canUseGimbal:Bool {accessoriesFresh && controlMode == "factory" && gimbalAvailable && !busy && !accessoryBusy}

    private var ws:URLSessionWebSocketTask?,session:URLSession?,reader:Task<Void,Never>?,pulse:Task<Void,Never>?
    private var rendered=false
    private var lastReceive=Date.distantPast,lastGuard=Date.distantPast
    private var seenLoops=Set<String>(),wanted=true
    func fresh(_ topic:String,_ seconds:Double=5)->Bool {connected && Date().timeIntervalSince(seen[topic] ?? .distantPast)<seconds}
    private var sessionPassword:String?
    private var sessionAccount=""
    var ssh:SSH {let account=user+"@"+host;return SSH(host:host,user:user,sessionPassword:sessionAccount==account ? sessionPassword:nil)}
    var freshGuard:Bool {connected && Date().timeIntervalSince(lastGuard)<3}
    var ready:Bool {freshGuard && !charging && bad.isEmpty && ["DISARMED","ARMED","FAULT"].contains(guardMode)}
    var explorationActive:Bool {freshGuard && guardMode == "ARMED" && (evidence.navigation.phase.inFlight || explorationRequested)}
    var canMove:Bool {authenticated && ready && leadClear && !busy && !explorationActive}
    var missionTitle:String {
        if !connected {return "Disconnected"}
        if !freshGuard {return "Guard telemetry stale"}
        if guardMode == "FAULT" {return guardReason.lowercased().contains("voltage") ? "Stopped · low battery":"Stopped · sensor fault"}
        if charging {return "Stopped · charging hold"}
        if busy && operation == "explore" {return "Starting exploration…"}
        if guardMode == "DISARMED" {return "Stopped · motors disarmed"}
        if guardMode == "ARMED" && evidence.navigation.phase.inFlight {return evidence.navigation.fresh() ? (goalActive ? "Exploring · navigation goal active":"Navigation · "+evidence.navigation.phase.title):"Navigation goal state stale"}
        if guardMode == "ARMED" {return "Armed · no active navigation goal"}
        return "Waiting for rover state"
    }
    var missionDetail:String {
        if guardMode == "FAULT" {return guardReason+". Exploration has stopped; review before rearming."}
        if charging {return "Clear the charging hold only after disconnecting power and its lead."}
        if guardMode == "ARMED" && evidence.navigation.phase.inFlight {return evidence.navigation.title+". This describes Nav2 status; movement is reported separately."}
        if guardMode == "ARMED" && !goalActive {return explorationRequested ? "Exploration was requested. Waiting for a confirmed navigation goal.":"No active navigation goal is confirmed."}
        return "Starting or opening the app does not start movement."
    }
    var missionColor:Color {guardMode == "FAULT" ? .red : explorationActive ? mint:.orange}
    var exploreTitle:String {
        if busy && operation == "explore" {return "Starting…"}
        if explorationActive {
            let nav=evidence.navigation
            if nav.phase.inFlight {return !nav.fresh() ? "Goal state stale":nav.phase == .executing ? "Exploring":nav.phase == .accepted ? "Goal accepted":"Canceling"}
            return "Exploration requested"
        }
        return guardMode == "FAULT" ? "Resume after fault":"Explore"
    }

    init(connectLive:Bool=true,diagnosticURL:URL?=nil){diagnosticHost=host;journal=MissionJournal(url:diagnosticURL ?? (connectLive ? MissionJournal.defaultURL:nil));guard connectLive else{return};connect();Task{try? await Task.sleep(nanoseconds:1_000_000_000);self.authenticate()};pulse=Task{while !Task.isCancelled {try? await Task.sleep(nanoseconds:1_000_000_000);missionClock=Date();checkMissionIdle();if Date().timeIntervalSince(lastReceive)>8 {connected=false};if authenticated && Date().timeIntervalSince(lastAccessoryAttempt)>12 {refreshAccessories()};capabilities.poll(connection:ssh,authenticated:authenticated,missionBusy:busy);if Date().timeIntervalSince(lastGuard)>3 && guardMode != "UNKNOWN" {captureIncident("Motor-guard telemetry lost");guardMode="UNKNOWN";guardReason="Guard telemetry stale; movement controls unavailable"}}}}
    func event(_ s:String){message=s;log.insert(Date().formatted(date:.omitted,time:.standard)+"  "+s,at:0);if log.count>50{log.removeLast()}}
    func connect(){
        connectionGeneration=UUID();let generation=connectionGeneration;diagnosticHost=host;currentDatabase=nil;evidence=MissionEvidence();idleSince=nil;idleCaptured=false
        reader?.cancel();ws?.cancel(with:.goingAway,reason:nil);connected=false;authenticated=false;lastReceive = .distantPast;lastGuard = .distantPast;activeSpeedLimit=nil
        capabilities.reset();camera.stop();controlMode="unknown";accessoryChecked = .distantPast;lightsAvailable=false;gimbalAvailable=false;pose=[];poseFrame="";guardMode="UNKNOWN";explorationRequested=false;grid=nil;plan=[];area=nil;voltage=nil;speed=nil;seen=[:];leadClear=false
        guard host.range(of:"^[A-Za-z0-9.-]+$",options:.regularExpression) != nil,let url=URL(string:"ws://\(host):5001") else {event("Enter a valid Tailscale address in Settings.");return}
        camera.connect(host:host,mode:"ros")
        let config=URLSessionConfiguration.default;config.timeoutIntervalForRequest=15
        session=URLSession(configuration:config);let task=session!.webSocketTask(with:url);ws=task;task.maximumMessageSize=16*1024*1024;task.resume()
        reader=Task{[weak self] in
            do {
                for (topic,type,rate) in [("/sensor_guard/status","std_msgs/msg/String",250),("/voltage","std_msgs/msg/Float32",1000),("/odom","nav_msgs/msg/Odometry",500),("/map","nav_msgs/msg/OccupancyGrid",5000),("/plan","nav_msgs/msg/Path",1000),("/info","rtabmap_msgs/msg/Info",1000),("/navigate_to_pose/_action/status","action_msgs/msg/GoalStatusArray",250),("/rover/navigation/feedback","std_msgs/msg/String",1000),("/explore/resume","std_msgs/msg/Bool",0),("/rosout","rcl_interfaces/msg/Log",0)] {
                    let d=try JSONSerialization.data(withJSONObject:["op":"subscribe","topic":topic,"type":type,"throttle_rate":rate,"queue_length":1])
                    try await task.send(.string(String(data:d,encoding:.utf8)!))
                }
                while !Task.isCancelled {
                    let m=try await task.receive();let d:Data
                    switch m{case .string(let s):d=Data(s.utf8);case .data(let v):d=v;@unknown default:continue}
                    if let v=try JSONSerialization.jsonObject(with:d) as? [String:Any], !Task.isCancelled,self?.connectionGeneration==generation {self?.receive(v)}
                }
            } catch {if !Task.isCancelled {self?.connected=false;self?.captureIncident("Live connection lost; motor state unconfirmed");self?.event("Live connection unavailable. Check the rover or use Reconnect.")}}
        }
    }
    func diagnostics(){
        guard ProcessInfo.processInfo.arguments.contains("--diagnostics") else{return}
        let status:[String:Any] = ["connected":connected,"guard":guardMode,"voltage":voltage ?? NSNull(),"area":area ?? NSNull(),"map_loaded":grid != nil,"plan_points":plan.count,"received_topics":Array(seen.keys)]
        if let data=try? JSONSerialization.data(withJSONObject:status,options:.sortedKeys){try? data.write(to:URL(fileURLWithPath:"/tmp/roverops-diagnostics.json"),options:.atomic)}
        if !rendered && grid != nil {
            rendered=true
            Task{try? await Task.sleep(nanoseconds:2_000_000_000)
                let renderer=ImageRenderer(content:Content(rover:self,preview:true).frame(width:1440,height:1340))
                if let cg=renderer.cgImage {let bitmap=NSBitmapImageRep(cgImage:cg);try? bitmap.representation(using:.png,properties:[:])?.write(to:URL(fileURLWithPath:"/tmp/roverops-preview.png"))}
            }
        }
    }
    func receive(_ envelope:[String:Any]) {
        guard envelope["op"] as? String == "publish",let topic=envelope["topic"] as? String,let d=envelope["msg"] as? [String:Any] else{return}
        if mapTransition && ["/map","/plan","/info","/odom"].contains(topic) {return}
        connected=true;lastReceive=Date();seen[topic]=Date();defer{diagnostics()}
        switch topic {
        case "/sensor_guard/status":
            if let s=d["data"] as? String,let v=try? JSONSerialization.jsonObject(with:Data(s.utf8)) as? [String:Any] {
                lastGuard=Date();let old=guardMode;guardMode=v["mode"] as? String ?? "UNKNOWN";guardReason=v["reason"] as? String ?? "";charging=v["charging_hold"] as? Bool ?? false;bad=v["bad_sources"] as? [String] ?? [];ages=v["receive_age"] as? [String:Double] ?? [:]
                if ["FAULT","DISARMED"].contains(guardMode) {explorationRequested=false;evidence.stopRequestedAt=nil}
                if let limit=v["forward_limit_mps"] as? Double,limit.isFinite,(0.10...1.30).contains(limit) {activeSpeedLimit=limit}else{activeSpeedLimit=nil}
                evidence.commandTimedOut=v["command_timeout"] as? Bool ?? true
                evidence.output=v["last_output"] as? [Double] ?? []
                evidence.owner=v["control_owner"] as? String ?? "NONE"
                if guardMode != old {
                    if ["DISARMED","FAULT"].contains(guardMode) {
                        evidence.lastStop=MissionNotice(id:"stop",title:"Motor guard stopped",explanation:guardMode == "FAULT" ? guardReason:"The guard reported disarmed. This report does not identify who requested Stop.",nextStep:"",raw:guardReason,source:"Motor guard",time:Date())
                    }
                    event("Sensor guard: "+guardMode+" — "+guardReason)
                    if guardMode == "FAULT" || (guardMode == "DISARMED" && old == "ARMED") {captureIncident("Motor guard: "+guardMode+" · "+guardReason)}
                }
            }
        case "/navigate_to_pose/_action/status":
            guard let statuses=d["status_list"] as? [[String:Any]] else{return}
            let previousGoalTime=evidence.lastGoalTime
            evidence.ingestGoals(statuses,reportStamp:d["stamp"])
            if evidence.lastGoalTime != previousGoalTime,let outcome=evidence.lastGoalOutcome,!outcome.contains("reached") {captureIncident(outcome)}
        case "/rover/navigation/feedback":
            if let raw=d["data"] as? String,raw.utf8.count<=4096,let value=try? JSONSerialization.jsonObject(with:Data(raw.utf8)) as? [String:Any] {evidence.navigation.ingestFeedback(value)}
        case "/explore/resume":explorationRequested=d["data"] as? Bool ?? false
        case "/rosout":
            let previous=evidence.explorerState
            evidence.ingestLog(d)
            if evidence.explorerState != previous && ["no_targets","paused"].contains(evidence.explorerState) {captureIncident(evidence.explorerState == "no_targets" ? "Explorer has no eligible targets":"Explorer paused")}
            if let notice=evidence.notices.first,notice.id == "route",notice.time.timeIntervalSinceNow > -1 {captureIncident("Navigation route or progress failure",cooldown:30)}
        case "/voltage":voltage=d["data"] as? Double
        case "/odom":
            if let a=d["pose"] as? [String:Any],let b=a["pose"] as? [String:Any],let p=b["position"] as? [String:Double],let q=b["orientation"] as? [String:Double],let x=p["x"],let y=p["y"],let z=p["z"],let qx=q["x"],let qy=q["y"],let qz=q["z"],let qw=q["w"], [x,y,z,qx,qy,qz,qw].allSatisfy({$0.isFinite}),abs(qx*qx+qy*qy+qz*qz+qw*qw-1)<0.1 {
                pose=[x,y,z,atan2(2*(qw*qz+qx*qy),1-2*(qy*qy+qz*qz))*180/Double.pi]
                poseFrame=(d["header"] as? [String:Any])?["frame_id"] as? String ?? "unknown"
            }else{pose=[];poseFrame=""}
            if let a=d["twist"] as? [String:Any],let b=a["twist"] as? [String:Any],let c=b["linear"] as? [String:Any] {speed=c["x"] as? Double}
        case "/info":
            slamID=d["ref_id"] as? Int ?? 0
            let id=d["loop_closure_id"] as? Int ?? 0
            if id>0 {let key="\(slamID):\(id)";if seenLoops.insert(key).inserted {loops+=1;event("Loop closure accepted: \(slamID) → \(id)")}}
        case "/plan":evidence.routeUpdates += 1;plan=(d["poses"] as? [[String:Any]] ?? []).compactMap{ p in guard let pose=p["pose"] as? [String:Any],let v=pose["position"] as? [String:Double],let x=v["x"],let y=v["y"] else{return nil};return CGPoint(x:x,y:y)}
        case "/map":
            guard let info=d["info"] as? [String:Any],let w=info["width"] as? Int,let h=info["height"] as? Int,w>0,h>0,w*h<4_000_000,
                  let res=info["resolution"] as? Double,res>0,let data=d["data"] as? [Int],data.count==w*h,
                  let origin=info["origin"] as? [String:Any],let pos=origin["position"] as? [String:Double],let q=origin["orientation"] as? [String:Double] else{return}
            guard let bmp=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:w,pixelsHigh:h,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:w*4,bitsPerPixel:32),let buf=bmp.bitmapData else{return}
            var known=0
            for y in 0..<h {for x in 0..<w {let v=data[y*w+x];let i=((h-y-1)*w+x)*4;let rgb:(UInt8,UInt8,UInt8)=v<0 ? (25,34,44) : v>50 ? (204,220,226) : (65,91,92);buf[i]=rgb.0;buf[i+1]=rgb.1;buf[i+2]=rgb.2;buf[i+3]=255;if v>=0 {known+=1}}}
            let im=NSImage(size:NSSize(width:w,height:h));im.addRepresentation(bmp)
            grid=Grid(image:im,width:Double(w),height:Double(h),resolution:res,x:pos["x"] ?? 0,y:pos["y"] ?? 0,yaw:2*atan2(q["z"] ?? 0,q["w"] ?? 1));area=Double(known)*res*res
        default:break
        }
    }
    func stop(){
        // Stop stays available without a local unlock or saved SSH password.
        if controlMode == "factory" && !freshGuard {event("ROS motor stop is unavailable in Standard control mode. Stop driving in the factory controls.");return}
        guard let ws=ws else{event("No live stop connection. Use the physical or terminal stop.");return}
        let d=try! JSONSerialization.data(withJSONObject:["op":"call_service","id":"stop-"+UUID().uuidString,"service":"/sensor_guard/disarm","type":"std_srvs/srv/Trigger","args":[:]] as [String:Any])
        Task{do{evidence.stopRequestedAt=Date();try await ws.send(.string(String(data:d,encoding:.utf8)!));event("Stop requested. Waiting for DISARMED confirmation.")}catch{evidence.actionFailure=MissionEvidence.failure(action:"stop",raw:error.localizedDescription);event("Stop request failed. Use the terminal or physical stop.")}}
    }
    func forgetLogin(){
        sessionPassword=nil;sessionAccount="";authenticated=false;password="";capabilities.reset()
        event("Session login cleared. The existing Keychain entry was left untouched.")
    }
    func authenticate(){
        if !password.isEmpty {
            guard !password.contains("\n"),!password.contains("\r"),!password.contains("\0") else{event("Enter a single-line rover SSH password.");return}
            sessionPassword=password;sessionAccount=user+"@"+host;password=""
        }
        run("status")
    }
    func run(_ action:String){
        if action == "explore" && !canMove {event("Explore needs a connected rover, lead clearance and healthy sensors.");return}
        if action == "test_map" && (!authenticated || !leadClear || busy) {event("Test mapping needs a connected rover and lead clearance.");return}
        if Self.requiresLocalAuthorization(action) {
            let context=LAContext()
            context.evaluatePolicy(.deviceOwnerAuthentication,localizedReason:"Authorize Rover Ops to change robot operation"){ success,error in
                Task{@MainActor in if success {self.execute(action)} else {self.event("Operation was not authorized.")}}
            }
        } else {execute(action)}
    }
    static func requiresLocalAuthorization(_ action:String)->Bool {
        // Explore is an explicit operator request, already gated by readiness and lead clearance.
        ["prepare","new_map","control"].contains(action)
    }
    private func execute(_ action:String){
        guard !busy else{return};operation=action;busy=true;event(action == "status" ? "Checking rover login…" : "Working: "+action+"…")
        if ["new_map","test_map"].contains(action) {
            mapTransition=true;currentDatabase=nil;newMapNotice=action == "test_map" ? "Closing the previous session and starting a test map. Skipping the backup copy; motors stay disarmed.":"Stopping and preserving the previous map before starting fresh. This may take several minutes.";resetMapDisplay()
        }
        let connection=ssh
        let payload: [String:Double] = ["new_map","test_map"].contains(action) ? ["forward_mps":nextRunSpeed]:[:]
        Task{
            var newMapFailed=false
            do{
                let result=try await Task.detached{try connection.perform(action:action,payload:payload)}.value
                if action == "status" {authenticated=true}
                else {evidence.actionFailure=nil}
                if action == "clear_hold" {leadClear=true}
                if action == "explore" {evidence.actionFailure=nil;evidence.explorerState="running";explorationRequested=true;event("Exploration requested; checking the live goal and interlock.")}
                if let path=result["database"] as? String {lastSaved=path;lastSavedBytes=(result["bytes"] as? NSNumber)?.int64Value;groundFiles=result["ground_files"] as? [String] ?? []}
                if ["new_map","test_map"].contains(action) {
                    currentDatabase=result["new_database"] as? String
                    newMapNotice=result["message"] as? String ?? "Check new map status"
                }
                event(result["message"] as? String ?? "Complete")
                if action == "save",let path=result["database"] as? String,result["integrity"] as? String == "ok" {
                    reviews.capture(connection:connection,path:path,bytes:lastSavedBytes);showMapReviews=true
                    event("Map saved on rover. Preparing your local 3D review; progress is in Saved maps.")
                }
            }catch{
                if action == "status" {authenticated=false;if !showMapReviews && reviews.records.isEmpty{settings=true}}
                if ["new_map","test_map"].contains(action) {newMapFailed=true;newMapNotice=error.localizedDescription}
                if action != "status" {evidence.actionFailure=MissionEvidence.failure(action:action,raw:error.localizedDescription);captureIncident("Request failed: "+action)}
                event(error.localizedDescription)
            }
            busy=false;operation=""
            if ["new_map","test_map"].contains(action) {
                let cleared=leadClear,newDatabase=currentDatabase
                mapTransition=false;resetMapDisplay();connect();authenticated=true;leadClear=cleared;currentDatabase=newMapFailed ? nil:newDatabase
                if newMapFailed {execute("status");return}
            }
            if authenticated {refreshAccessories()}
        }
    }
    func resetMapDisplay(){
        evidence.navigation=NavigationProgress()
        grid=nil;plan=[];area=nil;loops=0;slamID=0;pose=[];poseFrame="";speed=nil;seenLoops=[]
        explorationRequested=false
        for topic in ["/map","/plan","/info","/odom"] {seen.removeValue(forKey:topic)}
    }
    func reviewLatestMap(){
        guard let path=lastSaved else{return}
        reviews.capture(connection:ssh,path:path,bytes:lastSavedBytes);showMapReviews=true
    }
    func refreshAccessories(){
        guard authenticated && !busy && !accessoryBusy else{return}
        accessoryBusy=true;lastAccessoryAttempt=Date()
        let connection=ssh,requestedHost=host
        Task {
            defer{accessoryBusy=false}
            do {
                let result=try await Task.detached{try connection.perform(action:"accessory_status")}.value
                guard requestedHost==host else{return}
                controlMode=result["mode"] as? String ?? "unknown"
                lightsAvailable=result["lights_available"] as? Bool ?? false
                gimbalAvailable=result["gimbal_available"] as? Bool ?? false
                gimbalReason=result["gimbal_reason"] as? String ?? "Pan-tilt unavailable"
                accessoryChecked=Date()
                camera.connect(host:host,mode:controlMode)
            }catch{accessoryChecked = .distantPast;lightsAvailable=false;gimbalAvailable=false;gimbalReason="Hardware check unavailable"}
        }
    }
    func accessory(_ action:String,payload:[String:Double]=[:]){
        guard authenticated && !accessoryBusy && !busy else{return}
        guard action == "camera_start" || (action == "lights" && canUseLights) || (["gimbal","gimbal_stop"].contains(action) && canUseGimbal) else{return}
        if action == "gimbal" {
            let context=LAContext()
            context.evaluatePolicy(.deviceOwnerAuthentication,localizedReason:"Authorize Rover Ops to move the camera pan-tilt"){success,_ in
                Task{@MainActor in if success && self.canUseGimbal {self.sendAccessory(action,payload:payload)}else if !success {self.event("Camera movement was not authorized.")}}
            }
        }else{sendAccessory(action,payload:payload)}
    }
    private func sendAccessory(_ action:String,payload:[String:Double]){
        accessoryBusy=true
        let connection=ssh,requestedHost=host
        Task {
            defer{accessoryBusy=false}
            do {
                let result=try await Task.detached{try connection.perform(action:action,payload:payload)}.value
                guard requestedHost==host else{return}
                if action == "lights" {lightRequest="Requested: chassis \(Int((payload["chassis"] ?? 0)/255*100))% · camera \(Int((payload["head"] ?? 0)/255*100))%"}
                if action == "gimbal" {gimbalRequest=String(format:"Requested %.0f° pan / %.0f° tilt",payload["pan"] ?? 0,payload["tilt"] ?? 0)}
                if action == "gimbal_stop" {gimbalRequest="Pan-tilt stop requested"}
                if action == "camera_start" {camera.connect(host:host,mode:controlMode,force:true)}
                event(result["message"] as? String ?? "Accessory request sent")
            }catch{event(error.localizedDescription)}
        }
    }
    func stopGimbal(){
        guard canStopGimbal else{return}
        gimbalStopBusy=true;let connection=ssh
        Task {
            defer{gimbalStopBusy=false}
            do {let result=try await Task.detached{try connection.perform(action:"gimbal_stop")}.value;gimbalRequest="Pan-tilt stop requested";event(result["message"] as? String ?? gimbalRequest)}
            catch{event("Pan-tilt stop failed: "+error.localizedDescription)}
        }
    }
    func applyLights(){accessory("lights",payload:["chassis":chassisBrightness.rounded(),"head":headBrightness.rounded()])}
    func applyGimbal(center:Bool=false){if center{targetPan=0;targetTilt=0};accessory("gimbal",payload:["pan":targetPan,"tilt":targetTilt])}
    func exportGround(){
        guard groundFiles.count==2 else{return}
        let dialog=NSOpenPanel();dialog.canChooseDirectories=true;dialog.canChooseFiles=false;dialog.canCreateDirectories=true;dialog.prompt="Export ground map"
        guard dialog.runModal() == .OK,let folder=dialog.url else{return}
        let paths=groundFiles;let destinations=paths.map{folder.appendingPathComponent(URL(fileURLWithPath:$0).lastPathComponent)}
        if destinations.contains(where:{FileManager.default.fileExists(atPath:$0.path)}) {let a=NSAlert();a.messageText="Replace existing ground map files?";a.addButton(withTitle:"Replace");a.addButton(withTitle:"Cancel");if a.runModal() != .alertFirstButtonReturn{return}}
        busy=true;let connection=ssh
        Task{do{for (path,url) in zip(paths,destinations){_ = try await Task.detached{try connection.perform(download:path,destination:url)}.value};event("Ground map exported: PGM + YAML.")}catch{event("Ground map export failed: "+error.localizedDescription)};busy=false}
    }
    func export(){
        guard let path=lastSaved else{return};let panel=NSSavePanel();panel.nameFieldStringValue=URL(fileURLWithPath:path).lastPathComponent
        guard panel.runModal() == .OK,let url=panel.url else{return};busy=true;let connection=ssh
        Task{do{_ = try await Task.detached{try connection.perform(download:path,destination:url)}.value;event("Map exported: "+url.lastPathComponent)}catch{try? FileManager.default.removeItem(at:url);event("Export failed: "+error.localizedDescription)};busy=false}
    }
}

struct Badge:View {var text:String;var color:Color=mint;var body:some View {HStack(spacing:6){Circle().fill(color).frame(width:6,height:6);Text(text).font(.system(size:11,weight:.semibold,design:.monospaced))}.padding(.horizontal,10).padding(.vertical,7).background(color.opacity(0.1)).clipShape(Capsule())}}
struct Metric:View {let title:String;let value:String;let unit:String;let symbol:String;var body:some View{VStack(alignment:.leading,spacing:14){HStack{Text(title.uppercased()).font(.system(size:10,weight:.semibold,design:.monospaced)).foregroundStyle(.secondary);Spacer();Image(systemName:symbol).foregroundStyle(mint)};HStack(alignment:.firstTextBaseline,spacing:5){Text(value).font(.system(size:29,weight:.medium,design:.rounded));Text(unit).font(.caption).foregroundStyle(.secondary)}}.padding(18).frame(maxWidth:.infinity,alignment:.leading).background(panel).clipShape(RoundedRectangle(cornerRadius:14))}}
struct MissionMap:View {@ObservedObject var rover:Rover;var body:some View{GeometryReader{ geo in ZStack{
    Color(red:0.065,green:0.09,blue:0.115)
    Canvas{ctx,size in var p=Path();for x in stride(from:0.0,to:size.width,by:32){p.move(to:CGPoint(x:x,y:0));p.addLine(to:CGPoint(x:x,y:size.height))};for y in stride(from:0.0,to:size.height,by:32){p.move(to:CGPoint(x:0,y:y));p.addLine(to:CGPoint(x:size.width,y:y))};ctx.stroke(p,with:.color(.white.opacity(0.035)),lineWidth:1)}
    if let g=rover.grid {
        Image(nsImage:g.image).resizable().interpolation(.none).scaledToFit().padding(24)
        Canvas{ctx,size in let inner=CGSize(width:max(1,size.width-48),height:max(1,size.height-48));var p=Path();for (i,v) in rover.plan.enumerated(){let a=g.point(v.x,v.y,inner);let b=CGPoint(x:a.x+24,y:a.y+24);if i==0 {p.move(to:b)}else{p.addLine(to:b)}};ctx.stroke(p,with:.color(mint),style:StrokeStyle(lineWidth:2.5,lineCap:.round,lineJoin:.round))}
    }else{VStack(spacing:12){Image(systemName:"map").font(.system(size:42,weight:.ultraLight)).foregroundStyle(mint.opacity(0.6));Text(rover.connected ? "Waiting for a map update" : "Waiting for the rover").font(.headline);Text("The live map appears when RTAB-Map is publishing.").font(.caption).foregroundStyle(.secondary)}}
    VStack{HStack{Badge(text:"LIVE OCCUPANCY MAP",color:rover.connected ? mint:.gray);Spacer()};Spacer();HStack{Text("LIGHT · OBSTACLES     TEAL · FREE SPACE").font(.system(size:9,design:.monospaced)).foregroundStyle(.secondary);Spacer();Text("\(rover.grid?.resolution ?? 0,specifier:"%.2f") m / cell").font(.system(size:10,design:.monospaced)).foregroundStyle(.secondary)}}.padding(16)
}}.clipShape(RoundedRectangle(cornerRadius:16))}}
struct ActionButton:View {let title:String;let subtitle:String;let icon:String;var prominent=false;var disabled=false;var action:()->Void;var body:some View{Button(action:action){HStack(spacing:12){Image(systemName:icon).font(.title3).frame(width:24);VStack(alignment:.leading,spacing:3){Text(title).font(.system(size:13,weight:.semibold));Text(subtitle).font(.system(size:10)).foregroundStyle(prominent ? .black.opacity(0.65):.white.opacity(0.65))};Spacer();Image(systemName:"arrow.up.right").font(.caption)}.padding(13).foregroundStyle(prominent ? .black:.white).background(prominent ? mint:Color.white.opacity(0.045)).clipShape(RoundedRectangle(cornerRadius:10))}.buttonStyle(.plain).disabled(disabled).opacity(disabled ? 0.35:1)}}

@MainActor struct Content:View {
 @StateObject var r:Rover
 @StateObject var cobra=CobraFlex()
 var selectedCobra:Bool {cobra.selectedInFleet}
 var preview=false
 init(rover:Rover,preview:Bool=false){_r=StateObject(wrappedValue:rover);self.preview=preview}
 init(){_r=StateObject(wrappedValue:Rover())}
 var body:some View{
 HStack(spacing:0){
    VStack(alignment:.leading,spacing:0){HStack(spacing:11){Image(systemName:"viewfinder").font(.system(size:29,weight:.light)).foregroundStyle(mint);VStack(alignment:.leading,spacing:2){Text("ROVER OPS").font(.system(size:15,weight:.bold,design:.rounded));Text("MISSION CONTROL").font(.system(size:9,weight:.medium,design:.monospaced)).tracking(1.5).foregroundStyle(.secondary)}}.padding(.bottom,44)
        Text("FLEET").font(.system(size:10,weight:.semibold,design:.monospaced)).foregroundStyle(.secondary).padding(.bottom,12)
        Button{cobra.selectedInFleet=false}label:{HStack{Image(systemName:"truck.box.fill").foregroundStyle(mint);VStack(alignment:.leading,spacing:4){Text("Waveshare Rover").font(.system(size:12,weight:.semibold));Text("ROS · MAPPING").font(.system(size:9,design:.monospaced)).foregroundStyle(.secondary)};Spacer()}.padding(12).background(mint.opacity(selectedCobra ? 0:0.08)).clipShape(RoundedRectangle(cornerRadius:10))}.buttonStyle(.plain)
        Button{cobra.selectedInFleet=true}label:{HStack{Image(systemName:"car.side.fill").foregroundStyle(mint);VStack(alignment:.leading,spacing:4){Text("CobraFlex").font(.system(size:12,weight:.semibold));Text("STOCK CONTROLLER").font(.system(size:9,design:.monospaced)).foregroundStyle(.secondary)};Spacer()}.padding(12).background(mint.opacity(selectedCobra ? 0.08:0)).clipShape(RoundedRectangle(cornerRadius:10))}.buttonStyle(.plain).padding(.top,8)
        Spacer()
        if selectedCobra {
            CobraStopButton(robot:cobra).keyboardShortcut(".",modifiers:.command).padding(.bottom,8)
            Text("Stop targets CobraFlex only.\nCheck its wheel feedback.").font(.system(size:10)).foregroundStyle(.secondary).padding(.bottom,22)
            Text("STOCK ESP32\nMONITORING & STOP\nDRIVING NOT ENABLED").font(.system(size:9,design:.monospaced)).foregroundStyle(.tertiary).lineSpacing(5)
        } else {
        RoverStopButton(rover:r).keyboardShortcut(".",modifiers:.command).padding(.bottom,8)
        Text(r.controlMode == "factory" ? "Stop driving in standard controls.":r.freshGuard && r.guardMode == "DISARMED" ? "Stopped · motors disarmed":"After Stop, check the SAFETY status.").font(.system(size:10)).foregroundStyle(.secondary).padding(.bottom,22)
        Button{r.showTools=true}label:{Label("Tools & sensors",systemImage:"slider.horizontal.3")}.buttonStyle(.plain).foregroundStyle(.secondary).padding(.bottom,22)
        Button{r.showMapReviews=true}label:{Label("Saved maps",systemImage:"cube.transparent")}.buttonStyle(.plain).foregroundStyle(.secondary).padding(.bottom,22)
        Button{r.showCompanion=true;r.companion.refresh()}label:{Label("Rover identity & readiness",systemImage:"checklist")}.buttonStyle(.plain).foregroundStyle(.secondary).padding(.bottom,22)
        Button{r.settings=true}label:{Label("Connection & access",systemImage:"key.horizontal")}.buttonStyle(.plain).foregroundStyle(.secondary)
        Divider().padding(.vertical,22)
        Text("ACTIVE LIMIT\n"+r.activeSpeedText+"\nSENSOR GUARD REQUIRED").font(.system(size:9,design:.monospaced)).foregroundStyle(.tertiary).lineSpacing(5)
        }
    }.padding(24).frame(width:220).frame(maxHeight:.infinity).background(Color.black.opacity(0.16))
    if selectedCobra {ScrollView{CobraConsole(robot:cobra,live:!preview)}}else if preview {MissionPanel(r:r)}else{MissionPanel(r:r)}
 }.onChange(of:selectedCobra){_,selected in if selected{r.showVideo=false;r.camera.stop()}}
 .onDisappear{r.showVideo=false;r.camera.stop()}
 .onReceive(NotificationCenter.default.publisher(for:NSApplication.didHideNotification)){_ in r.showVideo=false;r.camera.stop()}
 .onReceive(NotificationCenter.default.publisher(for:NSWindow.didMiniaturizeNotification)){_ in r.showVideo=false;r.camera.stop()}
 .background(base).foregroundStyle(.white).frame(minWidth:1150,minHeight:720).preferredColorScheme(.dark)
 .sheet(isPresented:$r.showTools){RoverToolsView(r:r)}
 .sheet(isPresented:$r.showDiagnostics){VStack(alignment:.leading){HStack{Text("Status & diagnostics").font(.title2);Spacer();Button("Close"){r.showDiagnostics=false}};ScrollView{MissionStatusPanel(r:r)}}.padding(20).frame(width:1000,height:740).background(base).preferredColorScheme(.dark)}
 .sheet(isPresented:$r.showOperatorGuide){OperatorGuideView()}
 .sheet(isPresented:$r.showCapabilities){VStack(alignment:.leading,spacing:16){HStack{Text("Communications & sensors").font(.title2.bold());Spacer();Button("Close"){r.showCapabilities=false}};RoverCapabilitiesPanel(rover:r,capabilities:r.capabilities)}.padding(24).frame(width:1100).background(base).preferredColorScheme(.dark)}
 .sheet(isPresented:$r.showCompanion){CompanionStatusPanel(store:r.companion,direct:r.directProbe,connection:r.ssh,authenticated:r.authenticated)}
 .sheet(isPresented:$r.showMapReviews){MapReviewLibrary(rover:r,store:r.reviews)}
 .sheet(isPresented:$r.settings){VStack(alignment:.leading,spacing:18){Text("Connection & access").font(.title2.bold());Text("Your rover SSH login authorizes mission actions. Mode changes may also request a Mac unlock.").font(.callout).foregroundStyle(.secondary)
    TextField("Tailscale address",text:$r.host);TextField("SSH username",text:$r.user);SecureField("Rover SSH password · kept only until the app quits",text:$r.password)
    Text("Enter the rover’s SSH password, not your Mac password. It stays in memory for this app session and is not saved to Keychain. SSH keys also work. The first SSH connection records the rover’s host key; a changed key is refused.").font(.caption).foregroundStyle(.secondary)
    Text("Factory web and ROS interfaces retain their existing access rules. This app does not secure or revoke those interfaces.").font(.caption).foregroundStyle(.orange)
    Text(r.message).font(.caption).textSelection(.enabled)
    HStack{Button("Close"){r.settings=false};Button("Clear session login"){r.forgetLogin()}.disabled(r.busy);Spacer();Button("Connect"){UserDefaults.standard.set(r.host,forKey:"roverHost");UserDefaults.standard.set(r.user,forKey:"roverUser");r.connect();r.authenticate()}.buttonStyle(.borderedProminent).tint(mint).disabled(r.busy)}
 }.textFieldStyle(.roundedBorder).padding(28).frame(width:520).preferredColorScheme(.dark)}
 .alert(r.confirmation == "clear_hold" ? "Confirm the power lead is disconnected?":r.confirmation == "control" ? "Switch to standard control?":r.confirmation == "test_map" ? "Start a disposable test map?":r.confirmation == "new_map" ? "Save previous map and start fresh?":"Prepare mapping?",isPresented:Binding(get:{r.confirmation != nil},set:{if !$0 {r.confirmation=nil}})){
    Button("Cancel",role:.cancel){r.confirmation=nil};Button(r.confirmation == "test_map" ? "Start test map":r.confirmation == "new_map" ? "Save & start new map":"Continue"){let a=r.confirmation!;r.confirmation=nil;r.run(a)}
 }message:{Text(r.confirmation == "clear_hold" ? "This clears the manual charging hold. Confirm the supply is disconnected and its lead is clear of the rover. It will stay stopped until you choose Explore.":r.confirmation == "test_map" ? "The rover will stop and close the current mapper, then start a fresh disposable map without making a backup copy. Existing map files stay in place. Motors start DISARMED; choose Explore separately when ready.":r.confirmation == "new_map" ? "The rover will stop, save and verify the previous database, close the old mapping session, and start a uniquely named fresh map with motors DISARMED. If saving or clean shutdown fails, the new session will not start. Disconnect the supply, clear its lead, and verify that the camera is centered. Choose Explore separately when sensors are healthy.":r.confirmation == "control" ? "The rover will stop, save and verify its database, close ROS, and start the factory web interface. Exploration will remain off.":"The factory app will stop and mapping will start stationary. If mapping is already running, it will be left intact. The charger must be disconnected. Center the camera pan-tilt and verify its mapping alignment before continuing.")}
 }
}
#if !ROVER_TEST
@main struct RoverOpsApp:App {var body:some Scene{WindowGroup("Rover Ops"){Content()}.windowStyle(.hiddenTitleBar).commands{CommandGroup(replacing:.newItem){}}}}

#endif
