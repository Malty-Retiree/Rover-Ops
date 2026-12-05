import SwiftUI
import Foundation

struct AudioMessage:Identifiable {
    let id:String,text:String,direction:String,status:String,mode:String,error:String
    let time:Date
    init?(_ value:[String:Any]) {
        guard let id=value["id"] as? String,let text=value["text"] as? String,
              let direction=value["direction"] as? String,let status=value["status"] as? String else{return nil}
        self.id=id;self.text=text;self.direction=direction;self.status=status
        mode=value["mode"] as? String ?? "";error=value["error"] as? String ?? ""
        time=Date(timeIntervalSince1970:(value["updated_at"] as? NSNumber)?.doubleValue ?? 0)
    }
    var result:String {status == "sent" ? "Sent · local audio confirmed":status == "received" ? "Received":status == "queued" ? "Queued":status == "transmitting" ? "Transmitting":"Failed"}
}

@MainActor final class RoverCapabilities:ObservableObject {
    @Published var draft=""
    @Published var mode="fast"
    @Published var state="Connect to the rover"
    @Published var available=false
    @Published var refreshing=false
    @Published var sending=false
    @Published var checked=Date.distantPast
    @Published var messages:[AudioMessage]=[]
    @Published var received=0
    @Published var sent=0
    @Published var failed=0
    @Published var queued=0
    @Published var meshConnected=false
    @Published var metrics:[String:Double]=[:]
    @Published var sendNotice=""
    @Published var lastRXAge:Double?
    @Published var lastTXAge:Double?
    private var account=""
    private var generation=UUID()
    private var attempted=Date.distantPast
    private var pendingID:String?
    var fresh:Bool {Date().timeIntervalSince(checked)<15}
    var validDraft:Bool {!draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty && draft.utf8.count<=120}
    func canSend(connection:SSH,authenticated:Bool)->Bool {authenticated && connection.account==account && fresh && available && validDraft && !sending}
    func reset(){generation=UUID();account="";checked = .distantPast;attempted = .distantPast;state="Connect to the rover";available=false;refreshing=false;sending=false;messages=[];metrics=[:];meshConnected=false;pendingID=nil;sendNotice="";received=0;sent=0;failed=0;queued=0;lastRXAge=nil;lastTXAge=nil}
    func bind(_ newAccount:String){if account != newAccount{reset();account=newAccount}}
    func poll(connection:SSH,authenticated:Bool,force:Bool=false,missionBusy:Bool=false){
        guard authenticated else{if !account.isEmpty{reset()};return}
        bind(connection.account)
        guard !missionBusy && !refreshing && (force || Date().timeIntervalSince(attempted)>=10) else{return}
        refreshing=true;attempted=Date();let requestGeneration=generation
        Task {
            defer{if generation==requestGeneration{refreshing=false}}
            do {
                let result=try await Task.detached{try connection.perform(action:"capability_status")}.value
                guard generation==requestGeneration else{return}
                apply(result)
            }catch{
                guard generation==requestGeneration else{return}
                checked = .distantPast;available=false;meshConnected=false;metrics=[:];state="Capabilities unavailable"
            }
        }
    }
    func apply(_ result:[String:Any]){
        let audio=result["audio"] as? [String:Any] ?? [:],mesh=result["mesh"] as? [String:Any] ?? [:]
        checked=Date();available=audio["available"] as? Bool ?? false;state=audio["state"] as? String ?? "Unavailable"
        let totals=audio["totals"] as? [String:Any] ?? [:]
        received=(totals["received"] as? NSNumber)?.intValue ?? 0;sent=(totals["sent"] as? NSNumber)?.intValue ?? 0
        failed=(totals["failed"] as? NSNumber)?.intValue ?? 0;queued=(audio["queue_depth"] as? NSNumber)?.intValue ?? 0
        lastRXAge=(audio["last_rx_age"] as? NSNumber)?.doubleValue;lastTXAge=(audio["last_tx_age"] as? NSNumber)?.doubleValue
        messages=(audio["recent_messages"] as? [[String:Any]] ?? []).compactMap(AudioMessage.init)
        meshConnected=mesh["connected"] as? Bool ?? false
        metrics=mesh.reduce(into:[:]){result,pair in
            if let value=pair.value as? NSNumber,CFGetTypeID(value) != CFBooleanGetTypeID(),value.doubleValue.isFinite{result[pair.key]=value.doubleValue}
        }
        if let pendingID,let message=messages.first(where:{$0.id==pendingID}) {
            sendNotice=message.status == "failed" ? "Transmission failed: "+message.error:message.result
        }
    }
    func send(connection:SSH,authenticated:Bool){
        guard canSend(connection:connection,authenticated:authenticated) else{return}
        sending=true;let text=draft,selectedMode=mode,requestGeneration=generation
        sendNotice="Submitting message…"
        Task {
            defer{if generation==requestGeneration{sending=false}}
            do {
                let result=try await Task.detached{try connection.perform(action:"ggwave_send",messagePayload:["text":text,"mode":selectedMode])}.value
                guard generation==requestGeneration else{return}
                guard let identity=result["message_id"] as? String,result["queued"] as? Bool == true else{throw failure("Queue result unconfirmed")}
                pendingID=identity;sendNotice="Queued · waiting for local audio confirmation"
                if draft==text{draft=""}
                poll(connection:connection,authenticated:authenticated,force:true)
            }catch{
                guard generation==requestGeneration else{return}
                sendNotice="Send result unavailable. Check message history before retrying."
            }
        }
    }
    func metricFresh(_ key:String)->Bool {
        let source=["temperature","humidity","pressure"].contains(key) ? "environment_age":["latitude","longitude","satellites","pdop"].contains(key) ? "position_age":nil
        guard fresh,meshConnected else{return false}
        guard let source else{return true}
        guard let age=metrics[source] else{return false}
        return age+Date().timeIntervalSince(checked)<=120
    }
    func reading(_ key:String,_ format:String="%.1f",unit:String="")->String {guard metricFresh(key),let value=metrics[key] else{return "—"};return String(format:format,value)+unit}
    func age(_ seconds:Double?)->String {guard fresh,let seconds else{return "Not yet"};let age=seconds+Date().timeIntervalSince(checked);return age<60 ? "\(Int(age))s ago":age<3600 ? "\(Int(age/60))m ago":"\(Int(age/3600))h ago"}
}

