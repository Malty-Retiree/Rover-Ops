import Foundation
import SQLite3

func reviewError(_ message:String)->NSError {NSError(domain:"RoverOps.MapReview",code:1,userInfo:[NSLocalizedDescriptionKey:message])}

/// Cancellation touches only local export/download processes, never robot control.
final class ReviewProcessControl: @unchecked Sendable {
    private let lock=NSLock()
    private var process:Process?
    private var stopped=false
    var cancelled:Bool {lock.lock();defer{lock.unlock()};return stopped}
    func attach(_ process:Process){lock.lock();self.process=process;let stop=stopped;lock.unlock();if stop && process.isRunning{process.terminate()}}
    func detach(){lock.lock();process=nil;lock.unlock()}
    func cancel(){lock.lock();stopped=true;let p=process;lock.unlock();if let p,p.isRunning{p.terminate()}}
    func check()throws {if cancelled{throw reviewError("Review preparation cancelled. Your saved map is preserved.")}}
}

struct ReviewStats:Codable,Sendable {
    var points:Int
    var displayPoints:Int
    var observedArea:Double
    var resolution:Double
    var poses:Int
}

struct ReviewEngine {
    // URL resource values may cache the size sampled while a download was growing.
    // Read current filesystem attributes for progress, verification and disk budgeting.
    static func fileSize(_ url:URL)throws->Int64 {
        guard let size=try FileManager.default.attributesOfItem(atPath:url.path)[.size] as? NSNumber else{throw reviewError("Cannot read the map file size.")}
        return size.int64Value
    }
    static func verifyDatabase(_ url:URL,expectedBytes:Int64?=nil)throws {
        let size=try fileSize(url)
        if let expectedBytes,expectedBytes>0,Int64(size) != expectedBytes {throw reviewError("Map download is incomplete (received \(size) of \(expectedBytes) bytes). Retry the download; the saved rover map is preserved.")}
        guard size>=100 else{throw reviewError("The map file is empty or incomplete.")}
        var db:OpaquePointer?
        guard sqlite3_open_v2(url.path,&db,SQLITE_OPEN_READONLY,nil)==SQLITE_OK else{if let db{sqlite3_close(db)};throw reviewError("Cannot open this map database.")}
        defer{sqlite3_close(db)}
        var statement:OpaquePointer?
        guard sqlite3_prepare_v2(db,"PRAGMA quick_check",-1,&statement,nil)==SQLITE_OK else{throw reviewError("Cannot verify this map database.")}
        defer{sqlite3_finalize(statement)}
        guard sqlite3_step(statement)==SQLITE_ROW,let text=sqlite3_column_text(statement,0),String(cString:text)=="ok",sqlite3_step(statement)==SQLITE_DONE else{throw reviewError("Map database integrity check failed. Keep the original and retry the download.")}
        for table in ["Node","Data","Link"] {
            var query:OpaquePointer?
            guard sqlite3_prepare_v2(db,"SELECT count(*) FROM \(table)",-1,&query,nil)==SQLITE_OK else{sqlite3_finalize(query);throw reviewError("This is not a supported RTAB-Map database.")}
            defer{sqlite3_finalize(query)}
            guard sqlite3_step(query)==SQLITE_ROW,(table=="Link" || sqlite3_column_int64(query,0)>0) else{throw reviewError("This map contains no recorded sensor data.")}
        }
    }

    static func processor(in app:URL)throws->URL {
        let tool=app.appendingPathComponent("Contents/bin/rtabmap-export")
        guard app.pathExtension.lowercased()=="app",FileManager.default.isExecutableFile(atPath:tool.path),FileManager.default.fileExists(atPath:app.appendingPathComponent("Contents/Frameworks").path) else{throw reviewError("Choose the RTAB-Map application containing its map export tools.")}
        return tool
    }

    static func prepare(database:URL,folder:URL,processorApp:URL,template:URL,control:ReviewProcessControl)throws->ReviewStats {
        try control.check()
        let exporter=try processor(in:processorApp)
        let size=try fileSize(database)
        let free=(try FileManager.default.attributesOfFileSystem(forPath:folder.path)[.systemFreeSize] as? NSNumber)?.int64Value ?? 0
        guard free>Int64(size)+256_000_000 else{throw reviewError("Not enough free space to prepare the 3D review. Your saved local map is preserved.")}
        let working=folder.appendingPathComponent("processing.db")
        if FileManager.default.fileExists(atPath:working.path){try FileManager.default.removeItem(at:working)}
        try FileManager.default.copyItem(at:database,to:working)
        defer{try? FileManager.default.removeItem(at:working)}
        let log=folder.appendingPathComponent("processing.log")
        FileManager.default.createFile(atPath:log.path,contents:nil)
        let output=try FileHandle(forWritingTo:log);defer{try? output.close()}
        let p=Process();p.executableURL=exporter
        p.arguments=["--cloud","--map","--poses","--Optimizer/Strategy","1","--voxel","0.03","--decimation","4","--max_range","4","--threads","2","--output","map","--output_dir",folder.path,working.path]
        var environment=ProcessInfo.processInfo.environment
        let frameworks=processorApp.appendingPathComponent("Contents/Frameworks").path
        environment["DYLD_LIBRARY_PATH"]=frameworks;environment["DYLD_FRAMEWORK_PATH"]=frameworks
        p.environment=environment;p.standardInput=FileHandle.nullDevice;p.standardOutput=output;p.standardError=output
        try control.check();try p.run();control.attach(p);defer{control.detach()};p.waitUntilExit();try control.check()
        guard p.terminationStatus==0 else{throw reviewError("3D map preparation failed. Your local database is safe. Retry or choose a compatible RTAB-Map app. Processing details are available in the review folder.")}
        let stats=try buildViewer(folder:folder,template:template)
        try control.check()
        return stats
    }

