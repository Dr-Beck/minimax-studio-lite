using System;
using System.IO;
using System.Drawing;
using System.Reflection;
using System.Diagnostics;
using System.Windows.Forms;

// Lite. Terms apply to the named third-party components only.
internal static class ComponentTerms {
    static bool ru = System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru";
    static string T(string a, string b) { return ru ? a : b; }
    internal static readonly string[] Files = {"LICENSE", "NOTICE", "SOURCE.txt", "MiniMax-H3-Community-LICENSE.txt", "NVIDIA_RTX_Video_SDK_License.pdf", "COMPONENTS.txt", "Enhancer-MIT-LICENSE.txt"};
    static void Copy(string name, string path) {
        using (var s = typeof(ComponentTerms).Assembly.GetManifestResourceStream(name)) {
            if (s == null) throw new InvalidDataException(name);
            using (var f = new FileStream(path, FileMode.CreateNew, FileAccess.Write)) s.CopyTo(f);
        }
    }
    internal static void Save(string app) {
        string folder = Directory.CreateDirectory(Path.Combine(app,"Studio-Licenses")).FullName;
        foreach (var n in Files) Copy(n,Path.Combine(n == "LICENSE" || n == "NOTICE" ? app : folder,n));
    }
    static void Open(string name) {
        try {
            string dir = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),"Studio-"+Guid.NewGuid().ToString("N"))).FullName;
            string path = Path.Combine(dir, name + (name == "LICENSE" ? ".txt" : ""));
            Copy(name,path);
            Process.Start(new ProcessStartInfo(path){UseShellExecute=true});
        } catch (Exception ex) { MessageBox.Show(ex.Message,"MiniMax Studio"); }
    }
    static LinkLabel Link(SetupPage page, string title, string file) {
        var link = new LinkLabel {
            Text=title, AutoSize=true, UseCompatibleTextRendering=false, LinkColor=SetupPage.Green, ActiveLinkColor=SetupPage.Ink,
            VisitedLinkColor=SetupPage.Green, Margin=new Padding(0,0,page.Px(19),page.Px(6))
        };
        link.LinkClicked += delegate { Open(file); };
        return link;
    }
    internal static Form Build() {
        var page = new SetupPage(ru, 555);
        page.Step.Text = T("1 из 3     Условия","1 of 3     Terms");
        page.Heading.Text = T("Перед установкой","Before you install");
        page.Paragraph(T("Установщик найдёт файлы рядом с собой или скачает их с GitHub (до 5,3 ГБ). Модели вы выберете позже в Studio.",
                         "Setup uses the files next to the installer or downloads them from GitHub (up to 5.3 GB). Choose your models later in Studio."), 8);
        page.Paragraph(T("MiniMax Studio — независимая программа. Код доступен по AGPL-3.0 без гарантий. Для сторонних компонентов действуют отдельные условия.",
                         "MiniMax Studio is an independent application. Studio code is available under AGPL-3.0 without warranty. Third-party components have separate terms."), 14);
        page.Paragraph(T("Базовая лицензия MiniMax H3 исключает ЕС, Великобританию, Республику Корея и США. Ограничения касаются также готовых моделей и результатов. Используйте H3 только там, где у вас есть право. Соблюдайте раздел V и приложение A.",
                         "The MiniMax H3 community license excludes the EU, UK, Republic of Korea and US. This covers existing models and outputs. Use H3 only where authorized. Follow Section V and Exhibit A."), 10);
        page.Paragraph(T("Мастер отдельно скачивает модели H3 и модуль улучшения видео из выпуска Enhancer. К модулю применяются условия RTX Video.",
                         "The wizard downloads H3 models and the video enhancement module separately. The module comes from Enhancer and uses the RTX Video terms."), 10);
        var links = new FlowLayoutPanel {AutoSize=true, WrapContents=true};
        links.Controls.Add(Link(page,"MiniMax H3",Files[3]));
        links.Controls.Add(Link(page,"RTX Video (PDF)",Files[4]));
        links.Controls.Add(Link(page,T("Условия компонентов","Component terms"),Files[5]));
        links.Controls.Add(Link(page,"AGPL-3.0",Files[0]));
        links.Controls.Add(Link(page,T("Исходники","Source"),Files[2]));
        page.Row(links,13);
        var agree = new CheckBox {
            Name="agree", AutoSize=true, UseCompatibleTextRendering=false, CheckAlign=ContentAlignment.MiddleLeft,
            Text=T("Я вправе использовать H3 в своей стране. Принимаю условия H3, включая ограничения на результаты, и условия RTX Video.",
                   "I am authorized to use H3 in my territory. I accept the H3 terms, including restrictions on outputs, and the RTX Video terms.")
        };
        page.PinConsent(agree);
        // Focusing the first license link would scroll past the introduction.
        page.Shown+=delegate { agree.Focus(); page.TopOfPage(); };
        page.Primary.Text = T("К выбору диска","Choose drive");
        page.Primary.DialogResult = DialogResult.OK;
        page.Primary.Enabled = false;
        page.Secondary.DialogResult = DialogResult.Cancel;
        agree.CheckedChanged += delegate { page.Primary.Enabled = agree.Checked; };
        page.AcceptButton = page.Primary;
        page.CancelButton = page.Secondary;
        return page;
    }
    internal static bool Confirm() { using(var f=Build()) return f.ShowDialog()==DialogResult.OK; }
}

