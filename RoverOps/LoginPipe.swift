import Foundation
import Darwin

/// One SSH request's password channel. The secret travels through a private local
/// socket, never through arguments, environment variables, logs or a disk file.
final class LoginPipe: @unchecked Sendable {
    let directory:URL
    let path:String
    private let descriptor:Int32
    private var secret:Data
    private let queue=DispatchQueue(label:"roverops.login-pipe")
    private let lock=NSLock()
    private var stopped=false
    init(password:String) throws {
        guard !password.isEmpty,!password.contains("\n"),!password.contains("\r"),!password.contains("\0") else{throw failure("Enter a single-line rover SSH password.")}
        directory=FileManager.default.temporaryDirectory.appendingPathComponent("rl-"+String(UUID().uuidString.replacingOccurrences(of:"-",with:"").prefix(16)))
        path=directory.appendingPathComponent("socket").path
        secret=Data((password+"\n").utf8)
        try FileManager.default.createDirectory(at:directory,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        descriptor=Darwin.socket(AF_UNIX,SOCK_STREAM,0)
        guard descriptor>=0 else{try? FileManager.default.removeItem(at:directory);throw failure("Could not prepare the rover login channel.")}
        var address=sockaddr_un();address.sun_family=sa_family_t(AF_UNIX)
        let bytes=Array(path.utf8CString)
        guard bytes.count<=MemoryLayout.size(ofValue:address.sun_path) else{Darwin.close(descriptor);try? FileManager.default.removeItem(at:directory);throw failure("Rover login channel path is too long.")}
        withUnsafeMutableBytes(of:&address.sun_path){raw in raw.copyBytes(from:bytes.map{UInt8(bitPattern:$0)})}
        let length=socklen_t(MemoryLayout<sockaddr_un>.size)
        address.sun_len=UInt8(length)
        let bound=withUnsafePointer(to:&address){pointer in pointer.withMemoryRebound(to:sockaddr.self,capacity:1){Darwin.bind(descriptor,$0,length)}}
        guard bound==0,Darwin.listen(descriptor,4)==0 else{Darwin.close(descriptor);try? FileManager.default.removeItem(at:directory);throw failure("Could not open the private rover login channel.")}
        Darwin.chmod(path,0o600)
        queue.async{[weak self] in self?.serve()}
    }
    private func serve(){
        while true {
            let client=Darwin.accept(descriptor,nil,nil)
            if client<0{return}
            defer{Darwin.close(client)}
            var uid:uid_t=0,gid:gid_t=0
            guard getpeereid(client,&uid,&gid)==0,uid==geteuid() else{continue}
            var noSignal:Int32=1
            _=setsockopt(client,SOL_SOCKET,SO_NOSIGPIPE,&noSignal,socklen_t(MemoryLayout<Int32>.size))
            lock.lock();let data=stopped ? Data():secret;lock.unlock()
            data.withUnsafeBytes{buffer in
                guard let base=buffer.baseAddress else{return}
                var sent=0
                while sent<buffer.count {let count=Darwin.write(client,base.advanced(by:sent),buffer.count-sent);if count<=0{break};sent+=count}
            }
        }
    }
    func close(){
        lock.lock();if stopped{lock.unlock();return};stopped=true;secret.resetBytes(in:0..<secret.count);secret.removeAll();lock.unlock()
        Darwin.shutdown(descriptor,SHUT_RDWR);Darwin.close(descriptor)
        try? FileManager.default.removeItem(at:directory)
    }
}
