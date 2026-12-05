import Foundation
import SQLite3

@main struct TestCompletedDownload {
 @MainActor static func main() async throws {
  let root=FileManager.default.temporaryDirectory.appendingPathComponent("rover-completed-"+UUID().uuidString)
  try FileManager.default.createDirectory(at:root,withIntermediateDirectories:true)
  defer{try? FileManager.default.removeItem(at:root)}
  let id=UUID(),folder=root.appendingPathComponent(id.uuidString)
  try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
  let partial=folder.appendingPathComponent("download.partial")
  var db:OpaquePointer?
  precondition(sqlite3_open(partial.path,&db)==SQLITE_OK)
  precondition(sqlite3_exec(db,"CREATE TABLE Node(id INTEGER);CREATE TABLE Data(id INTEGER);CREATE TABLE Link(id INTEGER);INSERT INTO Node VALUES(1);INSERT INTO Data VALUES(1);",nil,nil,nil)==SQLITE_OK)
  sqlite3_close(db)
  let bytes=try ReviewEngine.fileSize(partial)
  let record=MapReviewRecord(id:id,created:Date(),title:"Completed download",sourceName:"map.db",host:"offline.invalid",user:"offline",remoteDatabase:"/home/ws/ugv_ws/test.db",bytes:bytes,stage:"failed",detail:"Interrupted verification")
  try JSONEncoder().encode([record]).write(to:root.appendingPathComponent("library.json"))
  let store=MapReviewStore(root:root,template:URL(fileURLWithPath:"/missing/template"),processorApp:URL(fileURLWithPath:"/missing/RTABMap.app"))
  store.retry(store.records[0],connection:SSH(host:"offline.invalid",user:"offline"))
  let deadline=Date().addingTimeInterval(30)
  while store.busy && Date()<deadline {try await Task.sleep(nanoseconds:100_000_000)}
  precondition(!store.busy)
  precondition(FileManager.default.fileExists(atPath:folder.appendingPathComponent("map.db").path),"Complete partial must be verified and promoted without SSH")
  precondition(!FileManager.default.fileExists(atPath:partial.path))
  precondition(store.records[0].detail.contains("Choose the RTAB-Map application"),store.records[0].detail)
  print("PASS: completed download recovered offline; processing failure preserves verified map")
 }
}
