import Foundation
import AppKit
@main struct TestMission {
 @MainActor static func main() {
  let r=Rover(connectLive:false)
  func guardState(_ mode:String,charging:Bool=false) {
   let data:[String:Any]=["mode":mode,"reason":mode == "FAULT" ? "mapping: stale/invalid frame":"Operator state","charging_hold":charging,"bad_sources":[],"receive_age":["mapping":0.5]]
   let encoded=String(data:try! JSONSerialization.data(withJSONObject:data),encoding:.utf8)!
   r.receive(["op":"publish","topic":"/sensor_guard/status","msg":["data":encoded]])
  }
  assert(r.missionTitle=="Disconnected")
  guardState("DISARMED");r.authenticated=true;r.leadClear=true
  assert(r.activeSpeedLimit == nil && r.activeSpeedText == "Not reported by this session")
  r.receive(["op":"publish","topic":"/sensor_guard/status","msg":["data":"{\"mode\":\"DISARMED\",\"forward_limit_mps\":0.5}"]])
  assert(r.activeSpeedLimit == 0.5 && r.activeSpeedText == "0.50 m/s")
  guardState("DISARMED")
  assert(r.activeSpeedLimit == nil)
  assert(r.missionTitle=="Stopped · motors disarmed" && r.canMove)
  guardState("ARMED");r.explorationRequested=true
  assert(r.missionTitle=="Armed · no active navigation goal" && !r.canMove)
  assert(r.exploreTitle=="Exploration requested")
  r.receive(["op":"publish","topic":"/navigate_to_pose/_action/status","msg":["status_list":[["status":2,"goal_info":["stamp":["sec":1,"nanosec":0],"goal_id":["uuid":[1]]]]]]])
  assert(r.missionTitle=="Exploring · navigation goal active" && r.exploreTitle=="Exploring" && !r.canMove)
  guardState("FAULT")
  assert(r.missionTitle=="Stopped · sensor fault" && !r.explorationActive && !r.goalActive && !r.explorationRequested)
  assert(r.exploreTitle=="Resume after fault")
  r.guardReason="Base voltage below 9 V"
  assert(r.missionTitle=="Stopped · low battery")
  guardState("DISARMED",charging:true)
  assert(r.missionTitle=="Stopped · charging hold" && !r.canMove)
  r.connected=false
  assert(r.missionTitle=="Disconnected" && !r.canMove)
  let feed=CameraFeed()
  assert(feed.paused)
  feed.connect(host:"127.0.0.1",mode:"ros")
  assert(feed.paused && feed.message.contains("Preview off"))
  feed.stop();assert(feed.paused && !feed.live)
  assert(CameraFeed.previewSubscription["topic"] as? String == "/rover/preview/image/compressed")
  assert(CameraFeed.previewSubscription["type"] as? String == "sensor_msgs/msg/CompressedImage")
  assert(CameraFeed.previewSubscription["throttle_rate"] as? Int == 1000)
  let raw:[String:Any] = ["width":1,"height":2,"step":4,"encoding":"bgr8","data":Data([0,0,255,0,255,0,0,0]).base64EncodedString()]
  let image=CameraFeed.decodeROS(raw)!
  let bitmap=image.representations.first as! NSBitmapImageRep
  assert(bitmap.colorAt(x:0,y:0)!.redComponent>0.99)
  assert(bitmap.colorAt(x:0,y:1)!.blueComponent>0.99)
  let jpeg=bitmap.representation(using:.jpeg,properties:[.compressionFactor:0.45])!
  assert(CameraFeed.decodeROS(["format":"jpeg","data":jpeg.base64EncodedString()]) != nil)
  assert(CameraFeed.decodeROS(["width":4097,"height":1,"step":3,"encoding":"rgb8","data":"AA=="]) == nil)
  assert(CameraFeed.decodeROS(["width":1,"height":1,"step":2,"encoding":"rgb8","data":"AAAA"]) == nil)
  assert(CameraFeed.decodeROS(["format":"jpeg","data":"not base64"]) == nil)
  r.receive(["op":"publish","topic":"/odom","msg":["header":["frame_id":"odom"],"pose":["pose":["position":["x":1.0,"y":2.0,"z":0.0],"orientation":["x":0.0,"y":0.0,"z":0.0,"w":1.0]]]]])
  assert(r.pose==[1,2,0,0] && r.poseFrame=="odom")
  r.receive(["op":"publish","topic":"/odom","msg":["pose":["pose":["position":["x":1.0]]]]])
  assert(r.pose.isEmpty)
  r.authenticated=true;r.accessoryChecked=Date();r.lightsAvailable=true;r.gimbalAvailable=true;r.controlMode="ros"
  assert(r.canUseLights && !r.canUseGimbal)
  r.controlMode="factory";assert(r.canUseGimbal)
  r.accessoryChecked = .distantPast;assert(!r.canUseLights && !r.canUseGimbal)
  r.loops=7;r.slamID=42;r.explorationRequested=true;r.currentDatabase="previous.db"
  r.mapTransition=true;r.resetMapDisplay()
  r.receive(["op":"publish","topic":"/info","msg":["ref_id":99,"loop_closure_id":1]])
  assert(r.loops==0 && r.slamID==0 && r.seen["/info"]==nil && !r.explorationRequested)
  guardState("DISARMED")
  assert(r.guardMode=="DISARMED")
  r.mapTransition=false
  r.receive(["op":"publish","topic":"/info","msg":["ref_id":1,"loop_closure_id":0]])
  assert(r.slamID==1 && r.loops==0)
  print("PASS: new map clears prior mission display, ignores old map packets during rotation, and preserves guard status")
  print("PASS: BGR camera colors, row stride, invalid frames, labelled pose, and accessory mode/freshness gates")
  print("PASS: offline, disarmed, requested, active goal, fault, charging, and disconnected mission states")
 }
}
