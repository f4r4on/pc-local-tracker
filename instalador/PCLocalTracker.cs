// PCLocalTracker.exe
//   sin argumentos: abre el panel en el navegador (y lo pone en marcha si hace falta).
//   /fondo:         icono junto al reloj; mantiene vivo el panel y muestra sus avisos.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyTitle("PC Local Tracker")]

static class PCLocalTracker
{
    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        if (Array.IndexOf(args, "/fondo") >= 0)
        {
            bool nuevo;
            using (var m = new Mutex(true, Comun.Unico, out nuevo))
            {
                if (!nuevo) return 0;
                Application.Run(new Fondo());
                GC.KeepAlive(m);
            }
            return 0;
        }
        return Abrir();
    }

    static int Abrir()
    {
        if (!Comun.Responde())
        {
            if (!Comun.LanzarTarea())
            {
                try { Process.Start(new ProcessStartInfo(Application.ExecutablePath, "/fondo") { Verb = "runas", UseShellExecute = true }); }
                catch (System.ComponentModel.Win32Exception) { return 1; }  // se ha pulsado «No»
            }
            if (!Comun.EsperarRespuesta(40))
            {
                MessageBox.Show("El panel no ha arrancado. Reinicia el PC y vuelve a probar.\n\nEl motivo está anotado en:\n"
                    + Path.Combine(Comun.Datos, "panel.log"), Comun.Nombre, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 1;
            }
        }
        Process.Start(Comun.Url);
        return 0;
    }
}

class Fondo : ApplicationContext
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern uint RegisterWindowMessage(string s);
    [DllImport("user32.dll")] static extern bool ChangeWindowMessageFilter(uint msg, uint accion);

    readonly string carpeta = AppDomain.CurrentDomain.BaseDirectory;
    readonly NotifyIcon icono = new NotifyIcon();
    readonly ToolStripMenuItem inicio = new ToolStripMenuItem("Iniciar con Windows");
    readonly Control hilo = new Control();
    readonly EventWaitHandle salir = new EventWaitHandle(false, EventResetMode.ManualReset, Comun.EventoSalir);
    readonly ManualResetEvent parar = new ManualResetEvent(false);
    readonly Thread vigilante;
    Process panel;

    public Fondo()
    {
        // Permite que el icono reaparezca si se reinicia el Explorador (este programa tiene mas permisos que el).
        ChangeWindowMessageFilter(RegisterWindowMessage("TaskbarCreated"), 1);
        hilo.CreateControl();
        IntPtr h = hilo.Handle;

        var menu = new ContextMenuStrip();
        var abrir = new ToolStripMenuItem("Abrir el panel", null, (s, e) => AbrirNavegador());
        abrir.Font = new Font(abrir.Font, FontStyle.Bold);
        inicio.Click += (s, e) =>
        {
            try { Comun.CrearTarea(Application.ExecutablePath, !inicio.Checked); }
            catch (Exception x) { MessageBox.Show(x.Message, Comun.Nombre, MessageBoxButtons.OK, MessageBoxIcon.Warning); }
        };
        menu.Items.Add(abrir);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add(inicio);
        menu.Items.Add(new ToolStripMenuItem("Salir (deja de recopilar datos)", null, (s, e) => Cerrar()));
        menu.Opening += (s, e) => { inicio.Checked = Comun.IniciaConWindows(); };

        icono.Icon = new Icon(Icon.ExtractAssociatedIcon(Application.ExecutablePath), SystemInformation.SmallIconSize);
        icono.Text = "PC Local Tracker: recopilando datos";
        icono.ContextMenuStrip = menu;
        icono.MouseClick += (s, e) => { if (e.Button == MouseButtons.Left) AbrirNavegador(); };
        icono.BalloonTipClicked += (s, e) => AbrirNavegador();
        icono.Visible = true;

        SystemEvents.SessionEnding += (s, e) => Detener();
        vigilante = new Thread(Vigilar) { IsBackground = true };
        vigilante.Start();
        new Thread(() => { salir.WaitOne(); EnVentana(Cerrar); }) { IsBackground = true }.Start();
    }

    // Lo abre el Explorador para que el navegador no herede los permisos de administrador.
    static void AbrirNavegador()
    {
        Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"), "\"" + Comun.Url + "\"");
    }

    void EnVentana(Action a) { try { hilo.BeginInvoke(a); } catch (InvalidOperationException) { } }

    void Mostrar(string titulo, string texto, ToolTipIcon tipo)
    {
        EnVentana(() => icono.ShowBalloonTip(10000, titulo, texto.Length > 250 ? texto.Substring(0, 250) : texto, tipo));
    }

    // Arranca el panel y, si se cierra solo, lo vuelve a abrir esperando cada vez un poco mas.
    void Vigilar()
    {
        int espera = 5; bool avisado = false;
        while (!parar.WaitOne(0))
        {
            int codigo = -1; var t = Stopwatch.StartNew();
            try
            {
                var i = new ProcessStartInfo(Path.Combine(carpeta, @"python\pythonw.exe"),
                    "-E -s \"" + Path.Combine(carpeta, @"app\servidor.py") + "\" --fondo")
                { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = carpeta,
                  RedirectStandardInput = true, RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8 };
                i.EnvironmentVariables["PANEL_DATOS"] = Comun.Datos;
                i.EnvironmentVariables.Remove("PANEL_PUERTO");
                panel = Process.Start(i);
                if (parar.WaitOne(0)) panel.StandardInput.Close();
                string linea;
                while ((linea = panel.StandardOutput.ReadLine()) != null)
                {
                    var p = linea.Split(new[] { '\t' }, 2);
                    if (p.Length == 2) Mostrar(p[0] == "alarma" ? "Alarma" : Comun.Nombre, p[1], p[0] == "alarma" ? ToolTipIcon.Info : ToolTipIcon.Warning);
                }
                panel.WaitForExit();
                codigo = panel.ExitCode;
            }
            catch (Exception x) { Anotar(x.Message); }
            if (parar.WaitOne(0)) return;
            if (t.Elapsed.TotalMinutes > 10) { espera = 5; avisado = false; }
            Anotar("El panel se ha cerrado (código " + codigo + "). Se reintenta en " + espera + " s.");
            if (!avisado)
            {
                avisado = true;
                Mostrar(Comun.Nombre, codigo == 3 ? "Ya hay otro panel abierto en una ventana negra. Ciérrala para que este empiece a recopilar datos."
                    : "El panel se ha cerrado por un error. Se está reiniciando solo.", ToolTipIcon.Warning);
            }
            parar.WaitOne(espera * 1000);
            espera = Math.Min(espera * 2, codigo == 3 ? 30 : 300);
        }
    }

    static void Anotar(string t)
    {
        try { File.AppendAllText(Path.Combine(Comun.Datos, "programa.log"), DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + t + "\r\n"); }
        catch { }
    }

    // Cortar la entrada del panel le pide que guarde lo pendiente y termine.
    void Detener()
    {
        if (parar.WaitOne(0)) return;
        parar.Set();
        var p = panel;
        if (p == null) return;
        try
        {
            if (p.HasExited) return;
            p.StandardInput.Close();
            if (!p.WaitForExit(12000)) p.Kill();
        }
        catch (Exception x) { Anotar("Al cerrar: " + x.Message); }
    }

    void Cerrar()
    {
        icono.Visible = false;
        Detener();
        ExitThread();
    }
}
