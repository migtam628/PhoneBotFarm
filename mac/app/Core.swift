// The logic of the PhoneBotFarm menu-bar app, kept free of windows so the app can check itself
// (PhoneBotFarm --self-test). Paths here must match install-mac.sh; tests/test_mac_app.py compares them.
import Foundation

let launchdPlistPath = "/Library/LaunchDaemons/com.phonebotfarm.dashboard.plist"
let launchdLabel = "com.phonebotfarm.dashboard"
let dashboardLogPath = "/Library/Logs/PhoneBotFarm/dashboard.log"
let defaultPort = 8080

enum DashboardState: Equatable {
    case notSetUp
    case stopped(port: Int)
    case running(port: Int)
}

/// The --port the installer wrote into the dashboard's launchd definition, or nil when there is none.
func portFromLaunchdPlist(_ data: Data) -> Int? {
    guard let plist = try? PropertyListSerialization.propertyList(from: data, options: [], format: nil) as? [String: Any],
          let args = plist["ProgramArguments"] as? [String],
          let at = args.firstIndex(of: "--port"), at + 1 < args.count,
          let port = Int(args[at + 1]), (1...65535).contains(port) else { return nil }
    return port
}

func classify(installed: Bool, port: Int, answered: Bool) -> DashboardState {
    if !installed { return .notSetUp }
    return answered ? .running(port: port) : .stopped(port: port)
}

struct MenuModel: Equatable {
    var status: String
    var canOpen: Bool
    var canRestart: Bool
    var setupTitle: String
    var symbol: String
}

func menuModel(for state: DashboardState) -> MenuModel {
    switch state {
    case .notSetUp:
        return MenuModel(status: "Not set up yet", canOpen: false, canRestart: false,
                         setupTitle: "Set up PhoneBotFarm…", symbol: "iphone.slash")
    case .stopped:
        return MenuModel(status: "Dashboard isn't running", canOpen: false, canRestart: true,
                         setupTitle: "Update PhoneBotFarm…", symbol: "iphone.slash")
    case .running(let port):
        return MenuModel(status: "Dashboard running on port \(port)", canOpen: true, canRestart: true,
                         setupTitle: "Update PhoneBotFarm…", symbol: "iphone")
    }
}

func dashboardURL(port: Int) -> URL { URL(string: "http://localhost:\(port)/")! }

/// A string safe inside single quotes in a shell command.
func shellQuote(_ s: String) -> String { "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'" }

/// A string safe inside an AppleScript literal.
func appleScriptQuote(_ s: String) -> String {
    "\"" + s.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"") + "\""
}

/// Restarts the dashboard service. Needs the Mac password, which macOS asks for in its own dialog.
func restartAppleScript() -> String {
    "do shell script " + appleScriptQuote("/bin/launchctl kickstart -k system/\(launchdLabel)") + " with administrator privileges"
}

/// The .command file that Terminal runs to set up or update: the same one-line installer, so it also rebuilds this app.
func updateCommandFile(installerURL: String) -> String {
    """
    #!/bin/bash
    echo "PhoneBotFarm setup. It will ask for your Mac password when it needs it."
    echo
    curl -fsSL \(shellQuote(installerURL)) | bash
    echo
    echo "Finished. You can close this window."

    """
}

// ---------------------------------------------------------------- self test
private func samplePlist(arguments: [String]) -> Data {
    let strings = arguments.map { "<string>\($0)</string>" }.joined()
    return Data("""
    <?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
    <plist version="1.0"><dict><key>Label</key><string>\(launchdLabel)</string>
    <key>ProgramArguments</key><array>\(strings)</array></dict></plist>
    """.utf8)
}

/// Runs the checks, prints one PASS or FAIL line each, and says whether all passed.
func runSelfTest() -> Bool {
    var failed = 0
    func check(_ name: String, _ ok: Bool) {
        print("\(ok ? "PASS" : "FAIL")  \(name)")
        if !ok { failed += 1 }
    }
    let args = ["/opt/python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "9090", "--log-level", "warning"]
    check("reads the port from the dashboard's launchd definition", portFromLaunchdPlist(samplePlist(arguments: args)) == 9090)
    check("no --port means no answer", portFromLaunchdPlist(samplePlist(arguments: ["/opt/python", "-m", "uvicorn"])) == nil)
    check("--port with nothing after it means no answer", portFromLaunchdPlist(samplePlist(arguments: ["a", "--port"])) == nil)
    check("a port out of range means no answer", portFromLaunchdPlist(samplePlist(arguments: ["a", "--port", "70000"])) == nil)
    check("a port that is not a number means no answer", portFromLaunchdPlist(samplePlist(arguments: ["a", "--port", "http"])) == nil)
    check("garbage is not a launchd definition", portFromLaunchdPlist(Data("not a plist".utf8)) == nil)

    check("no definition means not set up", classify(installed: false, port: 8080, answered: true) == .notSetUp)
    check("a definition and an answer means running", classify(installed: true, port: 8080, answered: true) == .running(port: 8080))
    check("a definition and no answer means stopped", classify(installed: true, port: 8081, answered: false) == .stopped(port: 8081))

    let setup = menuModel(for: .notSetUp), down = menuModel(for: .stopped(port: 8080)), up = menuModel(for: .running(port: 8080))
    check("not set up offers only setup", !setup.canOpen && !setup.canRestart && setup.setupTitle.hasPrefix("Set up"))
    check("stopped offers a restart but not opening", !down.canOpen && down.canRestart && down.setupTitle.hasPrefix("Update"))
    check("running offers everything and says the port", up.canOpen && up.canRestart && up.status.contains("8080"))
    check("only a running dashboard gets the plain icon", up.symbol == "iphone" && down.symbol == "iphone.slash" && setup.symbol == "iphone.slash")

    check("the dashboard address uses the port", dashboardURL(port: 8123).absoluteString == "http://localhost:8123/")
    check("a single quote is escaped for the shell", shellQuote("it's") == "'it'\\''s'")
    check("quotes and backslashes are escaped for AppleScript", appleScriptQuote("a\"b\\c") == "\"a\\\"b\\\\c\"")
    check("the restart asks for administrator privileges and names the service",
          restartAppleScript().hasSuffix("with administrator privileges") && restartAppleScript().contains("system/\(launchdLabel)"))
    let file = updateCommandFile(installerURL: "https://example.com/i'nstall.sh")
    check("the update script runs the installer from the given address, quoted", file.hasPrefix("#!/bin/bash") && file.contains("curl -fsSL 'https://example.com/i'\\''nstall.sh' | bash"))

    print(failed == 0 ? "All self-checks passed." : "\(failed) self-check(s) failed.")
    return failed == 0
}
