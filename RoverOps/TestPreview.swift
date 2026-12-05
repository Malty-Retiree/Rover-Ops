import Foundation
import AppKit
func failure(_ message:String)->NSError {NSError(domain:"PreviewTest",code:1,userInfo:[NSLocalizedDescriptionKey:message])}
@main struct TestPreview {
 @MainActor static func main() {
    let feed=CameraFeed()
    assert(feed.paused)
    feed.connect(host:"127.0.0.1",mode:"ros")
    assert(feed.paused && !feed.live && feed.message.contains("Preview off"))
    feed.stop();feed.connect(host:"127.0.0.2",mode:"factory")
    assert(feed.paused && !feed.live)
    let request=CameraFeed.previewSubscription
    assert(request["topic"] as? String == "/rover/preview/image/compressed")
    assert(request["type"] as? String == "sensor_msgs/msg/CompressedImage")
    assert(request["throttle_rate"] as? Int == 1000)
    assert(request["queue_length"] as? Int == 1)
    let bitmap=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:4,pixelsHigh:4,bitsPerSample:8,samplesPerPixel:3,hasAlpha:false,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:12,bitsPerPixel:24)!
    let pixels=bitmap.bitmapData!
    for i in 0..<16 {pixels[i*3]=255;pixels[i*3+1]=0;pixels[i*3+2]=0}
    let jpeg=bitmap.representation(using:.jpeg,properties:[.compressionFactor:0.45])!
    assert(CameraFeed.decodeROS(["format":"jpeg","data":jpeg.base64EncodedString()]) != nil)
    print("PASS: video defaults off, reconnect stays off, bounded compressed-only subscription and valid JPEG decoding")
 }
}
