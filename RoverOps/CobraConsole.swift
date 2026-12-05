import SwiftUI

@MainActor struct CobraStopButton:View {
    @ObservedObject var robot:CobraFlex
    var body:some View {
        Button{Task{await robot.stop()}}label:{Label(robot.stopping ? "STOPPING COBRA…":"STOP COBRAFLEX",systemImage:"stop.fill").font(.system(size:12,weight:.bold)).frame(maxWidth:.infinity).padding(14).background(Color(red:0.72,green:0.20,blue:0.23)).clipShape(RoundedRectangle(cornerRadius:9))}
            .buttonStyle(.plain).disabled(robot.stopping)
    }
}
@MainActor struct CobraConsole:View {
    @ObservedObject var robot:CobraFlex
    var live=true
    var body:some View {
        TimelineView(.periodic(from:.now,by:1)){context in
            let fresh=robot.fresh(at:context.date)
            VStack(alignment:.leading,spacing:20){
                HStack{VStack(alignment:.leading,spacing:6){Text("CobraFlex").font(.system(size:30,weight:.semibold,design:.rounded));Text("Waveshare · stock ESP32 controller").foregroundStyle(.secondary)};Spacer();Badge(text:fresh ? "CONTROLLER ONLINE":"TELEMETRY UNAVAILABLE",color:fresh ? mint:.orange)}
                OpsBox(title:"ROBOT STATUS",symbol:"antenna.radiowaves.left.and.right"){
                    Text(fresh ? (robot.sample?.wheelsAtRest == true ? "Wheels report near zero":"Wheel rotation reported"):"Waiting for fresh controller feedback").font(.title2)
                    Text(robot.message).textSelection(.enabled)
                    OpsNote(robot.checked.map{"Last feedback "+$0.formatted(date:.omitted,time:.standard)} ?? "No feedback received.")
                    OpsNote("This controller has no ROS motor guard. Zero wheel speed does not mean motors are disarmed; the remote can still drive it.")
                }
                HStack(spacing:14){
                    Metric(title:"Battery",value:fresh ? robot.sample.map{String(format:"%.2f",$0.voltage)} ?? "—":"—",unit:"V",symbol:"battery.75percent")
                    Metric(title:"Wi-Fi signal",value:fresh ? robot.signal.map{String(format:"%.0f",$0)} ?? "—":"—",unit:"dBm",symbol:"wifi")
                }
                OpsBox(title:"WHEEL FEEDBACK",symbol:"gearshape.2"){
                    HStack(spacing:14){ForEach(0..<4){i in
                        VStack(alignment:.leading,spacing:8){Text(["Front left","Front right","Rear right","Rear left"][i]).foregroundStyle(.secondary);Text(fresh ? robot.sample.map{String(format:"%.1f rpm",$0.wheels[i])} ?? "—":"—").font(.title2.monospacedDigit())}.frame(maxWidth:.infinity,alignment:.leading)
                    }}
                    OpsNote("Controller-reported motor speeds. These do not independently confirm ground movement.")
                    if fresh,let s=robot.sample{Text(String(format:"Odometry counters · left %.0f / right %.0f",s.left,s.right)).font(.caption.monospacedDigit())}
                }
                HStack(alignment:.top,spacing:16){
                    OpsBox(title:"CONTROL",symbol:"stop.circle"){
                        CobraStopButton(robot:robot)
                        Text(robot.stopMessage).font(.callout).textSelection(.enabled)
                        OpsNote("Driving is not enabled in Rover Ops for this robot. Stop is a network request; delayed or lost connectivity can prevent it from reaching the controller.")
                    }
                    OpsBox(title:"AVAILABLE CAPABILITIES",symbol:"list.bullet.rectangle"){
                        Text("Primary computer · Unassigned")
                        Text("Battery · wheel feedback · Wi-Fi · Stop")
                        OpsNote("Mapping, navigation, camera, sensor guard, and autonomous missions are unavailable on this stock-controller configuration.")
                    }
                }
                OpsBox(title:"CONNECTION & IDENTITY",symbol:"network"){
                    HStack{TextField("Local IPv4 address",text:$robot.host).textFieldStyle(.roundedBorder).disabled(robot.stopping || robot.reading);Button(robot.reading ? "Reading…":"Refresh"){Task{await robot.refresh()}}.disabled(robot.reading || robot.stopping)}
                    Text("Commissioned MAC · "+CobraFlex.commissionedMAC).font(.caption.monospaced()).textSelection(.enabled)
                    OpsNote("The controller identity is checked before accepting telemetry or sending Stop. The local address may change if your router assigns a new one.")
                }
                OpsBox(title:"SESSION HISTORY",symbol:"clock"){
                    if robot.history.isEmpty{OpsNote("Connection and Stop events appear here for this app session.")}
                    ForEach(Array(robot.history.prefix(12).enumerated()),id:\.offset){_,entry in Text(entry).font(.caption).textSelection(.enabled)}
                }
            }.padding(28)
        }.task{
            guard live else{return}
            while !Task.isCancelled {
                await robot.refresh()
                do{try await Task.sleep(nanoseconds:2_000_000_000)}catch{return}
            }
        }
    }
}
