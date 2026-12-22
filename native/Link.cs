using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Reflection;
using ZwSoft.ZwCAD.ApplicationServices;
using ZwSoft.ZwCAD.Runtime;
using App=ZwSoft.ZwCAD.ApplicationServices.Application;
using Ex=System.Exception;

public class Link : IExtensionApplication {
 static readonly string Home=Path.GetFullPath(Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),".."));
 static readonly string Bus=Path.Combine(Home,"exchange");
 static readonly UTF8Encoding Utf=new UTF8Encoding(false);
 static readonly System.Diagnostics.Process Host=System.Diagnostics.Process.GetCurrentProcess();
 static readonly string HostKey=Host.Id.ToString()+"\t"+Host.StartTime.ToUniversalTime().ToFileTimeUtc().ToString();
 static bool RightProfile(string name){
   try{return String.Equals(Convert.ToString(App.GetSystemVariable("CPROFILE")),name+"2025",StringComparison.OrdinalIgnoreCase);}
   catch(Ex){return false;}
 }
 static string mod="",sid="",dwg="",task="",cmd="";
 static Document doc;
 static string prior="";
 static bool started;
 static string Prompt(){
   try{return Convert.ToString(App.GetSystemVariable("LASTPROMPT"))??"";}catch(Ex){return "";}
 }
 static DateTime next,expires,sent;
 static string At(string name){return Path.Combine(Bus,name);}
 static void Write(string name,string text){
   string file=At(name),temp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
   File.WriteAllText(temp,text,Utf);
   if(File.Exists(file)) File.Replace(temp,file,null); else File.Move(temp,file);
 }
 static void Status(string state){
   Write(sid+".session",mod+"\t"+dwg+"\t"+state+"\t"+task+"\t"+DateTime.UtcNow.ToString("o")+"\t"+HostKey);
 }
 static void Mark(string state){
   if(task=="")return;
   string line=state+"\t"+cmd+"\t"+DateTime.UtcNow.ToString("o");
   File.AppendAllText(At(task+".events"),line+"\n",Utf);
   Write(task+".ack",line);
 }
 static void Finish(string state){
   Mark(state); task="";cmd="";
 }
 internal static string ExportPath(string command,string ext){
   if(doc==null || doc!=App.DocumentManager.MdiActiveDocument || !RightProfile(mod)
     || task=="" || cmd!=command || !started || doc.Name!=dwg || !File.Exists(dwg))return null;
   if(!((command=="GBSDWG" && ext==".dwg") || (command=="GBSDXF" && ext==".dxf")))return null;
   if((File.GetAttributes(dwg)&FileAttributes.ReparsePoint)!=0)return null;
   for(var dir=new DirectoryInfo(Path.GetDirectoryName(dwg));dir!=null;dir=dir.Parent){
     if((dir.Attributes&FileAttributes.ReparsePoint)!=0)return null;
     if(dir.FullName.Equals(Home,StringComparison.OrdinalIgnoreCase))break;
   }
   return Path.Combine(Path.GetDirectoryName(dwg),Path.GetFileNameWithoutExtension(dwg)+".gbs-"+task+ext);
 }
 internal static void ExportProof(string command,int before,int after,string sha){
   if(task!="" && cmd==command)Write(task+".drawing",command+"\t"+before+"\t"+after+"\t"+sha);
 }
 internal static void ExportFailed(string command){
   if(task!="" && cmd==command)Finish("export_failed");
 }
 public void Initialize(){ }
 public void Terminate(){Disconnect();}
 static void Disconnect(){
   App.Idle-=Idle;
   if(doc!=null){
    try{doc.CommandWillStart-=Start;doc.CommandEnded-=End;doc.CommandCancelled-=Cancel;doc.CommandFailed-=Fail;}catch(Ex){}
    try{if(task!="")Finish("disconnected");Status("offline");}catch(Ex){}
   }
   doc=null;sid="";task="";mod="";
 }
 [CommandMethod("GBSSTOP")] public static void Stop(){Disconnect();}
 public static void Bind(string m){
   Document d=App.DocumentManager.MdiActiveDocument;
   if(d==null || !Catalog.Ids.ContainsKey(m))return;
   if(!RightProfile(m)){
     d.Editor.WriteMessage("\nGBSLink 当前 CPROFILE 与目标模块不匹配，未绑定。");return;
   }
   string path=Path.GetFullPath(d.Name);
   string pref=Path.Combine(Home,"cases",m)+Path.DirectorySeparatorChar;
   if(!path.StartsWith(pref,StringComparison.OrdinalIgnoreCase)||!path.EndsWith(".dwg",StringComparison.OrdinalIgnoreCase)||!File.Exists(path)){
     d.Editor.WriteMessage("\nGBSLink 只连接对应模块的 DWG 测试副本，请先打开 "+pref+" 下的图纸。");return;
   }
   Disconnect();
   Directory.CreateDirectory(Bus);doc=d;dwg=path;mod=m;sid=Guid.NewGuid().ToString("N");
   expires=DateTime.UtcNow.AddMinutes(60);
   doc.CommandWillStart+=Start;doc.CommandEnded+=End;doc.CommandCancelled+=Cancel;doc.CommandFailed+=Fail;
   App.Idle+=Idle;Status("ready");
   d.Editor.WriteMessage("\nGBSLink 已连接 "+m+"，限当前副本与预设命令，60 分钟后断开。GBSSTOP 可提前断开。");
 }
 static bool Same(CommandEventArgs e){return task!="" && String.Equals(e.GlobalCommandName.TrimStart('.','_'),cmd,StringComparison.OrdinalIgnoreCase);}
 static void Start(object s,CommandEventArgs e){try{if(Same(e)){started=true;Mark("started");}}catch(Ex){Disconnect();}}
 static void End(object s,CommandEventArgs e){try{if(Same(e))Finish("command_ended");}catch(Ex){Disconnect();}}
 static void Cancel(object s,CommandEventArgs e){try{if(Same(e))Finish("cancelled");}catch(Ex){Disconnect();}}
 static void Fail(object s,CommandEventArgs e){try{if(Same(e))Finish("failed");}catch(Ex){Disconnect();}}
 static void Idle(object sender,EventArgs e){
   DateTime now=DateTime.UtcNow;
   if(doc==null || now<next)return;
   next=now.AddMilliseconds(850);
   try{
    if(now>expires || !RightProfile(mod)){Disconnect();return;}
    if(App.DocumentManager.MdiActiveDocument!=doc){Status("paused");return;}
    if(!String.Equals(doc.Name,dwg,StringComparison.OrdinalIgnoreCase)){Disconnect();return;}
    if(task!=""){
      if(!started && Convert.ToInt32(App.GetSystemVariable("CMDACTIVE"))==0){
        string p=Prompt();
        if(p!=prior && p.IndexOf(cmd,StringComparison.OrdinalIgnoreCase)>=0 &&
          (p.Contains("未知命令")||p.IndexOf("unknown command",StringComparison.OrdinalIgnoreCase)>=0)){
          Finish("unknown_command");Status("ready");return;
        }
      }
      if(now>sent.AddMinutes(10)){Finish("unconfirmed");Disconnect();return;}
      Status("busy");return;
    }
    if(Convert.ToInt32(App.GetSystemVariable("CMDACTIVE"))!=0){Status("busy");return;}
    Status("ready");
    string req=At(sid+".req");
    if(!File.Exists(req))return;
    string taken=req+".taken."+Guid.NewGuid().ToString("N");
    File.Move(req,taken);
    if(new FileInfo(taken).Length>256)return;
    string[] fields=File.ReadAllText(taken,Utf).Trim().Split('\t');
    if(fields.Length!=3 || fields[0]!=mod || !Regex.IsMatch(fields[1],@"\A[a-f0-9]{32}\z"))return;
    if(File.Exists(At(fields[1]+".ack")))return;
    task=fields[1];cmd=fields[2];
    if(now-File.GetLastWriteTimeUtc(taken)>TimeSpan.FromSeconds(45)){Finish("expired");return;}
    if(cmd=="PING"){Finish("pong");return;}
    if(cmd!="GBSDWG" && cmd!="GBSDXF" && !(mod=="SUN" && cmd=="GBSSUNCSV") && (!Regex.IsMatch(cmd,@"\ALJ_[A-Z0-9_]+\z")||!Catalog.Ids[mod].Contains(" "+cmd+" "))){Finish("rejected");return;}
    started=false;prior=Prompt();sent=now;Mark("dispatched");Status("busy");
    doc.SendStringToExecute(cmd+"\n",false,false,false);
   }catch(Ex){Disconnect();}
 }
}
