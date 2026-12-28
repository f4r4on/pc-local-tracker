// Partes comunes a PCLocalTracker.exe y al instalador.
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Security;
using System.Security.Principal;
using System.Text;
using System.Threading;

[assembly: AssemblyProduct(Comun.Nombre)]
[assembly: AssemblyCompany(Comun.Autor)]
[assembly: AssemblyCopyright("https://github.com/f4r4on/pc-local-tracker")]
[assembly: AssemblyVersion(Comun.Version + ".0")]
[assembly: AssemblyFileVersion(Comun.Version + ".0")]
[assembly: AssemblyInformationalVersion(Comun.Version)]

static class Comun
{
    public const string Nombre = "PC Local Tracker";
    public const string Autor = "f4r4on";
    public const string Version = "1.3.0";
    public const string Tarea = "PC Local Tracker";
    public const string Url = "http://127.0.0.1:8765";
    public const string EventoSalir = @"Local\PanelPC.Salir";
    public const string Unico = @"Local\PanelPC.Unico";
    public static readonly string Datos = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), Nombre);

    public static bool Responde()
    {
        try
        {
            var r = (HttpWebRequest)WebRequest.Create(Url + "/api/salud");
            r.Timeout = 2000; r.ReadWriteTimeout = 2000; r.Proxy = null; r.KeepAlive = false;
            using (var s = new StreamReader(r.GetResponse().GetResponseStream()))
                return s.ReadToEnd().Contains("panel-pc");
        }
        catch { return false; }
    }

    // Ejecuta un programa de System32 sin ventana. Devuelve el codigo; salida = lo que escribe.
    public static int Ejecutar(string exe, string args, out string salida)
    {
        var i = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, exe), args)
        { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true };
        using (var p = Process.Start(i))
        {
            var err = new StringBuilder();
            p.ErrorDataReceived += (s, e) => { if (e.Data != null) err.AppendLine(e.Data); };
            p.BeginErrorReadLine();
            salida = p.StandardOutput.ReadToEnd();
            p.WaitForExit();
            salida += err;
            return p.ExitCode;
        }
    }

    // Tarea programada: es la forma de arrancar con permisos sin que Windows pregunte cada vez.
    public static void CrearTarea(string exe, bool alIniciar)
    {
        string sid = WindowsIdentity.GetCurrent().User.Value;
        string xml = @"<?xml version=""1.0"" encoding=""UTF-16""?>
<Task version=""1.2"" xmlns=""http://schemas.microsoft.com/windows/2004/02/mit/task"">
  <RegistrationInfo><Description>Recopila los datos de PC Local Tracker en segundo plano.</Description></RegistrationInfo>
  <Triggers>" + (alIniciar ? "<LogonTrigger><Enabled>true</Enabled><UserId>" + sid + "</UserId><Delay>PT10S</Delay></LogonTrigger>" : "") + @"</Triggers>
  <Principals><Principal id=""Author""><UserId>" + sid + @"</UserId><LogonType>InteractiveToken</LogonType><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><AllowStartOnDemand>true</AllowStartOnDemand><Enabled>true</Enabled><ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Priority>7</Priority></Settings>
  <Actions Context=""Author""><Exec><Command>" + SecurityElement.Escape(exe) + @"</Command><Arguments>/fondo</Arguments><WorkingDirectory>" + SecurityElement.Escape(Path.GetDirectoryName(exe)) + @"</WorkingDirectory></Exec></Actions>
</Task>";
        // Solo se escribe en la carpeta de datos, que protege el instalador.
        string f = Path.Combine(Datos, "tarea.xml"), s;
        File.WriteAllText(f, xml, Encoding.Unicode);
        try
        {
            if (Ejecutar("schtasks.exe", "/create /f /tn \"" + Tarea + "\" /xml \"" + f + "\"", out s) != 0)
                throw new Exception("Windows no dejó programar el inicio automático: " + s.Trim());
        }
        finally { File.Delete(f); }
    }

    public static bool IniciaConWindows()
    {
        string s;
        return Ejecutar("schtasks.exe", "/query /tn \"" + Tarea + "\" /xml", out s) == 0 && s.Contains("<LogonTrigger>");
    }

    public static bool LanzarTarea()
    {
        string s;
        return Ejecutar("schtasks.exe", "/run /tn \"" + Tarea + "\"", out s) == 0;
    }

    public static bool EsperarRespuesta(int segundos)
    {
        var fin = DateTime.UtcNow.AddSeconds(segundos);
        while (DateTime.UtcNow < fin) { if (Responde()) return true; Thread.Sleep(400); }
        return false;
    }
}
