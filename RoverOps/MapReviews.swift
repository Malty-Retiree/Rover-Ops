import SwiftUI
import AppKit
import WebKit

struct MapReviewRecord:Codable,Identifiable,Sendable {
    var id:UUID
    var created:Date
    var title:String
    var sourceName:String
    var host:String?
    var user:String?
    var remoteDatabase:String?
    var bytes:Int64?
    var stage:String
    var detail:String
    var stats:ReviewStats?
}

@MainActor final class MapReviewStore:ObservableObject {
    @Published var records:[MapReviewRecord]=[]
    @Published var selectedID:UUID?
    @Published var activeID:UUID?
    @Published var transferFraction:Double?
    @Published var notice=""
    let root:URL
    private var pending:[UUID:SSH]=[:]
    private var imports:[UUID:URL]=[:]
    private var control:ReviewProcessControl?
    private var job:Task<Void,Never>?
    private let templateURL:URL?
    private let processorOverride:URL?
    var busy:Bool {activeID != nil}
    var selected:MapReviewRecord? {records.first{$0.id==selectedID}}
    var processorApp:URL {
        if let processorOverride{return processorOverride}
        if let path=UserDefaults.standard.string(forKey:"mapReviewProcessorApp"){return URL(fileURLWithPath:path)}
        let candidates=[URL(fileURLWithPath:"/Applications/RTABMap.app"),FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications/RTABMap.app")]
        return candidates.first{(try? ReviewEngine.processor(in:$0)) != nil} ?? candidates[0]
    }
    init(root:URL?=nil,template:URL?=nil,processorApp:URL?=nil){
        templateURL=template ?? Bundle.main.url(forResource:"MapReview",withExtension:"html")
        processorOverride=processorApp
        self.root=root ?? FileManager.default.urls(for:.applicationSupportDirectory,in:.userDomainMask)[0].appendingPathComponent("RoverOps/MapReviews",isDirectory:true)
        if let data=try? Data(contentsOf:self.root.appendingPathComponent("library.json")),let saved=try? JSONDecoder().decode([MapReviewRecord].self,from:data) {
            records=saved
            for index in records.indices {
                if ["queued","downloading","verifying","processing"].contains(records[index].stage){records[index].stage="interrupted";records[index].detail="Preparation was interrupted. Retry; completed local downloads will be reused."}
                if records[index].stage=="ready",!FileManager.default.fileExists(atPath:self.root.appendingPathComponent(records[index].id.uuidString+"/review.html").path){records[index].stage="failed";records[index].detail="The review files are missing. Retry to rebuild from the saved database."}
            }
            selectedID=records.first?.id
        }
    }
    func folder(_ id:UUID)->URL {root.appendingPathComponent(id.uuidString,isDirectory:true)}
    func viewer(_ id:UUID)->URL {folder(id).appendingPathComponent("review.html")}
    private func persist(){
        do{try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700]);try JSONEncoder().encode(records).write(to:root.appendingPathComponent("library.json"),options:.atomic)}catch{notice="Could not update the saved-map library: "+error.localizedDescription}
    }
    private func update(_ id:UUID,stage:String,detail:String,stats:ReviewStats?=nil){
        guard let index=records.firstIndex(where:{$0.id==id}) else{return}
        records[index].stage=stage;records[index].detail=detail;if let stats{records[index].stats=stats};persist()
    }
    func capture(connection:SSH,path:String,bytes:Int64?){
        if let record=records.first(where:{$0.host==connection.host && $0.user==connection.user && $0.remoteDatabase==path}) {
            selectedID=record.id
            if record.stage != "ready" && record.id != activeID {retry(record,connection:connection)}
            return
        }
        let id=UUID(),date=Date()
        records.insert(MapReviewRecord(id:id,created:date,title:"Map · "+date.formatted(date:.abbreviated,time:.shortened),sourceName:URL(fileURLWithPath:path).lastPathComponent,host:connection.host,user:connection.user,remoteDatabase:path,bytes:bytes,stage:"queued",detail:"Map saved on rover. Waiting to prepare the local review."),at:0)
        selectedID=id;pending[id]=connection;persist();schedule()
    }
    func importMap(){
        let panel=NSOpenPanel();panel.allowedContentTypes=[.data];panel.canChooseDirectories=false;panel.allowsMultipleSelection=false;panel.prompt="Import map";panel.message="Choose an RTAB-Map .db file. Rover Ops keeps the original and prepares a local review."
        panel.begin{response in Task{@MainActor in
            guard response == .OK,let url=panel.url else{return};self.enqueueImport(url)
        }}
    }
    func enqueueImport(_ url:URL){
        let id=UUID(),date=Date()
        records.insert(MapReviewRecord(id:id,created:date,title:"Imported map · "+date.formatted(date:.abbreviated,time:.shortened),sourceName:url.lastPathComponent,bytes:try? ReviewEngine.fileSize(url),stage:"queued",detail:"Waiting to import and verify the map."),at:0)
        selectedID=id;imports[id]=url;persist();schedule()
    }
    func retry(_ record:MapReviewRecord,connection:SSH){
        guard record.id != activeID else{return}
        if let host=record.host,let user=record.user,(host != connection.host || user != connection.user),!FileManager.default.fileExists(atPath:folder(record.id).appendingPathComponent("map.db").path){notice="Connect to the rover that created this map before retrying its download.";return}
        if record.remoteDatabase==nil && !FileManager.default.fileExists(atPath:folder(record.id).appendingPathComponent("map.db").path){notice="Import the original database again; its local copy was not completed.";return}
        pending[record.id]=connection;update(record.id,stage:"queued",detail:"Waiting to retry preparation.");selectedID=record.id;schedule()
    }
    func cancel(){control?.cancel()}
    func chooseProcessor(){
        let panel=NSOpenPanel();panel.allowedContentTypes=[.application];panel.canChooseDirectories=false;panel.prompt="Use RTAB-Map";panel.message="Choose the installed RTABMap.app. It supplies the local 3D map processing tools."
        panel.begin{response in Task{@MainActor in
            guard response == .OK,let url=panel.url else{return}
            do{_ = try ReviewEngine.processor(in:url);UserDefaults.standard.set(url.path,forKey:"mapReviewProcessorApp");self.notice="RTAB-Map processing tools selected. Retry the map to continue."}catch{self.notice=error.localizedDescription}
        }}
    }
    func reveal(_ id:UUID){NSWorkspace.shared.activateFileViewerSelecting([folder(id)])}
    private func schedule(){
        guard activeID==nil,let record=records.first(where:{$0.stage=="queued" && (pending[$0.id] != nil || imports[$0.id] != nil)}) else{return}
        let id=record.id,connection=pending.removeValue(forKey:id),source=imports.removeValue(forKey:id),folder=folder(record.id),processor=processorApp
        let control=ReviewProcessControl();self.control=control;activeID=id;transferFraction=nil
        let database=folder.appendingPathComponent("map.db"),partial=folder.appendingPathComponent("download.partial")
        let template=templateURL
        job=Task {
            do{
                try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
                // A finished transfer can survive an interrupted verification. Validate it
                // before requesting any network access; incomplete files are downloaded anew.
                if !FileManager.default.fileExists(atPath:database.path),
                   let expected=record.bytes,expected>0,
                   (try? ReviewEngine.fileSize(partial))==expected {
                    update(id,stage:"verifying",detail:"Checking the completed local download…")
                    let reusable=try await Task.detached{ () throws -> Bool in
                        try control.check()
                        do{try ReviewEngine.verifyDatabase(partial,expectedBytes:expected)}catch{return false}
                        try control.check()
                        try FileManager.default.moveItem(at:partial,to:database)
                        return true
                    }.value
                    if !reusable {try control.check()}
                }
                if !FileManager.default.fileExists(atPath:database.path){
                    update(id,stage:"downloading",detail:source==nil ? "Map saved on rover. Downloading a local copy…":"Copying the imported map…")
                    let meter=Task{@MainActor in
                        while !Task.isCancelled {
                            if let expected=record.bytes,expected>0,let size=try? ReviewEngine.fileSize(partial) {self.transferFraction=min(1,Double(size)/Double(expected))}
                            try? await Task.sleep(nanoseconds:500_000_000)
                        }
                    }
                    defer{meter.cancel()}
                    try await Task.detached{
                        try control.check()
                        let estimate=record.bytes ?? 1_000_000_000
                        guard estimate>=100,estimate<=1_000_000_000_000 else{throw reviewError("The saved map size is invalid or unsupported.")}
                        let needed=estimate*2+256_000_000
                        let free=(try FileManager.default.attributesOfFileSystem(forPath:folder.path)[.systemFreeSize] as? NSNumber)?.int64Value ?? 0
                        guard free>=needed else{throw reviewError("Not enough free space on this Mac to keep and review the map. Free some space, then retry.")}
                        if let source {
                            let scoped=source.startAccessingSecurityScopedResource();defer{if scoped{source.stopAccessingSecurityScopedResource()}}
                            if FileManager.default.fileExists(atPath:partial.path){try FileManager.default.removeItem(at:partial)}
                            try FileManager.default.copyItem(at:source,to:partial)
                        }else if let connection,let path=record.remoteDatabase {
                            _ = try connection.perform(download:path,destination:partial,processControl:control)
                        }else{throw reviewError("Connect to the rover and retry the map download.")}
                        try control.check()
                    }.value
                    update(id,stage:"verifying",detail:"Download complete. Checking the local database…")
                    try await Task.detached{try ReviewEngine.verifyDatabase(partial,expectedBytes:record.bytes);try control.check();try FileManager.default.moveItem(at:partial,to:database)}.value
                }else{
                    update(id,stage:"verifying",detail:"Checking the saved local database…")
                    try await Task.detached{try ReviewEngine.verifyDatabase(database,expectedBytes:record.bytes);try control.check()}.value
                }
                transferFraction=nil
                guard let template else{throw reviewError("The map review viewer is missing from this app. Reinstall Rover Ops.")}
                update(id,stage:"processing",detail:"Local map verified. Preparing the 3D view and ground map…")
                let stats=try await Task.detached{try ReviewEngine.prepare(database:database,folder:folder,processorApp:processor,template:template,control:control)}.value
                update(id,stage:"ready",detail:"Ready · saved on this Mac and available offline",stats:stats)
            }catch{
                let detail=control.cancelled ? "Preparation cancelled. Your saved map is preserved. Retry when ready.":error.localizedDescription.contains("Permission denied") ? "Map saved on rover. Reconnect in Connection & access, then retry the download.":error.localizedDescription
                update(id,stage:control.cancelled ? "cancelled":"failed",detail:detail)
            }
            activeID=nil;transferFraction=nil;self.control=nil;job=nil;schedule()
        }
    }
}