    private struct VertexProperty {var name:String;var type:String;var offset:Int}
    static func buildViewer(folder:URL,template:URL)throws->ReviewStats {
        let ply=try Data(contentsOf:folder.appendingPathComponent("map_cloud.ply"),options:.mappedIfSafe)
        guard let end=ply.range(of:Data("end_header\n".utf8),in:0..<min(ply.count,65536)),let header=String(data:ply[..<end.upperBound],encoding:.ascii),header.contains("format binary_little_endian 1.0") else{throw reviewError("The exported point cloud has an unsupported format.")}
        var count=0,properties:[VertexProperty]=[],stride=0,inVertex=false
        let sizes=["float":4,"float32":4,"double":8,"float64":8,"uchar":1,"uint8":1,"char":1,"int8":1,"short":2,"ushort":2,"int":4,"uint":4]
        for line in header.split(separator:"\n") {
            let fields=line.split(separator:" ").map(String.init)
            if fields.count==3,fields[0]=="element" {inVertex=fields[1]=="vertex";if inVertex{count=Int(fields[2]) ?? 0}}
            if inVertex,fields.first=="property" {
                guard fields.count==3,let width=sizes[fields[1]] else{throw reviewError("Point cloud properties are unsupported.")}
                properties.append(VertexProperty(name:fields[2],type:fields[1],offset:stride));stride+=width
            }
        }
        guard count>0,count<=100_000_000,stride>0,count<=(ply.count-end.upperBound)/stride else{throw reviewError("The exported point cloud is empty or incomplete.")}
        var byName:[String:VertexProperty]=[:]
        for property in properties {guard byName[property.name]==nil else{throw reviewError("The point cloud has duplicate properties.")};byName[property.name]=property}
        guard let x=byName["x"],let y=byName["y"],let z=byName["z"],[x,y,z].allSatisfy({["float","float32"].contains($0.type)}),let red=byName["red"],let green=byName["green"],let blue=byName["blue"],[red,green,blue].allSatisfy({["uchar","uint8"].contains($0.type)}) else{throw reviewError("The point cloud has no supported colored XYZ data.")}
        let step=max(1,Int(ceil(Double(count)/500000)))
        var vertices:[[Float]]=[];vertices.reserveCapacity(min(count,500000))
        ply.withUnsafeBytes{(bytes:UnsafeRawBufferPointer) in
            for index in Swift.stride(from:0,to:count,by:step){
                let start=end.upperBound+index*stride
                let xyz=[x,y,z].map{Float(bitPattern:UInt32(littleEndian:bytes.loadUnaligned(fromByteOffset:start+$0.offset,as:UInt32.self)))}
                if xyz.allSatisfy({$0.isFinite}){vertices.append(xyz+[red,green,blue].map{Float(bytes[start+$0.offset])/255})}
            }
        }
        guard !vertices.isEmpty else{throw reviewError("The point cloud contains no finite points.")}
        var lower:[Float]=[],upper:[Float]=[]
        for axis in 0..<3 {let values=vertices.map{$0[axis]}.sorted();lower.append(values[Int(Double(values.count-1)*0.005)]);upper.append(values[Int(Double(values.count-1)*0.995)])}
        let center=zip(lower,upper).map{($0+$1)/2}
        let radius=max(0.1,zip(lower,upper).map{$1-$0}.max() ?? 1)*0.64
        var packed=Data();packed.reserveCapacity(vertices.count*24)
        for vertex in vertices {for index in 0..<6{var value=(index<3 ? vertex[index]-center[index]:vertex[index]).bitPattern.littleEndian;withUnsafeBytes(of:&value){packed.append(contentsOf:$0)}}}
        let ground=try buildGround(folder:folder)
        var html=try String(contentsOf:template,encoding:.utf8)
        html=html.replacingOccurrences(of:"__POINT_DATA__",with:packed.base64EncodedString()).replacingOccurrences(of:"__RADIUS__",with:String(radius)).replacingOccurrences(of:"__DISPLAY_POINTS__",with:String(vertices.count))
        try html.write(to:folder.appendingPathComponent("review.html"),atomically:true,encoding:.utf8)
        return ReviewStats(points:count,displayPoints:vertices.count,observedArea:ground.area,resolution:ground.resolution,poses:ground.poses)
    }

