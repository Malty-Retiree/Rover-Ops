import Foundation

final class FakeCobra:CobraTransport {
    var calls:[CobraCommand]=[]
    var wrongIdentity=false
    var offline=false
    var moving=false
    var malformed=false
    func send(host:String,command:CobraCommand) async throws -> Data {
        calls.append(command)
        if offline{throw CobraError.message("Offline")}
        if command == .identity {
            return try JSONSerialization.data(withJSONObject:["mac":wrongIdentity ? "00:00:00:00:00:00":CobraFlex.commissionedMAC,"rssi":-52,"sta_password":"DO_NOT_RETAIN"])
        }
        if command == .stop{return Data("null".utf8)}
        if malformed{return Data("{\"T\":1001,\"v\":true}".utf8)}
        return try JSONSerialization.data(withJSONObject:["T":1001,"v":1205,"M1":moving ? 100:0,"M2":0,"M3":0,"M4":-3,"odl":-160,"odr":-106])
    }
}

@main struct TestCobraFlex {
    @MainActor static func main() async throws {
        if CommandLine.arguments.contains("--live-read-only") {
            let model=CobraFlex();model.host="192.168.1.173"
            await model.refresh()
            guard model.fresh(),let s=model.sample else{throw CobraError.message(model.message)}
            print("PASS live read only: verified controller; voltage \(s.voltage); wheels \(s.wheels); primary compute unassigned")
            return
        }
        let fake=FakeCobra(), model=CobraFlex(transport:FakeCobra())
        let robot=CobraFlex(transport:fake);robot.host="192.168.1.173"
        assert(fake.calls.isEmpty)
        await robot.refresh()
        assert(fake.calls == [.identity,.feedback])
        assert(robot.fresh() && robot.sample?.voltage==12.05 && robot.sample?.wheels.last == -0.3)
        assert(!robot.fresh(at:Date().addingTimeInterval(7)))
        assert(!robot.history.joined().contains("DO_NOT_RETAIN"))
        robot.host="192.168.1.174";assert(!robot.fresh());robot.host="192.168.1.173"
        fake.wrongIdentity=true;fake.calls=[]
        await robot.refresh();assert(!robot.fresh() && fake.calls == [.identity])
        await robot.stop();assert(!fake.calls.contains(.stop) && robot.stopMessage.contains("unconfirmed"))
        fake.wrongIdentity=false;fake.calls=[]
        await robot.stop()
        assert(fake.calls == [.identity,.stop,.feedback,.feedback,.feedback])
        assert(robot.stopMessage.contains("wheels report near zero"))
        fake.moving=true;await robot.stop();assert(robot.stopMessage.contains("not confirmed rest"))
        fake.offline=true;await robot.refresh();assert(!robot.fresh())
        fake.offline=false;fake.malformed=true;await robot.refresh();assert(!robot.fresh())
        for host in ["localhost","example.com","192.168.1.1/evil","127.0.0.1","8.8.8.8","192.168.1.999","192.168.1.1:80"]{assert(!CobraHTTP.validHost(host))}
        for host in ["192.168.1.173","10.0.0.2","172.16.0.2"]{assert(CobraHTTP.validHost(host))}
        assert(CobraCommand.stop.payload == ["T":1,"L":0,"R":0])
        assert(model.sample == nil)
        print("PASS: read-only polling, identity mismatch, malformed/offline data, expiry, host changes, stop confirmation and command boundaries")
    }
}
