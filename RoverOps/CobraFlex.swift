import Foundation
import Combine

enum CobraCommand: Equatable {
    case identity, feedback, stop
    var payload: [String:Int] {
        switch self {
        case .identity: return ["T":405]
        case .feedback: return ["T":130]
        case .stop: return ["T":1,"L":0,"R":0]
        }
    }
}

struct CobraSample {
    let voltage: Double
    let wheels: [Double]
    let left, right: Double
    init(_ data: Data) throws {
        guard let d = try JSONSerialization.jsonObject(with:data) as? [String:Any],
              Self.number(d["T"]) == 1001,
              let v = Self.number(d["v"]), (0...6000).contains(v),
              let l = Self.number(d["odl"]), let r = Self.number(d["odr"]) else {
            throw CobraError.message("Incomplete controller feedback.")
        }
        let values = (1...4).compactMap { Self.number(d["M\($0)"]) }
        guard values.count == 4, values.allSatisfy({abs($0)<=1800}) else {
            throw CobraError.message("Invalid wheel feedback.")
        }
        voltage=v/100; wheels=values.map{$0/10}; left=l; right=r
    }
    static func number(_ value: Any?) -> Double? {
        guard let n=value as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(), n.doubleValue.isFinite else{return nil}
        return n.doubleValue
    }
    var wheelsAtRest: Bool { wheels.allSatisfy {abs($0)<=0.5} }
}

import CoreFoundation
enum CobraError: LocalizedError {
    case message(String)
    var errorDescription: String? {if case let .message(s)=self{return s};return nil}
}
protocol CobraTransport {
    func send(host:String, command:CobraCommand) async throws -> Data
}
final class CobraHTTP: NSObject, CobraTransport, URLSessionTaskDelegate, @unchecked Sendable {
    // A redirect must never send a controller command to another host.
    func urlSession(_ session:URLSession, task:URLSessionTask, willPerformHTTPRedirection response:HTTPURLResponse,
                    newRequest request:URLRequest, completionHandler:@escaping (URLRequest?)->Void) {completionHandler(nil)}
    static func validHost(_ host:String)->Bool {
        let parts=host.split(separator:".",omittingEmptySubsequences:false)
        guard parts.count==4, parts.allSatisfy({!$0.isEmpty && $0.allSatisfy({$0.isASCII && $0.isNumber})}),
              parts.allSatisfy({Int($0).map{(0...255).contains($0)} ?? false}) else{return false}
        let octets=parts.map{Int($0)!}
        return octets[0]==10 || (octets[0]==192 && octets[1]==168) || (octets[0]==172 && (16...31).contains(octets[1]))
    }
    func send(host:String,command:CobraCommand) async throws -> Data {
        guard Self.validHost(host) else {throw CobraError.message("Enter a local IPv4 address, such as 192.168.1.173.")}
        var url=URLComponents();url.scheme="http";url.host=host;url.path="/js"
        let json=try JSONSerialization.data(withJSONObject:command.payload,options:.sortedKeys)
        url.queryItems=[URLQueryItem(name:"json",value:String(decoding:json,as:UTF8.self))]
        var request=URLRequest(url:url.url!);request.timeoutInterval=3;request.cachePolicy = .reloadIgnoringLocalCacheData
        let config=URLSessionConfiguration.ephemeral;config.timeoutIntervalForResource=4
        let session=URLSession(configuration:config,delegate:self,delegateQueue:nil)
        defer{session.invalidateAndCancel()}
        let (data,response)=try await session.data(for:request)
        guard (response as? HTTPURLResponse)?.statusCode==200, data.count<=65536 else {
            throw CobraError.message("Controller returned an invalid HTTP response.")
        }
        return data
    }
}

@MainActor final class CobraFlex: ObservableObject {
    nonisolated static let commissionedMAC="D8:3B:DA:4D:66:54"
    @Published var selectedInFleet=false
    @Published var host=UserDefaults.standard.string(forKey:"cobraHost") ?? "192.168.1.173"
    @Published private(set) var sample:CobraSample?
    @Published private(set) var checked:Date?
    @Published private(set) var message="Select Refresh to read the stock controller."
    @Published private(set) var stopMessage="No Stop requested in this session."
    @Published private(set) var reading=false
    @Published private(set) var stopping=false
    @Published private(set) var verified=false
    @Published private(set) var signal:Double?
    @Published private(set) var history:[String]=[]
    private let transport:any CobraTransport
    private var boundHost=""
    private var revision=0
    init(transport:any CobraTransport=CobraHTTP()){self.transport=transport}
    func fresh(at now:Date=Date())->Bool {verified && boundHost==host && checked.map{now.timeIntervalSince($0)<6} == true}
    private func event(_ text:String){history.insert(Date().formatted(date:.omitted,time:.standard)+" · "+text,at:0);history=Array(history.prefix(100))}
    private func identity(host:String) async throws -> Double? {
        let data=try await transport.send(host:host,command:.identity)
        guard let d=try JSONSerialization.jsonObject(with:data) as? [String:Any],
              (d["mac"] as? String)?.uppercased()==Self.commissionedMAC else {
            throw CobraError.message("Controller identity does not match the commissioned CobraFlex. Check its address.")
        }
        // Wi-Fi responses contain credentials. Retain only the signal strength.
        return CobraSample.number(d["rssi"])
    }
    func refresh() async {
        guard !reading && !stopping else{return}
        reading=true;defer{reading=false}
        let address=host, token=revision
        do {
            let strength=try await identity(host:address)
            let result=try CobraSample(await transport.send(host:address,command:.feedback))
            guard address==host,token==revision else{return}
            let reconnect = !verified || boundHost != address
            sample=result;checked=Date();boundHost=address;verified=true;signal=strength
            UserDefaults.standard.set(address,forKey:"cobraHost")
            message="Controller responding · identity verified"
            if reconnect{event("Connected to CobraFlex at "+address)}
        }catch{
            guard address==host,token==revision else{return}
            if verified{event("Connection lost: "+error.localizedDescription)}
            verified=false;message=error.localizedDescription
        }
    }
    func stop() async {
        guard !stopping else{return}
        stopping=true;revision+=1;defer{stopping=false}
        let address=host
        stopMessage="Sending Stop to CobraFlex…"
        event("Operator requested CobraFlex Stop")
        do {
            _ = try await identity(host:address)
            _ = try await transport.send(host:address,command:.stop)
            var resting=0
            for _ in 0..<5 {
                try await Task.sleep(nanoseconds:200_000_000)
                let result=try CobraSample(await transport.send(host:address,command:.feedback))
                guard address==host else{throw CobraError.message("Address changed during Stop; check the original robot.")}
                sample=result;checked=Date();boundHost=address;verified=true
                resting=result.wheelsAtRest ? resting+1:0
                if resting>=3{break}
            }
            stopMessage=resting>=3 ? "Stop sent · wheels report near zero (within ±0.5 rpm).":"Stop sent · wheel feedback has not confirmed rest."
            event(stopMessage)
        }catch{verified=false;stopMessage="Stop unconfirmed: "+error.localizedDescription;event(stopMessage)}
    }
}