    static func buildGround(folder:URL)throws->(area:Double,resolution:Double,poses:Int) {
        let bytes=try Data(contentsOf:folder.appendingPathComponent("map.pgm"))
        var offset=0
        func token()throws->String {
            while offset<bytes.count {
                if bytes[offset]==35{while offset<bytes.count && bytes[offset] != 10{offset+=1}}
                else if [9,10,13,32].contains(bytes[offset]){offset+=1}else{break}
            }
            let start=offset
            while offset<bytes.count && ![9,10,13,32].contains(bytes[offset]){offset+=1}
            guard start<offset,let value=String(data:bytes[start..<offset],encoding:.ascii) else{throw reviewError("The ground map header is incomplete.")}
            return value
        }
        guard try token()=="P5",let w=Int(try token()),let h=Int(try token()),w>0,h>0,w<=20000,h<=20000,try token()=="255",offset<bytes.count else{throw reviewError("The ground map format is unsupported.")}
        if bytes[offset]==13 && offset+1<bytes.count && bytes[offset+1]==10 {offset+=2}else{offset+=1}
        guard w*h<=bytes.count-offset else{throw reviewError("The ground map is incomplete.")}
        let pixels=bytes[offset..<(offset+w*h)]
        let yaml=try String(contentsOf:folder.appendingPathComponent("map.yaml"),encoding:.utf8)
        func field(_ name:String)->String? {yaml.split(separator:"\n").first(where:{$0.hasPrefix(name+":")}).map{String($0.dropFirst(name.count+1)).trimmingCharacters(in:.whitespaces)}}
        guard let value=field("resolution"),let resolution=Double(value),resolution.isFinite,resolution>0,let rawOrigin=field("origin"),let origins=rawOrigin.data(using:.utf8),let origin=try JSONSerialization.jsonObject(with:origins) as? [Double],origin.count==3,origin.allSatisfy({$0.isFinite}) else{throw reviewError("The map coordinates are missing or invalid.")}
        var paths:[UInt8:String]=[:]
        for row in 0..<h {
            var column=0
            while column<w {
                let value=pixels[pixels.startIndex+row*w+column];let start=column;column+=1
                while column<w && pixels[pixels.startIndex+row*w+column]==value {column+=1}
                paths[value,default:""] += "M\(start),\(row)h\(column-start)v1h-\(column-start)z"
            }
        }
        let margin=12.0,bottom=28.0
        var svg="<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"-\(margin) -\(margin) \(Double(w)+2*margin) \(Double(h)+margin+bottom)\"><rect x=\"-\(margin)\" y=\"-\(margin)\" width=\"\(Double(w)+2*margin)\" height=\"\(Double(h)+margin+bottom)\" fill=\"#101b27\"/>"
        for (value,path) in paths.sorted(by:{$0.key<$1.key}) {
            let color=value==205 ? "#1d2b38":value==254 ? "#bedfd7":value==0 ? "#f2f6f9":String(format:"#%02x%02x%02x",value,value,value)
            svg += "<path d=\"\(path)\" fill=\"\(color)\"/>"
        }
        let lines=try String(contentsOf:folder.appendingPathComponent("map_poses.txt"),encoding:.utf8).split(separator:"\n").filter{!$0.hasPrefix("#")}
        let points=lines.compactMap{line->(Double,Double)? in
            let values=line.split(whereSeparator:{$0.isWhitespace}).compactMap{Double($0)}
            guard values.count>=4,values[1].isFinite,values[2].isFinite else{return nil}
            let dx=values[1]-origin[0],dy=values[2]-origin[1],yaw=origin[2]
            return ((cos(yaw)*dx+sin(yaw)*dy)/resolution,Double(h)-(-sin(yaw)*dx+cos(yaw)*dy)/resolution)
        }
        if let first=points.first,let last=points.last {
            let path=points.enumerated().map{String(format:"%@%.3f,%.3f",$0.offset==0 ? "M":"L",$0.element.0,$0.element.1)}.joined()
            svg += "<path d=\"\(path)\" fill=\"none\" stroke=\"#956415\" stroke-width=\"0.8\" stroke-linejoin=\"round\"/>"
            for (point,color) in [(first,"#4bdabb"),(last,"#e7ae54")] {svg += "<circle cx=\"\(point.0)\" cy=\"\(point.1)\" r=\"1.7\" fill=\"\(color)\" stroke=\"#102432\" stroke-width=\"0.5\"/>"}
        }
        let metres=max(0.1,pow(10,floor(log10(Double(w)*resolution/4))))
        let length=metres/resolution,y=Double(h)+10
        svg += "<path d=\"M0,\(y)h\(length)m-\(length),-1.5v3m\(length),-3v3\" stroke=\"#eff5f9\" stroke-width=\"0.6\" fill=\"none\"/><text x=\"0\" y=\"\(y+7)\" fill=\"#afbfce\" font-family=\"Arial\" font-size=\"4\">\(String(format:"%g",metres)) metre\(metres==1 ? "":"s")</text></svg>"
        try svg.write(to:folder.appendingPathComponent("ground.svg"),atomically:true,encoding:.utf8)
        return (Double(pixels.filter{$0 != 205}.count)*resolution*resolution,resolution,points.count)
    }
}
