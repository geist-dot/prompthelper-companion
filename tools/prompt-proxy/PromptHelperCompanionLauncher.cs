using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

internal static class PromptHelperCompanionLauncher
{
    [STAThread]
    private static int Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string log = Path.Combine(root, "logs", "companion-launcher.log");
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(log));
            string powershell = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");
            string script = Path.Combine(root, "companion", "Start-Companion.ps1");
            if (!File.Exists(script))
            {
                throw new FileNotFoundException("找不到副手启动脚本：" + script);
            }
            var start = new ProcessStartInfo(powershell,
                "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + script + "\"")
            {
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            };
            using (var output = new StreamWriter(log, false, new UTF8Encoding(false)))
            using (var process = new Process { StartInfo = start })
            {
                object sync = new object();
                DataReceivedEventHandler record = delegate(object sender, DataReceivedEventArgs entry)
                {
                    if (entry.Data == null) return;
                    lock (sync) { output.WriteLine(entry.Data); output.Flush(); }
                };
                process.OutputDataReceived += record;
                process.ErrorDataReceived += record;
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.WaitForExit();
                if (process.ExitCode == 0) return 0;
                throw new InvalidOperationException("副手启动进程退出，错误码 " + process.ExitCode + "。");
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message + "\n\n启动日志：\n" + log, "PromptHelper Companion",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
