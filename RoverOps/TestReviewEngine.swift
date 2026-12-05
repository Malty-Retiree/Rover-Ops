import Foundation
import SQLite3

@main struct TestReviewEngine {
 static func expectFailure(_ body:()throws->Void){do{try body();fatalError("Expected a failure")}catch{}}
 static func sql(_ url:URL,_ commands:String){var db:OpaquePointer?;precondition(sqlite3_open(url.path,&db)==SQLITE_OK);defer{sqlite3_close(db)};precondition(sqlite3_exec(db,commands,nil,nil,nil)==SQLITE_OK)}
 static func main()throws {
  let root=FileManager.default.temporaryDirectory.appendingPathComponent("rover-review-test-"+UUID().uuidString,isDirectory:true)
  try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true);defer{try? FileManager.default.removeItem(at:root)}
  let database=root.appendingPathComponent("valid.db")
  sql(database,"CREATE TABLE Node(id INTEGER);CREATE TABLE Data(id INTEGER);CREATE TABLE Link(id INTEGER);INSERT INTO Node VALUES(1);INSERT INTO Data VALUES(1);")
  try ReviewEngine.verifyDatabase(database)
  // Match the progress meter: cache an early size, grow the same URL, then verify.
  let cachedSize=try database.resourceValues(forKeys:[.fileSizeKey]).fileSize!
  sql(database,"CREATE TABLE Growth(payload BLOB);INSERT INTO Growth VALUES(zeroblob(32768));")
  let currentSize=try ReviewEngine.fileSize(database)
  precondition(currentSize>Int64(cachedSize))
  try ReviewEngine.verifyDatabase(database,expectedBytes:currentSize)
  expectFailure{try ReviewEngine.verifyDatabase(database,expectedBytes:Int64(cachedSize))}
  expectFailure{try ReviewEngine.verifyDatabase(database,expectedBytes:1)}
  let arbitrary=root.appendingPathComponent("other.db");sql(arbitrary,"CREATE TABLE Other(id INTEGER);")
  expectFailure{try ReviewEngine.verifyDatabase(arbitrary)}
  let corrupt=root.appendingPathComponent("corrupt.db");try Data(repeating:17,count:512).write(to:corrupt)
  expectFailure{try ReviewEngine.verifyDatabase(corrupt)}
  let control=ReviewProcessControl();control.cancel();expectFailure{try control.check()}
  expectFailure{_ = try ReviewEngine.processor(in:root)}
  var cloud=Data("ply\nformat binary_little_endian 1.0\nelement vertex 3\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n".utf8)
  for (index,point) in [[Float(0),0,0],[1,0,1],[0,2,Float.nan]].enumerated(){for var value in point{withUnsafeBytes(of:&value){cloud.append(contentsOf:$0)}};cloud.append(contentsOf:[UInt8(index*80),100,200])}
  try cloud.write(to:root.appendingPathComponent("map_cloud.ply"))
  var pgm=Data("P5\n# measured test cells\n3 2\n255\n".utf8);pgm.append(contentsOf:[205,0,254,254,0,205]);try pgm.write(to:root.appendingPathComponent("map.pgm"))
  try "image: map.pgm\nresolution: 0.05\norigin: [0, 0, 0]\n".write(to:root.appendingPathComponent("map.yaml"),atomically:true,encoding:.utf8)
  try "# timestamp x y z qx qy qz qw id\n0 0 0 0 0 0 0 1 1\n1 0.05 0.05 0 0 0 0 1 2\n".write(to:root.appendingPathComponent("map_poses.txt"),atomically:true,encoding:.utf8)
  let template=root.appendingPathComponent("template.html");try "__POINT_DATA__ __RADIUS__ __DISPLAY_POINTS__".write(to:template,atomically:true,encoding:.utf8)
  let stats=try ReviewEngine.buildViewer(folder:root,template:template)
  precondition(stats.points==3 && stats.displayPoints==2 && abs(stats.observedArea-0.01)<0.000001 && stats.poses==2)
  let viewer=try String(contentsOf:root.appendingPathComponent("review.html"),encoding:.utf8)
  precondition(!viewer.contains("__POINT_DATA__") && !viewer.contains("nan"))
  try Data(cloud.dropLast(8)).write(to:root.appendingPathComponent("map_cloud.ply"))
  expectFailure{_ = try ReviewEngine.buildViewer(folder:root,template:template)}
  try cloud.write(to:root.appendingPathComponent("map_cloud.ply"))
  try Data(pgm.dropLast()).write(to:root.appendingPathComponent("map.pgm"))
  expectFailure{_ = try ReviewEngine.buildViewer(folder:root,template:template)}
  print("PASS: database integrity/schema/length, cancellation, finite cloud samples, measured ground area/route, and truncated exports")
 }
}
