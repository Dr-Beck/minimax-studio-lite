using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class UpdateWindow
{
    [DllImport("user32.dll")]
    private static extern bool SetProcessDPIAware();

    public static void Run(string root, string folder)
    {
        // The launcher starts this on its own STA. Keep the window alive even
        // when minimized, without showing a taskbar button for a quick check.
        try { SetProcessDPIAware(); } catch (EntryPointNotFoundException) { }
        Application.EnableVisualStyles();
        using (var view = new ProgressForm(root, folder))
        using (var loop = new ApplicationContext())
        using (var timer = new Timer { Interval = 150 })
        {
            view.FormClosed += delegate { loop.ExitThread(); };
            timer.Tick += delegate {
                if (!view.Poll()) {
                    timer.Stop();
                    loop.ExitThread();
                }
            };
            timer.Start();
            Application.Run(loop);
        }
    }

    private static GraphicsPath Round(RectangleF r, float radius)
    {
        var path = new GraphicsPath();
        float d = Math.Min(Math.Min(r.Width, r.Height), radius * 2);
        path.AddArc(r.Left, r.Top, d, d, 180, 90);
        path.AddArc(r.Right-d, r.Top, d, d, 270, 90);
        path.AddArc(r.Right-d, r.Bottom-d, d, d, 0, 90);
        path.AddArc(r.Left, r.Bottom-d, d, d, 90, 90);
        path.CloseFigure();
        return path;
    }

    private static readonly Color Ink = Color.FromArgb(72, 31, 58);
    private static readonly Color Muted = Color.FromArgb(102, 68, 95);
    private static readonly Color Berry = Color.FromArgb(163, 39, 99);

    private sealed class ActionButton : Button
    {
        public ActionButton()
        {
            FlatStyle = FlatStyle.Flat;
            FlatAppearance.BorderSize = 0;
            Cursor = Cursors.Hand;
            SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint, true);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(Parent.BackColor);
            bool hover = ClientRectangle.Contains(PointToClient(Cursor.Position));
            using (var path = Round(new RectangleF(2, 2, Width-5, Height-5), Height/2))
            using (var fill = new SolidBrush(hover ? Color.FromArgb(255,212,233) : Color.White))
            using (var pen = new Pen(Focused ? Ink : Berry, Focused ? 2 : 1.5f))
            {
                g.FillPath(fill, path);
                g.DrawPath(pen, path);
            }
            TextRenderer.DrawText(g, Text, Font, ClientRectangle, Ink,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
        }
    }

    private sealed class ProgressForm : Form
    {
        private const int W = 612, H = 330;
        private readonly bool ru = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru";
        private readonly string status, cancel, done;
        private readonly JavaScriptSerializer json = new JavaScriptSerializer();
        private readonly DateTime started = DateTime.UtcNow;
        private readonly ActionButton action = new ActionButton();
        private readonly TextBox error = new TextBox();
        private readonly Image cat;
        private readonly float scale;
        private string state = "checking", version = "", previous, localError = "";
        private DateTime lastWrite;
        private double bytes, total, speed;
        private int tick;
        private bool shown;

        private string T(string russian, string english) { return ru ? russian : english; }

        public ProgressForm(string root, string folder)
        {
            status = Path.Combine(folder, "status.json");
            cancel = Path.Combine(folder, "status.cancel");
            done = Path.Combine(folder, "done");
            lastWrite = started;
            Text = T("Обновление MiniMax Studio", "MiniMax Studio update");
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            MinimizeBox = true;
            AutoScaleMode = AutoScaleMode.None;
            DoubleBuffered = true;
            BackColor = Color.FromArgb(255,248,252);
            using (var g = Graphics.FromHwnd(IntPtr.Zero))
                scale = Math.Min(g.DpiX / 96f, Math.Min((Screen.PrimaryScreen.WorkingArea.Width-24)/(float)W,
                                                       (Screen.PrimaryScreen.WorkingArea.Height-64)/(float)H));
            ClientSize = new Size(P(W), P(H));
            // Clone the illustration so the installer can replace it on disk.
            try {
                using (var stream = new MemoryStream(File.ReadAllBytes(Path.Combine(root,"frontend","setup-cat.png"))))
                using (var image = Image.FromStream(stream)) cat = new Bitmap(image);
            } catch (Exception) { }
            try {
                using (var stream = new MemoryStream(File.ReadAllBytes(Path.Combine(root,"frontend","favicon.ico"))))
                using (var icon = new Icon(stream)) Icon = (Icon)icon.Clone();
            } catch (Exception) { }
            Font = new Font("Segoe UI", P(15), FontStyle.Regular, GraphicsUnit.Pixel);
            action.Font = new Font("Segoe UI", P(14), FontStyle.Bold, GraphicsUnit.Pixel);
            action.Bounds = R(367,262,218,44);
            action.Click += delegate { SkipOrClose(); };
            Controls.Add(action);
            error.Bounds = R(30,164,552,85);
            error.Multiline = true;
            error.ReadOnly = true;
            error.BorderStyle = BorderStyle.None;
            error.BackColor = BackColor;
            error.ForeColor = Ink;
            error.ScrollBars = ScrollBars.Vertical;
            error.Visible = false;
            Controls.Add(error);
            ApplyState("");
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing && cat != null) cat.Dispose();
            base.Dispose(disposing);
        }

        private int P(float value) { return (int)Math.Round(value * scale); }
        private Rectangle R(int x, int y, int width, int height) { return new Rectangle(P(x),P(y),P(width),P(height)); }
        private bool CanSkip { get { return state=="checking" || state=="downloading"; } }

        private void SkipOrClose()
        {
            if (state == "error") { Close(); return; }
            if (!CanSkip) { WindowState = FormWindowState.Minimized; return; }
            try {
                File.WriteAllText(cancel, "");
                action.Enabled = false;
                action.Text = T("Открываем Studio…", "Opening Studio…");
            } catch (IOException) { SkipFailed(); }
              catch (UnauthorizedAccessException) { SkipFailed(); }
        }

        private void SkipFailed()
        {
            localError = T("Не удалось пропустить проверку. Можно свернуть окно.", "Could not skip this check. You can minimize this window.");
            Invalidate();
        }

        protected override void WndProc(ref Message m)
        {
            // Treat the caption close button as Skip while checking and as
            // Minimize during installation. System shutdown is always allowed.
            if (m.Msg == 0x0010 && state != "error") {
                SkipOrClose();
                WindowState = FormWindowState.Minimized;
                return;
            }
            base.WndProc(ref m);
        }

        private static string Field(Dictionary<string,object> data, string name)
        {
            object value;
            return data.TryGetValue(name, out value) ? Convert.ToString(value,CultureInfo.InvariantCulture) : "";
        }

        private static double Number(Dictionary<string,object> data, string name)
        {
            double n;
            return Double.TryParse(Field(data,name), NumberStyles.Float, CultureInfo.InvariantCulture, out n)
                && n>0 && !Double.IsInfinity(n) ? n : 0;
        }

        private void ApplyState(string message)
        {
            bool failed = state == "error";
            error.Visible = failed;
            if (failed)
                error.Text = String.IsNullOrWhiteSpace(message) ? T("Не удалось установить обновление.", "The update could not be installed.") : message;
            action.Visible = CanSkip || failed;
            if (failed || !File.Exists(cancel)) {
                action.Enabled = true;
                action.Text = failed ? T("Закрыть","Close") : T("Открыть без ожидания","Open without waiting");
            }
        }

        public bool Poll()
        {
            if (File.Exists(done)) return false;
            try {
                if (File.Exists(status)) {
                    lastWrite = File.GetLastWriteTimeUtc(status);
                    string content;
                    using (var file = new FileStream(status,FileMode.Open,FileAccess.Read,FileShare.ReadWrite | FileShare.Delete))
                    using (var reader = new StreamReader(file)) content = reader.ReadToEnd();
                    if (content != previous) {
                        var data = json.Deserialize<Dictionary<string,object>>(content);
                        if (data != null) {
                            string next = Field(data,"state");
                            if (next == "done") return false;
                            if (next=="checking" || next=="downloading" || next=="verifying" ||
                                next=="installing" || next=="launching" || next=="error") state=next;
                            string v = Field(data,"version");
                            if (v.Length != 0) version=v;
                            bytes=Number(data,"bytes_downloaded");
                            total=Number(data,"bytes_total");
                            speed=Number(data,"bytes_per_second");
                            previous=content;
                            ApplyState(Field(data,"message"));
                            Invalidate();
                        }
                    }
                }
            } catch (IOException) { }
              catch (UnauthorizedAccessException) { }
              catch (ArgumentException) { }
              catch (InvalidOperationException) { }
            if ((DateTime.UtcNow-lastWrite).TotalMinutes >= 5) return false;
            if (!shown && (state!="checking" || (DateTime.UtcNow-started).TotalMilliseconds>=650)) {
                shown=true;
                Show();
            }
            tick++;
            if (shown && state!="error" && (state!="downloading" || total==0))
                Invalidate(R(28,222,556,14));
            return true;
        }

        private void Label(Graphics g, string text, Rectangle rect, int size, Color color, bool bold, bool right)
        {
            var flags = TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix | TextFormatFlags.WordBreak |
                        TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis;
            if (right) flags |= TextFormatFlags.Right;
            using (var font = new Font("Segoe UI", P(size), bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Pixel))
                TextRenderer.DrawText(g,text,font,rect,color,flags);
        }

        private string Amount(double n)
        {
            string[] units = ru ? new [] {"Б","КБ","МБ","ГБ"} : new [] {"B","KB","MB","GB"};
            int i=0;
            while (n>=1000 && i<3) { n/=1000; i++; }
            return n.ToString(i==0 ? "0" : "0.##",ru ? CultureInfo.GetCultureInfo("ru-RU") : CultureInfo.GetCultureInfo("en-US"))+" "+units[i];
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            Graphics g=e.Graphics;
            g.SmoothingMode=SmoothingMode.AntiAlias;
            g.InterpolationMode=InterpolationMode.HighQualityBicubic;
            using (var header=new LinearGradientBrush(R(0,0,W,180),Color.FromArgb(255,224,240),BackColor,90f))
                g.FillRectangle(header,R(0,0,W,180));

            // The same pink blossom and film cat used by the welcome screen.
            using (var pink=new SolidBrush(Color.FromArgb(233,82,144)))
            using (var yellow=new SolidBrush(Color.FromArgb(255,220,133))) {
                for(int i=0;i<5;i++) {
                    double angle=i*2*Math.PI/5-Math.PI/2;
                    g.FillEllipse(pink,P((float)(43+8*Math.Cos(angle))-7),P((float)(36+8*Math.Sin(angle))-7),P(14),P(14));
                }
                g.FillEllipse(yellow,R(39,32,8,8));
            }
            Label(g,"MiniMax Studio",R(67,18,200,36),19,Ink,true,false);
            if (version.Length>0) {
                using(var pill=Round(R(238,22,99,28),P(14)))
                using(var fill=new SolidBrush(Color.FromArgb(255,255,255))) g.FillPath(fill,pill);
                TextRenderer.DrawText(g,"v"+version,Font,R(238,22,99,28),Berry,TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
            }
            bool failed=state=="error";
            if(cat!=null) {
                int h=failed ? 122 : 163;
                int w=(int)Math.Round(h*(double)cat.Width/cat.Height);
                g.DrawImage(cat,R(490-w/2,failed ? 17 : 16,w,h));
            }
            string title = state=="checking" ? T("Проверяем обновления","Checking for updates") :
                           failed ? T("Обновление не установлено","Update not installed") :
                           state=="launching" ? T("Открываем Studio","Opening Studio") :
                           T("Ставим свежую версию","Installing the latest version");
            Label(g,title,R(30,67,376,82),27,Ink,true,false);
            if (failed) return;

            bool downloading=state=="downloading";
            string phase = downloading ? T("Скачиваем обновление","Downloading update") :
                           state=="verifying" ? T("Проверяем файлы","Verifying files") :
                           state=="installing" ? T("Устанавливаем обновление","Installing update") :
                           state=="launching" ? T("Запускаем приложение","Starting the app") :
                           T("Ищем новую версию","Looking for a new version");
            Label(g,phase,R(30,181,330,34),17,Ink,true,false);
            bool measured=downloading && total>0;
            double ratio=measured ? Math.Min(1,bytes/total) : 0;
            string details=measured ? Math.Floor(ratio*100).ToString("0")+"%" : "";
            if (downloading && (bytes>0 || total>0)) {
                details+=(details.Length>0 ? "   " : "")+Amount(bytes);
                if (total>0) details+=T(" из "," of ")+Amount(total);
            }
            Label(g,details,R(270,181,312,34),15,Muted,false,true);
            Rectangle track=R(30,224,552,10);
            using(var path=Round(track,P(5)))
            using(var background=new SolidBrush(Color.FromArgb(243,216,232)))
            using(var fill=new SolidBrush(Berry)) {
                g.FillPath(background,path);
                int width=measured ? (int)Math.Round(track.Width*ratio) : track.Width/4;
                if(width>0) {
                    var part=track;
                    part.Width=width;
                    if(!measured) part.X+=(int)((track.Width-width)*(.5-.5*Math.Cos(tick*.23)));
                    using(var segment=Round(part,P(5))) g.FillPath(fill,segment);
                }
            }
            string hint = T("Studio откроется автоматически.","Studio will open automatically.");
            if (localError.Length>0) hint=localError;
            else if (downloading) {
                Label(g,Amount(speed)+T("/с","/s"),R(30,252,322,30),17,Berry,true,false);
                Label(g,hint,R(30,281,322,30),15,Muted,false,false);
                return;
            }
            Label(g,hint,R(30,251,CanSkip ? 322 : 550,63),15,Muted,false,false);
        }
    }
}