@MainActor struct RoverCapabilitiesPanel:View {
    @ObservedObject var rover:Rover
    @ObservedObject var capabilities:RoverCapabilities
    var audio:some View {
        OpsBox(title:"GGWAVE MESSAGES",symbol:"waveform"){
            TimelineView(.periodic(from:.now,by:1)){_ in
                HStack{Badge(text:capabilities.fresh ? capabilities.state.uppercased():"UNAVAILABLE",color:capabilities.fresh && capabilities.available ? mint:.orange);Spacer();Text(capabilities.fresh ? "\(capabilities.received) received  ·  \(capabilities.sent) sent  ·  \(capabilities.queued) queued":"Waiting for current status").font(.system(size:10)).foregroundStyle(.secondary)}
            }
            HStack(alignment:.bottom,spacing:10){
                TextField("Message to nearby devices",text:$capabilities.draft,axis:.vertical).lineLimit(2...3).textFieldStyle(.roundedBorder).accessibilityLabel("GGWave message")
                VStack(spacing:7){Picker("Mode",selection:$capabilities.mode){Text("Normal").tag("normal");Text("Fast").tag("fast");Text("Fastest").tag("fastest")}.labelsHidden().frame(width:100).accessibilityLabel("GGWave mode")
                    TimelineView(.periodic(from:.now,by:1)){_ in Button(capabilities.sending ? "Queueing…":"Send message"){capabilities.send(connection:rover.ssh,authenticated:rover.authenticated)}.buttonStyle(.borderedProminent).tint(mint).disabled(rover.busy || !capabilities.canSend(connection:rover.ssh,authenticated:rover.authenticated))}
                }
            }
            HStack{OpsNote(capabilities.sendNotice.isEmpty ? "Send a short audio message through the onboard speaker.":capabilities.sendNotice);Spacer();Text("\(capabilities.draft.utf8.count)/120 bytes").font(.system(size:10,design:.monospaced)).foregroundStyle(capabilities.draft.utf8.count>120 ? .orange:.secondary)}
            TimelineView(.periodic(from:.now,by:1)){_ in OpsNote("Last received: "+capabilities.age(capabilities.lastRXAge)+" · Last sent: "+capabilities.age(capabilities.lastTXAge)+(capabilities.fresh ? " · \(capabilities.failed) failed":""))}
            Divider().opacity(0.3)
            ScrollView{LazyVStack(alignment:.leading,spacing:10){
                if capabilities.messages.isEmpty{OpsNote("Sent and received messages will appear here.")}
                ForEach(capabilities.messages){message in
                    HStack(alignment:.top,spacing:9){Image(systemName:message.direction == "RX" ? "arrow.down.left":"arrow.up.right").foregroundStyle(message.status == "failed" ? .orange:mint)
                        VStack(alignment:.leading,spacing:3){Text(message.text).font(.system(size:12)).textSelection(.enabled);Text(message.result+(message.error.isEmpty ? "":" · "+message.error)).font(.system(size:10)).foregroundStyle(.secondary)}
                        Spacer();Text(message.time,style:.time).font(.system(size:10,design:.monospaced)).foregroundStyle(.secondary)
                    }
                }
            }}.frame(height:140)
            OpsNote("Sent confirms local audio playback. Received text does not run robot commands.")
        }
    }
    var telemetry:some View {
        OpsBox(title:"ENVIRONMENT & RADIO",symbol:"antenna.radiowaves.left.and.right"){
            TimelineView(.periodic(from:.now,by:1)){_ in
                VStack(alignment:.leading,spacing:12){
                    HStack{Badge(text:capabilities.fresh && capabilities.meshConnected ? "MESHTASTIC CONNECTED":"RADIO UNAVAILABLE",color:capabilities.fresh && capabilities.meshConnected ? mint:.orange);Spacer();Button{capabilities.poll(connection:rover.ssh,authenticated:rover.authenticated,force:true)}label:{Image(systemName:"arrow.clockwise")}.buttonStyle(.plain).help("Refresh capabilities").disabled(!rover.authenticated || capabilities.refreshing)}
                    HStack(spacing:20){smallMetric("Ambient",capabilities.reading("temperature",unit:" °C"));smallMetric("Humidity",capabilities.reading("humidity",unit:"%"));smallMetric("Pressure",capabilities.reading("pressure","%.1f",unit:" hPa"))}
                    OpsNote("Carrier sensor · sample "+capabilities.age(capabilities.metrics["environment_age"]))
                    Divider().opacity(0.3)
                    HStack(spacing:20){smallMetric("Satellites",capabilities.reading("satellites","%.0f"));smallMetric("GNSS PDOP",capabilities.reading("pdop","%.2f"));smallMetric("Channel use",capabilities.reading("channel_utilization",unit:"%"))}
                    if capabilities.metricFresh("latitude"),let latitude=capabilities.metrics["latitude"],let longitude=capabilities.metrics["longitude"] {
                        Text(String(format:"Reported GNSS: %.5f, %.5f",latitude,longitude)).font(.system(size:11,design:.monospaced)).textSelection(.enabled)
                    }else{OpsNote("No fresh internal GNSS position")}
                    OpsNote("GNSS report is context, not validated navigation. Missing or stale readings stay unavailable.")
                }
            }
        }
    }
    func smallMetric(_ title:String,_ value:String)->some View {VStack(alignment:.leading,spacing:6){Text(title).font(.system(size:10)).foregroundStyle(.secondary);Text(value).font(.system(size:18,weight:.medium,design:.rounded)).monospacedDigit()}.frame(maxWidth:.infinity,alignment:.leading)}
    var body:some View {HStack(alignment:.top,spacing:14){audio;telemetry.frame(width:400)}}
}

@MainActor struct RoverCapabilitiesSummary:View {
    @ObservedObject var rover:Rover
    @ObservedObject var capabilities:RoverCapabilities
    var body:some View {
        TimelineView(.periodic(from:.now,by:1)){_ in
            HStack(spacing:18){
                VStack(alignment:.leading,spacing:6){Text("COMMUNICATIONS & SENSORS").font(.system(size:10,weight:.semibold,design:.monospaced)).foregroundStyle(.secondary);Text(capabilities.fresh ? "GGWave: "+capabilities.state:"GGWave unavailable").font(.system(size:12))}
                Spacer();Text("Ambient "+capabilities.reading("temperature",unit:" °C")+"  ·  Humidity "+capabilities.reading("humidity",unit:"%")+"  ·  Satellites "+capabilities.reading("satellites","%.0f")).font(.system(size:12)).monospacedDigit()
                Button("Messages & details"){rover.showCapabilities=true}.buttonStyle(.bordered)
            }.padding(16).background(panel).clipShape(RoundedRectangle(cornerRadius:12))
        }
    }
}
