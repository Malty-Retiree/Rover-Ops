import Foundation
import Darwin
@main struct TestLogin {
    static func main() throws {
        let fixture="fixture-only-not-a-credential"
        let channel=try LoginPipe(password:fixture)
        let directory=channel.directory
        defer{channel.close()}
        let permissions=try FileManager.default.attributesOfItem(atPath:directory.path)[.posixPermissions] as! NSNumber
        assert(permissions.intValue & 0o777 == 0o700)
        let process=Process();process.executableURL=URL(fileURLWithPath:"/bin/sh")
        process.arguments=[CommandLine.arguments[1],"Password:"]
        process.environment=["PATH":"/usr/bin:/bin","ROVER_AUTH_SOCKET":channel.path]
        let input=Pipe(),output=Pipe();process.standardInput=input;process.standardOutput=output
        try process.run();try input.fileHandleForWriting.close()
        let reply=output.fileHandleForReading.readDataToEndOfFile();process.waitUntilExit()
        assert(process.terminationStatus==0 && reply==Data((fixture+"\n").utf8))
        channel.close();assert(!FileManager.default.fileExists(atPath:directory.path))
        do{_ = try LoginPipe(password:"invalid\nvalue");assert(false)}catch{}
        print("PASS: private session login transfer, directory permissions, cleanup, and invalid input rejection; no Keychain access")
    }
}
