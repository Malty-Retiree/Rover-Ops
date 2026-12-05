import SwiftUI
import AppKit

struct OpsBox<Body:View>:View {
    let title:String
    let symbol:String
    @ViewBuilder var content:()->Body
    var body:some View {
        VStack(alignment:.leading,spacing:12){
            HStack{Image(systemName:symbol).foregroundStyle(mint);Text(title).font(.system(size:10,weight:.semibold,design:.monospaced)).tracking(1);Spacer()}
            content()
        }.padding(18).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
            .background(panel).clipShape(RoundedRectangle(cornerRadius:14))
            .overlay(RoundedRectangle(cornerRadius:14).stroke(.white.opacity(0.07),lineWidth:1))
    }
}
struct OpsNote:View {
    let text:String
    init(_ text:String){self.text=text}
    var body:some View {Text(text).font(.system(size:10)).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)}
}
@MainActor struct RoverCameraView:View {
    @ObservedObject var rover:Rover
    @ObservedObject var feed:CameraFeed
    var picture:some View {
        ZStack {
            Color(red:0.025,green:0.04,blue:0.055)
            if let image=feed.image {
                Image(nsImage:image).resizable().scaledToFit().opacity(feed.live ? 1:0.25)
                if !feed.live {VStack(spacing:8){Text("CAMERA DELAYED").font(.system(size:13,weight:.semibold,design:.monospaced));OpsNote("Last frame "+feed.age+" ago · "+feed.message)}.padding(18).background(.black.opacity(0.75)).clipShape(RoundedRectangle(cornerRadius:10))}
            }else{
                VStack(spacing:12){Image(systemName:"video").font(.system(size:36,weight:.ultraLight)).foregroundStyle(mint.opacity(0.6));Text(feed.paused ? "Video off":"Main camera").font(.system(size:18,weight:.medium));OpsNote(feed.paused ? "Choose Show preview when you need video.":feed.message);OpsNote("Mapping uses its own sensor streams.")}
            }
            VStack{HStack{Badge(text:"MAIN CAMERA",color:mint);Badge(text:feed.source.uppercased(),color:.gray);Spacer();Badge(text:feed.paused ? "VIDEO OFF":feed.live ? "LIVE · "+feed.age:"NO FRESH VIDEO",color:feed.paused ? .gray:feed.live ? mint:.orange)};Spacer();HStack{
                Button(feed.paused ? "Show preview":"Hide preview"){feed.togglePause()}.buttonStyle(.bordered).controlSize(.small)
                if !feed.live && !feed.paused {
                    Button("Reconnect video"){feed.connect(host:rover.host,mode:rover.controlMode,force:true)}.buttonStyle(.bordered).controlSize(.small)
                    if rover.controlMode == "ros" {Button("Start camera"){rover.accessory("camera_start")}.buttonStyle(.bordered).controlSize(.small).disabled(!rover.authenticated || rover.busy || rover.accessoryBusy)}
                }
                Spacer();Button{feed.enlarged.toggle()}label:{Image(systemName:"arrow.up.left.and.arrow.down.right")}.buttonStyle(.plain).help("Enlarge camera view")
            }}.padding(16)
        }.clipShape(RoundedRectangle(cornerRadius:16)).overlay(RoundedRectangle(cornerRadius:16).stroke(.white.opacity(0.07),lineWidth:1))
    }
    var body:some View {picture.frame(height:280).sheet(isPresented:$feed.enlarged){picture.frame(minWidth:960,minHeight:600).overlay(alignment:.bottom){Button("Close camera view"){feed.enlarged=false}.padding(15)}.preferredColorScheme(.dark)}}
}
@MainActor struct RoverStopButton:View {
    @ObservedObject var rover:Rover
    var unavailable:Bool {rover.controlMode == "factory" && !rover.freshGuard}
    var body:some View {
        Button{rover.stop()}label:{HStack(spacing:8){Image(systemName:"stop.fill");Text(unavailable ? "ROS STOP OFF":"STOP ROVER").font(.system(size:12,weight:.bold));Spacer(minLength:0)}.padding(14).foregroundStyle(.white).background(unavailable ? Color.gray.opacity(0.3):Color(red:0.72,green:0.20,blue:0.23)).clipShape(RoundedRectangle(cornerRadius:9))}
            .buttonStyle(.plain).disabled(unavailable)
            .help(unavailable ? "Stop factory-mode driving in the standard controls":"Disarm the ROS motor guard; confirm DISARMED")
    }
}
@MainActor struct MissionPanel:View {
    @ObservedObject var r:Rover
    @ObservedObject var reviews:MapReviewStore
    init(r:Rover){self.r=r;self.reviews=r.reviews}
    var safety:some View {
        OpsBox(title:"SAFETY",symbol:"shield.lefthalf.filled"){
            Badge(text:r.controlMode == "factory" ? "STANDARD MODE":r.freshGuard ? r.guardMode:"STATE UNAVAILABLE",color:r.freshGuard && r.guardMode == "ARMED" ? mint:.orange)
            RoverStopButton(rover:r)
            OpsNote(r.controlMode == "factory" ? "Use the standard interface to stop driving.":r.freshGuard && r.guardMode == "DISARMED" ? "Stop confirmed · motors disarmed":"After Stop, this status must read DISARMED.")
            Toggle("Supply disconnected; lead clear",isOn:Binding(get:{r.leadClear},set:{if $0 {r.confirmation="clear_hold"}else{r.leadClear=false}})).toggleStyle(.checkbox).font(.system(size:10)).disabled(!r.authenticated || r.busy)
            OpsNote(r.charging ? "Charging hold is active.":r.guardReason)
        }
    }
    var manual:some View {
        OpsBox(title:"MANUAL DRIVE",symbol:"gamecontroller"){
            Badge(text:r.controlMode == "factory" ? "STANDARD CONTROLS":r.controlMode == "ros" ? "ROS MISSION":"CONTROL UNAVAILABLE",color:.gray)
            VStack(spacing:5){driveKey("arrow.up");HStack(spacing:5){driveKey("arrow.left");driveKey("stop.fill");driveKey("arrow.right")};driveKey("arrow.down")}.frame(maxWidth:.infinity)
            if r.controlMode == "factory" {Button("Open standard controls"){NSWorkspace.shared.open(URL(string:"http://\(r.host):5000/")!)}.buttonStyle(.link).font(.system(size:11))}
            OpsNote(r.controlMode == "factory" ? "Manual driving uses the factory interface.":"Native manual takeover is planned. Switch modes using the mission panel.")
        }
    }
    func driveKey(_ symbol:String)->some View {Image(systemName:symbol).font(.system(size:16)).frame(width:38,height:29).background(.white.opacity(0.035)).clipShape(RoundedRectangle(cornerRadius:7)).foregroundStyle(.white.opacity(0.2)).accessibilityLabel("Manual drive not available in this panel")}
    var lights:some View {
        OpsBox(title:"LIGHTS",symbol:"lightbulb"){
            VStack(alignment:.leading,spacing:6){HStack{Text("Chassis lights");Spacer();Text("\(Int(r.chassisBrightness/255*100))%")};Slider(value:$r.chassisBrightness,in:0...255,step:1)}
            VStack(alignment:.leading,spacing:6){HStack{Text("Camera light");Spacer();Text("\(Int(r.headBrightness/255*100))%")};Slider(value:$r.headBrightness,in:0...255,step:1)}
            HStack{Button("Apply lights"){r.applyLights()}.buttonStyle(.borderedProminent).tint(mint);Button("All off"){r.chassisBrightness=0;r.headBrightness=0;r.applyLights()}.buttonStyle(.bordered)}
            OpsNote(r.accessoriesFresh && r.lightsAvailable ? r.lightRequest:"Waiting for the light controller")
            OpsNote("Requested brightness · physical state not measured")
        }.font(.system(size:11)).disabled(!r.canUseLights)
    }
    func targetRow(_ title:String,value:Binding<Double>,range:ClosedRange<Double>)->some View {
        HStack{Text(title).frame(width:26,alignment:.leading);Button{value.wrappedValue=max(range.lowerBound,value.wrappedValue-5)}label:{Image(systemName:"minus")};Text(String(format:"%.0f°",value.wrappedValue)).monospacedDigit().frame(maxWidth:.infinity);Button{value.wrappedValue=min(range.upperBound,value.wrappedValue+5)}label:{Image(systemName:"plus")}}.buttonStyle(.bordered).controlSize(.small)
    }
    var gimbal:some View {
        OpsBox(title:"PAN / TILT",symbol:"camera.rotate"){
            Text("Target angles").font(.system(size:11)).foregroundStyle(.secondary)
            targetRow("Pan",value:$r.targetPan,range:-90...90).disabled(!r.canUseGimbal)
            targetRow("Tilt",value:$r.targetTilt,range:-30...60).disabled(!r.canUseGimbal)
            HStack{Button("Apply"){r.applyGimbal()}.buttonStyle(.borderedProminent).tint(mint).disabled(!r.canUseGimbal);Button("Center"){r.applyGimbal(center:true)}.buttonStyle(.bordered).disabled(!r.canUseGimbal);Spacer(minLength:0);Button("Stop"){r.stopGimbal()}.buttonStyle(.bordered).disabled(!r.canStopGimbal)}
            OpsNote(r.canUseGimbal ? r.gimbalRequest:r.gimbalReason)
            OpsNote("Pan ±90° · tilt −30° to 60°")
        }.font(.system(size:11))
    }
    var pose:some View {
        OpsBox(title:"ROVER POSE",symbol:"location.north.line"){
            HStack(spacing:22){ForEach(Array(["X","Y","Z","HEADING"].enumerated()),id:\.offset){index,name in VStack(alignment:.leading,spacing:5){Text(name).font(.system(size:9,design:.monospaced)).foregroundStyle(.secondary);HStack(alignment:.firstTextBaseline,spacing:3){Text(r.fresh("/odom") && r.pose.count==4 ? String(format:index==3 ? "%.1f":"%.2f",r.pose[index]):"—").font(.system(size:22,weight:.medium,design:.rounded));Text(index==3 ? "°":"m").font(.caption).foregroundStyle(.secondary)}}}}
            OpsNote(r.fresh("/odom") && !r.poseFrame.isEmpty ? "Reference frame: "+r.poseFrame+" · odometry estimate":"Waiting for fresh odometry · no position assumed")
        }
    }
    var missionTools:some View {
        OpsBox(title:"MISSION & MAP FILES",symbol:"map"){
            VStack(alignment:.leading,spacing:9){
                HStack{Text("NEXT MAP SPEED").font(.system(size:10,weight:.semibold,design:.monospaced));Spacer();Text(String(format:"%.2f m/s",r.nextRunSpeed)).monospacedDigit()}
                Slider(value:$r.nextRunSpeed,in:0.10...1.30,step:0.05).accessibilityLabel("Next map forward speed in metres per second").disabled(r.busy)
                HStack{Button("0.25 m/s"){r.nextRunSpeed=0.25};Button("0.50 m/s"){r.nextRunSpeed=0.5};Spacer()}.buttonStyle(.bordered).controlSize(.small).disabled(r.busy)
                OpsNote("Remembered for new maps and test maps. Active limit: "+r.activeSpeedText)
                OpsNote("Forward ceiling · actual speed varies. Range 0.10–1.30 m/s. Higher settings need a clear stopping distance.")
            }.font(.system(size:11)).padding(.bottom,8)
            ActionButton(title:r.busy && r.operation == "test_map" ? "Starting test map…":"Test mapping",subtitle:"Fresh disposable run · skip previous-map backup",icon:"flask",prominent:true,disabled:!r.authenticated || r.busy || !r.leadClear){r.run("test_map")}
            ActionButton(title:r.busy && r.operation == "new_map" ? "Starting fresh map…":"Start New Map",subtitle:"Save previous map · start disarmed",icon:"plus.square",disabled:!r.authenticated || r.busy || !r.leadClear){r.confirmation="new_map"}
            if !r.newMapNotice.isEmpty {OpsNote(r.newMapNotice)}
            if let database=r.currentDatabase {Text("Current: "+URL(fileURLWithPath:database).lastPathComponent).font(.system(size:9,design:.monospaced)).foregroundStyle(.secondary).textSelection(.enabled)}
            ActionButton(title:"Prepare mapping",subtitle:"Keep existing session · starts stationary",icon:"map.fill",disabled:!r.authenticated || r.busy || !r.leadClear){r.confirmation="prepare"}
            ActionButton(title:r.exploreTitle,subtitle:"Arm sensors and resume exploration",icon:"arrow.up.forward",prominent:true,disabled:!r.canMove){r.run("explore")}
            ActionButton(title:"Stop & save map",subtitle:"Save safely · prepare local 3D review",icon:"externaldrive.badge.checkmark",disabled:!r.authenticated || r.busy){r.run("save")}
            ActionButton(title:"Saved maps & 3D review",subtitle:reviews.busy ? "Preparing review… · view progress":"Review your runs · available offline",icon:"cube.transparent"){r.showMapReviews=true}
            if r.lastSaved != nil {Button("Review latest saved map"){r.reviewLatestMap()}.buttonStyle(.link).font(.system(size:11)).disabled(r.busy)}
            ActionButton(title:"Export to this Mac",subtitle:"Download the verified database",icon:"arrow.down.to.line",disabled:r.lastSaved == nil || r.busy){r.export()}
            if !r.groundFiles.isEmpty {Button("Export ground map (PGM + YAML)"){r.exportGround()}.buttonStyle(.link).font(.system(size:11)).disabled(r.busy)}
            ActionButton(title:"Standard control mode",subtitle:"Save, close ROS, open factory app",icon:"gamecontroller",disabled:!r.authenticated || r.busy){r.confirmation="control"}
            if r.busy {ProgressView().controlSize(.small)}
        }
    }
    var map:some View {
        VStack(spacing:10){
            HStack{Label("LIVE MAP",systemImage:"map").font(.system(size:11,weight:.semibold,design:.monospaced));Spacer();Text(r.area.map{String(format:"%.1f m² known",$0)} ?? "Area unconfirmed").font(.caption).foregroundStyle(.secondary);Badge(text:r.fresh("/info",6) ? "SLAM UPDATING":"SLAM WAITING",color:r.fresh("/info",6) ? mint:.orange)}
            if r.mapTransition {VStack(spacing:10){ProgressView();OpsNote("Preparing a fresh session")}.frame(maxWidth:.infinity,maxHeight:.infinity)}else{MissionMap(rover:r).frame(maxWidth:.infinity,maxHeight:.infinity)}
        }.padding(14).frame(maxWidth:.infinity,maxHeight:.infinity).background(panel).clipShape(RoundedRectangle(cornerRadius:14))
    }
    var runControls:some View {
        VStack(alignment:.leading,spacing:12){
            Text("RUN CONTROLS").font(.system(size:10,weight:.semibold,design:.monospaced)).foregroundStyle(mint)
            Toggle("Supply disconnected; lead clear",isOn:Binding(get:{r.leadClear},set:{if $0 {r.confirmation="clear_hold"}else{r.leadClear=false}})).toggleStyle(.checkbox).font(.system(size:11)).disabled(!r.authenticated || r.busy)
            if r.charging {OpsNote("Software hold active · clear only when ready")}
            ActionButton(title:r.exploreTitle,subtitle:"Explicitly start or resume movement",icon:"arrow.up.forward",prominent:true,disabled:!r.canMove){r.run("explore")}
            ActionButton(title:r.operation == "test_map" && r.busy ? "Starting test map…":"Test mapping",subtitle:"Fresh run · no previous-map backup",icon:"flask",disabled:!r.authenticated || r.busy || !r.leadClear){r.run("test_map")}
            ActionButton(title:r.operation == "save" && r.busy ? "Saving map…":"Stop & save map",subtitle:"Stop, verify and retain this run",icon:"externaldrive.badge.checkmark",disabled:!r.authenticated || r.busy){r.run("save")}
            if r.busy {ProgressView().controlSize(.small);OpsNote(r.message).lineLimit(3)}
            Spacer(minLength:0)
            HStack{Text("Battery").foregroundStyle(.secondary);Spacer();Text(r.fresh("/voltage") ? r.voltage.map{String(format:"%.2f V",$0)} ?? "—":"—")}.font(.system(size:12))
            Button("Map files & settings…"){r.showTools=true}.buttonStyle(.bordered).controlSize(.small)
            OpsNote("Active speed ceiling: "+r.activeSpeedText)
        }.padding(16).frame(width:252).frame(maxHeight:.infinity,alignment:.top).background(panel).clipShape(RoundedRectangle(cornerRadius:14))
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12){
            HStack{Text("Rover · Mapping").font(.system(size:21,weight:.semibold));Spacer();Badge(text:r.connected ? "ONLINE":"OFFLINE",color:r.connected ? mint:.gray);Button(r.camera.paused ? "Video · off":"Video · on"){if r.camera.paused{r.camera.togglePause()};r.showVideo=true}.buttonStyle(.bordered);Button("Tools & sensors"){r.showTools=true}.buttonStyle(.bordered);Button{r.connect();r.authenticate()}label:{Image(systemName:"arrow.clockwise")}.buttonStyle(.bordered).help("Reconnect rover")}.controlSize(.small)
            CompactMissionStatus(r:r)
            NavigationProgressPanel(r:r)
            HStack(alignment:.top,spacing:12){map;runControls}.frame(maxWidth:.infinity,maxHeight:.infinity)
        }.padding(18)
        .sheet(isPresented:$r.showVideo,onDismiss:{r.camera.stop()}){VStack(spacing:12){HStack{Text("Camera preview · on request").font(.headline);Spacer();Button("Close preview"){r.showVideo=false}};RoverCameraView(rover:r,feed:r.camera)}.padding(18).frame(width:880,height:365).background(base).preferredColorScheme(.dark)}
    }
}

@MainActor struct RoverToolsView:View {
    @ObservedObject var r:Rover
    var body:some View {
        let controls=MissionPanel(r:r)
        VStack(alignment:.leading,spacing:16){
            HStack{Text("Rover tools & map files").font(.title2);Spacer();Button("Close"){r.showTools=false}}
            ScrollView{VStack(spacing:16){
                HStack(alignment:.top,spacing:14){controls.missionTools.frame(width:340);VStack(spacing:14){controls.safety;controls.lights;controls.gimbal;controls.pose}}
                HStack{Button("Communications & sensors"){r.showTools=false;r.showCapabilities=true};Button("Operator guide"){r.showTools=false;r.showOperatorGuide=true};Button("Open HyperView"){NSWorkspace.shared.open(URL(string:"http://100.94.206.76:3000/d/hyperview-fleet/")!)};Button("Full map tools"){NSWorkspace.shared.open(URL(string:"http://\(r.host):5100/")!)}}
            }}
        }.padding(22).frame(width:980,height:720).background(base).foregroundStyle(.white).preferredColorScheme(.dark)
    }
}
