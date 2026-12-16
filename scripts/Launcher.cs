using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class Launcher
{
    private static readonly string ProjectDirectory = AppDomain.CurrentDomain.BaseDirectory;

    [STAThread]
    private static int Main(string[] args)
    {
        bool openBrowser = Array.IndexOf(args, "--no-browser") == -1;
        int port = 8765;
        try
        {
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--no-browser") continue;
                if (args[i] != "--port" || ++i >= args.Length ||
                    !int.TryParse(args[i], NumberStyles.None, CultureInfo.InvariantCulture, out port) ||
                    port < 1 || port > 65535)
                {
                    throw new ArgumentException("请使用 --port 指定 1 到 65535 之间的端口。");
                }
            }

            string url = "http://127.0.0.1:" + port.ToString(CultureInfo.InvariantCulture);
            // Serialize launches on this port, including concurrent double-clicks.
            using (var launchLock = new Mutex(false, "Local\\MojianLauncher-" + port))
            {
                bool acquired;
                try { acquired = launchLock.WaitOne(TimeSpan.FromSeconds(30)); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) throw new InvalidOperationException("工作台仍在启动，请稍后重试。");
                try { EnsureRunning(url, port); }
                finally { launchLock.ReleaseMutex(); }
            }

            if (openBrowser)
            {
                try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
                catch (System.ComponentModel.Win32Exception)
                {
                    MessageBox.Show("工作台已启动。请在浏览器中打开：\n" + url, "墨间");
                }
            }
            return 0;
        }
        catch (Exception error)
        {
            if (openBrowser)
                MessageBox.Show(error.Message, "墨间启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static void EnsureRunning(string url, int port)
    {
        bool reachable;
        if (IsWorkbench(url, out reachable)) return;
        if (reachable)
            throw new InvalidOperationException("端口 " + port + " 当前提供其他页面，或墨间尚未构建。请关闭占用端口的服务，或用 --port 指定其他端口。");

        string python = Path.Combine(ProjectDirectory, @".venv\Scripts\pythonw.exe");
        string runner = Path.Combine(ProjectDirectory, @"scripts\run_local.py");
        if (!File.Exists(runner))
            throw new FileNotFoundException("请把启动器放在墨间项目根目录，再双击运行。");
        if (!File.Exists(python) || !File.Exists(Path.Combine(ProjectDirectory, @"frontend\dist\index.html")))
            throw new InvalidOperationException("缺少 Python 环境或网页构建。请先在项目根目录运行 scripts\\setup.ps1。");

        var start = new ProcessStartInfo(python, "-m scripts.run_local " + port.ToString(CultureInfo.InvariantCulture))
        {
            WorkingDirectory = ProjectDirectory,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        using (var server = Process.Start(start))
        {
            var timer = Stopwatch.StartNew();
            while (timer.Elapsed < TimeSpan.FromSeconds(25))
            {
                if (IsWorkbench(url, out reachable)) return;
                if (server.HasExited) break;
                Thread.Sleep(200);
            }
        }
        throw new InvalidOperationException("墨间未能启动。请查看启动日志：\n" +
            Path.Combine(ProjectDirectory, @".local\launcher.log"));
    }

    private static bool IsWorkbench(string url, out bool reachable)
    {
        reachable = false;
        try
        {
            using (var response = Get(url + "/"))
            {
                reachable = true;
                if (response.StatusCode != HttpStatusCode.OK) return false;
            }
            using (var response = Get(url + "/openapi.json"))
            using (var reader = new StreamReader(response.GetResponseStream()))
            {
                string schema = reader.ReadToEnd();
                var document = new JavaScriptSerializer().DeserializeObject(schema) as System.Collections.Generic.Dictionary<string, object>;
                object info;
                if (document == null || !document.TryGetValue("info", out info)) return false;
                var metadata = info as System.Collections.Generic.Dictionary<string, object>;
                object title;
                return metadata != null && metadata.TryGetValue("title", out title) && Equals(title, "Novel Workbench");
            }
        }
        catch (WebException error)
        {
            if (error.Response != null)
            {
                reachable = true;
                error.Response.Dispose();
            }
            return false;
        }
        catch (ArgumentException) { return false; }
        catch (InvalidOperationException) { return false; }
    }

    private static HttpWebResponse Get(string url)
    {
        var request = (HttpWebRequest)WebRequest.Create(url);
        request.Proxy = null;
        request.AllowAutoRedirect = false;
        request.Timeout = 800;
        request.ReadWriteTimeout = 800;
        return (HttpWebResponse)request.GetResponse();
    }
}
