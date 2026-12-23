// A new AC1024 copy only. Never open a DXF as the active document or save the source DWG.
using System;
using System.IO;
using System.Text;
using System.Globalization;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Diagnostics;
using System.Reflection;
using ZwSoft.ZwCAD.Runtime;
using ZwSoft.ZwCAD.DatabaseServices;
using App=ZwSoft.ZwCAD.ApplicationServices.Application;

public class Dxf2010 {
    const string Command="GBSDXF2010";
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
    static readonly Encoding Utf = new UTF8Encoding(false);

    static bool Normal(string path) {
        return File.Exists(path) && (File.GetAttributes(path)&FileAttributes.ReparsePoint)==0;
    }
    static bool Below(string folder,string root) {
        for(var d=new DirectoryInfo(folder); d!=null; d=d.Parent) {
            if(!d.Exists || (d.Attributes&FileAttributes.ReparsePoint)!=0)return false;
            if(String.Equals(d.FullName,root,StringComparison.OrdinalIgnoreCase))return true;
        }
        return false;
    }
    static string Digest(string path) {
        // The owner keeps a writable handle on the active DWG. Request read
        // access only; its byte digest is compared before and after cloning.
        using(var h=SHA256.Create())using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,
            path.EndsWith(".dwg",StringComparison.OrdinalIgnoreCase)?FileShare.ReadWrite:FileShare.Read))
            return BitConverter.ToString(h.ComputeHash(f)).Replace("-","").ToLowerInvariant();
    }
    static int Count(Database db) {
        int n=0;
        using(var t=db.TransactionManager.StartTransaction()){
            var bt=(BlockTable)t.GetObject(db.BlockTableId,OpenMode.ForRead);
            var m=(BlockTableRecord)t.GetObject(bt[BlockTableRecord.ModelSpace],OpenMode.ForRead);
            foreach(ObjectId id in m)if(!id.IsErased)n++;
            t.Commit();
        }
        return n;
    }
    static void Write(string path,string value) {
        using(var stream=new FileStream(path+".tmp",FileMode.CreateNew,FileAccess.Write))
        using(var writer=new StreamWriter(stream,Utf)) writer.WriteLine(value);
        File.Move(path+".tmp",path);
    }

    [CommandMethod(Command)]
    public static void Run() {
        string receipt=null;
        try {
            var doc=App.DocumentManager.MdiActiveDocument;
            if(doc==null)return;
            var process=Process.GetCurrentProcess();
            var home=Path.GetFullPath(Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),".."));
            string exchange=Path.Combine(home,"exchange");
            string marker=Path.Combine(exchange,"dxf-"+process.Id.ToString(Inv)+".req");
            if(!Below(exchange,home)||!Normal(marker)||new FileInfo(marker).Length>512)return;
            double age=(DateTime.UtcNow-File.GetLastWriteTimeUtc(marker)).TotalSeconds;
            if(age< -1 || age>30)return;
            string[] p=File.ReadAllText(marker,Utf).Split('\t');
            if(p.Length!=7 || p[0]!="GBSDXF1" || !Regex.IsMatch(p[1],@"\A[A-Z]{3,5}\z") ||
               !Regex.IsMatch(p[2],@"\A[0-9a-f]{32}\z") || !Regex.IsMatch(p[3],@"\A[0-9a-f]{32}\z") ||
               p[6]!=process.StartTime.ToUniversalTime().ToFileTimeUtc().ToString(Inv))return;
            if(!String.Equals(Convert.ToString(App.GetSystemVariable("CPROFILE")),p[1]+"2025",StringComparison.OrdinalIgnoreCase))return;
            string path=Path.GetFullPath(doc.Name);
            string root=Path.Combine(home,"cases",p[1])+Path.DirectorySeparatorChar;
            if(!path.StartsWith(root,StringComparison.OrdinalIgnoreCase) ||
               !path.EndsWith(".dwg",StringComparison.OrdinalIgnoreCase) ||
               !Below(Path.GetDirectoryName(path),home) || !Normal(path))return;
            string basis=Path.Combine(Path.GetDirectoryName(path),Path.GetFileNameWithoutExtension(path)+".gbs-"+p[2]+".dxf");
            if(!Normal(basis)||Digest(basis)!=p[4]||Digest(path)!=p[5])return;
            string proof=Path.Combine(exchange,p[2]+".drawing");
            int expected=Count(doc.Database);
            if(expected<1 || !Normal(proof) || new FileInfo(proof).Length>512)return;
            var raw=File.ReadAllText(proof,Utf).Trim().Split('\t');
            if(raw.Length!=4 || raw[0]!="GBSDXF" || raw[1]!=expected.ToString(Inv) || raw[3]!=p[4])return;
            string folder=Path.Combine(home,"exports",p[3]);
            if(!Below(folder,home)||!Normal(Path.Combine(folder,"dxf.json")))return;
            string tmp=Path.Combine(folder,"work.dxf");
            string target=Path.Combine(folder,"compat.dxf");
            string log=Path.Combine(folder,"dxf-read.log");
            if(File.Exists(tmp)||File.Exists(target)||File.Exists(log)||File.Exists(Path.Combine(folder,"reopen.txt")))return;
            File.Move(marker,Path.Combine(folder,"claimed"));
            receipt=Path.Combine(folder,"reopen.txt");
            int flags=Convert.ToInt32(App.GetSystemVariable("DBMOD"));
            using(var clone=doc.Database.Wblock()){
                if(Count(clone)!=expected)throw new InvalidOperationException();
                clone.DxfOut(tmp,16,DwgVersion.AC1024,false);
            }
            if(!Normal(tmp)||new FileInfo(tmp).Length<32)throw new InvalidOperationException();
            int read;
            using(var check=new Database(false,true)){
                check.DxfIn(tmp,log);
                read=Count(check);
            }
            if(read!=expected || doc!=App.DocumentManager.MdiActiveDocument ||
               !String.Equals(path,doc.Name,StringComparison.OrdinalIgnoreCase) || Count(doc.Database)!=expected ||
               Convert.ToInt32(App.GetSystemVariable("DBMOD"))!=flags || Digest(path)!=p[5] || Digest(basis)!=p[4])
                throw new InvalidOperationException();
            var sha=Digest(tmp);
            File.Move(tmp,target);
            Write(receipt,String.Join("\t","OK",p[2],p[3],p[4],p[5],sha,
                                     expected.ToString(Inv),read.ToString(Inv),"AC1024"));
        }catch(System.Exception ex){
            if(receipt!=null)try{
                var zw=ex as ZwSoft.ZwCAD.Runtime.Exception;
                Write(receipt,"FAIL\t"+(zw==null?"not_confirmed":zw.ErrorStatus.ToString()));
            }catch(System.Exception){}
        }
    }
}