// System-DPI aware. Keep standard window commands, tab navigation and native focus cues.
// The body scrolls independently so the actions stay reachable on a small laptop.
internal class SetupPage : Form {
    internal static readonly Color Ink = Color.FromArgb(22,35,28);
    internal static readonly Color Green = Color.FromArgb(39,102,45);
    internal static readonly Color Muted = Color.FromArgb(80,95,86);
    static readonly Color Lime = Color.FromArgb(207,245,74);
    readonly float scale;
    readonly bool russian;
    readonly Panel viewport;
    readonly TableLayoutPanel content;
    internal readonly Label Step, Heading;
    protected readonly Label FooterNote;
    internal readonly Button Primary, Secondary;
    internal int Px(int n) { return (int)Math.Round(n*scale); }
    protected string T(string a,string b) { return russian ? a : b; }
    protected Font Type(float size,bool bold) { return new Font("Segoe UI",size,bold ? FontStyle.Bold : FontStyle.Regular); }

    internal SetupPage(bool ru,int height) {
        russian=ru;
        AutoScaleMode=AutoScaleMode.None;
        using (var g=Graphics.FromHwnd(IntPtr.Zero)) scale=g.DpiX/96f;
        Text=T("Установка MiniMax Studio Lite","MiniMax Studio Lite Setup");
        StartPosition=FormStartPosition.CenterScreen;
        Font=Type(10,false);
        BackColor=Color.White;
        ForeColor=Ink;
        var area=Screen.FromPoint(Cursor.Position).WorkingArea;
        MinimumSize=new Size(Math.Min(Px(490),area.Width),Math.Min(Px(330),area.Height));
        ClientSize=new Size(Math.Min(Px(740),area.Width-Px(24)),Math.Min(Px(height),area.Height-Px(65)));

        var header=new Panel { Dock=DockStyle.Top, Height=Px(76), BackColor=Color.FromArgb(18,35,26), Padding=new Padding(Px(26),0,Px(30),0) };
        var brand=new Label { Text="MiniMax Studio Lite", Font=Type(15,true), ForeColor=Color.White,
                              Dock=DockStyle.Fill, TextAlign=ContentAlignment.MiddleLeft };
        Step=new Label { Dock=DockStyle.Right, Width=Px(156), ForeColor=Lime, TextAlign=ContentAlignment.MiddleRight };
        header.Controls.Add(brand);
        header.Controls.Add(Step);
        using (var stream=typeof(SetupPage).Assembly.GetManifestResourceStream("studio-icon.png")) {
            if (stream!=null) {
                using (var original=Image.FromStream(stream)) {
                    var logo=new PictureBox { Dock=DockStyle.Left, Width=Px(63), Padding=new Padding(0,Px(12),Px(11),Px(12)),
                                              SizeMode=PictureBoxSizeMode.Zoom, Image=new Bitmap(original) };
                    logo.Disposed+=delegate { logo.Image.Dispose(); };
                    header.Controls.Add(logo);
                }
                Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            }
        }
        var actions=new FlowLayoutPanel { Dock=DockStyle.Bottom, Height=Px(77), FlowDirection=FlowDirection.RightToLeft,
            WrapContents=false, BackColor=Color.FromArgb(246,248,245), Padding=new Padding(0,Px(17),Px(30),0) };
        actions.Paint+=delegate(object sender,PaintEventArgs e) { e.Graphics.DrawLine(Pens.Gainsboro,0,0,actions.Width,0); };
        Primary=MakeButton("next","",true);
        Secondary=MakeButton("cancel",T("Отмена","Cancel"),false);
        actions.Controls.Add(Primary);
        actions.Controls.Add(Secondary);
        FooterNote=new Label { Visible=false, ForeColor=Muted, TextAlign=ContentAlignment.MiddleLeft,
            UseCompatibleTextRendering=false, Height=Px(41), Margin=Padding.Empty };
        actions.Controls.Add(FooterNote);
        Action fit=delegate {
            bool compact=ClientSize.Height<Px(435);
            header.Height=Px(compact ? 64 : 76);
            actions.Height=Px(compact ? 65 : 77);
            actions.Padding=new Padding(0,Px(compact ? 11 : 17),Px(30),0);
            FooterNote.Width=Math.Max(1,ClientSize.Width-Px(190));
        };
        ClientSizeChanged+=delegate { fit(); };
        fit();

        viewport=new Panel { Dock=DockStyle.Fill, AutoScroll=true, TabIndex=0 };
        content=new TableLayoutPanel { Dock=DockStyle.Top, ColumnCount=1, RowCount=0, AutoSize=true,
            AutoSizeMode=AutoSizeMode.GrowAndShrink, Padding=new Padding(Px(30),Px(21),Px(30),Px(17)) };
        content.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
        viewport.Controls.Add(content);
        actions.TabIndex=2;
        Controls.Add(viewport);
        Controls.Add(actions);
        Controls.Add(header);
        Heading=Paragraph("",0);
        Heading.Font=Type(18,true);
    }
    internal void PinConsent(CheckBox agree) {
        // Keep the complete consent visible next to Continue even if the terms
        // scroll. Classic CheckBox otherwise reports just one line of text.
        var strip=new Panel { Dock=DockStyle.Bottom, Padding=new Padding(Px(30),Px(5),Px(30),Px(15)), TabIndex=1 };
        agree.AutoSize=false;
        agree.Dock=DockStyle.Fill;
        strip.Controls.Add(agree);
        strip.Resize+=delegate {
            int width=Math.Max(1,strip.ClientSize.Width-strip.Padding.Horizontal-Px(30));
            int height=TextRenderer.MeasureText(agree.Text,agree.Font,new Size(width,Int32.MaxValue),
                TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix).Height+Px(7)+strip.Padding.Vertical;
            if(strip.Height!=height) strip.Height=height;
        };
        Controls.Add(strip);
        Controls.SetChildIndex(strip,1);
    }
    protected Button MakeButton(string name,string text,bool primary) {
        var button=new Button {
            Name=name, Text=text, FlatStyle=FlatStyle.Flat, UseVisualStyleBackColor=false,
            ForeColor=Ink, BackColor=primary ? Lime : Color.White, Font=Type(10,primary),
            Size=new Size(Px(primary ? 182 : 120),Px(41)), Margin=new Padding(Px(10),0,0,0), Cursor=Cursors.Hand
        };
        button.FlatAppearance.BorderColor=primary ? Lime : Color.FromArgb(157,169,160);
        button.FlatAppearance.MouseOverBackColor=primary ? Color.FromArgb(190,231,57) : Color.FromArgb(234,240,231);
        if (primary) button.EnabledChanged+=delegate {
            button.BackColor=button.Enabled ? Lime : Color.FromArgb(229,233,226);
            button.FlatAppearance.BorderColor=button.BackColor;
        };
        return button;
    }
    internal void Row(Control c,int gap) {
        c.Dock=DockStyle.Fill;
        c.Margin=new Padding(0,Px(gap),0,0);
        int row=content.RowCount++;
        content.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        content.Controls.Add(c,0,row);
    }
    internal Label Paragraph(string text,int gap) {
        var label=new Label { Text=text, AutoSize=true, UseMnemonic=false, UseCompatibleTextRendering=false };
        Row(label,gap);
        return label;
    }
    internal void TopOfPage() { viewport.AutoScrollPosition=Point.Empty; }
}