struct ReviewWebView:NSViewRepresentable {
    let url:URL
    func makeCoordinator()->Coordinator {Coordinator(folder:url.deletingLastPathComponent())}
    func makeNSView(context:Context)->WKWebView {
        let configuration=WKWebViewConfiguration();configuration.preferences.javaScriptCanOpenWindowsAutomatically=false;configuration.websiteDataStore = .nonPersistent()
        let view=WKWebView(frame:.zero,configuration:configuration);view.navigationDelegate=context.coordinator;view.underPageBackgroundColor=NSColor(red:0.063,green:0.106,blue:0.153,alpha:1);view.loadFileURL(url,allowingReadAccessTo:url.deletingLastPathComponent());return view
    }
    func updateNSView(_ view:WKWebView,context:Context){if view.url != url{context.coordinator.folder=url.deletingLastPathComponent();view.loadFileURL(url,allowingReadAccessTo:url.deletingLastPathComponent())}}
    final class Coordinator:NSObject,WKNavigationDelegate {
        var folder:URL
        init(folder:URL){self.folder=folder}
        func webView(_ webView:WKWebView,decidePolicyFor navigationAction:WKNavigationAction,decisionHandler:@escaping(WKNavigationActionPolicy)->Void){
            guard let target=navigationAction.request.url else{decisionHandler(.cancel);return}
            decisionHandler(target.isFileURL && target.standardizedFileURL.path.hasPrefix(folder.standardizedFileURL.path+"/") ? .allow:.cancel)
        }
    }
}

