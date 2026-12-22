// Read SUN work-copy tables without exploding anything into the drawing.
// Observe the next SUN report's selection events only. No UI or dispatch here.
using System;
using System.IO;
using System.Text;
using System.Reflection;
using System.Globalization;
using ZwSoft.ZwCAD.ApplicationServices;
using ZwSoft.ZwCAD.Runtime;
using ZwSoft.ZwCAD.DatabaseServices;
using ZwSoft.ZwCAD.EditorInput;
using App = ZwSoft.ZwCAD.ApplicationServices.Application;

public class SunTables {
    const string Read = "GBSSUNTABLES";
    const string Report = "LJ_RZ_RZBG";
    static readonly Encoding Utf = new UTF8Encoding(false);
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    static string Encode(string s) { return Convert.ToBase64String(Utf.GetBytes(s ?? "")); }

    static bool Allowed(Document doc, string path) {
        var dir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        var home = Path.GetFullPath(Path.Combine(dir, ".."));
        var root = Path.Combine(home, "cases", "SUN") + Path.DirectorySeparatorChar;
        if (doc != App.DocumentManager.MdiActiveDocument ||
            !String.Equals(Convert.ToString(App.GetSystemVariable("CPROFILE")), "SUN2025", StringComparison.OrdinalIgnoreCase) ||
            !path.StartsWith(root, StringComparison.OrdinalIgnoreCase) ||
            !path.EndsWith(".dwg", StringComparison.OrdinalIgnoreCase) || !File.Exists(path) ||
            (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) return false;
        for(var d = new DirectoryInfo(Path.GetDirectoryName(path)); d != null; d = d.Parent) {
            if ((d.Attributes & FileAttributes.ReparsePoint) != 0) return false;
            if (d.FullName.Equals(home, StringComparison.OrdinalIgnoreCase)) return true;
        }
        return false;
    }
    static void Strings(Entity e, int level, StringBuilder result, ref int objects) {
        if (++objects > 60000 || result.Length > 8000000)
            throw new InvalidDataException();
        string value = null;
        var text = e as DBText;
        var multi = e as MText;
        if (text != null) value = text.TextString;
        else if (multi != null) value = multi.Text;
        if (value != null) {
            if (String.IsNullOrWhiteSpace(value)) return;
            if (value.Length > 1024) throw new InvalidDataException();
            var box = e.GeometricExtents;
            var p = box.MinPoint + (box.MaxPoint - box.MinPoint) * .5;
            result.AppendFormat(Inv, "T\t{0:F4}\t{1:F4}\t{2}\n", p.X, p.Y, Encode(value));
            return;
        }
        if (level >= 4 || e is Curve || e is Hatch || e is Solid) return;
        var temp = new DBObjectCollection();
        try {
            try { e.Explode(temp); } catch (ZwSoft.ZwCAD.Runtime.Exception) { return; }
            foreach (DBObject part in temp) {
                Entity next = part as Entity;
                if (next != null) Strings(next, level + 1, result, ref objects);
            }
        } finally {
            foreach (DBObject item in temp) if (item.ObjectId.IsNull) item.Dispose();
            temp.Dispose();
        }
    }

    [CommandMethod(Read)]
    public static void Inspect() {
        var doc = App.DocumentManager.MdiActiveDocument;
        if (doc == null) return;
        try {
            var file = Path.GetFullPath(doc.Name);
            if (!Allowed(doc, file)) return;
            var text = new StringBuilder("GBSSUN1\n");
            int count=0, objects=0;
            using (var tx = doc.Database.TransactionManager.StartTransaction()) {
                var bt = (BlockTable)tx.GetObject(doc.Database.BlockTableId, OpenMode.ForRead);
                var space = (BlockTableRecord)tx.GetObject(bt[BlockTableRecord.ModelSpace], OpenMode.ForRead);
                foreach (ObjectId id in space) {
                    if (id.ObjectClass.Name.IndexOf("Sheet", StringComparison.OrdinalIgnoreCase) < 0 &&
                        id.ObjectClass.DxfName.IndexOf("Sheet", StringComparison.OrdinalIgnoreCase) < 0) continue;
                    var e = tx.GetObject(id,OpenMode.ForRead) as Entity;
                    if (e == null || e.Layer != "建筑-文字" || !e.Visible) continue;
                    if (++count > 32) throw new InvalidDataException();
                    var box = e.GeometricExtents;
                    text.AppendFormat(Inv,"S\t{0}\t{1:F4}\t{2:F4}\t{3:F4}\t{4:F4}\n",
                        id.Handle,box.MinPoint.X,box.MinPoint.Y,box.MaxPoint.X,box.MaxPoint.Y);
                    Strings(e, 0, text, ref objects);
                }
                // No drawing changes.
                tx.Abort();
            }
            if (count == 0 || !Allowed(doc,file)) return;
            var name = Path.Combine(Path.GetDirectoryName(file),
                Path.GetFileNameWithoutExtension(file) + ".sun-tables-" + Guid.NewGuid().ToString("N"));
            using (var fs = new FileStream(name + ".txt", FileMode.CreateNew, FileAccess.Write))
            using (var output = new StreamWriter(fs, Utf)) output.Write(text.ToString());
            new Watch(doc, file, name + ".evt").Attach();
            doc.Editor.WriteMessage("\n已读取 {0} 张日照工作图表。",count);
        } catch (System.Exception) {
            doc.Editor.WriteMessage("\n读取日照工作图表失败，未派发报告。");
        }
    }

    private sealed class Watch {
        readonly Document doc;
        readonly string file, events;
        readonly DateTime started = DateTime.UtcNow;
        StreamWriter log;
        int count;
        bool closed;

        internal Watch(Document document, string path, string trace) {
            doc = document; file = path; events = trace;
        }
        internal void Attach() {
            doc.CommandWillStart += Begin;
            doc.CloseWillStart += Closing;
        }
        void Closing(object sender, EventArgs e) { Close(); }
        void Close() {
            if (closed) return;
            closed = true;
            doc.CommandWillStart -= Begin;
            doc.CloseWillStart -= Closing;
            if (log == null) return;
            doc.Editor.PromptingForSelection -= Before;
            doc.Editor.PromptedForSelection -= After;
            doc.Editor.SelectionAdded -= Added;
            doc.CommandEnded -= End;
            doc.CommandCancelled -= Stop;
            doc.CommandFailed -= Stop;
            log.Dispose();
        }
        void Begin(object sender, CommandEventArgs e) {
            try {
                if (log != null || (DateTime.UtcNow-started).TotalSeconds > 120 ||
                     !String.Equals(e.GlobalCommandName, Report, StringComparison.OrdinalIgnoreCase) ||
                     !String.Equals(doc.Name, file, StringComparison.OrdinalIgnoreCase) || !Allowed(doc,file)) {
                    Close(); return;
                }
                log = new StreamWriter(new FileStream(events,FileMode.CreateNew,FileAccess.Write,FileShare.Read),Utf);
                log.AutoFlush = true;
                doc.Editor.PromptingForSelection += Before;
                doc.Editor.PromptedForSelection += After;
                doc.Editor.SelectionAdded += Added;
                doc.CommandEnded += End;
                doc.CommandCancelled += Stop;
                doc.CommandFailed += Stop;
                Write("BEGIN");
            } catch (System.Exception) { Close(); }
        }
        void Write(string value) {
            try {
                if (++count > 32 || doc != App.DocumentManager.MdiActiveDocument ||
                    !String.Equals(doc.Name,file,StringComparison.OrdinalIgnoreCase) ||
                    (DateTime.UtcNow-started).TotalSeconds > 480) { Close(); return; }
                log.WriteLine(value);
            } catch (System.Exception) { Close(); }
        }
        void End(object sender, CommandEventArgs e) {
            Write(String.Equals(e.GlobalCommandName,Report,StringComparison.OrdinalIgnoreCase) ? "END" : "STOP");
            Close();
        }
        void Stop(object sender, CommandEventArgs e) { Write("STOP"); Close(); }
        void Before(object sender, PromptSelectionOptionsEventArgs e) {
            try {
                string message = e.Options.MessageForAdding ?? "";
                string kind = message.Contains("遮挡关系表") ? "shade" :
                    message.Contains("窗照分析表") ? "window" :
                    message.Contains("建筑统计表") ? "units" : "unknown";
                Write("ASK\t"+kind);
            } catch (System.Exception) { Close(); }
        }
        static string One(SelectionSet s) {
            return s != null && s.Count == 1 ? s.GetObjectIds()[0].Handle.ToString() : "-";
        }
        void After(object sender, PromptSelectionResultEventArgs e) {
            try { Write("TAKE\t"+ (e.Result.Status == PromptStatus.OK ? One(e.Result.Value) : "-")); }
            catch (System.Exception) { Close(); }
        }
        void Added(object sender, SelectionAddedEventArgs e) {
            try { Write("ADD\t"+One(e.AddedObjects)); } catch (System.Exception) { Close(); }
        }
    }
}
