// Earmark Annotate.exe: the small window that starts the portable app, opens it in the browser and stops it.
// Written for the C# compiler that is part of Windows (C# 5), so nothing has to be installed to build it.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Earmark Annotate")]
[assembly: AssemblyProduct("Earmark Annotate")]
[assembly: AssemblyDescription("Label images and voice recordings")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

static class Program
{
    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int id);

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        string home = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory).TrimEnd('\\');
        // one copy for each folder: a second double-click shows the first window again
        string id;
        using (var h = SHA256.Create()) id = BitConverter.ToString(h.ComputeHash(Encoding.UTF8.GetBytes(home.ToLowerInvariant())), 0, 8).Replace("-", "");
        bool first;
        using (var only = new Mutex(true, "Local\\EarmarkAnnotate-" + id, out first))
        using (var knock = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\EarmarkAnnotate-open-" + id))
        {
            if (!first) { AllowSetForegroundWindow(-1); knock.Set(); return 0; }
            Application.Run(new Window(home, Array.IndexOf(args, "--no-browser") < 0, knock));
            only.ReleaseMutex();
        }
        return 0;
    }
}

/// <summary>A pill, like the buttons in the app. It is still a normal button for the keyboard and for screen readers.</summary>
class Pill : Button
{
    readonly bool strong;
    bool over;
    public Pill(bool strong) { this.strong = strong; SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer, true); Cursor = Cursors.Hand; }
    protected override void OnMouseEnter(EventArgs e) { over = true; Invalidate(); base.OnMouseEnter(e); }
    protected override void OnMouseLeave(EventArgs e) { over = false; Invalidate(); base.OnMouseLeave(e); }
    static GraphicsPath Round(RectangleF r) { var p = new GraphicsPath(); p.AddArc(r.X, r.Y, r.Height, r.Height, 90, 180); p.AddArc(r.Right - r.Height, r.Y, r.Height, r.Height, 270, 180); p.CloseFigure(); return p; }
    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics; g.Clear(Parent.BackColor); g.SmoothingMode = SmoothingMode.AntiAlias;
        float d = g.DpiX / 96f; Color ink = Enabled ? Look.Accent : Look.Line;
        using (var p = Round(new RectangleF(3 * d, 3 * d, Width - 6 * d - 1, Height - 6 * d - 1)))
        {
            using (var b = new SolidBrush(strong ? (over && Enabled ? Look.AccentDark : ink) : (over && Enabled ? Look.Soft : Parent.BackColor))) g.FillPath(b, p);
            using (var q = new Pen(ink, 1.6f * d)) g.DrawPath(q, p);
        }
        if (Focused && ShowFocusCues) using (var p = Round(new RectangleF(0.8f * d, 0.8f * d, Width - 1.6f * d - 1, Height - 1.6f * d - 1))) using (var q = new Pen(Look.Ink, 1.4f * d)) g.DrawPath(q, p);
        TextRenderer.DrawText(g, Text, Font, ClientRectangle, strong ? Color.White : ink, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
    }
}

static class Look
{
    public static readonly Color Page = ColorTranslator.FromHtml("#FFF8EE"), Soft = ColorTranslator.FromHtml("#FEECDA"), Line = ColorTranslator.FromHtml("#D9A98A"),
        Ink = ColorTranslator.FromHtml("#2B1D12"), Ink2 = ColorTranslator.FromHtml("#5C4433"), Accent = ColorTranslator.FromHtml("#A84304"), AccentDark = ColorTranslator.FromHtml("#8A3603");
}

class Window : Form
{
    enum State { Starting, Running, Stopping, Problem }

    readonly string home, data;
    readonly bool browser;
    readonly Label title = new Label(), text = new Label();
    readonly Pill open = new Pill(true), stop = new Pill(false);
    readonly LinkLabel files = new LinkLabel();
    readonly System.Windows.Forms.Timer clock = new System.Windows.Forms.Timer();
    readonly List<string> said = new List<string>();
    StreamWriter log;
    Process app;
    State state;
    DateTime since;
    int port, asking;
    bool leave;

