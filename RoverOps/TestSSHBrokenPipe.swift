import Foundation
import Darwin

@main struct TestSSHBrokenPipe {
 static func main()throws {
  // Keep the default signal disposition: this test must fail with SIGPIPE if
  // writeScript stops applying per-descriptor protection.
  signal(SIGPIPE,SIG_DFL)
  let disconnected=Pipe()
  try disconnected.fileHandleForReading.close()
  var failed=false
  do{try SSH.writeScript(Data(repeating:65,count:1024*1024),to:disconnected.fileHandleForWriting)}catch{failed=true}
  precondition(failed,"Closed reader must report an error")
  try disconnected.fileHandleForWriting.close()
  let pipe=Pipe(),child=Process()
  child.executableURL=URL(fileURLWithPath:"/bin/sh")
  child.arguments=["-c","dd bs=1024 count=1 of=/dev/null 2>/dev/null; exit 42"]
  child.standardInput=pipe;child.standardOutput=FileHandle.nullDevice;child.standardError=FileHandle.nullDevice
  try child.run()
  failed=false
  do{try SSH.writeScript(Data(repeating:66,count:8*1024*1024),to:pipe.fileHandleForWriting)}catch{failed=true}
  try pipe.fileHandleForWriting.close();child.waitUntilExit()
  precondition(failed && child.terminationStatus==42)
  print("PASS: closed and early-exiting SSH input readers return errors without terminating the app")
 }
}
