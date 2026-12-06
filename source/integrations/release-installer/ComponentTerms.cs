using System;
using System.IO;
using System.Drawing;
using System.Drawing.Drawing2D;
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
            VisitedLinkColor=SetupPage.Green, Margin=new Padding(0,0,page.Px(10),page.Px(6))
        };
        link.LinkClicked += delegate { Open(file); };
        return link;
    }
    internal static Form Build() {
        var page = new SetupPage(ru, 580);
        page.Step.Text = T("1 из 3     Условия","1 of 3     Terms");
        page.Heading.Text = T("Перед установкой","Before you install");
        double size = Installer.CompatibleBytes / 1000000000.0;
        page.Paragraph(size > 0 ? String.Format(T(
            "Установщик скачает Studio ({0:N1} ГБ). При первом запуске Studio сама загрузит совместимый движок и эффекты (около 4,3 ГБ).",
            "Setup downloads Studio ({0:N1} GB). On first launch Studio downloads the compatible engine and effects automatically (about 4.3 GB)."), size)
            : T("Установщик скачает Studio (5,3 ГБ). При первом запуске Studio сама подготовит движки и эффекты (около 1,5 ГБ).",
                "Setup downloads Studio (5.3 GB). On first launch Studio sets up the engines and effects automatically (about 1.5 GB)."), 8);
        page.Paragraph(T("MiniMax Studio — независимая программа. Код доступен по AGPL-3.0 без гарантий. Для сторонних компонентов действуют отдельные условия.",
                         "MiniMax Studio is an independent application. Studio code is available under AGPL-3.0 without warranty. Third-party components have separate terms."), 14);
        page.Paragraph(T("Базовая лицензия MiniMax H3 исключает ЕС, Великобританию, Республику Корея и США. Ограничения касаются также готовых моделей и результатов. Используйте H3 только там, где у вас есть право. Соблюдайте раздел V и приложение A.",
                         "The MiniMax H3 community license excludes the EU, UK, Republic of Korea and US. This covers existing models and outputs. Use H3 only where authorized. Follow Section V and Exhibit A."), 10);
        page.Paragraph(T("Можно подключить папку ComfyUI или скачать модели для видео (63,6 ГБ). Сценарист загружается отдельно. Qwen 9B занимает 6,6 ГБ, Qwen 27B — 13 ГБ.",
                         "Link a ComfyUI folder or download the video models (63.6 GB). Writer models download separately. Qwen 9B takes 6.6 GB and Qwen 27B takes 13 GB."), 10);
        var links = new FlowLayoutPanel {AutoSize=true, WrapContents=true};
        links.Controls.Add(Link(page,"MiniMax H3",Files[3]));
        links.Controls.Add(Link(page,"RTX Video (PDF)",Files[4]));
        links.Controls.Add(Link(page,"Maxine (PDF)","NVIDIA-Software-License-Agreement-2025.05.05.pdf"));
        links.Controls.Add(Link(page,T("Условия компонентов","Component terms"),Files[5]));
        links.Controls.Add(Link(page,"AGPL-3.0",Files[0]));
        var source=Link(page,T("Исходники","Source"),Files[2]);
        source.Margin=new Padding(0,0,0,page.Px(6));
        links.Controls.Add(source);
        page.Row(links,13);
        var agree = new SweetCheck {
            Name="agree", AutoSize=true, UseCompatibleTextRendering=false, CheckAlign=ContentAlignment.MiddleLeft,
            Text=T("Я вправе использовать H3 в своей стране. Принимаю условия H3, включая ограничения на результаты, и условия NVIDIA RTX Video и Maxine.",
                   "I am authorized to use H3 in my territory. I accept the H3 terms, including restrictions on outputs, and the NVIDIA RTX Video and Maxine terms.")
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
    internal static readonly Color Ink=Candy.Ink, Green=Color.FromArgb(9,105,87), Muted=Color.FromArgb(91,77,97);
    protected readonly Image Mascot;
    readonly Image folderArt, finishArt;
    readonly Panel illustration;
    Image currentArt;
    bool showArt=true;
    bool stagePage;
    static Image LoadArt(string file) {
        using(var stream=typeof(SetupPage).Assembly.GetManifestResourceStream(file)) {
            if(stream==null) return null;
            using(var image=Image.FromStream(stream)) return new Bitmap(image);
        }
    }
    protected void SetArt(bool visible,bool folder,bool done) {
        stagePage=true;
        currentArt=(done ? finishArt : folder ? folderArt : null) ?? Mascot;
        showArt=visible;
        FitArt();
        illustration.Invalidate();
    }
    void FitArt() {
        illustration.Visible=showArt && currentArt!=null && ClientSize.Width>=Px(590);
        illustration.Width=stagePage ? Math.Min(Px(275),ClientSize.Width*31/100) : Math.Min(Px(238),ClientSize.Width/4);
    }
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
        BackColor=Candy.Cream;
        ForeColor=Ink;
        var area=Screen.FromPoint(Cursor.Position).WorkingArea;
        MinimumSize=new Size(Math.Min(Px(490),area.Width),Math.Min(Px(330),area.Height));
        ClientSize=new Size(Math.Min(Px(806),area.Width-Px(24)),Math.Min(Px(height),area.Height-Px(65)));

        Mascot=LoadArt("kawaii.png");
        folderArt=LoadArt("kawaii-folder.png");
        finishArt=LoadArt("kawaii-finish.png");
        currentArt=Mascot;
        Disposed+=delegate {
            if(Mascot!=null) Mascot.Dispose();
            if(folderArt!=null) folderArt.Dispose();
            if(finishArt!=null) finishArt.Dispose();
        };
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        var header=new Panel { Dock=DockStyle.Top, BackColor=Candy.Mint, Padding=new Padding(Px(83),0,Px(28),0) };
        var brand=new Label { Text="MiniMax Studio Lite", Font=Type(16,true), ForeColor=Ink,
                              Dock=DockStyle.Fill, TextAlign=ContentAlignment.MiddleLeft };
        Step=new Label { Dock=DockStyle.Right, Width=Px(164), Font=Type(10,true), ForeColor=Ink,
                         TextAlign=ContentAlignment.MiddleRight, UseCompatibleTextRendering=false };
        header.Controls.Add(brand);
        header.Controls.Add(Step);
        header.Paint+=delegate(object sender,PaintEventArgs e) {
            var g=e.Graphics;
            g.SmoothingMode=SmoothingMode.AntiAlias;
            Candy.Slate(g,Px(49),header.Height/2f,Math.Min(Px(46),header.Height*.69f));
        };
        illustration=new Panel { Dock=DockStyle.Right };
        illustration.Paint+=delegate(object sender,PaintEventArgs e) {
            int width=illustration.Width-Px(20);
            int side=Math.Min(width,illustration.Height-Px(16));
            Candy.Art(e.Graphics,new Rectangle(0,Math.Max(Px(8),(illustration.Height-side)/3),side,side),currentArt);
        };
        illustration.Resize+=delegate { illustration.Invalidate(); };
        var actions=new FlowLayoutPanel { Dock=DockStyle.Bottom, FlowDirection=FlowDirection.RightToLeft,
            WrapContents=false, BackColor=Candy.Cream };
        Primary=MakeButton("next","",true);
        Secondary=MakeButton("cancel",T("Отмена","Cancel"),false);
        actions.Controls.Add(Primary);
        actions.Controls.Add(Secondary);
        FooterNote=new Label { Visible=false, ForeColor=Muted, TextAlign=ContentAlignment.MiddleLeft,
            UseCompatibleTextRendering=false, Height=Px(41), Margin=Padding.Empty };
        actions.Controls.Add(FooterNote);
        Action fit=delegate {
            bool compact=ClientSize.Height<Px(470);
            FitArt();
            header.Height=Px(compact ? 51 : 70);
            header.Invalidate();
            actions.Height=Px(compact ? 60 : 76);
            actions.Padding=new Padding(0,Px(compact ? 8 : 15),Px(30),0);
            FooterNote.Width=Math.Max(1,ClientSize.Width-Px(180));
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
        Controls.Add(illustration);
        Controls.Add(actions);
        Controls.Add(header);
        Heading=Paragraph("",0);
        Heading.Font=Type(19,true);
    }
    internal void PinConsent(CheckBox agree) {
        // Keep the complete consent visible next to Continue even if the terms
        // scroll. Classic CheckBox otherwise reports just one line of text.
        var strip=new Panel { BackColor=Color.FromArgb(255,236,235), Dock=DockStyle.Bottom, Padding=new Padding(Px(30),Px(10),Px(30),Px(10)), TabIndex=1 };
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
        Controls.SetChildIndex(strip,2);
    }
    protected Button MakeButton(string name,string text,bool primary) {
        return new SweetButton {
            Name=name, Text=text, PrimaryStyle=primary, FlatStyle=FlatStyle.Flat, UseVisualStyleBackColor=false,
            ForeColor=Ink, Font=Type(10,true), Size=new Size(Px(primary ? 190 : 120),Px(44)),
            Margin=new Padding(Px(9),0,0,0), Cursor=Cursors.Hand
        };
    }
    protected void FitBody(bool compact) {
        int top=compact ? 9 : 18;
        if(showArt) top+=Math.Min(95,Math.Max(0,(int)(ClientSize.Height/scale-435)/2));
        content.Padding=new Padding(Px(compact ? 20 : 29),Px(top),Px(compact ? 20 : 29),Px(compact ? 5 : 13));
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
// use a moving stripe so unpacking never looks like a frozen download.
internal sealed class SetupWindow : SetupPage {
    public event Action BrowseRequested, InstallRequested, CancelRequested, LaunchRequested;
    public Func<string,long> SavedBytes;
    public Func<string,string> FindInstalled;
    public Func<string,Installer.ExistingAction> InstalledAction;
    public void SetDestination(string folder) { path.Text=folder; FitPath(); }
    public bool FreshStart { get; private set; }
    readonly Button restart;
    enum ScreenState { Folder, Installing, Stopping, Success, Error, Cancelled }
    ScreenState state;
    readonly Label hint, operation, metrics, destination, percent;
    readonly TextBox parent, path, details;
    readonly Panel picker, meter;
    readonly CandyMeter bar;
    readonly Button openFolder;
    readonly Label space;
    readonly Timer spaceDelay=new Timer { Interval=280 };
    readonly Timer rotate=new Timer { Interval=10500 };
    readonly ToolTip help=new ToolTip();
    readonly StoryCard feature;
    readonly Label featureTitle, featureBody, position;
    readonly Button pause, example, copy;
    readonly string[][] stories;
    int slide, pathVersion;
    bool paused, showingExample;

    public string ParentPath {
        get { return parent.Text.Trim(); }
        set { parent.Text=value ?? ""; }
    }
    public SetupWindow(bool russian) : base(russian,532) {
        stories=Stories(russian);
        FooterNote.AutoEllipsis=true;
        FooterNote.UseMnemonic=false;
        hint=Paragraph("",9);
        hint.ForeColor=Muted;
        picker=new Panel { Height=Px(43) };
        var browse=MakeButton("browse",T("Выбрать диск…","Browse drives…"),false);
        browse.Dock=DockStyle.Right;
        browse.Width=Px(161);
        browse.Click+=delegate { if(BrowseRequested!=null) BrowseRequested(); };
        parent=new TextBox { Name="parentPath", Font=Type(12,false), Dock=DockStyle.Top,
                             AccessibleName=T("Диск или папка","Drive or folder") };
        parent.BorderStyle=BorderStyle.None;
        var field=new Panel { Dock=DockStyle.Fill, Padding=new Padding(0,0,Px(10),0) };
        var frame=new SoftField { Dock=DockStyle.Fill, Padding=new Padding(Px(13),Px(10),Px(13),0) };
        parent.Enter+=delegate { frame.Invalidate(); };
        parent.Leave+=delegate { frame.Invalidate(); };
        frame.Click+=delegate { parent.Focus(); };
        frame.Controls.Add(parent);
        field.Controls.Add(frame);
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
        var track=new Panel { Dock=DockStyle.Fill, Padding=new Padding(0,Px(6),0,Px(6)) };
        bar=new CandyMeter { Name="progress", Dock=DockStyle.Fill, AccessibleName=T("Ход установки","Installation progress") };
        track.Controls.Add(bar);
        meter.Controls.Add(track);
        meter.Controls.Add(percent);
        Row(meter,9);
        feature=new StoryCard { Mascot=Mascot, Name="features", ColumnCount=1, RowCount=3, AutoSize=true,
            AutoSizeMode=AutoSizeMode.GrowAndShrink, BackColor=Candy.Peach,
            Padding=new Padding(Px(17),Px(12),Px(17),Px(10)) };
        feature.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
        for(int i=0;i<3;i++) feature.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        featureTitle=new Label { Name="featureTitle", AutoSize=true, Dock=DockStyle.Fill,
            ForeColor=Color.FromArgb(116,42,83), Font=Type(14,true), Margin=Padding.Empty, UseMnemonic=false, UseCompatibleTextRendering=false };
        featureBody=new Label { Name="featureBody", AutoSize=true, Dock=DockStyle.Fill,
            Margin=new Padding(0,Px(5),0,Px(8)), UseMnemonic=false, UseCompatibleTextRendering=false };
        var controls=new FlowLayoutPanel { AutoSize=true, WrapContents=true, Margin=Padding.Empty, Dock=DockStyle.Fill };
        var previous=StoryButton("previous","‹",T("Предыдущая возможность","Previous feature"),33);
        var next=StoryButton("nextFeature","›",T("Следующая возможность","Next feature"),33);
        previous.Font=next.Font=Type(14,true);
        position=new Label { Size=new Size(Px(44),Px(34)), Margin=Padding.Empty, TextAlign=ContentAlignment.MiddleCenter };
        pause=StoryButton("pause","","",110);
        example=StoryButton("example","","",138);
        copy=StoryButton("copy",T("Копировать","Copy"),T("Скопировать пример","Copy example"),110);
        previous.Click+=delegate { Advance(-1); };
        next.Click+=delegate { Advance(1); };
        pause.Click+=delegate { paused=!paused; showingExample=false; RenderStory(); };
        example.Click+=delegate { showingExample=!showingExample; RenderStory(); };
        copy.Click+=delegate {
            try { Clipboard.SetText(stories[slide][2]); copy.Text=T("Скопировано","Copied"); }
            catch(System.Runtime.InteropServices.ExternalException) { copy.Text=T("Ещё раз","Retry"); }
        };
        // Copy takes the place of Pause while the example is held on screen.
        controls.Controls.AddRange(new Control[]{previous,position,next,pause,copy,example});
        feature.Controls.Add(featureTitle,0,0);
        feature.Controls.Add(featureBody,0,1);
        feature.Controls.Add(controls,0,2);
        Row(feature,15);
        rotate.Tick+=delegate { Advance(1); };
        Resize+=delegate {
            if(state==ScreenState.Installing) FitProgress();
            else FitBody(ClientSize.Height<Px(490));
        };
        Disposed+=delegate { rotate.Dispose(); spaceDelay.Dispose(); help.Dispose(); };
        details=new TextBox { Name="details", ReadOnly=true, Multiline=true, ScrollBars=ScrollBars.Vertical,
            BorderStyle=BorderStyle.None, Height=Px(72), BackColor=Color.White, ForeColor=Color.FromArgb(146,37,25),
            AccessibleName=T("Подробности ошибки","Error details") };
        var errorField=new SoftField { Height=Px(90), Padding=new Padding(Px(12),Px(10),Px(12),Px(10)) };
        details.Dock=DockStyle.Fill;
        errorField.Controls.Add(details);
        Row(errorField,16);
        destination=Paragraph(T("Папка установки","Installation folder"),18);
        destination.ForeColor=Muted;
        path=new TextBox { Name="destination", ReadOnly=true, BorderStyle=BorderStyle.None, BackColor=Candy.Cream,
            ForeColor=Ink, Font=Type(11,true), AccessibleName=destination.Text };
        path.Multiline=true;
        path.WordWrap=true;
        path.AutoSize=false;
        path.ShortcutsEnabled=true;
        Row(path,4);
        path.Dock=DockStyle.Top;
        path.SizeChanged+=delegate { FitPath(); };
        path.HandleCreated+=delegate { FitPath(); };
        space=Paragraph("",9);
        space.ForeColor=Muted;
        spaceDelay.Tick+=delegate { spaceDelay.Stop(); ReadSpace(pathVersion,path.Text); };
        openFolder=MakeButton("openFolder",T("Открыть папку","Open folder"),false);
        openFolder.Width=Px(176);
        openFolder.Click+=delegate {
            try { Process.Start(new ProcessStartInfo(path.Text){UseShellExecute=true}); }
            catch(Exception ex) { MessageBox.Show(this,ex.Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Warning); }
        };
        Row(openFolder,12);
        openFolder.Dock=DockStyle.None;
        openFolder.Anchor=AnchorStyles.Top | AnchorStyles.Left;
        restart=MakeButton("restart",T("Начать заново…","Start over…"),false);
        restart.Width=Px(155);
        restart.Visible=false;
        Primary.Parent.Controls.Add(restart);
        Primary.Parent.Controls.SetChildIndex(restart,1);
        restart.Click+=delegate {
            if(MessageBox.Show(this,T("Удалить скачанные части этой установки и начать заново? Чтобы сохранить их, выберите «Нет» и нажмите «Продолжить установку».",
                "Discard the saved downloads for this installation and start over? Select No to keep them and resume."),
                Text,MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
            FreshStart=true;
            try { if(InstallRequested!=null) InstallRequested(); } finally { FreshStart=false; }
        };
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
    Button StoryButton(string name,string text,string description,int width) {
        var b=MakeButton(name,text,false);
        b.Size=new Size(Px(width),Px(35));
        b.Font=Type(9.5f,true);
        b.Margin=new Padding(0,0,Px(5),Px(3));
        b.AccessibleName=description;
        if(description.Length>0) help.SetToolTip(b,description);
        return b;
    }
    static string[][] Stories(bool ru) {
        return ru ? new string[][] {
            new[]{"Какой ролик вы хотите снять?", "Мы создали Studio, чтобы каждый мог попробовать себя в кино. Не нужно разбираться, какие узлы соединить и куда положить модели. Начните с идеи. Опишите, что зритель увидит и услышит.", "На рассвете бумажный кораблик плывёт по луже. Камера опускается к самой воде. В отражении проплывают облака, рядом щебечут птицы."},
            new[]{"Оживите фотографию", "Выберите снимок для первого кадра. Опишите, что в нём должно двигаться и куда направить камеру. Для начала хватит одного действия.", "Человек медленно поворачивается к окну и улыбается. Камера остаётся на месте, за окном шумит дождь."},
            new[]{"Задайте начало и финал", "Добавьте первый и последний кадры. Например, покажите пустую мастерскую и готовую картину. В описании подскажите, как одна сцена переходит в другую.", "Первый кадр — чистый холст, последний — готовый пейзаж. В ускоренной съёмке кисть наносит краску слой за слоем. Камера неподвижна."},
            new[]{"Меняйте видео словами", "Откройте исходный ролик в редакторе. Опишите, что хотите изменить, и уточните, какие детали важно сохранить.", "Перенеси сцену в осенний парк. Сохрани движения человека, его одежду и ракурс камеры. По дорожке ветер гонит жёлтые листья."},
            new[]{"Продолжите удачный дубль", "Когда хочется задержаться в сцене подольше, продолжите готовый ролик. Подскажите следующее действие и направление движения камеры.", "Камера продолжает следовать за велосипедистом. Он выезжает из тени на набережную. Вдали открывается море, слышен прибой."},
            new[]{"Придумайте целую историю", "Подключите сценариста и задайте сюжет и длительность. Он поможет разбить историю на сцены. Перед генерацией можно поправить каждую из них.", "Придумай короткий фильм без слов о том, как бумажный кораблик добирается из двора до моря. Начни с крупного плана и закончи общим планом на закате."},
            new[]{"Добавьте звук в описание", "Шаги по снегу, скрип двери или короткая реплика помогают рассказать историю. Попробуйте описать, какие звуки слышны рядом и какие доносятся издалека.", "Ночью смотритель открывает дверь маяка. Рядом звенят ключи, внизу разбиваются волны. Он тихо говорит «Пора зажигать свет»."},
            new[]{"Работайте над своими проектами", "Мастер поможет скачать и подключить модели. После настройки вы сможете создавать видео на своей видеокарте. Пока идёт установка, выберите идею для первого ролика.", "На столе лежит открытый альбом. Нарисованная птица расправляет крылья, взлетает со страницы и кружит над столом. Слышен шелест бумаги."}
        } : new string[][] {
            new[]{"What would you like to film?", "We built Studio so anyone can try filmmaking. Studio connects the nodes and puts models in place for you. Start with an idea. Describe what your audience will see and hear.", "At sunrise a paper boat floats across a puddle. The camera lowers to the water. Clouds drift past in the reflection and birds sing nearby."},
            new[]{"Bring a photo to life", "Use a photo as your first frame. Describe what moves and where the camera goes. One small gesture is enough to get started.", "The person slowly turns toward the window and smiles. The camera stays still. Rain taps against the glass."},
            new[]{"Choose the first and last frames", "Give Studio two images and describe what happens between them. Try a blank canvas and a finished painting.", "A brush paints the landscape layer by layer in time lapse, starting on the blank canvas and ending on the finished painting. The camera stays still."},
            new[]{"Edit video in words", "Open a clip in the editor. Describe what you want to change and which details you want to keep.", "Move the scene to a park in autumn. Keep the person's movements, clothes and camera angle. Yellow leaves blow across the path."},
            new[]{"Continue a favorite take", "If you want to stay in a scene a little longer, extend the clip. Tell Studio what happens next and how the camera moves.", "The camera keeps following the cyclist out of the shade and onto the promenade. The sea comes into view. Waves break in the distance."},
            new[]{"Plan a whole story", "Connect the writer, give it a story and choose a duration. It can break the story into scenes for you to review and edit before generation.", "Plan a short film without dialogue about a paper boat traveling from a courtyard to the sea. Start with a close-up and finish with a wide shot at sunset."},
            new[]{"Describe the sound", "Footsteps in snow, a creaking door or a single line of dialogue can tell a story. Try describing sounds nearby and in the distance.", "A lighthouse keeper opens the door at night. Keys jingle nearby and waves crash far below. He whispers, “Time to light the lamp.”"},
            new[]{"Make room for your own projects", "The wizard helps you download and connect models. Once set up, you can make videos on your own GPU. Pick an idea for your first clip while setup runs.", "A sketchbook lies open on a desk. A bird in the drawing stretches its wings, lifts off the page and circles the desk. Paper rustles."}
        };
    }
    void Advance(int delta) {
        slide=(slide+delta+stories.Length)%stories.Length;
        showingExample=false;
        RenderStory();
    }
    void RenderStory() {
        rotate.Stop();
        featureTitle.Text=stories[slide][0];
        featureBody.Text=stories[slide][showingExample ? 2 : 1];
        position.Text=(slide+1)+" / "+stories.Length;
        pause.Text=pause.AccessibleName=paused ? T("Автосмена","Play") : T("Пауза","Pause");
        ((SweetButton)pause).Playing=!paused;
        pause.Enabled=!showingExample;
        pause.Visible=!showingExample;
        example.Text=example.AccessibleName=showingExample ? T("К описанию","Description") : T("Пример промпта","Example prompt");
        copy.Visible=showingExample;
        copy.Text=T("Копировать","Copy");
        if(state==ScreenState.Installing && !paused && !showingExample && WindowState!=FormWindowState.Minimized) rotate.Start();
    }
    void FitProgress() {
        if(state!=ScreenState.Installing || IsDisposed) return;
        bool compact=ClientSize.Height<Px(490);
        FitBody(compact);
        Heading.Visible=!compact;
        operation.Margin=new Padding(0,compact ? 0 : Px(9),0,0);
        meter.Margin=new Padding(0,Px(compact ? 1 : 5),0,0);
        feature.Margin=new Padding(0,Px(compact ? 6 : 13),0,0);
        int art=ClientSize.Width<Px(565) || Mascot==null ? 0 : Math.Min(Px(203),ClientSize.Width-Px(498));
        feature.ArtWidth=art;
        feature.Padding=new Padding(Px(17),Px(compact ? 9 : 15),Px(13)+art,Px(compact ? 7 : 12));
        feature.Invalidate();
        // Keep navigation steady while the stories rotate.
        featureBody.MinimumSize=new Size(0,TextRenderer.MeasureText("Ag",featureBody.Font).Height*4);
        rotate.Enabled=!paused && !showingExample && WindowState!=FormWindowState.Minimized;
    }
    void FitPath() {
        if(!path.IsHandleCreated || path.Width<=0) return;
        int lines=1+path.GetLineFromCharIndex(path.TextLength);
        int height=Math.Min(4,Math.Max(1,lines))*path.Font.Height+Px(6);
        if(path.Height!=height) path.Height=height;
        help.SetToolTip(path,path.Text);
    }
    public void OfferInstalled(string folder) {
        ParentPath=folder;
        SetDestination(folder);
        Heading.Text=T("Studio уже установлена","Studio is installed");
        hint.Text=T("Для новой установки выберите другую папку.","Choose another folder for a new installation.");
        Primary.Text=T("Обновить Studio","Update Studio");
        space.Text=T("Проверяем версию…","Checking the version…");
        ActiveControl=Primary;
        Primary.Select();
    }
    public void OfferResume(string folder,long bytes) {
        ParentPath=folder;
        ResumeButtons(bytes);
        ActiveControl=Primary;
        Primary.Select();
    }
    void ResumeButtons(long bytes) {
        bool resume=bytes>=0;
        restart.Visible=resume;
        Primary.Width=Px(resume ? 222 : 190);
        Primary.Text=resume ? T("Продолжить установку","Resume setup") : T("Установить","Install");
        Heading.Text=resume ? T("Продолжим установку?","Resume setup?") : T("Куда установить Studio?","Where should Studio be installed?");
        hint.Text=resume ? String.Format(T("Сохранено {0:N1} МБ. Нажмите Enter, чтобы продолжить, или выберите другую папку.",
            "{0:N1} MB saved. Press Enter to resume or choose another folder."),bytes/1000000.0)
            : T("Выберите диск или введите путь для папки MiniMax Studio.","Choose a drive or enter a location for the MiniMax Studio folder.");
        AcceptButton=Primary;
    }
    void ReadSpace(int version,string target) {
        string selected=ParentPath.Trim('"');
        if(selected.Length==2 && selected[1]==':') selected+="\\";
        // A removable or network drive can take seconds to respond.
        System.Threading.ThreadPool.QueueUserWorkItem(delegate {
            try {
                string root=Path.GetPathRoot(target);
                if(String.IsNullOrEmpty(root) || root.StartsWith(@"\\")) return;
                long bytes=new DriveInfo(root).AvailableFreeSpace;
                string msg=String.Format(T("Свободно {0:N1} ГБ. Для установки оставьте около 110 ГБ.",
                    "{0:N1} GB free. Allow about 110 GB for setup."),bytes/1000000000.0);
                bool exists=Directory.Exists(target) || File.Exists(target);
                string installed=FindInstalled==null ? null : FindInstalled(selected);
                var action=installed!=null && InstalledAction!=null ? InstalledAction(installed) : Installer.ExistingAction.Update;
                long saved=exists || SavedBytes==null ? -1 : SavedBytes(Path.GetDirectoryName(target));
                if(exists) msg=T("Эта папка уже существует. Выберите другое место, чтобы сохранить прежнюю установку.",
                                "This folder already exists. Choose a different location to keep the existing installation.");
                BeginInvoke((MethodInvoker)delegate {
                    if(version!=pathVersion || state!=ScreenState.Folder || IsDisposed) return;
                    ResumeButtons(saved);
                    if(installed!=null) {
                        SetDestination(installed);
                        restart.Visible=false;
                        Primary.Text=T("Обновить Studio","Update Studio");
                        Heading.Text=T("Studio уже установлена","Studio is installed");
                        hint.Text=T("Закройте Studio перед обновлением. Для новой установки выберите другую папку.",
                                    "Close Studio before updating. Choose another folder for a new installation.");
                        space.Text=T("Модели, проекты и настройки сохранятся. Повторно скачивать Studio не нужно.",
                                     "Models, projects and settings are kept. No need to download Studio again.");
                        space.ForeColor=Green;
                        if(action!=Installer.ExistingAction.Update) {
                            bool shortcuts=action==Installer.ExistingAction.Shortcuts;
                            Primary.Width=Px(218);
                            Primary.Text=shortcuts ? T("Восстановить ярлыки","Restore shortcuts") : T("Продолжить","Continue");
                            hint.Text=shortcuts
                                ? T("Можно вернуть ярлыки на рабочий стол и в меню «Пуск».","Restore shortcuts on the desktop and in the Start menu.")
                                : T("Откройте Studio, чтобы получить обновления автоматически.","Open Studio to receive updates automatically.");
                            space.Text=T("Файлы программы останутся на месте.","Your installation will stay in place.");
                        }
                        return;
                    }
                    space.Text=msg;
                    space.ForeColor=exists ? Color.FromArgb(146,37,25) : Muted;
                });
            } catch(IOException) {} catch(UnauthorizedAccessException) {} catch(ArgumentException) {}
              catch(InvalidOperationException) {} catch(NotSupportedException) {} catch(System.Security.SecurityException) {}
        });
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
        FitPath();
        pathVersion++;
        spaceDelay.Stop();
        space.Visible=state==ScreenState.Folder;
        restart.Visible=false;
        if(state==ScreenState.Folder) {
            ResumeButtons(-1);
            Primary.Enabled=root.Length!=0;
            space.ForeColor=Muted;
            space.Text=T("Для установки оставьте около 110 ГБ.","Allow about 110 GB for setup.");
            if(root.Length!=0) spaceDelay.Start();
        }
    }
    void Change(ScreenState value,string title,string explanation,string action) {
        state=value;
        bool folder=value==ScreenState.Folder, active=value==ScreenState.Installing || value==ScreenState.Stopping;
        bool done=value==ScreenState.Success;
        Step.Text=folder ? T("2 из 3     Папка","2 of 3     Folder") : T("3 из 3     Установка","3 of 3     Install");
        SetArt(value!=ScreenState.Installing,folder,done);
        FitBody(ClientSize.Height<Px(490));
        Heading.Text=title;
        hint.Text=explanation;
        rotate.Stop();
        feature.Visible=value==ScreenState.Installing;
        Heading.Visible=true;
        destination.Visible=path.Visible=!active;
        FooterNote.Visible=value==ScreenState.Installing;
        FooterNote.Text=T("Установка в ","Installing to ")+path.Text;
        help.SetToolTip(FooterNote,FooterNote.Text);
        hint.Visible=explanation.Length!=0 && value!=ScreenState.Installing;
        picker.Visible=folder;
        openFolder.Visible=done;
        space.Visible=folder;
        if(done) FitPath();
        operation.Visible=metrics.Visible=false;
        meter.Visible=active;
        details.Parent.Visible=value==ScreenState.Error;
        Primary.Visible=!active;
        Primary.Text=action;
        Primary.Enabled=true;
        Secondary.Visible=!done || LaunchRequested!=null;
        Secondary.Enabled=value!=ScreenState.Stopping;
        Secondary.Text=active ? T("Отменить","Cancel") : folder ? T("Отмена","Cancel") : T("Закрыть","Close");
        AcceptButton=active ? null : Primary;
        if(!active) { bar.Animate(false); bar.Style=ProgressBarStyle.Blocks; }
        if(folder) PreviewPath();
        if(value==ScreenState.Installing) { FitProgress(); RenderStory(); }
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
                T("Выберите диск или введите путь для папки MiniMax Studio.",
                  "Choose a drive or enter a location for the MiniMax Studio folder."),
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
        bar.Animate(!known);
        percent.Visible=known;
        if(known) {
            bar.Value=Math.Min(100,progress);
            percent.Text=bar.Value+"%";
            bar.Invalidate();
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

// Drawing stays inside native controls. Windows still handles tab order,
// keyboard activation, screen readers, window commands and button events.
internal static class Candy {
    internal static readonly Color Ink=Color.FromArgb(61,44,69), Cream=Color.FromArgb(255,251,243),
        Mint=Color.FromArgb(206,248,231), Pink=Color.FromArgb(255,159,191),
        Peach=Color.FromArgb(255,230,219), Lilac=Color.FromArgb(234,224,255),
        Gold=Color.FromArgb(255,205,88), Edge=Color.FromArgb(97,73,100);
    internal static GraphicsPath Round(RectangleF box,float radius) {
        var p=new GraphicsPath();
        float d=Math.Max(0.2f,Math.Min(radius*2,Math.Min(box.Width,box.Height)));
        p.AddArc(box.Left,box.Top,d,d,180,90);
        p.AddArc(box.Right-d,box.Top,d,d,270,90);
        p.AddArc(box.Right-d,box.Bottom-d,d,d,0,90);
        p.AddArc(box.Left,box.Bottom-d,d,d,90,90);
        p.CloseFigure();
        return p;
    }
    internal static void Shape(Graphics g,RectangleF box,float radius,Color fill,Color edge,float line) {
        using(var path=Round(box,radius))
        using(var brush=new SolidBrush(fill)) {
            g.FillPath(brush,path);
            if(line>0) using(var pen=new Pen(edge,line)) g.DrawPath(pen,path);
        }
    }
    internal static void Spark(Graphics g,float x,float y,float r,Color color) {
        using(var b=new SolidBrush(color)) g.FillPolygon(b,new PointF[] {
            new PointF(x,y-r),new PointF(x+r*.29f,y-r*.28f),new PointF(x+r*.85f,y),
            new PointF(x+r*.29f,y+r*.28f),new PointF(x,y+r),new PointF(x-r*.29f,y+r*.28f),
            new PointF(x-r*.85f,y),new PointF(x-r*.29f,y-r*.28f) });
    }
    internal static void Slate(Graphics g,float x,float y,float size) {
        var saved=g.Save();
        g.TranslateTransform(x,y); g.ScaleTransform(size/48,size/48);
        g.RotateTransform(-7);
        Shape(g,new RectangleF(-19,-7,38,29),7,Pink,Ink,2.2f);
        using(var brush=new SolidBrush(Ink))
        using(var pen=new Pen(Ink,1.8f)) {
            g.FillEllipse(brush,-10,4,3.6f,5); g.FillEllipse(brush,6.4f,4,3.6f,5);
            g.DrawArc(pen,-4,6,8,6,12,156);
            g.FillRectangle(brush,-19,-6,38,5);
            g.RotateTransform(-13);
            Shape(g,new RectangleF(-17,-16,39,8),2,Ink,Ink,1.5f);
            using(var white=new Pen(Cream,4.5f))
                for(int i=-14;i<18;i+=10) g.DrawLine(white,i,-9,i+4,-15);
        }
        g.Restore(saved);
        Spark(g,x+size*.52f,y-size*.23f,size*.12f,Color.FromArgb(219,132,39));
    }
    internal static void Art(Graphics g,Rectangle bounds,Image image) {
        if(image==null || bounds.Width<4 || bounds.Height<4) return;
        g.SmoothingMode=SmoothingMode.AntiAlias;
        g.InterpolationMode=InterpolationMode.HighQualityBicubic;
        int side=Math.Min(bounds.Width,bounds.Height);
        int x=bounds.X+(bounds.Width-side)/2,y=bounds.Y+(bounds.Height-side)/2;
        g.DrawImage(image,x,y,side,side);
    }
}
internal sealed class SweetButton : Button {
    internal bool PrimaryStyle;
    internal bool Playing;
    bool over,down;
    internal SweetButton() {
        SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                 ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw,true);
    }
    protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); over=true; Invalidate(); }
    protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); over=down=false; Invalidate(); }
    protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); down=true; Invalidate(); }
    protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e); down=false; Invalidate(); }
    protected override void OnPaint(PaintEventArgs e) {
        Graphics g=e.Graphics;
        g.SmoothingMode=SmoothingMode.AntiAlias;
        g.Clear(Parent.BackColor);
        float s=g.DpiX/96f;
        Color ink=Enabled ? Candy.Ink : Color.FromArgb(107,96,109);
        Color fill=PrimaryStyle ? Candy.Pink : Name=="example" ? Candy.Lilac :
            Name=="browse" || Name=="copy" ? Candy.Mint : Color.White;
        if(!Enabled) fill=Color.FromArgb(236,231,233);
        else if(over) fill=PrimaryStyle ? Color.FromArgb(255,132,179) : Color.FromArgb(255,237,161);
        Color edge=Enabled ? Candy.Edge : Color.FromArgb(193,182,192);
        var box=new RectangleF(2*s,2*s,Width-4*s,Height-6*s);
        float lift=down ? 0 : 2*s;
        box.Y+=2*s-lift;
        Candy.Shape(g,new RectangleF(box.X,box.Y+lift,box.Width,box.Height),box.Height/2,edge,edge,1.55f*s);
        Candy.Shape(g,box,box.Height/2,fill,edge,1.55f*s);
        var text=Rectangle.Round(box);
        float cx=box.Left+box.Width/2,cy=box.Top+box.Height/2;
        using(var pen=new Pen(ink,2.1f*s))
        using(var brush=new SolidBrush(ink)) {
            pen.StartCap=pen.EndCap=LineCap.Round; pen.LineJoin=LineJoin.Round;
            if(Name=="previous" || Name=="nextFeature") {
                float dx=(Name=="previous" ? -1 : 1)*s;
                g.DrawLines(pen,new PointF[]{new PointF(cx-2*dx,cy-5*s),new PointF(cx+3*dx,cy),new PointF(cx-2*dx,cy+5*s)});
            } else {
                if(Name=="pause") {
                    float x=box.Left+14*s;
                    if(Playing) { g.DrawLine(pen,x-2*s,cy-4*s,x-2*s,cy+4*s); g.DrawLine(pen,x+2*s,cy-4*s,x+2*s,cy+4*s); }
                    else g.FillPolygon(brush,new PointF[]{new PointF(x-3*s,cy-5*s),new PointF(x+4*s,cy),new PointF(x-3*s,cy+5*s)});
                    text.X+=(int)(13*s); text.Width-=(int)(13*s);
                }
                TextRenderer.DrawText(g,Text,Font,text,ink,TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter |
                    TextFormatFlags.SingleLine | TextFormatFlags.NoPrefix | TextFormatFlags.NoPadding);
            }
        }
        if(Focused && ShowFocusCues) using(var focus=Candy.Round(RectangleF.Inflate(box,-3*s,-3*s),box.Height/2))
            using(var pen=new Pen(ink,1.4f*s){DashStyle=DashStyle.Dot}) g.DrawPath(pen,focus);
    }
}
internal sealed class SweetCheck : CheckBox {
    protected override void OnPaint(PaintEventArgs e) {
        var g=e.Graphics;
        g.SmoothingMode=SmoothingMode.AntiAlias;
        g.Clear(Parent.BackColor);
        float s=g.DpiX/96f, y=Height/2f;
        Candy.Shape(g,new RectangleF(2*s,y-10*s,20*s,20*s),6*s,Checked ? Candy.Mint : Color.White,Candy.Edge,1.7f*s);
        if(Checked) using(var pen=new Pen(Candy.Ink,2.4f*s){StartCap=LineCap.Round,EndCap=LineCap.Round,LineJoin=LineJoin.Round})
            g.DrawLines(pen,new PointF[]{new PointF(7*s,y),new PointF(11*s,y+4*s),new PointF(18*s,y-5*s)});
        int left=(int)(30*s);
        TextRenderer.DrawText(g,Text,Font,new Rectangle(left,0,Width-left,Height),ForeColor,
            TextFormatFlags.WordBreak | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
        if(Focused && ShowFocusCues) ControlPaint.DrawFocusRectangle(g,ClientRectangle);
    }
}
internal sealed class CandyMeter : ProgressBar {
    readonly Timer animation=new Timer { Interval=45 };
    int phase;
    internal CandyMeter() {
        SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                 ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw,true);
        animation.Tick+=delegate { phase=(phase+1)%100; Invalidate(); };
    }
    internal void Animate(bool run) { animation.Enabled=run; Invalidate(); }
    protected override void Dispose(bool disposing) { if(disposing) animation.Dispose(); base.Dispose(disposing); }
    protected override void OnPaint(PaintEventArgs e) {
        var g=e.Graphics;
        g.SmoothingMode=SmoothingMode.AntiAlias;
        g.Clear(Parent.BackColor);
        float s=g.DpiX/96f;
        var box=new RectangleF(1*s,1*s,Width-2*s,Height-2*s);
        if(box.Width<1 || box.Height<1) return;
        Candy.Shape(g,box,box.Height/2,Color.FromArgb(243,231,239),Candy.Edge,1.6f*s);
        var inside=RectangleF.Inflate(box,-2.2f*s,-2.2f*s);
        bool unknown=Style==ProgressBarStyle.Marquee;
        float width=inside.Width*(unknown ? .27f : Value/100f);
        if(width<=0) return;
        float x=inside.X+(unknown ? (inside.Width-width)*Math.Abs(phase-50)/50f : 0);
        using(var fill=Candy.Round(new RectangleF(x,inside.Y,width,inside.Height),inside.Height/2)) {
            var save=g.Save();
            g.SetClip(fill);
            g.Clear(Color.FromArgb(39,176,151));
            using(var stripe=new Pen(Color.FromArgb(108,224,189),9*s))
                for(float i=x-22*s;i<x+width+22*s;i+=19*s) g.DrawLine(stripe,i,inside.Bottom,i+11*s,inside.Top);
            using(var shine=new Pen(Color.FromArgb(140,255,255,255),2*s))
                g.DrawLine(shine,x+6*s,inside.Y+3*s,x+width-6*s,inside.Y+3*s);
            g.Restore(save);
        }
    }
}
internal sealed class SoftField : Panel {
    internal SoftField() { DoubleBuffered=true; ResizeRedraw=true; }
    protected override void OnPaint(PaintEventArgs e) {
        float s=e.Graphics.DpiX/96f;
        e.Graphics.SmoothingMode=SmoothingMode.AntiAlias;
        Candy.Shape(e.Graphics,new RectangleF(s,s,Width-2*s,Height-2*s),13*s,Color.White,
                    ContainsFocus ? SetupPage.Green : Candy.Edge,ContainsFocus ? 2.3f*s : 1.4f*s);
    }
}
internal sealed class StoryCard : TableLayoutPanel {
    internal Image Mascot;
    internal int ArtWidth;
    internal StoryCard() { DoubleBuffered=true; ResizeRedraw=true; }
    protected override void OnPaint(PaintEventArgs e) {
        base.OnPaint(e);
        var g=e.Graphics;
        float s=g.DpiX/96f;
        g.SmoothingMode=SmoothingMode.AntiAlias;
        g.Clear(Candy.Cream);
        Candy.Shape(g,new RectangleF(1*s,2*s,Width-2*s,Height-3*s),23*s,Color.FromArgb(231,178,165),Color.Transparent,0);
        Candy.Shape(g,new RectangleF(1*s,1*s,Width-2*s,Height-5*s),23*s,BackColor,Color.FromArgb(204,137,137),1.4f*s);
        if(ArtWidth>0) Candy.Art(g,new Rectangle(Width-ArtWidth-(int)(6*s),(int)(10*s),ArtWidth,Height-(int)(24*s)),Mascot);
    }
}
