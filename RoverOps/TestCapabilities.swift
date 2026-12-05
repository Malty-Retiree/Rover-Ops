import Foundation
@main struct TestCapabilities {
 @MainActor static func main(){
    let model=RoverCapabilities();let connection=SSH(host:"100.118.151.26",user:"ws")
    model.bind(connection.account)
    let sample:[String:Any]=["audio":["available":true,"state":"Listening","totals":["received":3,"sent":1],"queue_depth":0,"last_rx_age":10,"recent_messages":[["id":"one","text":"name that tune","direction":"RX","status":"received","updated_at":Date().timeIntervalSince1970]]],"mesh":["connected":true,"temperature":21.8,"humidity":55.7,"environment_age":30,"position_age":30,"satellites":5]]
    model.apply(sample);model.draft="hello"
    assert(model.received==3 && model.sent==1 && model.messages.first?.text=="name that tune")
    assert(model.canSend(connection:connection,authenticated:true))
    assert(!model.canSend(connection:connection,authenticated:false))
    assert(!model.canSend(connection:SSH(host:"other",user:"ws"),authenticated:true))
    model.draft=String(repeating:"é",count:61);assert(!model.validDraft)
    model.draft="  \n";assert(!model.validDraft)
    model.draft="hello";model.checked=Date(timeIntervalSinceNow:-16)
    assert(!model.canSend(connection:connection,authenticated:true));assert(model.reading("temperature")=="—")
    model.apply(sample);model.metrics["environment_age"]=121;assert(model.reading("temperature")=="—")
    model.metrics["environment_age"]=30;assert(model.reading("temperature") != "—")
    model.bind("ws@other");assert(!model.available && model.messages.isEmpty && model.metrics.isEmpty)
    assert(AudioMessage(["text":"incomplete"])==nil)
    model.poll(connection:connection,authenticated:true,force:true,missionBusy:true)
    assert(!model.refreshing)
    print("PASS: audio send gates, UTF-8 bounds, sensor expiry, account changes and message parsing")
 }
}
