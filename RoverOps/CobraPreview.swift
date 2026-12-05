import SwiftUI
import AppKit

@main struct CobraPreview {
    @MainActor static func main() async throws {
        _ = NSApplication.shared
        let robot=CobraFlex(transport:PreviewCobra())
        await robot.refresh()
        let view=CobraConsole(robot:robot,live:false).frame(width:1100).background(base).foregroundStyle(.white).preferredColorScheme(.dark)
        let renderer=ImageRenderer(content:view);renderer.scale=1
        guard let cg=renderer.cgImage,let png=NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:]) else{throw failure("Preview failed")}
        try png.write(to:URL(fileURLWithPath:CommandLine.arguments[1]))
    }
}
private struct PreviewCobra:CobraTransport {
    func send(host:String,command:CobraCommand) async throws -> Data {
        if command == .identity{return Data("{\"mac\":\"D8:3B:DA:4D:66:54\",\"rssi\":-52}".utf8)}
        return Data("{\"T\":1001,\"v\":1205,\"M1\":0,\"M2\":0,\"M3\":0,\"M4\":0,\"odl\":-160,\"odr\":-106}".utf8)
    }
}