struct MapReviewLibrary:View {
    @ObservedObject var rover:Rover
    @ObservedObject var store:MapReviewStore
    var body:some View {
        VStack(spacing:0){
            HStack{Image(systemName:"cube.transparent").foregroundStyle(mint);Text("Saved maps & 3D review").font(.title2.weight(.semibold));Spacer();Button("Import saved map…"){store.importMap()};Button("Done"){rover.showMapReviews=false}.keyboardShortcut(.cancelAction)}.padding(20)
            Divider()
            HSplitView{
                ScrollView{VStack(spacing:8){
                    ForEach(store.records){record in Button{store.selectedID=record.id}label:{VStack(alignment:.leading,spacing:6){Text(record.title).font(.system(size:12,weight:.semibold));Text(record.stage=="ready" ? "Ready · available offline":record.id==store.activeID ? "Preparing review…":record.stage.capitalized).font(.system(size:10)).foregroundStyle(record.stage=="ready" ? mint:.secondary)}.frame(maxWidth:.infinity,alignment:.leading).padding(12).background(store.selectedID==record.id ? mint.opacity(0.10):Color.white.opacity(0.025)).clipShape(RoundedRectangle(cornerRadius:8))}.buttonStyle(.plain)}
                    if store.records.isEmpty {OpsNote("Saved maps will appear here after Stop & save map. You can also import an existing RTAB-Map database.").padding()}
                }.padding(12)}.frame(minWidth:210,idealWidth:240,maxWidth:290)
                VStack(alignment:.leading,spacing:12){
                    if let record=store.selected {
                        HStack{VStack(alignment:.leading,spacing:5){Text(record.title).font(.headline);Text(record.sourceName).font(.system(size:10,design:.monospaced)).foregroundStyle(.secondary).lineLimit(2).textSelection(.enabled)};Spacer();Button("Show files"){store.reveal(record.id)}}
                        if record.stage=="ready",let stats=record.stats {
                            HStack(spacing:22){Text("\(stats.points.formatted()) points");Text(String(format:"%.1f m² observed",stats.observedArea));Text(String(format:"%.0f cm ground cells",stats.resolution*100));Spacer();Text("LOCAL COPY").foregroundStyle(mint)}.font(.system(size:11))
                            ReviewWebView(url:store.viewer(record.id)).id(record.id).clipShape(RoundedRectangle(cornerRadius:12))
                        }else{
                            Spacer();VStack(alignment:.leading,spacing:16){Image(systemName:record.id==store.activeID ? "cube.transparent":"externaldrive").font(.system(size:36,weight:.ultraLight)).foregroundStyle(mint);Text(record.detail).font(.callout).textSelection(.enabled)
                                if record.id==store.activeID {
                                    if record.stage=="downloading",let fraction=store.transferFraction {ProgressView(value:fraction);Text("\(Int(fraction*100))% downloaded").font(.caption).foregroundStyle(.secondary)}else{ProgressView().controlSize(.small)}
                                    Button("Cancel preparation"){store.cancel()}
                                }else if record.stage != "queued"{Button("Retry preparation"){store.retry(record,connection:rover.ssh)}.buttonStyle(.borderedProminent).tint(mint)}
                                OpsNote("Your saved database is kept separately from the review. Preparing or cancelling a review does not move the rover.")
                            }.frame(maxWidth:500,alignment:.leading).frame(maxWidth:.infinity);Spacer()
                        }
                    }else{Spacer();Text("Review your saved runs in 3D").font(.title2);OpsNote("Save a run or import an RTAB-Map database to begin.");Spacer()}
                }.padding(18).frame(minWidth:630,maxWidth:.infinity,maxHeight:.infinity)
            }
            Divider()
            HStack{Text(store.notice.isEmpty ? "3D preparation uses RTAB-Map installed on this Mac. Saved reviews work offline.":store.notice).font(.system(size:11)).foregroundStyle(.secondary);Spacer();Button("Choose RTAB-Map…"){store.chooseProcessor()}.font(.system(size:11))}.padding(14)
        }.frame(minWidth:1050,minHeight:740).background(base).foregroundStyle(.white).preferredColorScheme(.dark)
    }
}
