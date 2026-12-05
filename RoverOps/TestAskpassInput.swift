import Foundation
import Darwin
@main struct TestAskpassInput {
 static func main() throws {
  var failures=0
  for _ in 0..<12 {
   let fixture="fixture-only-not-a-credential"
   let channel=try LoginPipe(password:fixture)
   let input=Pipe(),output=Pipe(),errors=Pipe()
   let inspection=FileHandle(fileDescriptor:dup(input.fileHandleForReading.fileDescriptor),closeOnDealloc:true)
   // The real SSH process has an unread remote Python script on stdin.
   let payload=Data(repeating:65,count:4096)
   try input.fileHandleForWriting.write(contentsOf:payload)
   let p=Process();p.executableURL=URL(fileURLWithPath:"/bin/sh");p.arguments=[CommandLine.arguments[1],"test@localhost's password:"]
   p.environment=["PATH":"/usr/bin:/bin","ROVER_AUTH_SOCKET":channel.path]
   p.standardInput=input;p.standardOutput=output;p.standardError=errors
   try p.run()
   DispatchQueue.global().asyncAfter(deadline:.now()+3){if p.isRunning{p.terminate()}}
   let reply=output.fileHandleForReading.readDataToEndOfFile();p.waitUntilExit()
   // The helper must neither consume stdin nor exit nonzero: OpenSSH discards
   // the returned password when its helper fails.
   input.fileHandleForWriting.closeFile()
   let remaining=try inspection.readToEnd() ?? Data()
   if p.terminationStatus != 0 || reply != Data((fixture+"\n").utf8) || remaining != payload {failures+=1}
   channel.close()
  }
  print("Inherited-stdin handoff failures: \(failures) of 12")
  if failures != 0 {exit(1)}
 }
}
