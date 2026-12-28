// Instalador y desinstalador. El mismo codigo se compila dos veces:
// con el programa dentro (instalador) y sin el (Desinstalar.exe).
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Instalador de PC Local Tracker")]

static class Instalador
{
    const string Clave = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PCLocalTracker";
    static readonly string Destino = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), Comun.Nombre);
    static readonly string Exe = Path.Combine(Destino, "PCLocalTracker.exe");
    static readonly string MenuInicio = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms), Comun.Nombre + ".lnk");
    static readonly string Escritorio = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory), Comun.Nombre + ".lnk");

    // Versiones 1.0.x, cuando el programa se llamaba "Panel del PC".
    const string NombreAntiguo = "Panel del PC";
    static readonly string DestinoAntiguo = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), NombreAntiguo);
    static readonly string DatosAntiguos = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), NombreAntiguo);

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        bool instalar = Assembly.GetExecutingAssembly().GetManifestResourceStream("programa.zip") != null;
        if (args.Contains("/silencioso"))
        {
            // Sin preguntas; el resultado queda en la carpeta de datos (o en %TEMP% al desinstalar).
            string registro = instalar ? Path.Combine(Comun.Datos, "instalacion.log") : Path.Combine(Path.GetTempPath(), "PCLocalTracker-desinstalar.log");
            string r; int codigo = 0;
            try { if (instalar) Instalar(true, true); else Desinstalar(false); r = "OK"; }
            catch (Exception e) { r = "ERROR: " + e.Message; codigo = 1; }
            try { File.WriteAllText(registro, r); } catch { }
            return codigo;
        }
        Application.Run(new Ventana(instalar));
        return 0;
    }

    static string HistorialAnterior()
    {
        string f = Path.Combine(DatosAntiguos, "historial.db");
        if (!File.Exists(f)) f = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"datos\historial.db");
        return File.Exists(f) && !File.Exists(Path.Combine(Comun.Datos, "historial.db")) ? f : null;
    }

    public static string Instalar(bool conWindows, bool escritorio)
    {
        CerrarPrograma();
        if (Comun.Responde())
            throw new Exception("El panel anterior sigue abierto. Cierra su ventana negra y vuelve a pulsar Instalar.");

        // Carpeta de datos: la escribe solo el programa; los demas pueden leerla.
        Directory.CreateDirectory(Comun.Datos);
        string s;
        if (Comun.Ejecutar("icacls.exe", "\"" + Comun.Datos + "\" /inheritance:r /grant:r *S-1-5-18:(OI)(CI)F *S-1-5-32-544:(OI)(CI)F *S-1-5-32-545:(OI)(CI)RX", out s) != 0)
            throw new Exception("No se pudo proteger la carpeta de datos: " + s.Trim());
        bool importado = false;
        string viejo = HistorialAnterior();
        if (viejo != null)
        {
            if (File.Exists(viejo + "-wal")) File.Copy(viejo + "-wal", Path.Combine(Comun.Datos, "historial.db-wal"), true);
            File.Copy(viejo, Path.Combine(Comun.Datos, "historial.db"));
            importado = true;
        }

        BorrarPrograma();
        Directory.CreateDirectory(Destino);
        using (var z = new ZipArchive(Assembly.GetExecutingAssembly().GetManifestResourceStream("programa.zip")))
            z.ExtractToDirectory(Destino);

        Comun.CrearTarea(Exe, conWindows);
        Acceso(MenuInicio);
        if (escritorio) Acceso(Escritorio); else File.Delete(Escritorio);
        using (var k = Registry.LocalMachine.CreateSubKey(Clave))
        {
            k.SetValue("DisplayName", Comun.Nombre);
            k.SetValue("DisplayVersion", Comun.Version);
            k.SetValue("Publisher", Comun.Autor);
            k.SetValue("DisplayIcon", Exe);
            k.SetValue("InstallLocation", Destino);
            k.SetValue("UninstallString", "\"" + Path.Combine(Destino, "Desinstalar.exe") + "\"");
            k.SetValue("EstimatedSize", (int)(new DirectoryInfo(Destino).GetFiles("*", SearchOption.AllDirectories).Sum(f => f.Length) / 1024), RegistryValueKind.DWord);
            k.SetValue("NoModify", 1, RegistryValueKind.DWord);
            k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
        QuitarVersionAntigua();
        if (!Comun.LanzarTarea() || !Comun.EsperarRespuesta(60))
            throw new Exception("Se ha instalado, pero no responde. Mira el motivo en " + Path.Combine(Comun.Datos, "panel.log"));
        return importado ? "Se ha conservado tu historial anterior." : "";
    }

    public static string Desinstalar(bool borrarDatos)
    {
        CerrarPrograma();
        string s;
        Comun.Ejecutar("schtasks.exe", "/delete /f /tn \"" + Comun.Tarea + "\"", out s);
        File.Delete(MenuInicio);
        File.Delete(Escritorio);
        BorrarPrograma();
        if (borrarDatos && Directory.Exists(Comun.Datos)) Directory.Delete(Comun.Datos, true);
        Registry.LocalMachine.DeleteSubKey(Clave, false);
        // Este mismo archivo sigue en uso: se borra justo despues de cerrar.
        Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"),
            "/c ping -n 4 127.0.0.1 >nul & rmdir /s /q \"" + Destino + "\"")
        { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Environment.SystemDirectory });
        return borrarDatos ? "" : "Tu historial sigue guardado en " + Comun.Datos;
    }

    // El historial antiguo ya se ha copiado; se borra el programa y se deja esa carpeta como copia.
    static void QuitarVersionAntigua()
    {
        if (!Directory.Exists(DestinoAntiguo)) return;
        string s;
        Comun.Ejecutar("schtasks.exe", "/delete /f /tn \"" + NombreAntiguo + "\"", out s);
        foreach (var d in new[] { Environment.SpecialFolder.CommonPrograms, Environment.SpecialFolder.CommonDesktopDirectory })
            File.Delete(Path.Combine(Environment.GetFolderPath(d), NombreAntiguo + ".lnk"));
        Registry.LocalMachine.DeleteSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PanelDelPC", false);
        Directory.Delete(DestinoAntiguo, true);
    }

    static Process[] DelPrograma()
    {
        int yo = Process.GetCurrentProcess().Id;
        return Process.GetProcesses().Where(p =>
        {
            try { return p.Id != yo && new[] { Destino, DestinoAntiguo }.Any(d => p.MainModule.FileName.StartsWith(d + "\\", StringComparison.OrdinalIgnoreCase)); }
            catch { return false; }
        }).ToArray();
    }

    static void CerrarPrograma()
    {
        EventWaitHandle e;
        if (EventWaitHandle.TryOpenExisting(Comun.EventoSalir, out e)) using (e) e.Set();
        for (int i = 0; i < 60 && DelPrograma().Length > 0; i++) Thread.Sleep(250);
        foreach (var p in DelPrograma()) { try { p.Kill(); p.WaitForExit(3000); } catch { } }
    }

    // Borra solo lo que instala este programa, salvo el desinstalador en marcha.
    static void BorrarPrograma()
    {
        foreach (var d in new[] { "python", "app", "lhm", "presentmon", "licencias" })
        {
            string r = Path.Combine(Destino, d);
            if (Directory.Exists(r)) Directory.Delete(r, true);
        }
        foreach (var f in new[] { "PCLocalTracker.exe", "GUIA.md", "Desinstalar.exe" })
        {
            string r = Path.Combine(Destino, f);
            if (File.Exists(r) && !string.Equals(r, Application.ExecutablePath, StringComparison.OrdinalIgnoreCase)) File.Delete(r);
        }
    }

    static void Acceso(string ruta)
    {
        Type t = Type.GetTypeFromProgID("WScript.Shell");
        object sh = Activator.CreateInstance(t);
        object l = t.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, sh, new object[] { ruta });
        Action<string, string> pon = (k, v) => l.GetType().InvokeMember(k, BindingFlags.SetProperty, null, l, new object[] { v });
        pon("TargetPath", Exe); pon("WorkingDirectory", Destino); pon("Description", "Abre PC Local Tracker en el navegador");
        l.GetType().InvokeMember("Save", BindingFlags.InvokeMethod, null, l, null);
    }

    class Ventana : Form
    {
        readonly Label texto = new Label();
        readonly CheckBox a = new CheckBox(), b = new CheckBox();
        readonly Button si = new Button(), no = new Button();
        readonly ProgressBar barra = new ProgressBar();
        bool hecho, ocupado;

        public Ventana(bool instalar)
        {
            AutoScaleDimensions = new SizeF(96, 96); AutoScaleMode = AutoScaleMode.Dpi;
            Font = new Font("Segoe UI", 10); Text = Comun.Nombre;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            ClientSize = new Size(480, 306); FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = false; StartPosition = FormStartPosition.CenterScreen; BackColor = Color.White;

            var titulo = new Label { Text = (instalar ? "Instalar " : "Desinstalar ") + Comun.Nombre, Font = new Font("Segoe UI Semibold", 15), Location = new Point(24, 20), Size = new Size(432, 34) };
            texto.SetBounds(24, 62, 432, 104);
            texto.Text = instalar
                ? "Recopila los datos de tu PC en segundo plano, con un icono junto al reloj. El panel se ve en el navegador cuando quieras."
                + (HistorialAnterior() != null ? " Se conservará tu historial." : "")
                : "Se quitarán el programa, sus accesos directos y el inicio automático.";
            a.SetBounds(24, 170, 432, 26); b.SetBounds(24, 198, 432, 26);
            a.Text = instalar ? "Iniciar con Windows" : "Borrar también el historial guardado";
            a.Checked = instalar;
            b.Text = "Crear un acceso directo en el escritorio"; b.Checked = true; b.Visible = instalar;
            barra.SetBounds(24, 232, 432, 8); barra.Style = ProgressBarStyle.Marquee; barra.Visible = false;
            si.SetBounds(236, 256, 116, 32); no.SetBounds(360, 256, 96, 32);
            si.Text = instalar ? "Instalar" : "Desinstalar"; no.Text = "Cancelar";
            no.Click += (s, e) => Close();
            si.Click += (s, e) =>
            {
                if (hecho) { Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"), "\"" + Comun.Url + "\""); Close(); return; }
                ocupado = true; a.Enabled = b.Enabled = si.Enabled = no.Enabled = false; barra.Visible = true;
                texto.ForeColor = SystemColors.ControlText;
                texto.Text = instalar ? "Instalando. Tarda menos de un minuto…" : "Desinstalando…";
                bool x = a.Checked, y = b.Checked;
                Task.Factory.StartNew(() => instalar ? Instalar(x, y) : Desinstalar(x)).ContinueWith(t =>
                {
                    ocupado = false; barra.Visible = false; no.Enabled = true;
                    if (t.IsFaulted)
                    {
                        a.Enabled = b.Enabled = si.Enabled = true;
                        texto.ForeColor = Color.Firebrick; texto.Text = t.Exception.InnerException.Message;
                        return;
                    }
                    hecho = true; a.Visible = b.Visible = false; no.Text = "Cerrar";
                    si.Visible = si.Enabled = instalar; si.Text = "Abrir el panel";
                    texto.Text = (instalar ? "Listo. El panel ya está en marcha: verás su icono junto al reloj (quizá dentro de la flecha ^). " : "Se ha desinstalado. ") + t.Result;
                }, TaskScheduler.FromCurrentSynchronizationContext());
            };
            FormClosing += (s, e) => { if (ocupado) e.Cancel = true; };
            AcceptButton = si; CancelButton = no;
            Controls.AddRange(new Control[] { titulo, texto, a, b, barra, si, no });
        }
    }
}
