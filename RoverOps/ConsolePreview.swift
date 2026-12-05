// Render the actual dashboard without opening a network or robot connection.
import SwiftUI
import AppKit
@main struct RenderConsolePreview {
    @MainActor static func main() throws {
        _ = NSApplication.shared
        let rover=Rover(connectLive:false)
        if CommandLine.arguments.contains("--active") || CommandLine.arguments.contains("--fault") {
            let state:[String:Any]=["mode":"ARMED","reason":"Operator armed","bad_sources":[],"charging_hold":false,"receive_age":["scan":0.01,"camera":0.04,"odom":0.02,"mapping":0.2],"last_output":[0.18,0.0],"command_timeout":false,"control_owner":"AUTONOMY"]
            rover.receive(["op":"publish","topic":"/sensor_guard/status","msg":["data":String(data:try JSONSerialization.data(withJSONObject:state),encoding:.utf8)!]])
            rover.authenticated=true;rover.leadClear=true;rover.activeSpeedLimit=0.3
            rover.speed=0.18;rover.voltage=11.6;rover.seen["/odom"]=Date();rover.seen["/voltage"]=Date();rover.seen["/info"]=Date()
            let uuid=[Int](0..<16)
            rover.receive(["op":"publish","topic":"/navigate_to_pose/_action/status","msg":["status_list":[["status":2,"goal_info":["stamp":["sec":1,"nanosec":0],"goal_id":["uuid":uuid]]]]]])
            let feedback:[String:Any]=["goal_id":["uuid":uuid],"feedback":["distance_remaining":2.8,"navigation_time":["sec":120,"nanosec":0],"estimated_time_remaining":["sec":30,"nanosec":0],"number_of_recoveries":1]]
            rover.receive(["op":"publish","topic":"/rover/navigation/feedback","msg":["data":String(data:try JSONSerialization.data(withJSONObject:feedback),encoding:.utf8)!]])
            let bitmap=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:320,pixelsHigh:240,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:1280,bitsPerPixel:32)!
            let pixels=bitmap.bitmapData!
            for y in 0..<240 {for x in 0..<320 {
                let inside=(x>30 && x<160 && y>25 && y<190) || (x>140 && x<285 && y>80 && y<220)
                let wall=(x==30 || x==159 || x==284 || y==25 || y==189 || y==219) && inside
                let i=(y*320+x)*4;pixels[i]=wall ? 204:inside ? 65:25;pixels[i+1]=wall ? 220:inside ? 91:34;pixels[i+2]=wall ? 226:inside ? 92:44;pixels[i+3]=255
            }}
            let image=NSImage(size:NSSize(width:320,height:240));image.addRepresentation(bitmap)
            rover.grid=Grid(image:image,width:320,height:240,resolution:0.05,x:0,y:0,yaw:0);rover.area=42.3;rover.plan=[CGPoint(x:3,y:4),CGPoint(x:5,y:4),CGPoint(x:6,y:6),CGPoint(x:10,y:6)]
            if CommandLine.arguments.contains("--fault"){rover.guardMode="FAULT";rover.guardReason="mapping: stale/invalid frame";rover.bad=["mapping: stale/invalid frame"];rover.seen.removeValue(forKey:"/info")}
        }
        let width=CommandLine.arguments.count>2 ? Double(CommandLine.arguments[2]) ?? 1440:1440
        let height=CommandLine.arguments.count>3 ? Double(CommandLine.arguments[3]) ?? 900:900
        let renderer=ImageRenderer(content:Content(rover:rover,preview:true).frame(width:width,height:height))
        renderer.scale=1
        guard let cg=renderer.cgImage,let png=NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]) else {throw failure("Could not render console preview")}
        try png.write(to:URL(fileURLWithPath:CommandLine.arguments[1]))
        print("Rendered actual offline dashboard")
    }
}
