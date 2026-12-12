// PhoneBotFarm.app: a menu-bar app for the Mac that hosts the lab. It shows whether the dashboard is running and
// opens it, restarts it, shows its log, and sets up or updates PhoneBotFarm. The dashboard itself keeps running as
// a boot service whether or not this app is open.
import AppKit

if CommandLine.arguments.contains("--self-test") { exit(runSelfTest() ? 0 : 1) }

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var statusItem: NSStatusItem!
    private var state: DashboardState = .notSetUp
    private var timer: Timer?
    private let menu = NSMenu()
    private let statusRow = NSMenuItem(title: "Checking…", action: nil, keyEquivalent: "")
    private let openRow = NSMenuItem(title: "Open dashboard", action: #selector(openDashboard), keyEquivalent: "o")
    private let restartRow = NSMenuItem(title: "Restart dashboard…", action: #selector(restartDashboard), keyEquivalent: "")
    private let logRow = NSMenuItem(title: "Show log", action: #selector(showLog), keyEquivalent: "")
    private let setupRow = NSMenuItem(title: "Update PhoneBotFarm…", action: #selector(setUpOrUpdate), keyEquivalent: "")
    private let quitRow = NSMenuItem(title: "Quit PhoneBotFarm", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        menu.autoenablesItems = false
        statusRow.isEnabled = false
        for row in [openRow, restartRow, logRow, setupRow] { row.target = self }
        quitRow.target = NSApp
        let rows: [NSMenuItem] = [statusRow, openRow, .separator(), restartRow, logRow, .separator(), setupRow, .separator(), quitRow]
        rows.forEach { menu.addItem($0) }
        statusItem.menu = menu
        apply(menuModel(for: state))
        refresh()
        timer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in self?.refresh() }
    }

    /// Reads the dashboard's definition, asks it if it is up, and updates the menu.
    private func refresh() {
        let definition = FileManager.default.contents(atPath: launchdPlistPath)
        let port = definition.flatMap(portFromLaunchdPlist) ?? defaultPort
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/api/session")!, timeoutInterval: 2)
        request.httpMethod = "GET"
        URLSession.shared.dataTask(with: request) { [weak self] _, response, _ in
            let answered = (response as? HTTPURLResponse)?.statusCode == 200
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.state = classify(installed: definition != nil, port: port, answered: answered)
                self.apply(menuModel(for: self.state))
            }
        }.resume()
    }

    private func apply(_ model: MenuModel) {
        statusRow.title = model.status
        openRow.isEnabled = model.canOpen
        restartRow.isEnabled = model.canRestart
        logRow.isEnabled = FileManager.default.fileExists(atPath: dashboardLogPath)
        setupRow.title = model.setupTitle
        if let image = NSImage(systemSymbolName: model.symbol, accessibilityDescription: "PhoneBotFarm") {
            image.isTemplate = true
            statusItem.button?.image = image
            statusItem.button?.title = ""
        } else {
            statusItem.button?.image = nil
            statusItem.button?.title = "PBF"
        }
    }

    @objc private func openDashboard() {
        if case .running(let port) = state { NSWorkspace.shared.open(dashboardURL(port: port)) }
    }

    @objc private func restartDashboard() {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        process.arguments = ["-e", restartAppleScript()]
        let errors = Pipe()
        process.standardError = errors
        process.terminationHandler = { [weak self] done in
            let text = String(data: errors.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            DispatchQueue.main.async {
                // Cancelling the password dialog is not an error worth a message.
                if done.terminationStatus != 0 && !text.contains("User canceled") { self?.alert("The dashboard didn't restart", text) }
                DispatchQueue.main.asyncAfter(deadline: .now() + 3) { self?.refresh() }
            }
        }
        do { try process.run() } catch { alert("The dashboard didn't restart", error.localizedDescription) }
    }

    @objc private func showLog() {
        NSWorkspace.shared.open(URL(fileURLWithPath: dashboardLogPath))
    }

    /// Runs the one-line installer in Terminal, where it can show its progress and ask for the Mac password.
    @objc private func setUpOrUpdate() {
        guard let url = Bundle.main.object(forInfoDictionaryKey: "PFInstallerURL") as? String, url.hasPrefix("https://") else {
            alert("Can't find the installer", "This copy of the app was built without an installer address.")
            return
        }
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("PhoneBotFarm-setup.command")
        do {
            try updateCommandFile(installerURL: url).write(to: file, atomically: true, encoding: .utf8)
            try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: file.path)
            NSWorkspace.shared.open(file)
        } catch {
            alert("Couldn't start the setup", error.localizedDescription)
        }
    }

    private func alert(_ title: String, _ detail: String) {
        let box = NSAlert()
        box.messageText = title
        box.informativeText = detail
        NSApp.activate(ignoringOtherApps: true)
        box.runModal()
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