// The foreground advances only on measured progress. Unknown-duration operations
// use the native marquee so unpacking never looks like a frozen download.
internal sealed class SetupWindow : SetupPage {
    public event Action BrowseRequested, InstallRequested, CancelRequested, LaunchRequested;
    enum ScreenState { Folder, Installing, Stopping, Success, Error, Cancelled }
    ScreenState state;
    readonly Label hint, operation, metrics, destination, percent;
    readonly TextBox parent, path, details;
    readonly Panel picker, meter;
    readonly ProgressBar bar;
    readonly LinkLabel openFolder;

    public string ParentPath {
        get { return parent.Text.Trim(); }
        set { parent.Text=value ?? ""; }
    }
    public SetupWindow(bool russian) : base(russian,445) {
        hint=Paragraph("",9);
        hint.ForeColor=Muted;
        picker=new Panel { Height=Px(43) };
        var browse=MakeButton("browse",T("Выбрать диск…","Browse drives…"),false);
        browse.Dock=DockStyle.Right;
        browse.Width=Px(161);
        browse.Click+=delegate { if(BrowseRequested!=null) BrowseRequested(); };
        parent=new TextBox { Name="parentPath", Font=Type(12,false), Dock=DockStyle.Top,
                             AccessibleName=T("Диск или папка","Drive or folder") };
        var field=new Panel { Dock=DockStyle.Fill, Padding=new Padding(0,Px(6),Px(12),0) };
        field.Controls.Add(parent);
        picker.Controls.Add(field);
        picker.Controls.Add(browse);
        Row(picker,21);
        operation=Paragraph("",15);
        operation.Font=Type(12,false);
        metrics=Paragraph("",5);
        metrics.Font=Type(15,true);
        metrics.ForeColor=Green;
        meter=new Panel { Height=Px(34) };
        percent=new Label { Dock=DockStyle.Right, Width=Px(78), TextAlign=ContentAlignment.MiddleRight, Font=Type(14,true) };
        var track=new Panel { Dock=DockStyle.Fill, Padding=new Padding(0,Px(10),0,Px(10)) };
        bar=new ProgressBar { Name="progress", Dock=DockStyle.Fill, MarqueeAnimationSpeed=30 };
        track.Controls.Add(bar);
        meter.Controls.Add(track);
        meter.Controls.Add(percent);
        Row(meter,9);
        details=new TextBox { Name="details", ReadOnly=true, Multiline=true, ScrollBars=ScrollBars.Vertical,
            Height=Px(80), BackColor=Color.White, ForeColor=Color.FromArgb(146,37,25),
            AccessibleName=T("Подробности ошибки","Error details") };
        Row(details,16);
        destination=Paragraph(T("Папка установки","Installation folder"),18);
        destination.ForeColor=Muted;
        path=new TextBox { Name="destination", ReadOnly=true, BorderStyle=BorderStyle.None, BackColor=Color.White,
            ForeColor=Ink, Font=Type(11,true), AccessibleName=destination.Text };
        Row(path,4);
        openFolder=new LinkLabel { Text=T("Открыть папку","Open folder"), AutoSize=true, LinkColor=Green, ActiveLinkColor=Ink };
        openFolder.LinkClicked+=delegate {
            try { Process.Start(new ProcessStartInfo(path.Text){UseShellExecute=true}); }
            catch(Exception ex) { MessageBox.Show(this,ex.Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Warning); }
        };
        Row(openFolder,12);
        parent.TextChanged+=delegate { PreviewPath(); };
        Primary.Click+=delegate {
            switch(state) {
                case ScreenState.Folder: if(InstallRequested!=null) InstallRequested(); break;
                case ScreenState.Error:
                case ScreenState.Cancelled: SetBusy(false); break;
                case ScreenState.Success: if(LaunchRequested!=null) LaunchRequested(); else Close(); break;
            }
        };
        Secondary.Click+=delegate {
            if(state==ScreenState.Installing) { if(CancelRequested!=null) CancelRequested(); }
            else if(state!=ScreenState.Stopping) Close();
        };
        // Form.CancelButton sets DialogResult.Cancel automatically. Keep the busy
        // window alive until the worker has acknowledged cancellation.
        CancelButton=Secondary;
        Secondary.DialogResult=DialogResult.None;
        SetBusy(false);
    }
    void PreviewPath() {
        string root=ParentPath.Trim('"');
        if(root.Length==2 && root[1]==':') root+="\\";
        if(root.Length!=0) {
            // Match the installer's absolute destination, including pasted
            // quoted paths. Let the worker report invalid paths on submission.
            try { root=Path.GetFullPath(root); }
            catch(ArgumentException) {}
            catch(NotSupportedException) {}
            catch(PathTooLongException) {}
            catch(System.Security.SecurityException) {}
        }
        path.Text=root.Length==0 ? T("Выберите диск или введите путь выше","Choose a drive or enter a path above")
            : root.TrimEnd('\\','/')+@"\MiniMax Studio";
        path.SelectionStart=0;
        if(state==ScreenState.Folder) Primary.Enabled=root.Length!=0;
    }
    void Change(ScreenState value,string title,string explanation,string action) {
        state=value;
        bool folder=value==ScreenState.Folder, active=value==ScreenState.Installing || value==ScreenState.Stopping;
        bool done=value==ScreenState.Success;
        Step.Text=folder ? T("2 из 3     Папка","2 of 3     Folder") : T("3 из 3     Установка","3 of 3     Install");
        Heading.Text=title;
        hint.Text=explanation;
        FooterNote.Visible=value==ScreenState.Installing;
        FooterNote.Text=explanation;
        hint.Visible=explanation.Length!=0 && value!=ScreenState.Installing;
        picker.Visible=folder;
        openFolder.Visible=done;
        operation.Visible=metrics.Visible=false;
        meter.Visible=active;
        details.Visible=value==ScreenState.Error;
        Primary.Visible=!active;
        Primary.Text=action;
        Primary.Enabled=true;
        Secondary.Visible=!done || LaunchRequested!=null;
        Secondary.Enabled=value!=ScreenState.Stopping;
        Secondary.Text=active ? T("Отменить","Cancel") : folder ? T("Отмена","Cancel") : T("Закрыть","Close");
        AcceptButton=active ? null : Primary;
        if(!active) bar.Style=ProgressBarStyle.Blocks;
        PreviewPath();
        TopOfPage();
        if(Visible) {
            if(folder) parent.Focus();
            else if(active) Heading.Select();
            else Primary.Focus();
        }
    }
    public void SetBusy(bool busy) {
        if(!busy) {
            Change(ScreenState.Folder,T("Куда установить Studio?","Where should Studio be installed?"),
                T("Выберите диск или введите путь. Установщик создаст там папку MiniMax Studio.",
                  "Choose a drive or enter a path. Setup will create a MiniMax Studio folder there."),
                T("Установить","Install"));
            return;
        }
        Change(ScreenState.Installing,T("Устанавливаем Studio","Installing Studio"),
               T("Окно можно свернуть. Установка продолжится.","You can minimize this window while setup continues."),"");
        ShowProgress(T("Подготовка файлов…","Preparing files…"));
    }
    public void ShowProgress(string text) { ShowProgress(text,-1); }
    public void ShowProgress(string text,int progress) {
        if(state!=ScreenState.Installing) return;
        string[] lines=(text ?? "").Split(new char[]{'\n'},2);
        operation.Text=lines[0].TrimEnd();
        operation.Visible=operation.Text.Length!=0;
        metrics.Text=lines.Length>1 ? lines[1].Trim() : "";
        metrics.Visible=metrics.Text.Length!=0;
        SetMeter(progress);
    }
    void SetMeter(int progress) {
        bool known=progress>=0;
        var style=known ? ProgressBarStyle.Continuous : ProgressBarStyle.Marquee;
        if(bar.Style!=style) bar.Style=style;
        percent.Visible=known;
        if(known) {
            bar.Value=Math.Min(100,progress);
            percent.Text=bar.Value+"%";
        }
    }
    public void ShowCancelling() {
        Change(ScreenState.Stopping,T("Отменяем установку","Cancelling installation"),
               T("Дожидаемся остановки текущей операции. Окно можно свернуть.",
                 "Waiting for the current operation to stop. You can minimize this window."),"");
        SetMeter(-1);
        Secondary.Text=T("Отменяем…","Cancelling…");
    }
    public void ShowSuccess() { ShowSuccess(T("Запустите MiniMax Studio.exe в папке установки.","Run MiniMax Studio.exe in the installation folder.")); }
    public void ShowSuccess(string message) {
        Change(ScreenState.Success,T("Studio установлена","Studio is installed"),message,
               LaunchRequested!=null ? T("Запустить Studio","Launch Studio") : T("Готово","Finish"));
    }
    public void ShowError(string message) {
        details.Text=message;
        details.SelectionStart=0;
        Change(ScreenState.Error,T("Не удалось установить Studio","Setup could not install Studio"),
               T("Можно вернуться к выбору папки и повторить установку.","You can return to the folder selection and try again."),
               T("К выбору папки","Choose folder"));
    }
    public void ShowCancelled(string message) {
        Change(ScreenState.Cancelled,T("Установка отменена","Installation cancelled"),message,T("Начать заново","Start again"));
    }
}
