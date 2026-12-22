using System;
using System.IO;
using System.Globalization;
using System.Security.Cryptography;
using ZwSoft.ZwCAD.Runtime;
using ZwSoft.ZwCAD.DatabaseServices;
using App=ZwSoft.ZwCAD.ApplicationServices.Application;

// The live CAD document is never renamed, saved, closed, cloned over an existing
// file, or switched. Only Link can supply an in-flight request and its destination.
public class DrawingExport {
 [CommandMethod("GBSDWG")]
 public static void Dwg(){Export("GBSDWG",".dwg");}
 [CommandMethod("GBSDXF")]
 public static void Dxf(){Export("GBSDXF",".dxf");}
 static int Count(Database db){
  int result=0;
  using(var tx=db.TransactionManager.StartTransaction()){
   var table=(BlockTable)tx.GetObject(db.BlockTableId,OpenMode.ForRead);
   var space=(BlockTableRecord)tx.GetObject(table[BlockTableRecord.ModelSpace],OpenMode.ForRead);
   foreach(ObjectId id in space)if(!id.IsErased)result++;
   tx.Commit();
  }
  return result;
 }
 static void Export(string command, string ext){
  string target=Link.ExportPath(command,ext);
  if(target==null)return;
  try{
   var doc=App.DocumentManager.MdiActiveDocument;
   string active=doc.Name;
   int before=Count(doc.Database);
   if(before<1||File.Exists(target)) throw new InvalidOperationException("empty or occupied");
   var folder=Path.GetDirectoryName(target);
   string temp=Path.Combine(folder,".gbs-"+Guid.NewGuid().ToString("N")+ext);
   using(Database copy=doc.Database.Wblock()){
    if(Count(copy)!=before)throw new InvalidOperationException("clone count");
    if(ext==".dwg")copy.SaveAs(temp,DwgVersion.Current);
    else copy.DxfOut(temp,16,DwgVersion.Current,false);
   }
   if(!File.Exists(temp)||new FileInfo(temp).Length<32)throw new InvalidOperationException("empty output");
   int after;
   if(ext==".dwg"){
    using(Database check=new Database(false,true)){
     check.ReadDwgFile(temp,FileShare.Read,true,null);
     after=Count(check);
    }
   }else{
    // Some OEM builds can write DXF but throw on DxfIn. Only an independent,
    // lossless read in the client can then complete the export verification.
    try{
     using(Database check=new Database(false,true)){
      check.DxfIn(temp,Path.ChangeExtension(temp,".log"));
      after=Count(check);
     }
    }catch(ZwSoft.ZwCAD.Runtime.Exception){after=-1;}
   }
   if((after!=before && after!=-1) || doc!=App.DocumentManager.MdiActiveDocument || doc.Name!=active
       || Link.ExportPath(command,ext)!=target || Count(doc.Database)!=before)
       throw new InvalidOperationException("drawing changed or count mismatch");
   string sha;
   using(var input=File.OpenRead(temp))
   using(var hash=SHA256.Create())
     sha=BitConverter.ToString(hash.ComputeHash(input)).Replace("-","").ToLowerInvariant();
   File.Move(temp,target);
   Link.ExportProof(command,before,after,sha);
   if(after<0)doc.Editor.WriteMessage("\nGBSLink 已写出 DXF，等待客户端独立重读。未确认中望回读。");
   else doc.Editor.WriteMessage("\nGBSLink 已另存并用 CAD 重读 "+after.ToString(CultureInfo.InvariantCulture)+" 个模型空间对象。原工作图保持打开。");
  }catch(System.Exception e){
   Link.ExportFailed(command);
   try{App.DocumentManager.MdiActiveDocument.Editor.WriteMessage("\nGBSLink 另存未通过核对，原工作图未改名。"+e.GetType().Name);}catch(System.Exception){}
  }
 }
}
