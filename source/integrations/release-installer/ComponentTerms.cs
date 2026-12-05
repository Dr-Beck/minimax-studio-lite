using System;
using System.IO;
using System.Drawing;
using System.Reflection;
using System.Diagnostics;
using System.Windows.Forms;

// Lite 1.164, 2026-12-05. Terms apply to the named third-party components only.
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
    static LinkLabel Link(string title, string file) {
        var l = new LinkLabel {Text=title,AutoSize=true,Margin=new Padding(0,5,18,8)};
        l.LinkClicked += delegate { Open(file); };
        return l;
    }
    static Label Line(string text) {
        return new Label {Text=text,AutoSize=true,MaximumSize=new Size(540,0),Margin=new Padding(0,4,0,8)};
    }
    internal static Form Build() {
        var f = new Form {Text="MiniMax Studio Lite 1.164", StartPosition=FormStartPosition.CenterScreen,
            Font=SystemFonts.MessageBoxFont,AutoScaleMode=AutoScaleMode.Font,AutoSize=true,
            AutoSizeMode=AutoSizeMode.GrowAndShrink,FormBorderStyle=FormBorderStyle.FixedDialog,MaximizeBox=false,MinimizeBox=false};
        var p = new FlowLayoutPanel {AutoSize=true,AutoSizeMode=AutoSizeMode.GrowAndShrink,FlowDirection=FlowDirection.TopDown,WrapContents=false,Padding=new Padding(20),Dock=DockStyle.Fill};
        f.Controls.Add(p);
        var heading=Line(T("Перед установкой","Before installation"));
        heading.Font=new Font(f.Font.FontFamily,15,FontStyle.Bold);
        p.Controls.Add(heading);
        p.Controls.Add(Line(T("Установщик возьмёт части выпуска из своей папки или скачает их с GitHub (до 5,3 ГБ). Набор моделей вы выберете в Studio.",
            "Setup uses release parts beside this file or downloads them from GitHub (up to 5.3 GB). Choose your models later in Studio.")));
        p.Controls.Add(Line(T("Код Studio доступен по AGPL-3.0 без гарантий. Для сторонних компонентов действуют отдельные условия.",
            "Studio code is available under AGPL-3.0 without warranty. Third-party components have separate terms.")));
        p.Controls.Add(Line(T("MiniMax H3. Базовая лицензия исключает ЕС, Великобританию, Республику Корея и США. Ограничения касаются также готовых моделей и результатов. Используйте H3 только там, где у вас есть право. Соблюдайте раздел V и приложение A.",
            "MiniMax H3. The community license excludes the EU, UK, Republic of Korea and US. This covers existing models and outputs. Use H3 only where authorized. Follow Section V and Exhibit A.")));
        p.Controls.Add(Line(T("Это независимая программа. Мастер отдельно скачивает модели H3 и модуль улучшения видео из выпуска Enhancer. К модулю применяются условия RTX Video.",
            "This is an independent application. The wizard downloads H3 models and the video enhancement module from separate sources. The module comes from Enhancer and uses the RTX Video terms.")));
        var links=new FlowLayoutPanel {AutoSize=true,WrapContents=false};
        links.Controls.Add(Link("MiniMax H3",Files[3])); links.Controls.Add(Link("RTX Video (PDF)",Files[4]));
        links.Controls.Add(Link(T("Условия компонентов","Component terms"),Files[5]));
        links.Controls.Add(Link("AGPL-3.0",Files[0])); links.Controls.Add(Link(T("Исходники","Source"),Files[2]));
        p.Controls.Add(links);
        var agree=new CheckBox {Name="agree",AutoSize=true,MaximumSize=new Size(530,0),Margin=new Padding(0,8,0,14),
            Text=T("Я вправе использовать H3 в своей стране.\r\nПринимаю условия H3, включая ограничения на результаты,\r\nи условия RTX Video.",
                   "I am authorized to use H3 in my territory.\r\nI accept the H3 terms, including restrictions on outputs,\r\nand the RTX Video terms.")};
        p.Controls.Add(agree);
        var buttons=new FlowLayoutPanel {AutoSize=true,FlowDirection=FlowDirection.RightToLeft,Dock=DockStyle.Fill};
        var next=new Button {Name="next",Text=T("Выбрать папку…","Choose folder…"),AutoSize=true,Enabled=false,DialogResult=DialogResult.OK};
        var cancel=new Button {Name="cancel",Text=T("Отмена","Cancel"),AutoSize=true,DialogResult=DialogResult.Cancel};
        agree.CheckedChanged += delegate { next.Enabled=agree.Checked; };
        buttons.Controls.Add(next); buttons.Controls.Add(cancel); p.Controls.Add(buttons);
        f.CancelButton=cancel; f.AcceptButton=next;
        return f;
    }
    internal static bool Confirm() { using(var f=Build()) return f.ShowDialog()==DialogResult.OK; }
}
