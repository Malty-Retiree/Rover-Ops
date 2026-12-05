import Foundation
import AppKit

@main struct TestReviewWorkflow {
 @MainActor static func wait(_ store:MapReviewStore) async throws {
  let deadline=Date().addingTimeInterval(120)
  while store.busy && Date()<deadline {try await Task.sleep(nanoseconds:200_000_000)}
  precondition(!store.busy,"Review did not finish within two minutes")
 }
 @MainActor static func main() async throws {
  precondition(CommandLine.arguments.count==3,"Pass source database and viewer template")
  let source=URL(fileURLWithPath:CommandLine.arguments[1]),template=URL(fileURLWithPath:CommandLine.arguments[2])
  let before=try source.resourceValues(forKeys:[.fileSizeKey,.contentModificationDateKey])
  let root=FileManager.default.temporaryDirectory.appendingPathComponent("rover-review-workflow-"+UUID().uuidString,isDirectory:true)
  defer{try? FileManager.default.removeItem(at:root)}
  let first=MapReviewStore(root:root,template:template,processorApp:URL(fileURLWithPath:"/missing/RTABMap.app"))
  first.enqueueImport(source);try await wait(first)
  precondition(first.records.count==1 && first.records[0].stage=="failed")
  let saved=first.records[0]
  precondition(FileManager.default.fileExists(atPath:first.folder(saved.id).appendingPathComponent("map.db").path),"Verified database must survive processing failure")
  let retry=MapReviewStore(root:root,template:template,processorApp:URL(fileURLWithPath:"/Applications/RTABMap.app"))
  retry.retry(retry.records[0],connection:SSH(host:"no-rover.invalid",user:"offline"))
  try await wait(retry)
  let result=retry.records[0]
  guard result.stage=="ready",let stats=result.stats else{fatalError("Review failed: "+result.detail)}
  precondition(stats.points>1_000_000 && stats.displayPoints<=500000 && stats.observedArea>40 && stats.poses>400)
  for name in ["map.db","review.html","ground.svg","map_cloud.ply","map.pgm","map.yaml","map_poses.txt"] {precondition(FileManager.default.fileExists(atPath:retry.folder(result.id).appendingPathComponent(name).path),name+" missing")}
  precondition(!FileManager.default.fileExists(atPath:retry.folder(result.id).appendingPathComponent("processing.db").path))
  let reopened=MapReviewStore(root:root,template:template)
  precondition(reopened.records[0].stage=="ready" && reopened.records[0].stats?.points==stats.points)
  let after=try source.resourceValues(forKeys:[.fileSizeKey,.contentModificationDateKey])
  precondition(before.fileSize==after.fileSize && before.contentModificationDate==after.contentModificationDate)
  print("PASS: verified local import survives missing processor; offline retry exports real saved run; library reopens ready; source unchanged")
  print("Real review: \(stats.points) points, \(stats.displayPoints) displayed, \(stats.observedArea) m², \(stats.poses) optimized poses")
 }
}