    public Window(string home, bool browser, EventWaitHandle knock)
    {
        this.home = home; this.browser = browser; data = Path.Combine(home, "data");
        SuspendLayout();
        AutoScaleDimensions = new SizeF(96, 96); AutoScaleMode = AutoScaleMode.Dpi;
        Text = "Earmark Annotate"; BackColor = Look.Page; ForeColor = Look.Ink; Font = new Font("Segoe UI", 10.5f);
        FormBorderStyle = FormBorderStyle.FixedSingle; MaximizeBox = false; StartPosition = FormStartPosition.CenterScreen; ClientSize = new Size(520, 212);
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (ArgumentException) { } // on a network folder
        var cat = new PictureBox { Image = Image.FromStream(Assembly.GetExecutingAssembly().GetManifestResourceStream("cat.png")), SizeMode = PictureBoxSizeMode.Zoom, Bounds = new Rectangle(26, 30, 104, 108), AccessibleRole = AccessibleRole.Graphic, AccessibleName = "An orange cat" };
        title.SetBounds(152, 26, 344, 38); title.Font = new Font("Segoe UI Semibold", 17f); title.UseMnemonic = false;
        text.SetBounds(154, 66, 340, 62); text.ForeColor = Look.Ink2; text.UseMnemonic = false;
        open.SetBounds(150, 136, 170, 46); open.Font = stop.Font = new Font("Segoe UI Semibold", 10.5f); open.Click += delegate { if (state == State.Problem) Begin(); else Browse(); };
        stop.SetBounds(326, 136, 104, 46); stop.Click += delegate { Close(); };
        files.SetBounds(24, 156, 116, 24); files.Text = "Show my files"; files.LinkColor = files.ActiveLinkColor = Look.Accent; files.TextAlign = ContentAlignment.MiddleCenter; files.Font = new Font("Segoe UI", 9.5f);
        files.LinkClicked += delegate { try { Directory.CreateDirectory(data); Process.Start("explorer.exe", "\"" + data + "\""); } catch (Exception e) { if (!Expected(e)) throw; } };
        Controls.AddRange(new Control[] { title, text, open, stop, files, cat });
        ResumeLayout(false); PerformLayout();
        clock.Interval = 250; clock.Tick += delegate { Tick(); };
        var ear = new Thread(delegate() { while (true) { knock.WaitOne(); try { BeginInvoke((Action)delegate { Front(); if (browser) Browse(); }); } catch (InvalidOperationException) { return; } } });
        ear.IsBackground = true;
        Shown += delegate { ear.Start(); Begin(); };
    }

    static bool Expected(Exception e) { return e is IOException || e is UnauthorizedAccessException || e is Win32Exception || e is InvalidOperationException; }

    void Front() { if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal; Activate(); }

    void Show(State s, string head, string more)
    {
        state = s; title.Text = head; text.Text = more; text.AccessibleName = head + ". " + more;
        open.Text = s == State.Problem ? "Try again" : "Open the app"; stop.Text = s == State.Problem ? "Close" : "Stop";
        files.Visible = s != State.Problem || Directory.Exists(data);
        open.Enabled = s == State.Running || s == State.Problem; stop.Enabled = s != State.Stopping;
        // a long explanation makes the window taller
        int need = TextRenderer.MeasureText(more, text.Font, new Size(text.Width, 0), TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix).Height + 6, d = Math.Max(need, (int)(62 * CurrentAutoScaleDimensions.Width / 96f)) - text.Height;
        if (d != 0) { text.Height += d; open.Top += d; stop.Top += d; files.Top += d; ClientSize = new Size(ClientSize.Width, ClientSize.Height + d); }
        if (open.Enabled) open.Focus();
    }

