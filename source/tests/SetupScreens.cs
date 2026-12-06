// Windows Forms regression test. No installation, downloads or clipboard writes.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

// Screen tests compile ComponentTerms.cs without the download engine.
internal static class Installer {
    internal static long CompatibleBytes;
    internal enum ExistingAction { Update, Shortcuts, Open }
}

class SetupScreens {
    static void Check(bool ok,string why) { if(!ok) throw new Exception(why); }
    static Control Find(Form f,string name) { return f.Controls.Find(name,true)[0]; }
    static void Click(Form f,string name) {
        var b=(Button)Find(f,name);
        Check(b.Visible && b.Enabled,name);
        b.PerformClick(); Application.DoEvents();
    }
    static void Pump(int milliseconds) {
        var sw=System.Diagnostics.Stopwatch.StartNew();
        while(sw.ElapsedMilliseconds<milliseconds){ Application.DoEvents(); Thread.Sleep(12); }
    }
    static void Show(Form f) {
        f.StartPosition=FormStartPosition.Manual;
        f.ShowInTaskbar=false;
        f.Location=new Point(-16000,-16000);
        f.Show(); Pump(100);
    }
    static void Visible(Form f,string name) {
        var c=Find(f,name);
        Check(c.Visible,name+" hidden");
        var rect=c.RectangleToScreen(c.ClientRectangle);
        for(var p=c.Parent;p!=null;p=p.Parent)
            Check(p.RectangleToScreen(p.ClientRectangle).Contains(rect),name+" clipped at "+f.ClientSize+" in "+p.GetType().Name);
    }
    static void Test(bool ru,int width,int height) {
        using(var f=new SetupWindow(ru)) {
            bool cancel=false,start=false;
            f.CancelRequested+=delegate { cancel=true; };
            f.InstallRequested+=delegate { start=true; };
            f.LaunchRequested+=delegate {};
            Show(f);
            f.ClientSize=new Size(f.Px(width),f.Px(height));
            Check(!Find(f,"next").Enabled,"empty folder");
            // A real installation may already live directly under TEMP.
            string folderPath=Path.Combine(Path.GetTempPath(),Guid.NewGuid().ToString("N"));
            f.FindInstalled=delegate(string path) { return null; };
            f.InstalledAction=delegate(string path) { return Installer.ExistingAction.Update; };
            f.SavedBytes=delegate(string folder) { return 12345678; };
            f.OfferResume(folderPath,12345678);
            Pump(400);
            Visible(f,"restart"); Visible(f,"next"); Visible(f,"cancel");
            Check(f.AcceptButton==Find(f,"next") && Find(f,"next").Text==(ru?"Продолжить установку":"Resume setup"),"default resume");
            Check((bool)typeof(Form).GetMethod("ProcessDialogKey",BindingFlags.NonPublic|BindingFlags.Instance)
                .Invoke(f,new object[]{Keys.Enter}) && start,"Enter resumes");
            start=false;f.SavedBytes=null;f.ParentPath="";
            Check(!Find(f,"restart").Visible,"stale restart");
            f.ParentPath=folderPath;
            Click(f,"next"); Check(start,"install event");
            f.SetBusy(true);
            f.ShowProgress(ru ? "Часть 2 из 3 · 2 680,1 из 5 263,9 МБ\nСкорость: 12,35 МБ/с · Осталось примерно 4 мин" :
                                "Part 2 of 3 · 2,680.1 of 5,263.9 MB\nSpeed: 12.35 MB/s · About 4 min left",51);
            Pump(100);
            var timer=(System.Windows.Forms.Timer)typeof(SetupWindow).GetField("rotate",BindingFlags.Instance|BindingFlags.NonPublic).GetValue(f);
            Check(timer.Enabled && timer.Interval>=8000,"automatic rotation");
            var first=Find(f,"featureTitle").Text;
            if(ru && width==740) {
                Pump(timer.Interval+250);
                Check(Find(f,"featureTitle").Text!=first,"automatic transition");
                Click(f,"previous");
            }
            Click(f,"pause"); Check(!timer.Enabled,"pause");
            var seen=new HashSet<string>();
            for(int i=0;i<8;i++) {
                Check(seen.Add(Find(f,"featureTitle").Text),"duplicate feature");
                var description=Find(f,"featureBody").Text;
                Check(description.Length>35,"description");
                foreach(var n in new[]{"featureTitle","featureBody","previous","nextFeature","pause","example","progress","cancel"}) Visible(f,n);
                Click(f,"example");
                Check(Find(f,"featureBody").Text!=description && !timer.Enabled,"reading");
                Visible(f,"copy"); Visible(f,"featureBody");
                Check(((ProgressBar)Find(f,"progress")).Value==51,"progress disturbed");
                Click(f,"example"); Click(f,"nextFeature");
            }
            Check(first==Find(f,"featureTitle").Text && !timer.Enabled,"wrap and pause");
            Click(f,"pause"); Check(timer.Enabled,"resume");
            Click(f,"example"); Check(!timer.Enabled,"hold example");
            Click(f,"example"); Check(timer.Enabled,"auto after example");
            f.WindowState=FormWindowState.Minimized; Pump(60);
            Check(!timer.Enabled,"minimized timer");
            f.WindowState=FormWindowState.Normal; Pump(60);
            Check(timer.Enabled,"restored timer");
            Click(f,"cancel"); Check(cancel,"cancel event");
            f.ShowCancelling(); Check(!timer.Enabled && !Find(f,"features").Visible,"stop");
            f.ShowCancelled("Cancelled"); Click(f,"next");
            Check(f.ParentPath==folderPath,"retry lost path");
            f.SetBusy(true); f.ShowError("Offline"); Click(f,"next");
            f.SetBusy(true); f.ShowSuccess();
            Check(!timer.Enabled && Find(f,"next").Enabled && Find(f,"next").Text==(ru?"Запустить Studio":"Launch Studio"),"finish");
        }
    }
    [STAThread] static int Main() {
        try {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            foreach(long bytes in new long[] {0,2693074892L}) {
              Installer.CompatibleBytes=bytes;
              using(var terms=ComponentTerms.Build()) {
                Show(terms);
                Check(!Find(terms,"next").Enabled,"terms must require consent");
                ((CheckBox)Find(terms,"agree")).Checked=true;
                Check(Find(terms,"next").Enabled,"terms checkbox");
              }
            }
            foreach(bool ru in new[]{true,false}) { Test(ru,740,535); Test(ru,620,405); }
            Console.WriteLine("PASS: consent, RU/EN, 8 features, examples, timers, controls, resize, retry, finish");
            return 0;
        } catch(Exception ex) { Console.Error.WriteLine(ex);return 1; }
    }
}
