using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

internal static class PypitATCLauncher
{
    [STAThread]
    private static int Main(string[] args)
    {
        string baseDir = AppDomain.CurrentDomain.BaseDirectory;
        string venvPythonW = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
        string venvPython = Path.Combine(baseDir, ".venv", "Scripts", "python.exe");

        // If .venv is not installed yet, automatically open PypitATC-Setup.exe.
        if (!File.Exists(venvPythonW) && !File.Exists(venvPython))
        {
            string setupExe = Path.Combine(baseDir, "PypitATC-Setup.exe");
            if (File.Exists(setupExe))
            {
                try
                {
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = setupExe,
                        WorkingDirectory = baseDir,
                        UseShellExecute = true
                    });
                    return 0;
                }
                catch (Exception ex)
                {
                    MessageBox.Show(
                        "PypitATC is not set up yet and PypitATC-Setup.exe could not be started:\n\n" + ex.Message,
                        "PypitATC",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }
            }

            MessageBox.Show(
                "PypitATC virtual environment (.venv) was not found.\n\nPlease run PypitATC-Setup.exe to complete installation.",
                "PypitATC",
                MessageBoxButtons.OK,
                MessageBoxIcon.Warning
            );
            return 1;
        }

        // Launch the PypitATC Launcher GUI (always opens even when MSFS / Ollama / models are offline).
        string exePath = File.Exists(venvPythonW) ? venvPythonW : venvPython;
        string extraArgs = BuildArgs(args);
        string fullArgs = "-m src.settings_ui" + (string.IsNullOrEmpty(extraArgs) ? "" : " " + extraArgs);

        try
        {
            var psi = new ProcessStartInfo
            {
                FileName = exePath,
                Arguments = fullArgs,
                WorkingDirectory = baseDir,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            Process.Start(psi);
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "Could not launch PypitATC:\n\n" + ex.Message,
                "PypitATC",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }
    }

    private static string BuildArgs(string[] args)
    {
        if (args == null || args.Length == 0)
            return "";
        var sb = new StringBuilder();
        foreach (string a in args)
        {
            if (sb.Length > 0) sb.Append(' ');
            if (a.IndexOfAny(new[] { ' ', '\t', '"' }) >= 0)
                sb.Append('"').Append(a.Replace("\"", "\\\"")).Append('"');
            else
                sb.Append(a);
        }
        return sb.ToString();
    }
}