    void Begin()
    {
        string python = Path.Combine(home, "app", "python", "python.exe");
        if (!File.Exists(python) || !File.Exists(Path.Combine(home, "app", "server", "apm", "__main__.py")))
        {
            Show(State.Problem, "Some files are missing", "This program needs the “app” folder that comes with it. If you opened it from a ZIP file, extract the whole folder first, then open it from there.");
            return;
        }
        try
        {
            Directory.CreateDirectory(data);
            string probe = Path.Combine(data, "can-write.tmp"); File.WriteAllText(probe, ""); File.Delete(probe);
        }
        catch (Exception e)
        {
            if (!Expected(e)) throw;
            Show(State.Problem, "This folder is read-only", "Your work is saved next to this program, and Windows does not allow that here. Move the whole folder somewhere else, such as Documents or a USB drive.\n" + data);
            return;
        }
        port = FreePort();
        if (port == 0) { Show(State.Problem, "No free connection", "Other programs are using every address this app can use (4242 to 4299). Close some of them or restart the computer, then try again."); return; }
        lock (said) { said.Clear(); if (log != null) log.Dispose(); log = null; try { log = new StreamWriter(Path.Combine(data, "last-run.log"), false, new UTF8Encoding(true)) { AutoFlush = true }; } catch (Exception e) { if (!Expected(e)) throw; } }
        var i = new ProcessStartInfo(python, "-X utf8 -B -m apm") { WorkingDirectory = Path.Combine(home, "app"), UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
        // settings of another copy on this computer must not leak into this one
        var names = new List<string>(); foreach (string k in i.EnvironmentVariables.Keys) names.Add(k);
        foreach (string k in names) if (k.StartsWith("apm_", StringComparison.OrdinalIgnoreCase)) i.EnvironmentVariables.Remove(k);
        i.EnvironmentVariables["APM_DATA"] = data; i.EnvironmentVariables["APM_MODELS"] = Path.Combine(home, "models"); i.EnvironmentVariables["APM_PORT"] = port.ToString(); i.EnvironmentVariables["APM_STOP_WITH_PARENT"] = "1";
        try
        {
            app = new Process { StartInfo = i }; app.OutputDataReceived += Hear; app.ErrorDataReceived += Hear;
            app.Start(); app.BeginOutputReadLine(); app.BeginErrorReadLine();
        }
        catch (Exception e)
        {
            if (!Expected(e)) throw;
            app = null; Show(State.Problem, "The app cannot start", "Windows did not allow it to run. A security program may be blocking it.\n" + e.Message); return;
        }
        since = DateTime.Now; clock.Start();
        Show(State.Starting, "Starting…", "This takes a few seconds. The first time can take longer.");
    }

    void Hear(object sender, DataReceivedEventArgs e)
    {
        if (e.Data == null) return;
        lock (said) { said.Add(e.Data); if (said.Count > 80) said.RemoveAt(0); if (log != null) try { log.WriteLine(e.Data); } catch (Exception x) { if (!Expected(x)) throw; } }
    }

    static int FreePort()
    {
        for (int p = 4242; p < 4300; p++)
        {
            var l = new TcpListener(IPAddress.Loopback, p) { ExclusiveAddressUse = true };
            try { l.Start(); l.Stop(); return p; } catch (SocketException) { }
        }
        return 0;
    }

    void Tick()
    {
        if (app == null) return;
        if (app.HasExited)
        {
            app.WaitForExit(); int code = app.ExitCode; app.Dispose(); app = null; clock.Stop();
            if (state == State.Stopping) { leave = true; Close(); return; }
            string why; lock (said) why = Reason(said);
            Show(State.Problem, state == State.Starting ? "The app cannot start" : "The app has stopped", why.Length > 0 ? why : "It ended without saying why (code " + code + "). Your saved work is safe. Try again, or restart the computer.");
            Front();
        }
        else if (state == State.Stopping) { if (DateTime.Now - since > TimeSpan.FromSeconds(10)) End(); }
        else if (state == State.Starting)
        {
            if (DateTime.Now - since > TimeSpan.FromSeconds(25) && !text.Text.StartsWith("Still")) Show(State.Starting, "Starting…", "Still starting. On a slow drive, or while a security program checks the files, this can take a few minutes.");
            if (Interlocked.CompareExchange(ref asking, 1, 0) == 0) ThreadPool.QueueUserWorkItem(delegate { bool up = Answers(); asking = 0; if (up) try { BeginInvoke((Action)Up); } catch (InvalidOperationException) { } });
        }
    }

    /// <summary>The app explains itself in whole sentences. Anything else belongs in the log.</summary>
    static string Reason(List<string> lines)
    {
        var r = new List<string>();
        foreach (string l in lines)
        {
            if (l.StartsWith("Traceback")) return "Something went wrong. The details are in “last-run.log”, under “Show my files”. Your saved work is safe.";
            if (l.Trim().Length > 0 && !l.StartsWith("Earmark Annotate is running") && !l.StartsWith("Your files are kept in") && !l.StartsWith("Close this window")) r.Add(l.Trim());
        }
        return string.Join("\n", r.GetRange(Math.Max(0, r.Count - 4), Math.Min(4, r.Count)).ToArray());
    }

    bool Answers()
    {
        try
        {
            var q = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + port + "/api/health"); q.Proxy = null; q.Timeout = 2000;
            using (var r = (HttpWebResponse)q.GetResponse()) return r.StatusCode == HttpStatusCode.OK;
        }
        catch (WebException) { return false; }
    }

    void Up()
    {
        if (state != State.Starting || app == null) return;
        Show(State.Running, "The app is running", "It is open in your browser. Keep this window open while you work, and press Stop when you finish.");
        if (browser) Browse();
    }

    void Browse()
    {
        if (state != State.Running) return;
        string url = "http://127.0.0.1:" + port;
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
        catch (Exception e) { if (!Expected(e)) throw; Show(State.Running, "The app is running", "Windows could not open a browser. Open one yourself and go to " + url); }
    }

    void Ask() { try { app.StandardInput.Close(); } catch (Exception e) { if (!Expected(e)) throw; } }

    void End() { try { app.Kill(); } catch (Exception e) { if (!Expected(e)) throw; } }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        base.OnFormClosing(e);
        if (leave || app == null) { clock.Stop(); return; }
        Ask();
        if (e.CloseReason == CloseReason.WindowsShutDown || e.CloseReason == CloseReason.TaskManagerClosing) { if (!app.WaitForExit(3500)) End(); return; }
        e.Cancel = true;
        if (state != State.Stopping) { since = DateTime.Now; Show(State.Stopping, "Stopping…", "Saving and closing."); }
    }
}
