import AppKit
import CoreGraphics
let directory=CommandLine.arguments[1]
try FileManager.default.createDirectory(atPath:directory,withIntermediateDirectories:true)
for (name,size) in [("icon_16x16",16),("icon_16x16@2x",32),("icon_32x32",32),("icon_32x32@2x",64),("icon_128x128",128),("icon_128x128@2x",256),("icon_256x256",256),("icon_256x256@2x",512),("icon_512x512",512),("icon_512x512@2x",1024)] {
 let c=CGContext(data:nil,width:size,height:size,bitsPerComponent:8,bytesPerRow:size*4,space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
 c.scaleBy(x:CGFloat(size)/1024,y:CGFloat(size)/1024)
 c.setFillColor(CGColor(red:0.045,green:0.075,blue:0.10,alpha:1));c.addPath(CGPath(roundedRect:CGRect(x:50,y:50,width:924,height:924),cornerWidth:210,cornerHeight:210,transform:nil));c.fillPath()
 c.setStrokeColor(CGColor(red:0.18,green:0.27,blue:0.30,alpha:0.6));c.setLineWidth(3)
 for i in stride(from:190,through:840,by:108){c.move(to:CGPoint(x:i,y:150));c.addLine(to:CGPoint(x:i,y:874));c.move(to:CGPoint(x:150,y:i));c.addLine(to:CGPoint(x:874,y:i))};c.strokePath()
 c.setStrokeColor(CGColor(red:0.35,green:0.90,blue:0.73,alpha:1));c.setLineWidth(25);c.setLineCap(.round);c.setLineJoin(.round)
 c.move(to:CGPoint(x:240,y:265));c.addLine(to:CGPoint(x:350,y:265));c.addLine(to:CGPoint(x:350,y:445));c.addLine(to:CGPoint(x:700,y:445));c.addLine(to:CGPoint(x:700,y:680));c.strokePath()
 c.setFillColor(CGColor(red:0.89,green:0.96,blue:0.97,alpha:1));c.addPath(CGPath(roundedRect:CGRect(x:572,y:622,width:256,height:175),cornerWidth:43,cornerHeight:43,transform:nil));c.fillPath()
 c.setFillColor(CGColor(red:0.15,green:0.23,blue:0.27,alpha:1));c.fillEllipse(in:CGRect(x:664,y:672,width:72,height:72))
 c.setFillColor(CGColor(red:0.35,green:0.90,blue:0.73,alpha:1));c.fillEllipse(in:CGRect(x:680,y:688,width:40,height:40));c.fillEllipse(in:CGRect(x:208,y:233,width:64,height:64))
 let image=c.makeImage()!;let bitmap=NSBitmapImageRep(cgImage:image);try bitmap.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:directory+"/"+name+".png"))
}
