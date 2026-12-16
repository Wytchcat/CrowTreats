// ClipsSetup.exe: installs and removes "Clips (no AI)" for the current user only. No PATH change, no admin.
// The only network use is fetching ffmpeg and Deno during install: one pinned file from each maker, checked against a fixed SHA-256.
// Built by build.py with the C# compiler that ships with Windows (C# 5). The payload zip is the embedded resource "payload".
// Switches: /S (silent), /D=folder, /uninstall, and for tests only /desk=folder /menu=folder /key=name /ffurl=address
// /denourl=address (another place to fetch them from; each file must still have its pinned SHA-256).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

static class Setup
{
    const string Name = "Clips (no AI)";
    const string Version = "1.0";
    static readonly Color Bg = ColorTranslator.FromHtml("#1e1b19"), Field = ColorTranslator.FromHtml("#3a322d"),
        Fg = ColorTranslator.FromHtml("#e8e3df"), Dim = ColorTranslator.FromHtml("#a79d94"), Accent = ColorTranslator.FromHtml("#e8833a");
    static string dir, desk, menu, key = "ClipsNoAI";
    static bool silent;

    // ffmpeg is not inside this file: it is fetched from its builder (Gyan's release on GitHub), this exact file only
    static string ffUrl = "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip";
    const string FfSha = "60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba";
    const string FfTop = "ffmpeg-9.0.2-essentials_build/";
    // Deno (MIT) runs the small scripts YouTube needs for some formats; yt-dlp is pointed at it
    static string denoUrl = "https://github.com/denoland/deno/releases/download/v2.9.9/deno-x86_64-pc-windows-msvc.zip";
    const string DenoSha = "efdeb5d780faba02b4af2dddaaae6b360c188f97f0e43774df56e0240b7aeade";
    // what those two zips unpack to: a copy already installed and unchanged is kept, not downloaded again
    static readonly string[,] FfFiles = {
        { @"ffmpeg\bin\ffmpeg.exe", "3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec" },
        { @"ffmpeg\bin\ffprobe.exe", "f0d36ecbbdd3bcfac3efa078c96c7271c2e68b3810595552ac3b7f17e9a65c52" },
        { @"ffmpeg\bin\ffplay.exe", "befbbd00a25965365f7fb3eed6ad5aa5f805eb70fabc567883a006de3b26c06f" } };
    static readonly string[,] DenoFiles = {
        { @"deno\deno.exe", "0c4af03c7512cd49fb3133539a75d4df13359ea4dc60fbf0029c8303ec061b88" } };
    static readonly string[] FfNotes = { @"LICENSES\FFmpeg-GPL-3.0.txt", @"LICENSES\FFmpeg-build-readme.txt" };
    static volatile bool cancelled;
    static bool busy;

