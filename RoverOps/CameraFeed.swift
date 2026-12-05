import Foundation
import AppKit
import Combine

/// Read-only camera transport. Never opens a camera device or changes camera settings.
@MainActor final class CameraFeed:ObservableObject {
    @Published var enlarged=false
    @Published var paused=true
    private var requestedHost="",requestedMode=""
    static let previewTopic="/rover/preview/image/compressed"
    static var previewSubscription:[String:Any] {["op":"subscribe","topic":previewTopic,"type":"sensor_msgs/msg/CompressedImage","throttle_rate":1000,"queue_length":1]}
    @Published var image:NSImage?
    @Published var received=Date.distantPast
    @Published var message="Waiting for the rover"
    @Published var source="ROS camera"
    @Published var clock=Date()
    private var reader:Task<Void,Never>?
    private var ticker:Task<Void,Never>?
    private var socket:URLSessionWebSocketTask?
    private var session:URLSession?
    private var selection=""
    var live:Bool {image != nil && clock.timeIntervalSince(received)<3}
    var age:String {received == .distantPast ? "No frames" : String(format:"%.1fs",max(0,clock.timeIntervalSince(received)))}
    init(){ticker=Task{[weak self] in while !Task.isCancelled {try? await Task.sleep(nanoseconds:500_000_000);guard let self else{return};self.clock=Date()}}}
    private func closeTransport(){reader?.cancel();socket?.cancel(with:.goingAway,reason:nil);session?.invalidateAndCancel();reader=nil;socket=nil;session=nil;selection="";image=nil;received = .distantPast;message="Camera disconnected"}
    func stop(){paused=true;closeTransport();message="Preview off · choose Show preview"}
    func connect(host:String,mode:String,force:Bool=false){
        guard host.range(of:"^[A-Za-z0-9.-]+$",options:.regularExpression) != nil else{return}
        if !requestedHost.isEmpty && (requestedHost != host || requestedMode != mode){stop()}
        requestedHost=host;requestedMode=mode
        guard !paused else{message="Preview off · choose Show preview";return}
        let key=host+":"+mode
        guard force || selection != key else{return}
        closeTransport();selection=key;source=mode == "factory" ? "Standard camera":"OAK preview · 1 fps";message="Connecting to camera…"
        reader=Task{[weak self] in
            while !Task.isCancelled {
                guard let self else{return}
                do{if mode == "factory" {try await self.readMJPEG(host)}else{try await self.readROS(host)}}
                catch {if Task.isCancelled{return};self.message="Camera unavailable · retrying"}
                if Task.isCancelled{return}
                try? await Task.sleep(nanoseconds:3_000_000_000)
            }
        }
    }
    func togglePause(){
        if paused {paused=false;if !requestedHost.isEmpty{connect(host:requestedHost,mode:requestedMode,force:true)}}
        else {stop()}
    }
    private func accept(_ frame:NSImage){image=frame;received=Date();clock=received;message="Live camera"}
    private func readROS(_ host:String) async throws {
        let config=URLSessionConfiguration.default;config.timeoutIntervalForRequest=15
        let client=URLSession(configuration:config);session=client
        defer{client.invalidateAndCancel()}
        let ws=client.webSocketTask(with:URL(string:"ws://\(host):5001")!);socket=ws;ws.maximumMessageSize=128*1024;ws.resume()
        func send(_ object:[String:Any]) async throws {let data=try JSONSerialization.data(withJSONObject:object);try await ws.send(.string(String(decoding:data,as:UTF8.self)))}
        // Only the bounded preview topic crosses the network. Never fall back to
        // raw RGB or the camera's full-resolution compressed mapping transport.
        let topic=Self.previewTopic
        try await send(Self.previewSubscription)
        while !Task.isCancelled {
            let packet=try await ws.receive();let bytes:Data
            switch packet{case .string(let string):bytes=Data(string.utf8);case .data(let data):bytes=data;@unknown default:continue}
            guard let envelope=try JSONSerialization.jsonObject(with:bytes) as? [String:Any] else{continue}
            guard envelope["op"] as? String == "publish",envelope["topic"] as? String == topic,let msg=envelope["msg"] as? [String:Any] else{continue}
            let frame=await Task.detached(priority:.utility){CameraFeed.decodeROS(msg)}.value
            if !Task.isCancelled,let frame {accept(frame)}
        }
    }
    private func readMJPEG(_ host:String) async throws {
        let config=URLSessionConfiguration.default;config.timeoutIntervalForRequest=12
        let client=URLSession(configuration:config);session=client
        defer{client.invalidateAndCancel()}
        let (bytes,response)=try await client.bytes(from:URL(string:"http://\(host):5000/video_feed")!)
        guard let response=response as? HTTPURLResponse,response.statusCode==200,
              response.value(forHTTPHeaderField:"Content-Type")?.lowercased().contains("multipart/")==true else{throw failure("Camera stream unavailable")}
        // Parse JPEG markers inside the multipart stream with a strict memory bound.
        var frame=Data(),previous:UInt8=0,inFrame=false
        for try await byte in bytes {
            if Task.isCancelled{return}
            if !inFrame && previous==0xff && byte==0xd8 {frame=Data([0xff,0xd8]);inFrame=true}
            else if inFrame {
                frame.append(byte)
                if frame.count>8*1024*1024 {frame.removeAll(keepingCapacity:false);inFrame=false}
                else if previous==0xff && byte==0xd9 {
                    if let decoded=NSImage(data:frame){accept(decoded)}
                    frame.removeAll(keepingCapacity:true);inFrame=false
                }
            }
            previous=byte
        }
        throw failure("Camera stream ended")
    }
    nonisolated static func decodeROS(_ msg:[String:Any])->NSImage? {
        let data:Data
        if let encoded=msg["data"] as? String {guard encoded.utf8.count<=24*1024*1024,let decoded=Data(base64Encoded:encoded) else{return nil};data=decoded}
        else if let array=msg["data"] as? [UInt8],array.count<=16*1024*1024 {data=Data(array)}
        else{return nil}
        if msg["format"] != nil {return NSImage(data:data)}
        guard let w=msg["width"] as? Int,let h=msg["height"] as? Int,w>0,h>0,w<=4096,h<=2160,
              let step=msg["step"] as? Int,let encoding=msg["encoding"] as? String else{return nil}
        let channels:Int
        switch encoding.lowercased(){case "rgb8","bgr8":channels=3;case "rgba8","bgra8":channels=4;case "mono8":channels=1;default:return nil}
        guard step>=w*channels,step<=65536,data.count>=step*h else{return nil}
        guard let bitmap=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:w,pixelsHigh:h,bitsPerSample:8,samplesPerPixel:3,hasAlpha:false,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:w*3,bitsPerPixel:24),let target=bitmap.bitmapData else{return nil}
        let bgr=encoding.lowercased().hasPrefix("bgr")
        data.withUnsafeBytes{(raw:UnsafeRawBufferPointer) in
            guard let bytes=raw.baseAddress?.assumingMemoryBound(to:UInt8.self) else{return}
            for y in 0..<h {for x in 0..<w {let i=y*step+x*channels,o=(y*w+x)*3
                if channels==1 {target[o]=bytes[i];target[o+1]=bytes[i];target[o+2]=bytes[i]}
                else {target[o]=bytes[i+(bgr ? 2:0)];target[o+1]=bytes[i+1];target[o+2]=bytes[i+(bgr ? 0:2)]}
            }}
        }
        let image=NSImage(size:NSSize(width:w,height:h));image.addRepresentation(bitmap);return image
    }
}
