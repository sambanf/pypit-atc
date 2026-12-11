using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class PypitATCSetupLauncher
{
    [STAThread]
    private static int Main()
    {
        string baseDir = AppDomain.CurrentDomain.BaseDirectory;

        string pyFile;
        string pyPrefixArgs;
        if (!FindPython(baseDir, out pyFile, out pyPrefixArgs))
        {
            if (!TryInstallPythonViaWinget())
                return 1;

            if (!FindPython(baseDir, out pyFile, out pyPrefixArgs))
            {
                MessageBox.Show(
                    "Python 3.12 was installed, but could not be detected yet.\n\nPlease double-click PypitATC-Setup.exe once more to open the Setup Wizard.",
                    "PypitATC Setup",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information
                );
                return 0;
            }
        }

        string fullArgs = string.IsNullOrEmpty(pyPrefixArgs)
            ? "-m src.installer_ui"
            : pyPrefixArgs + " -m src.installer_ui";

        try
        {
            var psi = new ProcessStartInfo
            {
                FileName = pyFile,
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
                "Could not launch PypitATC Setup Wizard:\n\n" + ex.Message,
                "PypitATC Setup",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return 1;
        }
    }

    private static bool FindPython(string baseDir, out string fileName, out string prefixArgs)
    {
        // 1. Existing .venv pythonw
        string venvPyW = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
        if (File.Exists(venvPyW))
        {
            fileName = venvPyW;
            prefixArgs = "";
            return true;
        }

        // 2. Standard per-user / system Python 3.12 locations (works even before PATH refresh)
        string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string progFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        string[] directCandidates =
        {
            Path.Combine(localApp, "Programs", "Python", "Python312", "pythonw.exe"),
            Path.Combine(progFiles, "Python312", "pythonw.exe"),
            Path.Combine(localApp, "Programs", "Python", "Python313", "pythonw.exe"),
            Path.Combine(localApp, "Programs", "Python", "Python311", "pythonw.exe")
        };
        foreach (string candidate in directCandidates)
        {
            if (File.Exists(candidate))
            {
                fileName = candidate;
                prefixArgs = "";
                return true;
            }
        }

        // 3. Python Launcher pyw -3.12
        if (CommandWorks("pyw", "-3.12 -c \"import sys\""))
        {
            fileName = "pyw";
            prefixArgs = "-3.12";
            return true;
        }

        // 4. pythonw on PATH
        if (CommandWorks("pythonw", "-c \"import sys\""))
        {
            fileName = "pythonw";
            prefixArgs = "";
            return true;
        }

        // 5. python on PATH
        if (CommandWorks("python", "-c \"import sys\""))
        {
            fileName = "python";
            prefixArgs = "";
            return true;
        }

        fileName = "";
        prefixArgs = "";
        return false;
    }

    private static bool CommandWorks(string fileName, string args)
    {
        try
        {
            using (var proc = Process.Start(new ProcessStartInfo
            {
                FileName = fileName,
                Arguments = args,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            }))
            {
                if (proc == null) return false;
                proc.WaitForExit(4000);
                return proc.HasExited && proc.ExitCode == 0;
            }
        }
        catch
        {
            return false;
        }
    }

    private static bool TryInstallPythonViaWinget()
    {
        bool hasWinget = CommandWorks("winget", "--version");
        if (hasWinget)
        {
            var res = MessageBox.Show(
                "Python 3.12 is required to set up PypitATC.\n\nInstall Python 3.12 automatically via winget now?",
                "PypitATC Setup — Prerequisite Required",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Question
            );
            if (res == DialogResult.Yes)
            {
                try
                {
                    using (var proc = Process.Start(new ProcessStartInfo
                    {
                        FileName = "winget",
                        Arguments = "install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements",
                        UseShellExecute = true
                    }))
                    {
                        if (proc != null) proc.WaitForExit();
                    }
                    return true;
                }
                catch (Exception ex)
                {
                    MessageBox.Show(
                        "Automatic Python 3.12 install failed:\n\n" + ex.Message,
                        "PypitATC Setup",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return false;
                }
            }
            return false;
        }

        var openRes = MessageBox.Show(
            "Python 3.12 (64-bit) is required to install PypitATC.\n\nOpen python.org/downloads in your browser now?",
            "PypitATC Setup — Python 3.12 Required",
            MessageBoxButtons.YesNo,
            MessageBoxIcon.Information
        );
        if (openRes == DialogResult.Yes)
        {
            try
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = "https://www.python.org/downloads/",
                    UseShellExecute = true
                });
            }
            catch { }
        }
        return false;
    }
}