    class FetchFailed : Exception { public FetchFailed(string m) : base(m) { } }

    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);

    [STAThread]
    static int Main(string[] args)
    {
        string uninstallDir = null;
        dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "ClipsNoAI");
        desk = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        menu = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.StartMenu), "Programs");
        bool remove = false;
        foreach (string a in args)
        {
            string l = a.ToLowerInvariant();
            if (l == "/s") silent = true;
            else if (l == "/uninstall") remove = true;
            else if (l.StartsWith("/d=")) dir = a.Substring(3).Trim('"');
            else if (l.StartsWith("/desk=")) desk = a.Substring(6).Trim('"');
            else if (l.StartsWith("/menu=")) menu = a.Substring(6).Trim('"');
            else if (l.StartsWith("/key=")) key = a.Substring(5);
            else if (l.StartsWith("/ffurl=")) ffUrl = a.Substring(7).Trim('"');
            else if (l.StartsWith("/denourl=")) denoUrl = a.Substring(9).Trim('"');
        }
        Application.EnableVisualStyles();
        try
        {
            if (remove) return Uninstall();
            return silent ? Install(null) : Wizard();
        }
        catch (Exception e)
        {
            try { File.AppendAllText(Path.Combine(Path.GetTempPath(), "ClipsSetup.log"), DateTime.Now + " " + e + Environment.NewLine); } catch (Exception) { }
            if (!silent) Tell("Clips setup", e.Message);
            return 1;
        }
    }

    // ---------- the window ----------
    static int Wizard()
    {
        bool had = Installed();
        Form f = NewForm(Name + " setup", 560, 300);
        Label text = Lbl(f, had ? "Clips (no AI) is already installed here. Installing again replaces its files; your clips and downloads are never touched. ffmpeg and Deno are kept, and downloaded only if they are missing or have changed."
            : "Cut a long video into short vertical clips. No AI. It installs for you only, in the folder below, with its own Python and yt-dlp. "
            + "Setup also downloads ffmpeg (GPL v3 licence) and Deno (MIT licence), free, about 160 MB, from their makers: internet needed this once.", 20, 18, 505, 78);
        Lbl(f, "Install in", 20, 100, 200, 20).ForeColor = Dim;
        TextBox path = new TextBox(); path.Text = dir; path.SetBounds(20, 122, 400, 26);
        path.BackColor = Field; path.ForeColor = Fg; path.BorderStyle = BorderStyle.FixedSingle; f.Controls.Add(path);
        Button browse = Btn(f, "Browse...", 430, 120, 95, false);
        browse.Click += delegate
        {
            using (FolderBrowserDialog d = new FolderBrowserDialog()) { if (d.ShowDialog(f) == DialogResult.OK) path.Text = Path.Combine(d.SelectedPath, "ClipsNoAI"); }
        };
        Panel bar = new Panel(); bar.SetBounds(20, 170, 505, 10); bar.BackColor = Field; f.Controls.Add(bar);
        Panel fill = new Panel(); fill.SetBounds(0, 0, 0, 10); fill.BackColor = Accent; bar.Controls.Add(fill);
        Label status = Lbl(f, "", 20, 190, 505, 40); status.ForeColor = Dim;
        Button go = Btn(f, had ? "Reinstall" : "Install", 320, 235, 100, true);
        Button cancel = Btn(f, "Cancel", 430, 235, 95, false);
        go.Click += delegate
        {
            if (go.Text == "Open Clips") return;
            dir = path.Text.Trim();
            go.Enabled = browse.Enabled = path.Enabled = false;
            busy = true; cancelled = false; status.Text = "";
            try
            {
                Install(delegate(int done, int total, string what)
                {
                    fill.Width = total == 0 ? 0 : (int)((long)bar.Width * done / total);
                    status.Text = what;
                    Application.DoEvents();
                });
            }
            catch (Exception e)
            {
                busy = false;
                status.Text = "";
                fill.Width = 0;
                if (cancelled) { f.Close(); return; }
                if (e is FetchFailed)
                {
                    status.Text = "The download did not finish. Nothing was changed. Check the internet, then press Retry.";
                    go.Text = "Retry";
                    Tell("Clips setup", e.Message);
                }
                else Tell("Clips setup", "It could not be installed: " + e.Message + "\r\n\r\nNothing was left behind. If Clips is open, close it and try again.");
                go.Enabled = browse.Enabled = path.Enabled = true;
                return;
            }
            busy = false;
            text.Text = "Installed. Find \"" + Name + "\" in the Start menu" + (had ? "." : " and on your desktop (the desktop icon is only added the first time).");
            status.Text = "";
            LinkLabel lic = new LinkLabel(); lic.Text = "Show ffmpeg's licence"; lic.SetBounds(20, 195, 300, 24); lic.LinkColor = Accent; lic.ActiveLinkColor = Fg;
            lic.LinkClicked += delegate { Process.Start("notepad.exe", "\"" + Sub(dir, @"LICENSES\FFmpeg-GPL-3.0.txt") + "\""); };
            status.Visible = false; f.Controls.Add(lic);
            go.Text = "Open Clips"; go.Enabled = true; cancel.Text = "Close";
            go.Click += delegate { Launch(); f.Close(); };
            f.AcceptButton = go;
        };
        cancel.Click += delegate { if (busy) cancelled = true; else f.Close(); };
        f.FormClosing += delegate(object s, FormClosingEventArgs a) { if (busy) { cancelled = true; a.Cancel = true; } };
        f.CancelButton = cancel; f.AcceptButton = go;
        f.ActiveControl = go;
        Application.Run(f);
        return 0;
    }

    static Form NewForm(string title, int w, int h)
    {
        Form f = new Form();
        f.Text = title; f.ClientSize = new Size(w, h); f.BackColor = Bg; f.ForeColor = Fg; f.Font = new Font("Segoe UI", 10f);
        f.FormBorderStyle = FormBorderStyle.FixedDialog; f.MaximizeBox = false; f.StartPosition = FormStartPosition.CenterScreen;
        f.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        f.HandleCreated += delegate { DarkTitle(f); };
        return f;
    }

    static void DarkTitle(Form f)
    {
        int on = 1;
        try { DwmSetWindowAttribute(f.Handle, 20, ref on, 4); } catch (Exception) { }
    }

    static Label Lbl(Form f, string text, int x, int y, int w, int h)
    {
        Label l = new Label(); l.Text = text; l.SetBounds(x, y, w, h); l.ForeColor = Fg; l.BackColor = Bg; f.Controls.Add(l); return l;
    }

    static Button Btn(Form f, string text, int x, int y, int w, bool accent)
    {
        Button b = new Button(); b.Text = text; b.SetBounds(x, y, w, 32); b.FlatStyle = FlatStyle.Flat; b.FlatAppearance.BorderSize = 0;
        b.BackColor = accent ? Accent : Field; b.ForeColor = accent ? Bg : Fg; b.UseVisualStyleBackColor = false;
        if (accent) b.Font = new Font(b.Font, FontStyle.Bold);
        f.Controls.Add(b); return b;
    }

    // The one pop-up: this app's colours; Escape and X mean No, Enter presses only the default button, modal.
    static bool Ask(string title, string text, string yes, string no)
    {
        return Box(title, text, yes, no, 1);
    }

    static void Tell(string title, string text) { Box(title, text, "OK", null, 0); }

    static bool Box(string title, string text, string yes, string no, int def)
    {
        bool answer = false;
        Form f = NewForm(title, 460, 190);
        Lbl(f, text, 20, 18, 420, 100);
        Button b1 = Btn(f, yes, no == null ? 340 : 230, 140, 100, def == 0);
        Button b2 = no == null ? null : Btn(f, no, 340, 140, 100, def == 1);
        b1.Click += delegate { answer = no != null; f.Close(); };
        if (b2 != null) { b2.Click += delegate { f.Close(); }; f.CancelButton = b2; } else f.CancelButton = b1;
        f.AcceptButton = def == 0 ? b1 : b2;
        f.ShowDialog();
        return answer;
    }

    // ---------- install ----------
    delegate void Progress(int done, int total, string what);

    static string Sub(string a, string b) { return Path.Combine(a, b); }

    static bool Installed()
    {
        using (RegistryKey k = Registry.CurrentUser.OpenSubKey(UninstallKey())) { return k != null; }
    }

    static string UninstallKey() { return @"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + key; }

    static int Install(Progress progress)
    {
        if (string.IsNullOrEmpty(dir) || !Path.IsPathRooted(dir)) throw new Exception("Choose a full folder path.");
        dir = Path.GetFullPath(dir);
        bool first = !Installed();
        if (Directory.Exists(dir) && !File.Exists(Sub(dir, "install.log")) && Directory.GetFileSystemEntries(dir).Length > 0)
            throw new Exception("That folder already has other files in it. Choose an empty or new folder.");
        // any download comes first, so a failed one changes nothing
        string ffZip = null, denoZip = null;
        try
        {
            if (!Have(FfFiles) || !File.Exists(Sub(dir, FfNotes[0]))) ffZip = Fetch(progress, "ffmpeg", ffUrl, FfSha);
            if (!Have(DenoFiles)) denoZip = Fetch(progress, "Deno", denoUrl, DenoSha);
            return Unpack(progress, first, ffZip, denoZip);
        }
        finally
        {
            try { if (ffZip != null) File.Delete(ffZip); } catch (Exception) { }
            try { if (denoZip != null) File.Delete(denoZip); } catch (Exception) { }
        }
    }

    static bool Have(string[,] files)
    {
        for (int i = 0; i < files.GetLength(0); i++)
        {
            string f = Sub(dir, files[i, 0]);
            if (!File.Exists(f)) return false;
            using (FileStream s = File.OpenRead(f))
            using (SHA256 h = SHA256.Create())
                if (BitConverter.ToString(h.ComputeHash(s)).Replace("-", "").ToLowerInvariant() != files[i, 1]) return false;
        }
        return true;
    }

    static string Fetch(Progress progress, string name, string url, string sha)
    {
        string zip = Path.Combine(Path.GetTempPath(), "clips-" + name.ToLowerInvariant() + "-" + Guid.NewGuid().ToString("N") + ".zip");
        Exception bad = null;
        long got = 0, size = 0;
        Thread t = new Thread((ThreadStart)delegate
        {
            try
            {
                ServicePointManager.SecurityProtocol |= (SecurityProtocolType)3072;      // TLS 1.2
                HttpWebRequest q = (HttpWebRequest)WebRequest.Create(url);
                q.UserAgent = "ClipsSetup"; q.Timeout = 30000; q.ReadWriteTimeout = 30000;
                using (WebResponse r = q.GetResponse())
                using (Stream i = r.GetResponseStream())
                using (FileStream o = File.Create(zip))
                {
                    Interlocked.Exchange(ref size, r.ContentLength);
                    byte[] b = new byte[1 << 16];
                    int n;
                    while (!cancelled && (n = i.Read(b, 0, b.Length)) > 0) { o.Write(b, 0, n); Interlocked.Add(ref got, n); }
                }
            }
            catch (Exception e) { bad = e; }
        });
        t.IsBackground = true;
        t.Start();
        while (!t.Join(100))
        {
            long have = Interlocked.Read(ref got), all = Interlocked.Read(ref size);
            if (progress != null) progress((int)(have / 1024), (int)(Math.Max(all, have) / 1024), "Downloading " + name + "... " + (have / 1000000) + " MB");
            if (cancelled) break;
        }
        string why = null;
        if (cancelled) why = "Cancelled.";
        else if (bad != null) why = name + " could not be downloaded: " + bad.Message;
        else
        {
            using (FileStream s = File.OpenRead(zip))
            using (SHA256 h = SHA256.Create())
                if (BitConverter.ToString(h.ComputeHash(s)).Replace("-", "").ToLowerInvariant() != sha)
                    why = "The downloaded " + name + " file is not the expected one (its checksum is wrong), so it was not used.";
        }
        if (why == null) return zip;
        t.Join(2000);
        try { File.Delete(zip); } catch (Exception) { }
        throw new FetchFailed(why);
    }

    static int Unpack(Progress progress, bool first, string ffZip, string denoZip)
    {
        List<string> keep = new List<string>();
        if (ffZip == null)
        {
            for (int i = 0; i < FfFiles.GetLength(0); i++) keep.Add(Sub(dir, FfFiles[i, 0]));
            foreach (string note in FfNotes) if (File.Exists(Sub(dir, note))) keep.Add(Sub(dir, note));
        }
        if (denoZip == null) for (int i = 0; i < DenoFiles.GetLength(0); i++) keep.Add(Sub(dir, DenoFiles[i, 0]));
        if (!first) RemoveFiles(keep);      // an older copy of this app: its own files only
        List<string> made = new List<string>(keep);
        try
        {
            using (Stream res = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))
            using (ZipArchive zip = new ZipArchive(res, ZipArchiveMode.Read))
            {
                int n = 0, total = zip.Entries.Count;
                foreach (ZipArchiveEntry e in zip.Entries)
                {
                    string target = Path.GetFullPath(Path.Combine(dir, e.FullName));
                    if (!target.StartsWith(dir + Path.DirectorySeparatorChar)) throw new Exception("The setup file is damaged.");
                    if (e.FullName.EndsWith("/")) { Directory.CreateDirectory(target); continue; }
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    e.ExtractToFile(target, true);
                    made.Add(target);
                    n++;
                    if (progress != null && n % 20 == 0) progress(n, total, "Copying files...");
                }
            }
            if (ffZip != null)
            using (ZipArchive ff = ZipFile.OpenRead(ffZip))
            {
                string[,] take = { { "bin/ffmpeg.exe", @"ffmpeg\bin\ffmpeg.exe" }, { "bin/ffprobe.exe", @"ffmpeg\bin\ffprobe.exe" },
                    { "bin/ffplay.exe", @"ffmpeg\bin\ffplay.exe" }, { "LICENSE", @"LICENSES\FFmpeg-GPL-3.0.txt" },
                    { "README.txt", @"LICENSES\FFmpeg-build-readme.txt" } };
                for (int i = 0; i < take.GetLength(0); i++)
                {
                    if (progress != null) progress(i, take.GetLength(0), "Unpacking ffmpeg...");
                    string target = Sub(dir, take[i, 1]);
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    made.Add(target);
                    ff.GetEntry(FfTop + take[i, 0]).ExtractToFile(target, true);
                }
            }
            if (denoZip != null)
            using (ZipArchive dz = ZipFile.OpenRead(denoZip))
            {
                if (progress != null) progress(0, 1, "Unpacking Deno...");
                string target = Sub(dir, @"deno\deno.exe");
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                made.Add(target);
                dz.GetEntry("deno.exe").ExtractToFile(target, true);
            }
            string exe = Sub(dir, "uninstall.exe");
            File.Copy(Application.ExecutablePath, exe, true);
            made.Add(exe);
            File.WriteAllLines(Sub(dir, "install.log"), made.ToArray(), Encoding.UTF8);
            made.Add(Sub(dir, "install.log"));
            if (progress != null) progress(1, 1, "Adding the shortcuts...");
            string menuLink = Sub(menu, Name + ".lnk");
            Directory.CreateDirectory(menu);
            Shortcut(menuLink);
            string links = menuLink;
            if (first) { Directory.CreateDirectory(desk); Shortcut(Sub(desk, Name + ".lnk")); links += "\r\n" + Sub(desk, Name + ".lnk"); }
            File.AppendAllText(Sub(dir, "install.log"), links.Replace("\r\n", Environment.NewLine) + Environment.NewLine, Encoding.UTF8);
            using (RegistryKey k = Registry.CurrentUser.CreateSubKey(UninstallKey()))
            {
                k.SetValue("DisplayName", Name);
                k.SetValue("DisplayVersion", Version);
                k.SetValue("Publisher", "The Smithy");
                k.SetValue("InstallLocation", dir);
                k.SetValue("DisplayIcon", Sub(dir, @"app\clips.ico"));
                k.SetValue("UninstallString", "\"" + exe + "\" /uninstall" + (key == "ClipsNoAI" ? "" : " /key=" + key));
                k.SetValue("NoModify", 1, RegistryValueKind.DWord);
                k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                k.SetValue("EstimatedSize", (int)(DirSize(dir) / 1024), RegistryValueKind.DWord);
            }
        }
        catch
        {
            foreach (string f in made) { try { File.Delete(f); } catch (Exception) { } }
            PruneEmpty(dir);
            throw;
        }
        return 0;
    }

    static void Shortcut(string link)
    {
        Type t = Type.GetTypeFromProgID("WScript.Shell");
        object sh = Activator.CreateInstance(t);
        object s = t.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, sh, new object[] { link });
        Type st = s.GetType();
        Action<string, object> set = delegate(string n, object v) { st.InvokeMember(n, BindingFlags.SetProperty, null, s, new object[] { v }); };
        set("TargetPath", Sub(dir, @"runtime\pythonw.exe"));
        set("Arguments", "-B \"" + Sub(dir, @"app\Clips.pyw") + "\"");
        set("WorkingDirectory", Sub(dir, "app"));
        set("IconLocation", Sub(dir, @"app\clips.ico") + ",0");
        set("Description", "Cut a long video into short clips, without AI");
        st.InvokeMember("Save", BindingFlags.InvokeMethod, null, s, null);
    }

    static long DirSize(string d)
    {
        long n = 0;
        foreach (string f in Directory.GetFiles(d, "*", SearchOption.AllDirectories)) n += new FileInfo(f).Length;
        return n;
    }

    static void Launch()
    {
        Process.Start(new ProcessStartInfo(Sub(dir, @"runtime\pythonw.exe"), "-B \"" + Sub(dir, @"app\Clips.pyw") + "\"") { WorkingDirectory = Sub(dir, "app") });
    }

    // ---------- remove ----------
    static int Uninstall()
    {
        using (RegistryKey k = Registry.CurrentUser.OpenSubKey(UninstallKey()))
        {
            if (k != null && k.GetValue("InstallLocation") != null) dir = (string)k.GetValue("InstallLocation");
        }
        dir = Path.GetFullPath(dir);
        if (!File.Exists(Sub(dir, "install.log"))) throw new Exception("Clips (no AI) is not installed in " + dir + ".");
        if (!silent && !Ask("Remove " + Name, "Remove Clips (no AI) from this computer?\r\n\r\nYour clips and downloaded videos are not touched.", "Remove", "Keep it")) return 0;
        RemoveFiles(new List<string>());
        try { File.Delete(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "clips-window.log")); } catch (Exception) { }
        // this running file cannot delete itself: a hidden helper waits for it to end, then removes it and the folder
        ProcessStartInfo p = new ProcessStartInfo("cmd.exe", "/c ping -n 3 127.0.0.1 >nul & del /f /q \"" + Sub(dir, "uninstall.exe") + "\" & rmdir /s /q \"" + dir + "\"");
        p.CreateNoWindow = true; p.UseShellExecute = false;
        Process.Start(p);
        if (!silent) Tell("Removed", "Clips (no AI) has been removed.");
        return 0;
    }

    // Deletes only what this install wrote (its install.log), the shortcuts, and the uninstall entry.
    static void RemoveFiles(List<string> keep)
    {
        string log = Sub(dir, "install.log");
        if (File.Exists(log))
        {
            foreach (string line in File.ReadAllLines(log))
            {
                string f = line.Trim();
                if (f.Length == 0 || f.EndsWith("uninstall.exe", StringComparison.OrdinalIgnoreCase)) continue;
                bool shortcut = f.EndsWith(".lnk", StringComparison.OrdinalIgnoreCase);
                if (!shortcut && !f.StartsWith(dir + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) continue;
                if (!File.Exists(f) || keep.Contains(f, StringComparer.OrdinalIgnoreCase)) continue;
                try { File.Delete(f); } catch (Exception) { if (!shortcut) throw new Exception("A file is in use: " + f); }
            }
            try { File.Delete(log); } catch (Exception) { }
        }
        foreach (string pyc in Directory.Exists(dir) ? Directory.GetDirectories(dir, "__pycache__", SearchOption.AllDirectories) : new string[0])
            try { Directory.Delete(pyc, true); } catch (Exception) { }
        // Deno's own small cache, which the app points into the install folder
        if (Directory.Exists(Sub(dir, @"deno\cache"))) try { Directory.Delete(Sub(dir, @"deno\cache"), true); } catch (Exception) { }
        PruneEmpty(dir);
        Registry.CurrentUser.DeleteSubKeyTree(UninstallKey(), false);
    }

    static void PruneEmpty(string d)
    {
        if (!Directory.Exists(d)) return;
        foreach (string sub in Directory.GetDirectories(d)) PruneEmpty(sub);
        string[] left = Directory.GetFileSystemEntries(d);
        if (left.Length == 0 || (left.Length == 1 && left[0].EndsWith("uninstall.exe", StringComparison.OrdinalIgnoreCase) && false))
            try { Directory.Delete(d); } catch (Exception) { }
    }
}
