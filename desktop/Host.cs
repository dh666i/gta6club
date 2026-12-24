using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: System.Reflection.AssemblyTitle("GTA 6 Club")]
[assembly: System.Reflection.AssemblyProduct("GTA 6 Club")]
[assembly: System.Reflection.AssemblyDescription("GTA 6 Club")]
[assembly: System.Reflection.AssemblyCompany("迟迟")]
[assembly: System.Reflection.AssemblyCopyright("Copyright © 迟迟")]
[assembly: System.Reflection.AssemblyFileVersion("0.8.9.0")]
[assembly: System.Reflection.AssemblyVersion("0.8.9.0")]

namespace GTA6Club {
    internal static class Program {
        internal static string LocalData {
            get {
                var folder = Environment.GetEnvironmentVariable("LOCALAPPDATA");
                return String.IsNullOrWhiteSpace(folder)
                    ? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData)
                    : Path.GetFullPath(folder);
            }
        }

        [DllImport("shell32.dll", CharSet=CharSet.Unicode)] private static extern int SetCurrentProcessExplicitAppUserModelID(string id);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] private static extern bool SetDllDirectory(string dir);
        [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr hwnd);
        [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr hwnd);
        [DllImport("user32.dll")] private static extern bool ShowWindowAsync(IntPtr hwnd, int command);
        [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern IntPtr GetProp(IntPtr hwnd, string name);
        [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern bool SetProp(IntPtr hwnd, string name, IntPtr value);
        private const string DefaultInstance = @"Local\GTA6Club.Desktop";
        private const string IsolatedWindow = "GTA6Club.AlternateProfile";
        private static readonly string Instance = ProfileInstance();

        private static string ProfileInstance() {
            string folder = LocalData.TrimEnd(Path.DirectorySeparatorChar);
            string standard = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (String.Equals(folder, standard, StringComparison.OrdinalIgnoreCase)) return DefaultInstance;
            using (var sha = SHA256.Create()) {
                return DefaultInstance + "." + BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(folder.ToUpperInvariant()))).Replace("-", "");
            }
        }

        internal static void IdentifyWindow(IntPtr hwnd) {
            if (Instance == DefaultInstance) return;
            SetProp(hwnd, IsolatedWindow, new IntPtr(1));
            SetProp(hwnd, Instance, new IntPtr(1));
        }

        private static bool Prerequisites() {
            string system=Environment.SystemDirectory;
            foreach(string name in new[] {"vcruntime140.dll","vcruntime140_1.dll","msvcp140.dll"}) {
                if(File.Exists(Path.Combine(system,name))) continue;
                var wanted=MessageBox.Show("这台电脑缺少 Microsoft Visual C++ x64 运行库。现在打开微软下载页吗？安装完成后，再次打开 GTA 6 Club。","GTA 6 Club",MessageBoxButtons.YesNo,MessageBoxIcon.Information);
                if(wanted==DialogResult.Yes) Process.Start(new ProcessStartInfo("https://aka.ms/vs/17/release/vc_redist.x64.exe"){UseShellExecute=true});
                return false;
            }
            try {
                if(!string.IsNullOrEmpty(CoreWebView2Environment.GetAvailableBrowserVersionString())) return true;
            } catch(WebView2RuntimeNotFoundException) { }
            var getWeb=MessageBox.Show("需要 Microsoft Edge WebView2 才能显示界面。现在打开微软安装程序下载页吗？","GTA 6 Club",MessageBoxButtons.YesNo,MessageBoxIcon.Information);
            if(getWeb==DialogResult.Yes) Process.Start(new ProcessStartInfo("https://go.microsoft.com/fwlink/p/?LinkId=2124703"){UseShellExecute=true});
            return false;
        }

        [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int RegisterWindowMessage(string name);
        [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr h, int msg, IntPtr w, IntPtr l);
        internal static string QuickAction;
        internal static int ActionMessage(string action) {
            return RegisterWindowMessage("GTA6Club.Quick." + action);
        }

        [STAThread] static void Main(string[] args) {
            if (args.Length == 1 && System.Text.RegularExpressions.Regex.IsMatch(args[0], @"\A--club-(play|safe|compat|map|[a-f0-9]{24})\z"))
                QuickAction=args[0].Substring(7);
            bool first;
            using (var mutex = new Mutex(true, Instance, out first)) {
                if (!first) {
                    var current = Process.GetCurrentProcess();
                    foreach (var app in Process.GetProcessesByName(current.ProcessName)) {
                        var hwnd = app.MainWindowHandle;
                        if (app.Id == current.Id || hwnd == IntPtr.Zero) continue;
                        if (Instance == DefaultInstance ? GetProp(hwnd, IsolatedWindow) != IntPtr.Zero : GetProp(hwnd, Instance) == IntPtr.Zero) continue;
                        if (IsIconic(hwnd)) ShowWindowAsync(hwnd, 9);
                        SetForegroundWindow(hwnd);
                        if (QuickAction != null)
                            PostMessage(hwnd, ActionMessage(QuickAction), IntPtr.Zero, IntPtr.Zero);
                        break;
                    }
                    return;
                }
                string root=AppDomain.CurrentDomain.BaseDirectory;
                if(File.Exists(Path.Combine(root,".gta6club-update","pending.json"))) {
                    var helper=Path.Combine(LocalData,"GTA6Club","updater","GTA6ClubUpdater.exe");
                    try {
                        Process.Start(new ProcessStartInfo(helper,"--apply-club-update") {WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true});
                    } catch (Exception ex) {
                        MessageBox.Show("等待完成的更新无法恢复。请检查更新程序。\n\n"+ex.Message,"GTA 6 Club",MessageBoxButtons.OK,MessageBoxIcon.Error);
                    }
                    return;
                }
                SetDllDirectory(Path.Combine(root, "desktop"));
                SetCurrentProcessExplicitAppUserModelID("GTA6Club.Desktop");
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                if(Prerequisites()) Application.Run(new MainWindow());
            }
        }
    }

    internal class ClubWindow : Form {
        private readonly int logicalWidth, logicalHeight;
        public ClubWindow(int width, int height) {
            logicalWidth = width;
            logicalHeight = height;
            FormBorderStyle = FormBorderStyle.Sizable;
        }

        protected override void OnHandleCreated(EventArgs args) {
            base.OnHandleCreated(args);
            int rounding = 2;
            DwmSetWindowAttribute(Handle,33,ref rounding,4);
            int dark = 1;
            DwmSetWindowAttribute(Handle,20,ref dark,4);
            int noBorder = unchecked((int)0xfffffffe); // DWMWA_COLOR_NONE
            DwmSetWindowAttribute(Handle,34,ref noBorder,4);
            int captionColor = 0x201613;
            DwmSetWindowAttribute(Handle,35,ref captionColor,4);
        }

        [DllImport("dwmapi.dll")] private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int val, int size);
        [DllImport("user32.dll")] private static extern uint GetDpiForWindow(IntPtr hwnd);
        [DllImport("user32.dll")] private static extern bool IsZoomed(IntPtr hwnd);
        [DllImport("user32.dll")] private static extern IntPtr MonitorFromPoint(Point point, uint flags);
        [DllImport("Shcore.dll")] private static extern int GetDpiForMonitor(IntPtr monitor, int type, out uint x, out uint y);
        [DllImport("user32.dll")] protected static extern bool PostMessage(IntPtr hwnd,int message,IntPtr wParam,IntPtr lParam);
        [DllImport("user32.dll")] private static extern bool ReleaseCapture();
        [StructLayout(LayoutKind.Sequential)]
        private struct MinMaxInfo { public Point Reserved, MaxSize, MaxPosition, MinTrack, MaxTrack; }
        [StructLayout(LayoutKind.Sequential)]
        private struct WindowRect { public int Left, Top, Right, Bottom; }

        protected static uint ScreenDpi(Point point) {
            uint x, y;
            if(GetDpiForMonitor(MonitorFromPoint(point,2),0,out x,out y)==0 && x>0) return x;
            using(var screen=Graphics.FromHwnd(IntPtr.Zero)) return (uint)Math.Round(screen.DpiX);
        }

        protected static Size WindowSize(int clientWidth, int clientHeight, uint dpi, Size work) {
            return new Size(Math.Min(work.Width,(int)Math.Ceiling(clientWidth*dpi/96.0)),
                            Math.Min(work.Height,(int)Math.Ceiling(clientHeight*dpi/96.0)));
        }

        // WebView2 owns the full client area. Return its edge presses to the system sizing loop.
        internal void BeginResize(int hit) {
            const int HTLEFT = 10, HTBOTTOMRIGHT = 17, WM_NCLBUTTONDOWN = 0x00A1;
            if (hit < HTLEFT || hit > HTBOTTOMRIGHT || WindowState != FormWindowState.Normal ||
                (Control.MouseButtons & MouseButtons.Left) == 0) return;
            var point = Cursor.Position;
            int position = (point.X & 0xffff) | (point.Y << 16);
            ReleaseCapture();
            PostMessage(Handle, WM_NCLBUTTONDOWN, new IntPtr(hit), new IntPtr(position));
        }

        // The minimized window is a tiny taskbar rectangle. Keep the WebView's
        // viewport intact until Windows supplies the restored client size.
        protected override void OnLayout(LayoutEventArgs e) {
            if (WindowState != FormWindowState.Minimized) base.OnLayout(e);
        }

        private bool applyingWindowPosition;

        protected override void SetBoundsCore(int x, int y, int width, int height, BoundsSpecified specified) {
            // WM_NCCALCSIZE gives us the entire frame. During restore WinForms can
            // add a standard caption and border to the size Windows just restored.
            if (applyingWindowPosition && specified == BoundsSpecified.All &&
                WindowState == FormWindowState.Normal && x == Left && y == Top &&
                ClientSize == Size && base.SizeFromClientSize(ClientSize) == new Size(width, height)) {
                width = Width;
                height = Height;
            }
            base.SetBoundsCore(x, y, width, height, specified);
        }

        protected override void WndProc(ref Message m) {
            if (m.Msg == 0x47) { // WM_WINDOWPOSCHANGED
                bool previous = applyingWindowPosition;
                applyingWindowPosition = true;
                try { base.WndProc(ref m); }
                finally { applyingWindowPosition = previous; }
                return;
            }
            // Keep the system menu, native sizing and Snap, but let the web view occupy the caption.
            if (m.Msg == 0x83) { // WM_NCCALCSIZE
                // A maximized sizing frame can extend past the monitor or under the taskbar.
                if (m.LParam != IntPtr.Zero && IsZoomed(m.HWnd)) {
                    var rect = (WindowRect)Marshal.PtrToStructure(m.LParam, typeof(WindowRect));
                    var proposed = Rectangle.FromLTRB(rect.Left, rect.Top, rect.Right, rect.Bottom);
                    var work = Screen.FromRectangle(proposed).WorkingArea;
                    if (proposed.Contains(work)) {
                        rect.Left = work.Left;
                        rect.Top = work.Top;
                        rect.Right = work.Right;
                        rect.Bottom = work.Bottom;
                        Marshal.StructureToPtr(rect, m.LParam, false);
                    }
                }
                m.Result = IntPtr.Zero;
                return;
            }
            if(m.Msg==0x24 && m.LParam!=IntPtr.Zero) { // WM_GETMINMAXINFO
                base.WndProc(ref m);
                var monitor=Screen.FromHandle(m.HWnd);
                var bounds=monitor.Bounds; var work=monitor.WorkingArea;
                var limits=(MinMaxInfo)Marshal.PtrToStructure(m.LParam,typeof(MinMaxInfo));
                limits.MaxPosition=new Point(work.Left-bounds.Left,work.Top-bounds.Top);
                limits.MaxSize=new Point(work.Width,work.Height);
                var minimum=WindowSize(logicalWidth,logicalHeight,ScreenDpi(new Point(work.Left+work.Width/2,work.Top+work.Height/2)),work.Size);
                limits.MinTrack=new Point(minimum.Width,minimum.Height);
                Marshal.StructureToPtr(limits,m.LParam,false);
                return;
            }
            if(m.Msg==0x84 && IsHandleCreated && WindowState!=FormWindowState.Maximized) { // WM_NCHITTEST
                int packed=unchecked((int)m.LParam.ToInt64());
                var pt=PointToClient(new Point((short)(packed&65535),(short)(packed>>16)));
                int b=(int)Math.Ceiling(4.0*GetDpiForWindow(Handle)/96);
                bool left=pt.X<b,right=pt.X>=ClientSize.Width-b,top=pt.Y<b,bottom=pt.Y>=ClientSize.Height-b;
                int edge=top?(left?13:right?14:12):bottom?(left?16:right?17:15):left?10:right?11:0;
                if(edge!=0) { m.Result=new IntPtr(edge); return; }
            }
            base.WndProc(ref m);
        }
    }

    internal sealed class MainWindow : ClubWindow {
        private readonly WebView2 view = new WebView2();
        private readonly string root = AppDomain.CurrentDomain.BaseDirectory;
        private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 24 * 1024 * 1024 };
        private Process worker;
        private StreamWriter requests;
        private bool closing;
        private bool unsaved;
        private bool closeApproved;
        private DateTime? pendingClose;
        private bool hosting;
        private Form mapWindow;
        private bool mapHotkey;
        private const int MapShortcut = 0x4754;
        [DllImport("user32.dll")] private static extern bool RegisterHotKey(IntPtr window, int id, uint flags, uint key);
        [DllImport("user32.dll")] private static extern bool UnregisterHotKey(IntPtr window, int id);

        private Icon ownedIcon;
        private readonly System.Windows.Forms.Timer gameTimer = new System.Windows.Forms.Timer();
        private Process gameProcess;
        private bool tuckedAway;
        private bool waitingForGame;
        private FormWindowState previousWindowState;

        private void AdjustBackgroundWork() {
            if (closing || view.CoreWebView2 == null) return;
            bool hidden = WindowState == FormWindowState.Minimized;
            if (!hidden) tuckedAway = false;
            view.Visible = !hidden;
            try {
                view.CoreWebView2.MemoryUsageTargetLevel = hidden
                    ? CoreWebView2MemoryUsageTargetLevel.Low : CoreWebView2MemoryUsageTargetLevel.Normal;
            } catch (NotImplementedException) { } // Older WebView2 runtimes still honor visibility.
        }

        private const int KeyHelp = 0x4755, MarkIssue = 0x4756;
        private bool helpRegistered, markRegistered;
        private int activeHelpKey;
        private HintWindow playingHint;
        [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
        private sealed class HintWindow : Form {
            protected override bool ShowWithoutActivation { get { return true; } }
            protected override CreateParams CreateParams {
                get { var p=base.CreateParams; p.ExStyle |= 0x080800a0; return p; }
            }
            private readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer();
            [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
            protected override void OnPaintBackground(PaintEventArgs e) {
                if (Width<2 || Height<2) return;
                using(var fill=new System.Drawing.Drawing2D.LinearGradientBrush(ClientRectangle,
                    Color.FromArgb(63,46,74), Color.FromArgb(23,25,50), 35f))
                    e.Graphics.FillRectangle(fill,ClientRectangle);
                using(var rim=new Pen(Color.FromArgb(255,181,156),3))
                    e.Graphics.DrawLine(rim,4,16,4,Height-16);
            }
            internal HintWindow(string text, Rectangle area, IntPtr ownerWindow, int heldKey) {
                FormBorderStyle=FormBorderStyle.None; ShowInTaskbar=false; TopMost=true;
                StartPosition=FormStartPosition.Manual; BackColor=Color.FromArgb(28,24,45); Opacity=.97;
                DoubleBuffered=true;
                var label=new Label { Text=text, UseMnemonic=false, AutoSize=true,
                    MaximumSize=new Size(Math.Min(530,area.Width-80),area.Height-80),
                    Font=new Font("Microsoft YaHei UI",11), Padding=new Padding(21,17,19,16),
                    BackColor=Color.Transparent, ForeColor=Color.FromArgb(249,242,255) };
                Controls.Add(label); ClientSize=label.PreferredSize;
                using(var curve=new System.Drawing.Drawing2D.GraphicsPath()) {
                    const int d=30;
                    curve.AddArc(0,0,d,d,180,90); curve.AddArc(Width-d,0,d,d,270,90);
                    curve.AddArc(Width-d,Height-d,d,d,0,90); curve.AddArc(0,Height-d,d,d,90,90);
                    curve.CloseFigure(); Region=new Region(curve);
                }
                Location=new Point(area.Right-Width-24,area.Top+42);
                int displayMs=text.Length>80?9000:4700;
                var elapsed=System.Diagnostics.Stopwatch.StartNew();
                bool held=false;
                timer.Interval=75;
                timer.Tick+=(o,e)=>{
                    if(GetForegroundWindow()!=ownerWindow) { Close(); return; }
                    bool down=heldKey!=0 && (GetAsyncKeyState(heldKey)&0x8000)!=0;
                    if(down && elapsed.ElapsedMilliseconds>=300) held=true;
                    if((held && !down) || (!held && elapsed.ElapsedMilliseconds>=displayMs)) Close();
                };
                FormClosed+=(o,e)=>timer.Dispose(); timer.Start();
            }
        }
        private void QueryHint(int mode) {
            if (gameProcess==null || closing || waitingForGame) return;
            try {
                if(gameProcess.HasExited || GetForegroundWindow()!=gameProcess.MainWindowHandle) return;
                PostOnWindow(json.Serialize(new { @event="playHint", pid=gameProcess.Id, mode=mode }));
            } catch(InvalidOperationException) {}
        }
        private void WatchGame(int pid, string helpKey) {
            StopWatching();
            try {
                gameProcess = Process.GetProcessById(pid);
                uint shortcut = helpKey!=null && helpKey.Length==1 && "KJHLQTYUVWXZ".Contains(helpKey) ? (uint)helpKey[0] : (uint)Keys.K;
                activeHelpKey=(int)shortcut;
                helpRegistered=RegisterHotKey(Handle,KeyHelp,0x4003,shortcut);
                markRegistered=RegisterHotKey(Handle,MarkIssue,0x4003,(uint)Keys.B);
                if(!helpRegistered || !markRegistered)PostOnWindow(json.Serialize(new { @event="hintConflict" }));
                waitingForGame = true;
                gameTimer.Interval = 250;
                gameTimer.Start();
            } catch (ArgumentException) { GameClosed(pid); }
        }

        private void StopWatching() {
            gameTimer.Stop();
            if(helpRegistered) UnregisterHotKey(Handle,KeyHelp);
            if(markRegistered) UnregisterHotKey(Handle,MarkIssue);
            helpRegistered=markRegistered=false;
            if(playingHint!=null && !playingHint.IsDisposed) playingHint.Close();
            if (gameProcess != null) gameProcess.Dispose();
            gameProcess = null;
            waitingForGame = false;
        }

        private void GameClosed(int pid) {
            StopWatching();
            if (closing) return;
            if (tuckedAway && WindowState == FormWindowState.Minimized) WindowState = previousWindowState;
            tuckedAway = false;
            PostOnWindow("{\"event\":\"gameClosed\",\"pid\":" + pid + "}");
        }

        private void PollGame(object sender, EventArgs args) {
            if (closing || gameProcess == null) return;
            int pid = gameProcess.Id;
            try {
                if (gameProcess.HasExited) { GameClosed(pid); return; }
                if (!waitingForGame) { QueryHint(0); return; }
                gameProcess.Refresh();
                if (gameProcess.MainWindowHandle == IntPtr.Zero) return;
                waitingForGame = false;
                gameTimer.Interval = 1250;
                PostOnWindow("{\"event\":\"gameVisible\",\"pid\":" + pid + "}");
            } catch (InvalidOperationException) { GameClosed(pid); }
            catch (System.ComponentModel.Win32Exception) { GameClosed(pid); }
        }
        private void UpdateFrame() {
            if(view.CoreWebView2!=null) PostOnWindow("{\"event\":\"windowState\",\"maximized\":"+(WindowState==FormWindowState.Maximized?"true":"false")+"}");
        }

        private readonly Dictionary<int,string> jumpActions = new Dictionary<int,string>();
        private string jumpKey;

        private void SetupTasks(Dictionary<string,object> fields) {
            var entries = new Dictionary<string,string> {
                {"play","开始游戏"}, {"safe","安全启动"}, {"compat","兼容启动"}, {"map","打开互动地图"}
            };
            if (fields != null) {
                foreach (var field in fields) {
                    string label = field.Value as string;
                    if (label != null && label.Length <= 48 &&
                        System.Text.RegularExpressions.Regex.IsMatch(field.Key, @"\A[a-f0-9]{24}\z"))
                        entries[field.Key] = "游玩 · " + label;
                    if (entries.Count >= 7) break;
                }
            }
            string key = json.Serialize(entries);
            if (key == jumpKey) return;
            var exe = Environment.GetEnvironmentVariable("GTA6CLUB_ENTRY_EXE") ?? Application.ExecutablePath;
            var list = new System.Windows.Shell.JumpList();
            jumpActions.Clear();
            foreach (var pair in entries) {
                int msg = Program.ActionMessage(pair.Key);
                if (msg != 0) jumpActions[msg] = pair.Key;
                list.JumpItems.Add(new System.Windows.Shell.JumpTask {
                    ApplicationPath=exe, WorkingDirectory=Path.GetDirectoryName(exe),
                    IconResourcePath=exe, IconResourceIndex=0,
                    Arguments="--club-"+pair.Key, Title=pair.Value
                });
            }
            // A separate test profile must never replace the player's Windows jump list.
            if (String.Equals(Program.LocalData.TrimEnd('\\'), Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                              StringComparison.OrdinalIgnoreCase)) list.Apply();
            jumpKey = key;
        }

        protected override void WndProc(ref Message m) {
            string action;
            if (m.Msg >= 0xc000 && jumpActions != null && jumpActions.TryGetValue(m.Msg, out action)) {
                PostOnWindow(json.Serialize(new { @event="quickAction", action=action }));
                return;
            }
            if (m.Msg == 0x312 && (m.WParam.ToInt32()==KeyHelp || m.WParam.ToInt32()==MarkIssue)) {
                QueryHint(m.WParam.ToInt32()==KeyHelp ? 1 : 2); return;
            }
            if (m.Msg == 0x312 && m.WParam.ToInt32() == MapShortcut) { // WM_HOTKEY
                if (mapWindow != null && mapWindow.Visible && mapWindow.WindowState != FormWindowState.Minimized)
                    mapWindow.Hide();
                else ShowMap();
                return;
            }
            base.WndProc(ref m);
            if(m.Msg==0x02E0) UpdateFrame(); // WM_DPICHANGED
        }

        private static void RememberBounds(Form target,string key) {
            string location=Path.Combine(Program.LocalData,"GTA6Club","position-"+key+".txt");
            try {
                var saved=File.ReadAllLines(location);
                if(saved.Length==5) {
                    var rect=new Rectangle(Int32.Parse(saved[0]),Int32.Parse(saved[1]),Int32.Parse(saved[2]),Int32.Parse(saved[3]));
                    Rectangle area=Screen.FromRectangle(rect).WorkingArea;
                    if (rect.Width>=520 && rect.Height>=380 && area.IntersectsWith(rect)) {
                        rect.Width=Math.Min(rect.Width,area.Width);
                        rect.Height=Math.Min(rect.Height,area.Height);
                        rect.X=Math.Max(area.X,Math.Min(rect.X,area.Right-rect.Width));
                        rect.Y=Math.Max(area.Y,Math.Min(rect.Y,area.Bottom-rect.Height));
                        target.Bounds=rect;
                        if(saved[4]=="1")target.WindowState=FormWindowState.Maximized;
                    }
                }
            } catch(Exception) {}
            target.FormClosed+=(sender,eventArgs)=>{
                try {
                    var rect=target.WindowState==FormWindowState.Normal?target.Bounds:target.RestoreBounds;
                    File.WriteAllLines(location,new[]{rect.X.ToString(),rect.Y.ToString(),rect.Width.ToString(),rect.Height.ToString(),target.WindowState==FormWindowState.Maximized?"1":"0"});
                } catch(Exception) {}
            };
        }
        private static void GameShortcut() {
            string exe=Environment.GetEnvironmentVariable("GTA6CLUB_ENTRY_EXE")??Application.ExecutablePath;
            string path=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),"GTA 6 Club · 开始游戏.lnk");
            if(File.Exists(path))path=Path.Combine(Path.GetDirectoryName(path),"GTA 6 Club · 开始游戏 "+DateTime.Now.ToString("yyyyMMddHHmmss")+".lnk");
            var t=Type.GetTypeFromProgID("WScript.Shell");
            object shell=Activator.CreateInstance(t);
            var link=t.InvokeMember("CreateShortcut",System.Reflection.BindingFlags.InvokeMethod,null,shell,new object[]{path});
            foreach(var prop in new Dictionary<string,string>{{"TargetPath",exe},{"Arguments","--club-play"},{"WorkingDirectory",Path.GetDirectoryName(exe)},{"IconLocation",exe+",0"}})
                link.GetType().InvokeMember(prop.Key,System.Reflection.BindingFlags.SetProperty,null,link,new object[]{prop.Value});
            link.GetType().InvokeMember("Save",System.Reflection.BindingFlags.InvokeMethod,null,link,null);
        }
        public MainWindow() : base(760,540) {
            Text = "GTA 6 Club";
            FormBorderStyle = FormBorderStyle.Sizable;
            AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.Manual;
            var cursor=Cursor.Position;
            var area=Screen.FromPoint(cursor).WorkingArea;
            var initial=WindowSize(1240,840,ScreenDpi(cursor),area.Size);
            Bounds=new Rectangle(area.Left+(area.Width-initial.Width)/2,area.Top+(area.Height-initial.Height)/2,
                                 initial.Width,initial.Height);
            BackColor = Color.FromArgb(19, 22, 32);
            var icon = Path.Combine(root, "ui","assets","launcher.ico");
            if (File.Exists(icon)) { ownedIcon = new Icon(icon); Icon = ownedIcon; }
            view.DefaultBackgroundColor = BackColor;
            view.Dock = DockStyle.Fill;
            Controls.Add(view);
            RememberBounds(this,"main");
            gameTimer.Tick += PollGame;
            SizeChanged += (s,e) => { UpdateFrame(); AdjustBackgroundWork(); };
            Shown += async (sender, args) => {
                try {
                    Program.IdentifyWindow(Handle);
                    var profile = Path.Combine(Program.LocalData,"GTA6Club","WebView2");
                    var preparingEngine = CoreWebView2Environment.CreateAsync(null, profile);
                    StartWorker();
                    var engine = await preparingEngine;
                    await view.EnsureCoreWebView2Async(engine);
                    var core = view.CoreWebView2;
                    core.Settings.AreDefaultContextMenusEnabled = false;
                    core.Settings.AreDevToolsEnabled = false;
                    core.Settings.IsStatusBarEnabled = false;
                    core.Settings.IsZoomControlEnabled = false;
                    core.Settings.IsPasswordAutosaveEnabled = false;
                    core.Settings.IsGeneralAutofillEnabled = false;
                    core.Settings.IsNonClientRegionSupportEnabled = true;
                    core.NavigationCompleted += (s,e) => UpdateFrame();
                    core.NewWindowRequested += (s,e) => { e.Handled=true; };
                    core.NavigationStarting += (s,e) => { if (!LocalUri(e.Uri)) e.Cancel=true; };
                    core.PermissionRequested += (s,e) => {e.State=CoreWebView2PermissionState.Deny;};
                    ServeLocal(core);
                    mapHotkey = RegisterHotKey(Handle, MapShortcut, 0x4003, (uint)Keys.M); // Ctrl+Alt+M, no repeat
                    core.WebMessageReceived += (s,e) => {
                        if (!LocalUri(e.Source)) return;
                        try { HandleMessage(e.TryGetWebMessageAsString(), e); }
                        catch (Exception ex) { Diagnostic(ex.Message); }
                    };
                    core.Navigate("https://gta6club.local/index.html");
                } catch (Exception ex) {
                    MessageBox.Show("GTA 6 Club 无法打开，请重新启动程序。\n\n"+ex.Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Error);
                    Close();
                }
            };
        }

        private void ServeLocal(CoreWebView2 core) {
            var interfaceDir = Path.Combine(root,"ui");
            if (Environment.GetEnvironmentVariable("GTA6CLUB_DISTRIBUTION") == "single" ||
                File.Exists(Path.Combine(interfaceDir,"club-interface.id")))
                PackedInterface.Serve(core,interfaceDir);
            else
                core.SetVirtualHostNameToFolderMapping("gta6club.local",interfaceDir,CoreWebView2HostResourceAccessKind.Deny);
        }
        private async void ShowMap() {
            if (closing || view.CoreWebView2 == null) return;
            var open = mapWindow;
            if (open != null) {
                if (open.WindowState==FormWindowState.Minimized) open.WindowState=FormWindowState.Normal;
                open.Show();
                open.Activate();
                return;
            }
            var area = Screen.FromControl(this).WorkingArea;
            uint dpi = ScreenDpi(new Point(area.Left + area.Width/2, area.Top + area.Height/2));
            var size = WindowSize(1020, 740, dpi, area.Size);
            int left = area.Left + (area.Width-size.Width)/2;
            var form = new ClubWindow(616,450) {
                Text="互动地图 · GTA 6 Club", Icon=Icon, BackColor=BackColor,
                AutoScaleMode=AutoScaleMode.Dpi, StartPosition=FormStartPosition.Manual,
                MinimumSize=WindowSize(616, 450, dpi, area.Size),
                Bounds=new Rectangle(left, area.Top + (area.Height-size.Height)/2, size.Width, size.Height)
            };
            var browser = new WebView2 { Dock=DockStyle.Fill, DefaultBackgroundColor=BackColor };
            RememberBounds(form,"map");
            form.Controls.Add(browser);
            mapWindow=form;
            form.FormClosed += (s,e) => {
                if (mapWindow==form) mapWindow=null;
            };
            form.Show();
            try {
                await browser.EnsureCoreWebView2Async(view.CoreWebView2.Environment);
                if (form.IsDisposed || closing) return;
                var core=browser.CoreWebView2;
                core.Settings.IsNonClientRegionSupportEnabled=true;
                core.Settings.IsWebMessageEnabled=true;
                // Only window controls are local to the pop-out. Map data uses the existing restricted channel.
                Action frame = () => {
                    if (!form.IsDisposed && !browser.IsDisposed && browser.CoreWebView2!=null)
                        core.PostWebMessageAsJson(json.Serialize(new { @event="windowState",
                            maximized=form.WindowState==FormWindowState.Maximized }));
                };
                core.NavigationCompleted += (s,e) => frame();
                form.SizeChanged += (s,e) => frame();
                core.WebMessageReceived += (s,e) => {
                    if (!LocalUri(e.Source) || form.IsDisposed) return;
                    try {
                        var msg = json.DeserializeObject(e.TryGetWebMessageAsString()) as Dictionary<string,object>;
                        if (msg == null || !msg.ContainsKey("method")) return;
                        switch (msg["method"] as string) {
                            case "window.close": form.BeginInvoke(new Action(form.Close)); break;
                            case "window.minimize": form.WindowState=FormWindowState.Minimized; break;
                            case "window.maximize":
                                form.WindowState=form.WindowState==FormWindowState.Maximized ?
                                    FormWindowState.Normal : FormWindowState.Maximized;
                                break;
                            case "window.resize":
                                var fields=msg["params"] as Dictionary<string,object>;
                                form.BeginResize(Convert.ToInt32(fields["hit"]));
                                break;
                        }
                    } catch (Exception error) { Diagnostic(error.Message); }
                };
                core.Settings.AreHostObjectsAllowed=false;
                core.Settings.AreDefaultContextMenusEnabled=false;
                core.Settings.AreDevToolsEnabled=false;
                core.Settings.IsZoomControlEnabled=false;
                core.Settings.IsStatusBarEnabled=false;
                core.NavigationStarting += (s,e) => { if (!LocalUri(e.Uri)) e.Cancel=true; };
                core.PermissionRequested += (s,e) => { e.State=CoreWebView2PermissionState.Deny; };
                core.NewWindowRequested += (s,e) => { e.Handled=true; };
                ServeLocal(core);
                core.Navigate("https://gta6club.local/index.html#map");
            } catch (Exception ex) {
                if (form.IsDisposed || closing) return;
                form.Close();
                Diagnostic(ex.Message);
                MessageBox.Show("独立地图窗口暂时无法打开，请使用侧栏的互动地图。", Text);
            }
        }

        private static bool LocalUri(string value) {
            Uri uri;
            return Uri.TryCreate(value,UriKind.Absolute,out uri) && uri.Scheme=="https" && uri.Host=="gta6club.local" && uri.IsDefaultPort;
        }
        private void StartWorker() {
            var exe=Path.Combine(root,"desktop","backend.exe");
            var cmd=new ProcessStartInfo(exe) {
                WorkingDirectory=root, UseShellExecute=false, CreateNoWindow=true,
                RedirectStandardInput=true, RedirectStandardOutput=true, RedirectStandardError=true,
                StandardOutputEncoding=new UTF8Encoding(false), StandardErrorEncoding=new UTF8Encoding(false)
            };
            cmd.EnvironmentVariables["GTA6CLUB_HOST_PID"]=Process.GetCurrentProcess().Id.ToString();
            worker=new Process { StartInfo=cmd, EnableRaisingEvents=true };
            worker.OutputDataReceived += (s,e) => { if (e.Data!=null) PostOnWindow(e.Data); };
            worker.ErrorDataReceived += (s,e) => { if (!string.IsNullOrEmpty(e.Data)) Diagnostic(e.Data); };
            worker.Exited += (s,e) => { if (!closing) PostOnWindow("{\"event\":\"backendExit\"}"); };
            worker.Start();
            requests=new StreamWriter(worker.StandardInput.BaseStream,new UTF8Encoding(false)) {AutoFlush=true};
            worker.BeginOutputReadLine();
            worker.BeginErrorReadLine();
        }
        private void PostOnWindow(string message) {
            if (closing || !IsHandleCreated) return;
            try {
                BeginInvoke(new Action(() => {
                    if (!closing && view.CoreWebView2!=null) view.CoreWebView2.PostWebMessageAsJson(message);
                }));
            } catch (InvalidOperationException) { }
        }
        private static void Diagnostic(string message) {
            try {
                var folder=Path.Combine(Program.LocalData,"GTA6Club","logs");
                Directory.CreateDirectory(folder);
                File.AppendAllText(Path.Combine(folder,"desktop-errors.txt"), DateTime.Now.ToString("s")+" "+message+Environment.NewLine);
            } catch (IOException) { }
        }
        private void Reply(int id, bool ok, object result) {
            var msg = new Dictionary<string, object>{{"id",id},{"ok",ok},{ok?"result":"error",result}};
            view.CoreWebView2.PostWebMessageAsJson(json.Serialize(msg));
        }
        private void HandleMessage(string raw, CoreWebView2WebMessageReceivedEventArgs message) {
            if (raw==null || raw.Length>2300000) return;
            var data=json.Deserialize<Dictionary<string,object>>(raw);
            if (!data.ContainsKey("method") || !data.ContainsKey("id")) return;
            string method=Convert.ToString(data["method"]);
            int id=Convert.ToInt32(data["id"]);
            try {
                if(method=="window.playShortcut") {GameShortcut(); Reply(id,true,true);return;}
                if(method=="playerCenter"){
                    var opts=(Dictionary<string,object>)data["params"];
                    var cmd=Convert.ToString(opts["op"]);
                    if(cmd=="detect" || cmd=="load" && message.AdditionalObjects!=null && message.AdditionalObjects.Count>0){
                        var list=message.AdditionalObjects;
                        var dropped=list!=null && list.Count==1?list[0] as CoreWebView2File:null;
                        if(dropped==null){Reply(id,false,"请拖入游戏目录或主程序，或点更换目录。");return;}
                        opts["path"]=dropped.Path;
                    } else if(cmd=="folder"){
                        using(var picker=new FolderBrowserDialog()){
                            picker.Description="选择保存资料的位置，原有资料会保留";
                            Reply(id,true,picker.ShowDialog(this)==DialogResult.OK?picker.SelectedPath:null);return;
                        }
                    } else if(cmd=="save" || cmd=="exportKeys" || cmd=="load" && !opts.ContainsKey("path") || cmd=="keyPreview"&&!opts.ContainsKey("plan")){
                        using(FileDialog file=cmd=="save"||cmd=="exportKeys"?(FileDialog)new SaveFileDialog():new OpenFileDialog()){
                            file.Filter=cmd=="keyPreview"||cmd=="exportKeys"?"Club 键位配置|*.club":"Club 换机包|*.clubmove";
                            file.DefaultExt=cmd=="keyPreview"||cmd=="exportKeys"?"club":"clubmove";
                            if(cmd=="save")file.FileName="GTA6Club-"+DateTime.Today.ToString("yyyyMMdd")+".clubmove";
                            if(file.ShowDialog(this)!=DialogResult.OK){Reply(id,true,null);return;}
                            opts["path"]=file.FileName;
                        }
                    }
                    raw=json.Serialize(data);
                }
                if (method=="window.hint") {
                    var hint=data["params"] as Dictionary<string,object>;
                    if(gameProcess==null || gameProcess.HasExited || gameProcess.Id!=Convert.ToInt32(hint["pid"])) return;
                    IntPtr target=gameProcess.MainWindowHandle;
                    if(target==IntPtr.Zero || target!=GetForegroundWindow()) return;
                    if(playingHint!=null && !playingHint.IsDisposed) playingHint.Close();
                    int heldKey=hint.ContainsKey("help") && true.Equals(hint["help"])?activeHelpKey:0;
                    playingHint=new HintWindow(Convert.ToString(hint["text"]),Screen.FromHandle(target).Bounds,target,heldKey);
                    playingHint.Show(); return;
                }
                if (method=="window.cancelClose") { pendingClose=null; return; }
                if (method=="window.close") {
                    var options=data["params"] as Dictionary<string,object>;
                    pendingClose=null;
                    closeApproved=options!=null && options.ContainsKey("discard") && Equals(options["discard"],true);
                    try { Close(); } finally { closeApproved=false; }
                    return;
                }
                if (method=="window.resize") {
                    var fields = (Dictionary<string,object>)data["params"];
                    BeginResize(Convert.ToInt32(fields["hit"]));
                    return;
                }
                if (method=="window.watchGame") {
                    var fields = (Dictionary<string,object>)data["params"];
                    WatchGame(Convert.ToInt32(fields["pid"]),fields.ContainsKey("helpKey")?Convert.ToString(fields["helpKey"]):null);
                    return;
                }
                if (method=="window.yieldToGame") {
                    var fields = (Dictionary<string,object>)data["params"];
                    if (gameProcess != null && !waitingForGame && gameProcess.Id == Convert.ToInt32(fields["pid"]) &&
                        !gameProcess.HasExited && WindowState != FormWindowState.Minimized) {
                        previousWindowState = WindowState;
                        tuckedAway = true;
                        WindowState = FormWindowState.Minimized;
                    }
                    return;
                }
                if (method=="window.hosting") {
                    var state=data["params"] as Dictionary<string,object>;
                    hosting=state!=null && state.ContainsKey("value") && Equals(state["value"],true);
                    return;
                }
                if (method=="window.dirty") {
                    var state=data["params"] as Dictionary<string,object>;
                    unsaved=state!=null && state.ContainsKey("value") && Equals(state["value"],true);
                    return;
                }
                if (method=="window.minimize" || method=="window.maximize") {
                    int command=method=="window.minimize"?0xf020:WindowState==FormWindowState.Maximized?0xf120:0xf030;
                    PostMessage(Handle,0x112,new IntPtr(command),IntPtr.Zero); return;
                }
                if (method=="window.tasks") {
                    try { SetupTasks(data["params"] as Dictionary<string,object>); }
                    catch(Exception taskError) { Diagnostic(taskError.Message); }
                    string action=Program.QuickAction;
                    Program.QuickAction=null;
                    Reply(id,true,action);
                    return;
                }
                if (method=="savePoster") {
                    var fields = data["params"] as Dictionary<string,object>;
                    byte[] picture = Convert.FromBase64String((string)fields["jpeg"]);
                    using(var dialog=new SaveFileDialog()) {
                        dialog.Title=fields.ContainsKey("card")?"保存操作卡":"保存生涯海报";
                        dialog.Filter="JPEG 图片|*.jpg";dialog.DefaultExt="jpg";
                        dialog.FileName=fields.ContainsKey("card")?"GTA 6 Club · 操作卡.jpg":"GTA 6 Club · 我的生涯.jpg";dialog.RestoreDirectory=true;
                        if(dialog.ShowDialog(this)!=DialogResult.OK) { Reply(id,true,null); return; }
                        if (!String.Equals(Path.GetExtension(dialog.FileName),".jpg",StringComparison.OrdinalIgnoreCase) ||
                            picture.Length<4 || picture[0]!=255 || picture[1]!=216)
                            throw new InvalidDataException("请选择 JPG 图片文件。");
                        string temp = Path.Combine(Path.GetDirectoryName(dialog.FileName),Path.GetRandomFileName());
                        try {
                            File.WriteAllBytes(temp,picture);
                            if (File.Exists(dialog.FileName)) File.Replace(temp,dialog.FileName,null);
                            else File.Move(temp,dialog.FileName);
                        } finally { if (File.Exists(temp)) File.Delete(temp); }
                        Reply(id,true,dialog.FileName);
                    }
                    return;
                }
                if (method=="window.map") {
                    ShowMap();
                    Reply(id,true,true);
                    return;
                }
                if (method=="window.mapShortcut") { Reply(id,true,mapHotkey); return; }
                if (method=="pickMapProgress") {
                    using (var picker=new OpenFileDialog()) {
                        picker.Title="选择 GTAVIMap.exe 旁的 progress.json";
                        picker.Filter="GTAVIMap 收集记录|progress.json";
                        if (picker.ShowDialog(Form.ActiveForm ?? this)!=DialogResult.OK) { Reply(id,true,null); return; }
                        data["method"]="mapLink";
                        data["params"]=new Dictionary<string,object>{{"path",picker.FileName}};
                        raw=json.Serialize(data);
                    }
                }
                if (method=="openGroupInvite") {
                    Process.Start(new ProcessStartInfo("https://qm.qq.com/q/MpMMK8IIYC") { UseShellExecute=true });
                    Reply(id,true,true); return;
                }
                if (method=="copyText") {
                    var fields=data["params"] as Dictionary<string,object>;
                    var text=fields!=null && fields.ContainsKey("text") ? fields["text"] as string : null;
                    if(string.IsNullOrEmpty(text) || text.Length>130000) { Reply(id,false,"没有可复制的文本。");return; }
                    Clipboard.SetText(text); Reply(id,true,true); return;
                }
                if (method=="pickCrash" || method=="dropCrash" ||
                    method=="dropOfflinePack" || method=="pickOfflinePack" || method=="saveOfflinePack" ||
                    method=="dropPlan" || method=="pickPlan" || method=="savePlanAs") {
                    bool crash=method=="pickCrash" || method=="dropCrash";
                    bool plan=method=="dropPlan" || method=="pickPlan" || method=="savePlanAs";
                    var fields = data.ContainsKey("params") ? data["params"] as Dictionary<string,object> : null;
                    if(fields==null)fields=new Dictionary<string,object>();
                    string filter=crash?"Club 崩溃包 (*.zip)|*.zip":plan?"Club 画质配置 (*.club)|*.club":"Club 离线组件包 (*.clubpack)|*.clubpack";
                    if(method=="pickOfflinePack") filter="Club 离线组件包与分卷|*.clubpack;*.clubparts;*.clubpart001";
                    string path;
                    if(method=="dropCrash" || method=="dropOfflinePack" || method=="dropPlan") {
                        var attached=message.AdditionalObjects;
                        var file=attached!=null && attached.Count==1 ? attached[0] as CoreWebView2File : null;
                        if(file==null){Reply(id,false,crash?"请拖入一个 Club 崩溃包 ZIP。":plan?"请拖入一个 .club 文件。":"请拖入一个 .clubpack 文件。");return;}
                        path=file.Path;
                    }else if(method=="saveOfflinePack" || method=="savePlanAs"){
                        using(var dialog=new SaveFileDialog()){
                            dialog.Title=plan?"导出画质配置":"保存离线组件包";dialog.Filter=filter;
                            dialog.DefaultExt=plan?"club":"clubpack";
                            string planName = plan ? Convert.ToString(fields["name"]) : "";
                            foreach(char c in Path.GetInvalidFileNameChars()) planName=planName.Replace(c,'_');
                            dialog.FileName=plan ? planName+".club" : "GTA6Club-components.clubpack";
                            dialog.RestoreDirectory=true;
                            if(dialog.ShowDialog(this)!=DialogResult.OK){Reply(id,true,null);return;}
                            path=dialog.FileName;
                        }
                    }else{
                        using(var dialog=new OpenFileDialog()){
                            dialog.Title=crash?"分析 Club 崩溃包":plan?"导入 Club 配置":"打开离线组件包";dialog.Filter=filter;dialog.RestoreDirectory=true;
                            if(dialog.ShowDialog(this)!=DialogResult.OK){Reply(id,true,null);return;}
                            path=dialog.FileName;
                        }
                    }
                    fields["path"]=path;data["params"]=fields;
                    data["method"]=crash ? "inspectCrash" : plan ? (method=="savePlanAs"?"exportPlan":"importPlan") : (method=="saveOfflinePack"?"exportOfflinePack":"inspectOfflinePack");
                    raw=json.Serialize(data);
                }
                if (method=="pickComponent" || method=="pickMod" || method=="pickWorldsmith" || method=="pickSave" || method=="pickGraphicsArchive" || method=="pickVisualMod") {
                    bool component = method=="pickComponent";
                    bool save = method=="pickSave";
                    bool graphics = method=="pickGraphicsArchive";
                    bool worldsmith = method=="pickWorldsmith";
                    bool visual = method=="pickVisualMod";
                    using (var dialog = new OpenFileDialog()) {
                        dialog.Title = component ? "选择该组件的本地发行文件" : worldsmith ? "选择作者发行的 Worldsmith DLL" : graphics ? "选择 NVIDIA 图形组件离线包" : save ? "导入游戏进度备份" : "选择本地扩展";
                        var fields = data.ContainsKey("params") ? data["params"] as Dictionary<string,object> : null;
                        bool localPlugin = component && fields!=null && fields.ContainsKey("id") && Convert.ToString(fields["id"]).StartsWith("local-",StringComparison.Ordinal);
                        const string plugins = "扩展压缩包及插件 (*.zip;*.7z;*.rar;*.dll;*.asi)|*.zip;*.7z;*.rar;*.dll;*.asi";
                        dialog.Filter = visual ? "扩展发行包 (*.zip;*.exe)|*.zip;*.exe" : localPlugin ? plugins : component ? "组件发行文件 (*.zip;*.exe;*.dll;*.asi)|*.zip;*.exe;*.dll;*.asi" : graphics ? "图形组件包 (*.zip)|*.zip" :
                            worldsmith ? "Worldsmith 插件 (*.dll)|*.dll" : save ? "游戏进度备份 (*.zip)|*.zip" : plugins+"|ReShade 安装包 (*.exe)|*.exe";
                        dialog.CheckFileExists = true;
                        dialog.RestoreDirectory = true;
                        if (dialog.ShowDialog(this)!=DialogResult.OK) { Reply(id,true,null); return; }
                        data["method"] = component ? "componentImport" : graphics ? "importGraphicsSdk" : save ? "importSave" : "importMod";
                        if (fields == null) fields = new Dictionary<string,object>();
                        if(worldsmith)fields["id"]="worldsmith";
                        fields["path"] = dialog.FileName;
                        data["params"] = fields;
                        raw = json.Serialize(data);
                    }
                }
                if (method=="prepareVisualExtension" || method=="pickMod" || method=="pickVisualMod") {
                    var fields = data.ContainsKey("params") ? data["params"] as Dictionary<string,object> : null;
                    if (fields!=null && ((fields.ContainsKey("id") && Convert.ToString(fields["id"])=="fishsub" && !(fields.ContainsKey("keepFolder") && fields["keepFolder"] is bool && (bool)fields["keepFolder"])) ||
                        (method=="pickMod" && fields.ContainsKey("path") &&
                         Path.GetFileName(Convert.ToString(fields["path"])).StartsWith("FishSub-",StringComparison.OrdinalIgnoreCase)))) {
                        using(var folder = new FolderBrowserDialog()) {
                            folder.Description="选择 FishSub 和字幕库的存放位置。会自动新建独立文件夹，建议预留 7 GB。";
                            folder.ShowNewFolderButton=true;
                            if(folder.ShowDialog(this)!=DialogResult.OK) { Reply(id,true,null); return; }
                            fields["parent"]=folder.SelectedPath;
                            raw=json.Serialize(data);
                        }
                    }
                }
                if (method=="pickComponentFolder" || method=="pickGame" || method=="pickCache" || method=="pickSaveExport" || method=="pickGraphicsSdk") {
                    bool cache=method=="pickCache";
                    bool export=method=="pickSaveExport";
                    bool graphics=method=="pickGraphicsSdk";
                    using (var dialog=new FolderBrowserDialog()) {
                        dialog.Description=method=="pickComponentFolder"?"选择存放内核和组件的磁盘，将自动建立独立文件夹。":graphics?"选择已安装的 NVIDIA 图形组件文件夹":export?"选择存放进度备份的文件夹":cache?"选择磁盘或独立的缓存文件夹。选择磁盘时会自动建立 GTA6Club-Cache。":"选择 GTA VI 的游戏安装文件夹";
                        dialog.ShowNewFolderButton=cache || export || method=="pickComponentFolder";
                        if(dialog.ShowDialog(this)!=DialogResult.OK) { Reply(id,true,null); return; }
                        data["method"]=method=="pickComponentFolder"?"componentFolder":graphics?"importGraphicsSdk":export?"exportSave":cache?"previewCacheMove":"chooseGame";
                        var fields=data.ContainsKey("params")?data["params"] as Dictionary<string,object>:null;
                        if(fields==null){
                            if(export){Reply(id,false,"缺少备份编号。");return;}
                            fields=new Dictionary<string,object>();
                        }
                        fields[cache?"path":"directory"]=dialog.SelectedPath;
                        data["params"]=fields;
                        raw=json.Serialize(data);
                    }
                }
                if (worker==null || worker.HasExited) {Reply(id,false,"本地服务已退出，请重新打开启动器。");return;}
                requests.WriteLine(raw);
            } catch(Exception ex) { Reply(id,false,ex.Message); }
        }
        protected override void OnFormClosing(FormClosingEventArgs e) {
            bool checkEdits=unsaved && !closeApproved;
            // Alt+F4 and the taskbar close button use the same save dialog as
            // the title bar. A stalled WebView still has a native fallback.
            if(checkEdits && e.CloseReason==CloseReason.UserClosing && view.CoreWebView2!=null) {
                if(!pendingClose.HasValue) {
                    pendingClose=DateTime.UtcNow;
                    PostOnWindow("{\"event\":\"requestClose\"}");
                    e.Cancel=true;
                    base.OnFormClosing(e);
                    return;
                }
                if((DateTime.UtcNow-pendingClose.Value).TotalSeconds<3) {
                    e.Cancel=true;
                    base.OnFormClosing(e);
                    return;
                }
                pendingClose=null;
            }
            string question=hosting ? "关闭 Club 会中断联机。如果你是房主，房间也会解散。" +
                (checkEdits ? "还有未保存的设置。" : "") + "确定关闭？" : "还有未保存的设置。放弃修改并关闭？";
            if((checkEdits || hosting) && e.CloseReason==CloseReason.UserClosing &&
               MessageBox.Show(question,"GTA 6 Club",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) {
                e.Cancel=true;
            }
            base.OnFormClosing(e);
        }
        protected override void OnFormClosed(FormClosedEventArgs e) {
            closing=true;
            StopWatching();
            gameTimer.Dispose();
            if (mapHotkey) UnregisterHotKey(Handle,MapShortcut);
            if (mapWindow!=null) mapWindow.Close();
            if(ownedIcon!=null) ownedIcon.Dispose();
            if(requests!=null) requests.Dispose();
            if(worker!=null) worker.Dispose();
            base.OnFormClosed(e);
        }
    }
}

