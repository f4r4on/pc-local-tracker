// Icono en la barra de menús: mantiene vivo el panel, muestra sus avisos y lo abre en el navegador.
// Hace en Mac el papel de PCLocalTracker.cs.
import AppKit
import ServiceManagement
import UserNotifications

let nombre = "PC Local Tracker"
let url = URL(string: "http://127.0.0.1:8765")!
let datos = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent(nombre)

final class Programa: NSObject, NSApplicationDelegate, NSMenuDelegate, UNUserNotificationCenterDelegate {
    var icono: NSStatusItem!
    let inicio = NSMenuItem(title: "Iniciar con el Mac", action: #selector(cambiarInicio), keyEquivalent: "")
    let candado = NSLock()
    var panel: Process?, entrada: Pipe?, parar = false
    let acabado = DispatchSemaphore(value: 0)
    var actividad: NSObjectProtocol?

    func applicationDidFinishLaunching(_ n: Notification) {
        let ruta = Bundle.main.bundlePath
        if ruta.hasPrefix("/Volumes/") || ruta.contains("/AppTranslocation/") {
            alerta("Primero instala la app", "Arrastra «\(nombre)» a la carpeta Aplicaciones y ábrela desde allí.")
            exit(1)
        }
        try? FileManager.default.createDirectory(at: datos, withIntermediateDirectories: true)
        // Sin esto macOS podría frenar el programa por no tener ventanas. No impide que el Mac se suspenda.
        actividad = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "Recopilar datos")

        icono = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        icono.button?.image = NSImage(systemSymbolName: "waveform.path.ecg", accessibilityDescription: nombre)
        icono.button?.toolTip = nombre + ": recopilando datos"
        let menu = NSMenu()
        menu.delegate = self
        menu.addItem(NSMenuItem(title: "Abrir el panel", action: #selector(abrir), keyEquivalent: ""))
        menu.addItem(.separator())
        menu.addItem(inicio)
        menu.addItem(NSMenuItem(title: "Salir (deja de recopilar datos)", action: #selector(salir), keyEquivalent: ""))
        for i in menu.items { i.target = self }
        icono.menu = menu

        let centro = UNUserNotificationCenter.current()
        centro.delegate = self
        centro.requestAuthorization(options: [.alert, .sound]) { _, _ in }

        // Al iniciar sesión se abre en silencio; si lo abres tú, muestra el panel.
        let e = NSAppleEventManager.shared().currentAppleEvent
        let alEntrar = e?.paramDescriptor(forKeyword: keyAEPropData)?.enumCodeValue == keyAELaunchedAsLogInItem
        Thread.detachNewThread { self.vigilar() }
        if !UserDefaults.standard.bool(forKey: "preguntado") {
            UserDefaults.standard.set(true, forKey: "preguntado")
            let a = NSAlert()
            a.messageText = "¿Iniciar con el Mac?"
            a.informativeText = "Así recopila datos en segundo plano sin que tengas que acordarte de abrirlo. Puedes cambiarlo en el icono de la barra de menús."
            a.addButton(withTitle: "Sí, iniciar con el Mac")
            a.addButton(withTitle: "Ahora no")
            NSApp.activate(ignoringOtherApps: true)
            if a.runModal() == .alertFirstButtonReturn { ponerInicio(true) }
        }
        if !alEntrar { abrir() }
    }

    func applicationShouldHandleReopen(_ s: NSApplication, hasVisibleWindows v: Bool) -> Bool { abrir(); return false }
    func menuNeedsUpdate(_ m: NSMenu) { inicio.state = SMAppService.mainApp.status == .enabled ? .on : .off }

    func alerta(_ titulo: String, _ texto: String) {
        let a = NSAlert()
        a.messageText = titulo
        a.informativeText = texto
        NSApp.activate(ignoringOtherApps: true)
        a.runModal()
    }

    // ----- Menú -----
    @objc func abrir() {
        Thread.detachNewThread {
            for _ in 0..<80 where !self.responde() { Thread.sleep(forTimeInterval: 0.5) }
            let bien = self.responde()
            DispatchQueue.main.async {
                if bien { NSWorkspace.shared.open(url) }
                else { self.alerta("El panel no ha arrancado", "El motivo está anotado en:\n\(datos.path)/panel.log") }
            }
        }
    }

    func responde() -> Bool {
        var p = URLRequest(url: url.appendingPathComponent("api/salud"))
        p.timeoutInterval = 1
        let s = DispatchSemaphore(value: 0)
        var bien = false
        URLSession.shared.dataTask(with: p) { d, _, _ in
            bien = d.flatMap { String(data: $0, encoding: .utf8) }?.contains("panel-pc") ?? false
            s.signal()
        }.resume()
        _ = s.wait(timeout: .now() + 2)
        return bien
    }

    @objc func cambiarInicio() { ponerInicio(SMAppService.mainApp.status != .enabled) }

    func ponerInicio(_ si: Bool) {
        do {
            if si { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
        } catch {
            anotar("Inicio con el Mac: \(error.localizedDescription)")
            alerta("No se pudo cambiar", "Hazlo en Ajustes del Sistema > General > Ítems de inicio.\n\n\(error.localizedDescription)")
        }
    }

    @objc func salir() { NSApp.terminate(nil) }

    // ----- Avisos -----
    func mostrar(_ titulo: String, _ texto: String) {
        let c = UNMutableNotificationContent()
        c.title = titulo
        c.body = String(texto.prefix(250))
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: c, trigger: nil))
    }
    func userNotificationCenter(_ c: UNUserNotificationCenter, willPresent n: UNNotification,
                                withCompletionHandler f: @escaping (UNNotificationPresentationOptions) -> Void) { f([.banner, .list]) }
    func userNotificationCenter(_ c: UNUserNotificationCenter, didReceive r: UNNotificationResponse,
                                withCompletionHandler f: @escaping () -> Void) { abrir(); f() }

    // ----- Panel -----
    // Lo arranca y, si se cierra solo, lo vuelve a abrir esperando cada vez un poco más.
    func vigilar() {
        var espera = 5.0, avisado = false
        while true {
            let t = Date(), p = Process(), ent = Pipe(), sal = Pipe()
            let base = Bundle.main.resourceURL!
            p.executableURL = base.appendingPathComponent("python/bin/python3.13")
            p.arguments = ["-E", "-s", "-B", base.appendingPathComponent("app/servidor.py").path, "--fondo"]
            p.currentDirectoryURL = datos
            var e = ProcessInfo.processInfo.environment
            e["PANEL_DATOS"] = datos.path
            e["PANEL_PUERTO"] = nil
            p.environment = e
            p.standardInput = ent
            p.standardOutput = sal
            p.standardError = FileHandle.nullDevice   // el panel escribe sus errores en panel.log
            var codigo: Int32 = -1, arrancado = false
            candado.lock()
            if parar { candado.unlock(); break }
            do { try p.run(); panel = p; entrada = ent; arrancado = true } catch { anotar(error.localizedDescription) }
            candado.unlock()
            if arrancado {
                try? sal.fileHandleForWriting.close()
                leer(sal.fileHandleForReading)
                p.waitUntilExit()
                codigo = p.terminationStatus
            }
            candado.lock(); let fin = parar; candado.unlock()
            if fin { break }
            if Date().timeIntervalSince(t) > 600 { espera = 5; avisado = false }
            anotar("El panel se ha cerrado (código \(codigo)). Se reintenta en \(Int(espera)) s.")
            if !avisado {
                avisado = true
                mostrar(nombre, codigo == 3 ? "Ya hay otro panel abierto. Ciérralo para que este empiece a recopilar datos."
                    : "El panel se ha cerrado por un error. Se está reiniciando solo.")
            }
            Thread.sleep(forTimeInterval: espera)
            espera = min(espera * 2, codigo == 3 ? 30 : 300)
        }
        acabado.signal()
    }

    func leer(_ f: FileHandle) {
        var resto = Data()
        while true {
            let d = f.availableData
            if d.isEmpty { return }
            resto.append(d)
            while let i = resto.firstIndex(of: 10) {
                let p = String(decoding: resto[resto.startIndex..<i], as: UTF8.self).split(separator: "\t", maxSplits: 1)
                resto = Data(resto[resto.index(after: i)...])
                if p.count == 2 { mostrar(p[0] == "alarma" ? "Alarma" : nombre, String(p[1])) }
            }
        }
    }

    func anotar(_ t: String) {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd HH:mm:ss "
        let ruta = datos.appendingPathComponent("programa.log")
        if !FileManager.default.fileExists(atPath: ruta.path) { FileManager.default.createFile(atPath: ruta.path, contents: nil) }
        if let h = try? FileHandle(forWritingTo: ruta) {
            h.seekToEndOfFile(); h.write((f.string(from: Date()) + t + "\n").data(using: .utf8)!); try? h.close()
        }
    }

    // Cortar la entrada del panel le pide que guarde lo pendiente y termine. También ocurre al apagar el Mac.
    func applicationWillTerminate(_ n: Notification) {
        candado.lock()
        parar = true
        let p = panel, e = entrada
        candado.unlock()
        guard let p = p, p.isRunning else { return }
        try? e?.fileHandleForWriting.close()
        if acabado.wait(timeout: .now() + 12) == .timedOut { kill(p.processIdentifier, SIGKILL) }
    }
}

signal(SIGPIPE, SIG_IGN)
let programa = Programa()
NSApplication.shared.delegate = programa
NSApplication.shared.setActivationPolicy(.accessory)
NSApplication.shared.run()
