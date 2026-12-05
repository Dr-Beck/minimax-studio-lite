using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

// Windows Common Item Dialog: address bar, search, navigation and a real owner.
public static class StudioNativeDialog {
    [ComImport, Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")] class FileOpenDialog { }
    [ComImport, Guid("D57C7288-D4AD-4768-BE02-9D969532D960"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Dialog {
        [PreserveSig] int Show(IntPtr owner);
        void SetFileTypes(uint count, [MarshalAs(UnmanagedType.LPArray)] Filter[] filters);
        void SetFileTypeIndex(uint index); void GetFileTypeIndex(out uint index);
        void Advise(IntPtr events, out uint cookie); void Unadvise(uint cookie);
        void SetOptions(uint options); void GetOptions(out uint options);
        void SetDefaultFolder(Item item); void SetFolder(Item item); void GetFolder(out Item item);
        void GetCurrentSelection(out Item item); void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
        void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string name);
        void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
        void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
        void GetResult(out Item item); void AddPlace(Item item, uint alignment);
        void SetDefaultExtension([MarshalAs(UnmanagedType.LPWStr)] string extension);
        void Close(int hr); void SetClientGuid(ref Guid guid); void ClearClientData(); void SetFilter(IntPtr filter);
        void GetResults(out Items items); void GetSelectedItems(out Items items);
    }
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct Filter { [MarshalAs(UnmanagedType.LPWStr)] public string Name; [MarshalAs(UnmanagedType.LPWStr)] public string Spec; }
    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Item {
        void BindToHandler(IntPtr context, ref Guid handler, ref Guid iid, out IntPtr result);
        void GetParent(out Item parent); void GetDisplayName(uint kind, out IntPtr name);
        void GetAttributes(uint mask, out uint attributes); void Compare(Item item, uint hint, out int order);
    }
    [ComImport, Guid("B63EA76D-1F85-456F-A19C-48159EFA858B"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Items {
        void BindToHandler(IntPtr context, ref Guid handler, ref Guid iid, out IntPtr result);
        void GetPropertyStore(int flags, ref Guid iid, out IntPtr result);
        void GetPropertyDescriptionList(IntPtr key, ref Guid iid, out IntPtr result);
        void GetAttributes(uint flags, uint mask, out uint attributes);
        void GetCount(out uint count); void GetItemAt(uint index, out Item item);
        void EnumItems(out IntPtr enumerator);
    }
    [DllImport("shell32.dll", CharSet=CharSet.Unicode, PreserveSig=false)]
    static extern void SHCreateItemFromParsingName(string path, IntPtr context, ref Guid iid, out Item item);
    delegate bool EnumProc(IntPtr window, IntPtr parameter);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc callback, IntPtr parameter);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr window, int command);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr window, uint command);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr window, StringBuilder text, int length);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr window, StringBuilder text, int length);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] static extern int GetWindowLongW(IntPtr window, int index);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromWindow(IntPtr window, uint flags);
    [StructLayout(LayoutKind.Sequential)] struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct MonitorInfo { public int Size; public Rect Monitor, Work; public uint Flags; }
    [DllImport("user32.dll")] static extern bool GetMonitorInfoW(IntPtr monitor, ref MonitorInfo info);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window, out Rect rect);
    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("shell32.dll", CharSet=CharSet.Unicode)] static extern IntPtr CommandLineToArgvW(string command, out int count);
    [DllImport("kernel32.dll")] static extern IntPtr LocalFree(IntPtr memory);

    public static bool Raise(IntPtr window, IntPtr owner) {
        var previous = SetThreadDpiAwarenessContext(new IntPtr(-4));
        try { return RaiseWindow(window, owner); }
        finally { if (previous != IntPtr.Zero) SetThreadDpiAwarenessContext(previous); }
    }
    static bool RaiseWindow(IntPtr window, IntPtr owner) {
        var foreground = GetForegroundWindow();
        bool activate = foreground == owner || foreground == window;
        if (IsIconic(window)) {
            ShowWindowAsync(window, activate ? 9 : 4);
            for (int i=0; i<25 && IsIconic(window); i++) Thread.Sleep(20);
        }
        if (owner != IntPtr.Zero && MonitorFromWindow(window, 2) != MonitorFromWindow(owner, 2)) {
            var info = new MonitorInfo { Size=Marshal.SizeOf(typeof(MonitorInfo)) }; Rect rect;
            if (GetMonitorInfoW(MonitorFromWindow(owner, 2), ref info) && GetWindowRect(window, out rect)) {
                int width=Math.Min(rect.Right-rect.Left, info.Work.Right-info.Work.Left-48);
                int height=Math.Min(rect.Bottom-rect.Top, info.Work.Bottom-info.Work.Top-48);
                SetWindowPos(window, IntPtr.Zero, info.Work.Left+24, info.Work.Top+24,
                             Math.Max(1, width), Math.Max(1, height), 0x14);
            }
        }
        // Keyboard focus is global even with two monitors. Only activate when
        // Studio (or this window) is active; another app can keep its focus.
        if (activate) SetForegroundWindow(window);
        // A local HTTP worker does not inherit the user's foreground rights.
        // Raise this exact window once, preserving its original topmost state.
        bool topmost = (GetWindowLongW(window, -20) & 8) != 0;
        bool raised, restored = true;
        try { raised=SetWindowPos(window, new IntPtr(-1), 0,0,0,0, 0x53); }
        finally { if (!topmost) restored=SetWindowPos(window, new IntPtr(-2), 0,0,0,0, 0x53); }
        if (activate) SetForegroundWindow(window);
        return raised && restored && IsWindowVisible(window) && !IsIconic(window);
    }

    public static bool MatchesProfile(string command, string root) {
        int count; var args = CommandLineToArgvW(command, out count);
        if (args == IntPtr.Zero) return false;
        try {
            for (int i=0; i<count; i++) {
                string arg = Marshal.PtrToStringUni(Marshal.ReadIntPtr(args, i*IntPtr.Size));
                if (!arg.StartsWith("--user-data-dir=")) continue;
                string path = System.IO.Path.GetFullPath(arg.Substring(16)).TrimEnd('\\');
                foreach (string profile in new [] { "chrome-profile", "browser-profile" })
                    if (String.Equals(path, System.IO.Path.Combine(root, "runtime", profile), StringComparison.OrdinalIgnoreCase)) return true;
            }
            return false;
        } finally { LocalFree(args); }
    }
    public static IntPtr FindOwner(int[] pids) {
        var allowed = new HashSet<int>(pids); var foreground = GetForegroundWindow(); var owner = IntPtr.Zero;
        EnumWindows((window, unused) => {
            uint pid; GetWindowThreadProcessId(window, out pid);
            if (!allowed.Contains((int)pid) || !IsWindowVisible(window) || GetWindow(window, 4) != IntPtr.Zero) return true;
            owner = window; return window != foreground;
        }, IntPtr.Zero);
        if (owner == IntPtr.Zero) {
            var title = new StringBuilder(512); GetWindowText(foreground, title, title.Capacity);
            if (title.ToString().IndexOf("MiniMax Studio", StringComparison.OrdinalIgnoreCase) >= 0) owner = foreground;
        }
        return owner;
    }
    public static string Choose(string title, string initial, bool folder, int[] ownerPids) {
        var paths = ChoosePaths(title, initial, folder, false, new [] { "Модель GGUF" }, new [] { "*.gguf" }, ownerPids);
        return paths.Length == 0 ? "" : paths[0];
    }
    public static string[] ChoosePaths(string title, string initial, bool folder, bool multiple,
                                      string[] names, string[] patterns, int[] ownerPids) {
        var dialog = (Dialog)new FileOpenDialog(); Items results = null;
        IntPtr owner = FindOwner(ownerPids); uint thread = GetCurrentThreadId(); int raised = 0;
        // A background server can be denied activation. Raise only our own dialog
        // once, restore normal z-order, and never pin Studio always-on-top.
        using (var timer = new Timer(unused => {
            if (Interlocked.CompareExchange(ref raised, 0, 0) != 0) return;
            EnumWindows((window, ignored) => {
                uint pid; if (GetWindowThreadProcessId(window, out pid) != thread || !IsWindowVisible(window)) return true;
                var kind = new StringBuilder(64); GetClassName(window, kind, kind.Capacity);
                if (kind.ToString() != "#32770") return true;
                if (Interlocked.Exchange(ref raised, 1) == 0) {
                    Raise(window, owner);
                }
                return false;
            }, IntPtr.Zero);
        }, null, 100, 100)) {
            try {
                uint options; dialog.GetOptions(out options);
                dialog.SetOptions(options | 0x40 | 0x800 | 0x8 | 0x02000000 | (folder ? 0x20u : 0x1000u) | (multiple ? 0x200u : 0u));
                dialog.SetTitle(title); dialog.SetOkButtonLabel(folder ? "Выбрать папку" : "Выбрать");
                if (!folder) {
                    var filters = new Filter[names.Length];
                    for (int i=0; i<names.Length; i++) filters[i] = new Filter {Name=names[i], Spec=patterns[i]};
                    dialog.SetFileTypes((uint)filters.Length, filters);
                }
                if (!String.IsNullOrEmpty(initial) && System.IO.Directory.Exists(initial)) {
                    Item start; Guid iid = typeof(Item).GUID;
                    SHCreateItemFromParsingName(initial, IntPtr.Zero, ref iid, out start);
                    try { dialog.SetFolder(start); } finally { Marshal.ReleaseComObject(start); }
                }
                if (owner != IntPtr.Zero && IsIconic(owner)) ShowWindowAsync(owner, 9);
                int hr = dialog.Show(owner);
                if (hr == unchecked((int)0x800704C7)) return new string[0];
                Marshal.ThrowExceptionForHR(hr); dialog.GetResults(out results);
                uint count; results.GetCount(out count); var paths = new string[count];
                for (uint i=0; i<count; i++) {
                    Item item; results.GetItemAt(i, out item);
                    try {
                        IntPtr name; item.GetDisplayName(0x80058000, out name);
                        try { paths[i] = Marshal.PtrToStringUni(name); } finally { Marshal.FreeCoTaskMem(name); }
                    } finally { Marshal.ReleaseComObject(item); }
                }
                return paths;
            } finally {
                if (results != null) Marshal.ReleaseComObject(results);
                Marshal.ReleaseComObject(dialog);
            }
        }
    }
}
