using System;
using System.IO;
using System.Diagnostics;
using System.Reflection;
using ZwSoft.ZwCAD.Runtime;
using App=ZwSoft.ZwCAD.ApplicationServices.Application;

public class ParameterModules {
 [CommandMethod("GBSDEPS05")]
 public static void Prepare(){
  var doc=App.DocumentManager.MdiActiveDocument;
  if(doc==null)return;
  string home=Path.GetFullPath(Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),".."));
  string dwg=Path.GetFullPath(doc.Name);
  string module=null;
  foreach(var m in new[]{"SUN","VENT","DALI"})
   if(dwg.StartsWith(Path.Combine(home,"cases",m)+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))module=m;
  if(module==null||!dwg.EndsWith(".dwg",StringComparison.OrdinalIgnoreCase)||!File.Exists(dwg))return;
  var proc=Process.GetCurrentProcess();
  string suite=Path.GetDirectoryName(Path.GetDirectoryName(proc.MainModule.FileName));
  string root=Path.Combine(suite,module+"2025"), bin=Path.Combine(root,"SysZ21X64");
  bool loaded=false;
  foreach(ProcessModule p in proc.Modules)
   if(String.Equals(p.FileName,Path.Combine(bin,"swr_StartUp.zrx"),StringComparison.OrdinalIgnoreCase))loaded=true;
  if(!loaded)return;
  string prev=Environment.GetEnvironmentVariable("PATH");
  string[] libs=module=="VENT"?new[]{"Office","DataMan","WeaData","VentBase","VentModel","VisTool","WeaAns","Vent"}:
      module=="DALI"?new[]{"Office","DataMan","SunBase","DaliModel","DaliSet"}:new[]{"Office","SunBase","VisTool","Sunlight"};
  try{
   Environment.SetEnvironmentVariable("PATH",Path.Combine(root,"Sys")+";"+bin+";"+prev,EnvironmentVariableTarget.Process);
   Assembly.LoadFrom(Path.Combine(root,"Sys","swr_OfficeX64.dll"));
   foreach(string lib in libs){
    string path=Path.Combine(bin,"swr_"+lib+".zrx");
    bool found=false;
    foreach(ProcessModule p in Process.GetCurrentProcess().Modules)
     if(String.Equals(p.FileName,path,StringComparison.OrdinalIgnoreCase))found=true;
    if(!found)try{SystemObjects.DynamicLinker.LoadModule(path,false,false);}
     catch(System.Exception e){doc.Editor.WriteMessage("\n"+lib+" "+e.Message);}
   }
  }finally{Environment.SetEnvironmentVariable("PATH",prev,EnvironmentVariableTarget.Process);}
 }
}
