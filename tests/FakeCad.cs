// Offline contract test only. No ZWCAD references, no CAD commands executed.
using System;
using System.IO;
using System.Reflection;
using System.Text;
using ZwSoft.ZwCAD.ApplicationServices;
namespace ZwSoft.ZwCAD.Runtime {
 public interface IExtensionApplication{void Initialize();void Terminate();}
 public class CommandMethodAttribute:Attribute { public CommandMethodAttribute(string name){} }
}
namespace ZwSoft.ZwCAD.ApplicationServices {
 public class CommandEventArgs:EventArgs {public string GlobalCommandName;}
 public class Document {
   public string Name; public Document(string path){Name=path;}
   public Document Editor{get{return this;}}
   public void WriteMessage(string text){}
   public event EventHandler<CommandEventArgs> CommandWillStart,CommandEnded,CommandCancelled,CommandFailed;
   public void SendStringToExecute(string name,bool a,bool b,bool c){
    var arg=new CommandEventArgs{GlobalCommandName=name.Trim()};
    if(Environment.GetEnvironmentVariable("TEST_RESULT")=="unknown"){Application.Prompt="Unknown command "+name;return;}
    Application.Prompt="";
    CommandWillStart(this,arg);
    string mode=Environment.GetEnvironmentVariable("TEST_RESULT");
    if(mode=="cancel") CommandCancelled(this,arg);
    else if(mode=="fail")CommandFailed(this,arg);
    else CommandEnded(this,arg);
   }
 }
 public class Docs {public Document MdiActiveDocument;}
 public static class Application {
  public static Docs DocumentManager=new Docs();
  public static string Prompt="";
  public static string Profile="";
  public static object GetSystemVariable(string name){
    if(name=="LASTPROMPT")return Prompt;
    if(name=="CPROFILE")return Profile;
    return 0;
  }
  public static event EventHandler Idle;
  public static void Tick(){Idle(null,EventArgs.Empty);}
 }
}
public class FakeCad {
 public static void Main(){
  var dir=Directory.GetParent(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location)).FullName;
  string line;
  while((line=Console.ReadLine())!=null){
   if(line.StartsWith("bind ")){
    var m=line.Substring(5);
    string file=Path.Combine(dir,"cases",m,"test.dwg");
    Directory.CreateDirectory(Path.GetDirectoryName(file));
    File.WriteAllText(file,"mock");
    Application.DocumentManager.MdiActiveDocument=new Document(file);
    Application.Profile=m+"2025";
    Link.Bind(m);
   } else {
    Environment.SetEnvironmentVariable("TEST_RESULT",line);
    typeof(Link).GetField("next",BindingFlags.NonPublic|BindingFlags.Static).SetValue(null,DateTime.MinValue);
    Application.Tick();
    if(line=="ok") File.WriteAllText(Path.Combine(Path.GetDirectoryName(Application.DocumentManager.MdiActiveDocument.Name),"mock.csv"),Guid.NewGuid().ToString());
   }
   Console.WriteLine("ok");
  }
  Link.Stop();
 }
}
