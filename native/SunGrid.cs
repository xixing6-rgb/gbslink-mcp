using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Reflection;
using System.Globalization;
using ZwSoft.ZwCAD.Runtime;
using ZwSoft.ZwCAD.DatabaseServices;
using App=ZwSoft.ZwCAD.ApplicationServices.Application;

// Explicit, read-only snapshot of the current SUN working drawing. No dialog handling.
public class SunGridExport {
 [CommandMethod("GBSSUNCSV")]
 public static void Export(){
  var doc=App.DocumentManager.MdiActiveDocument;
  if(doc==null)return;
  var home=Path.GetFullPath(Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),".."));
  var path=Path.GetFullPath(doc.Name);
  var root=Path.Combine(home,"cases","SUN")+Path.DirectorySeparatorChar;
  if(!path.StartsWith(root,StringComparison.OrdinalIgnoreCase)||!path.EndsWith(".dwg",StringComparison.OrdinalIgnoreCase)||!File.Exists(path))return;
  for(var dir=new DirectoryInfo(Path.GetDirectoryName(path));dir!=null;dir=dir.Parent){
    if((dir.Attributes & FileAttributes.ReparsePoint)!=0)return;
    if(dir.FullName.Equals(home,StringComparison.OrdinalIgnoreCase))break;
  }
  var text=new StringBuilder("handle,x_mm,y_mm,z_mm,label,aci\n");
  int count=0;
  using(var tx=doc.Database.TransactionManager.StartTransaction()){
   var bt=(BlockTable)tx.GetObject(doc.Database.BlockTableId,OpenMode.ForRead);
   var space=(BlockTableRecord)tx.GetObject(bt[BlockTableRecord.ModelSpace],OpenMode.ForRead);
   foreach(ObjectId id in space){
    if(id.ObjectClass.DxfName!="TEXT")continue;
    var t=tx.GetObject(id,OpenMode.ForRead) as DBText;
    if(t==null||t.Layer!="日-结果")continue;
    string label=t.TextString.Trim();
    if(!Regex.IsMatch(label,@"\A[0-9]{1,2}([.:][0-9]{1,5})?\+?\z")){
      doc.Editor.WriteMessage("\n发现不支持的日照标记，已停止导出。");return;
    }
    var e=t.GeometricExtents;
    var p=e.MinPoint+(e.MaxPoint-e.MinPoint)*0.5;
    text.AppendFormat(CultureInfo.InvariantCulture,"{0},{1:F4},{2:F4},{3:F4},{4},{5}\n",id.Handle,p.X,p.Y,p.Z,label,t.ColorIndex);
    if(++count>250000)return;
   }
   tx.Commit();
  }
  if(count==0){doc.Editor.WriteMessage("\n没有日-结果 TEXT。");return;}
  var file=Path.Combine(Path.GetDirectoryName(path),Path.GetFileNameWithoutExtension(path)+".sun-"+Guid.NewGuid().ToString("N")+".csv");
  using(var f=new FileStream(file,FileMode.CreateNew,FileAccess.Write))
   using(var w=new StreamWriter(f,new UTF8Encoding(false)))w.Write(text.ToString());
  doc.Editor.WriteMessage("\n已导出 "+count+" 个标注中心及原文，按毫米解释，须核对图纸单位和工况。"+file);
 }
}
