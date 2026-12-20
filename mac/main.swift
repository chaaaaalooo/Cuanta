// Cuanta para Mac: ventana nativa (WKWebView) sobre el servidor local de Cuanta.
// El servidor Python corre como proceso hijo y solo escucha en 127.0.0.1.
import AppKit
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var servidor: Process?
    var demo = false

    var rutaApp: String {
        if let r = Bundle.main.object(forInfoDictionaryKey: "CuantaAppDir") as? String { return (r as NSString).expandingTildeInPath }
        return NSHomeDirectory() + "/Documents/startup/cuanta/app"
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        construirMenu()
        let conf = WKWebViewConfiguration()
        web = WKWebView(frame: .zero, configuration: conf)
        web.navigationDelegate = self
        web.uiDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1320, height: 900),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Cuanta"
        window.minSize = NSSize(width: 980, height: 640)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("CuantaVentana")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        demo = false
        arrancar()
    }

    func construirMenu() {
        let menu = NSMenu()
        let app = NSMenuItem(); menu.addItem(app)
        let m = NSMenu()
        m.addItem(withTitle: "About Cuanta", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        m.addItem(.separator())
        m.addItem(withTitle: "Reload", action: #selector(recargar), keyEquivalent: "r")
        m.addItem(.separator())
        m.addItem(withTitle: "Hide Cuanta", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        m.addItem(withTitle: "Quit Cuanta", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        app.submenu = m
        let editar = NSMenuItem(); menu.addItem(editar)
        let e = NSMenu(title: "Edit")
        e.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        e.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        e.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        e.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        e.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editar.submenu = e
        let ventana = NSMenuItem(); menu.addItem(ventana)
        let v = NSMenu(title: "Window")
        v.addItem(withTitle: "Minimize", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        v.addItem(withTitle: "Print", action: #selector(imprimir), keyEquivalent: "p")
        ventana.submenu = v
        NSApp.mainMenu = menu
    }

    @objc func verMisDatos() { demo = false; arrancar() }
    @objc func verDemo() { demo = true; arrancar() }
    @objc func recargar() { web.reload() }
    @objc func imprimir() {
        let op = web.printOperation(with: NSPrintInfo.shared)
        op.view?.frame = web.bounds
        op.runModal(for: window, delegate: nil, didRun: nil, contextInfo: nil)
    }

    func arrancar() {
        servidor?.terminate()
        web.loadHTMLString("<body style='font:13px ui-monospace,Menlo;background:#000;color:#8a8a8a;padding:40px'>Loading Cuanta…</body>", baseURL: nil)
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        var args = ["-W", "ignore", rutaApp + "/cuanta_app.py", "--sin-abrir"]
        if demo { args.append("--demo") }
        p.arguments = args
        let tubo = Pipe()
        p.standardOutput = tubo
        p.standardError = FileHandle.standardError
        tubo.fileHandleForReading.readabilityHandler = { [weak self] h in
            guard let s = String(data: h.availableData, encoding: .utf8), let r = s.range(of: "http://127.0.0.1:[0-9]+/", options: .regularExpression) else { return }
            let url = URL(string: String(s[r]))!
            h.readabilityHandler = nil
            DispatchQueue.main.async {
                self?.window.title = self?.demo == true ? "Cuanta · Demo" : "Cuanta"
                self?.web.load(URLRequest(url: url))
            }
        }
        do { try p.run(); servidor = p } catch {
            let a = NSAlert(); a.messageText = "Could not start Cuanta"; a.informativeText = error.localizedDescription; a.runModal()
        }
    }

    // Diálogos de la página (confirm/alert) como diálogos nativos
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = m; a.addButton(withTitle: "Yes"); a.addButton(withTitle: "No")
        completionHandler(a.runModal() == .alertFirstButtonReturn)
    }
    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = m; a.runModal(); completionHandler()
    }
    func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel(); panel.allowsMultipleSelection = p.allowsMultipleSelection
        panel.begin { r in completionHandler(r == .OK ? panel.urls : nil) }
    }
    // Enlaces externos, al navegador del sistema
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = a.request.url, let h = u.host, h != "127.0.0.1", u.scheme?.hasPrefix("http") == true {
            NSWorkspace.shared.open(u); decisionHandler(.cancel); return
        }
        decisionHandler(.allow)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ n: Notification) { servidor?.terminate() }
}

let app = NSApplication.shared
let delegado = AppDelegate()
app.delegate = delegado
app.setActivationPolicy(.regular)
app.run()
