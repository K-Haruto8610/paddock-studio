// Windows console entry point shared by codex.exe, claude.exe and paddock-agent.exe.
// The installer embeds the supervisor's Python path. Never look it up on PATH.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;

internal static class PaddockEntry
{
    // ProcessStartInfo in .NET Framework takes a single Windows command line.
    // Escape runs of backslashes before a quote, including the closing quote.
    private static void AppendArgument(StringBuilder line, string value)
    {
        line.Append(" \"");
        int slashes = 0;
        foreach (char c in value)
        {
            if (c == '\\')
            {
                ++slashes;
                continue;
            }
            line.Append('\\', c == '"' ? slashes * 2 + 1 : slashes);
            line.Append(c);
            slashes = 0;
        }
        line.Append('\\', slashes * 2).Append('"');
    }

    private static int Main(string[] args)
    {
        try
        {
            Assembly entry = Assembly.GetExecutingAssembly();
            string name = Path.GetFileNameWithoutExtension(entry.Location).ToLowerInvariant();
            if (name != "claude" && name != "codex" && name != "paddock-agent")
                throw new InvalidOperationException("Unknown launcher name.");

            string python;
            using (var reader = new StreamReader(entry.GetManifestResourceStream("SupervisorPython"),
                                                 new UTF8Encoding(false, true)))
                python = reader.ReadToEnd();
            string supervisor = Directory.GetParent(Path.GetDirectoryName(entry.Location)).FullName;
            var line = new StringBuilder("-I -B -X utf8");
            AppendArgument(line, Path.Combine(supervisor, "scripts", "pc_gate.py"));
            AppendArgument(line, name);
            foreach (string value in args)
                AppendArgument(line, value);

            // Share the caller's console, standard handles, environment and working directory.
            // Ctrl+C reaches the child too. Wait for its own cleanup and exit code.
            Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; };
            var info = new ProcessStartInfo(python, line.ToString()) { UseShellExecute = false };
            using (Process child = Process.Start(info))
            {
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("Paddock launcher: " + error.Message);
            return 1;
        }
    }
}
