//! The logic of the PhoneBotFarm desktop app, kept free of windows so it can be tested on any computer.
//! The paths and names here must match install-mac.sh; dashboard/server/tests/test_desktop_app.py compares them.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::time::Duration;

pub const LAUNCHD_PLIST_PATH: &str = "/Library/LaunchDaemons/com.phonebotfarm.dashboard.plist";
pub const LAUNCHD_LABEL: &str = "com.phonebotfarm.dashboard";
pub const DASHBOARD_LOG_PATH: &str = "/Library/Logs/PhoneBotFarm/dashboard.log";
pub const DEFAULT_PORT: u16 = 8080;
pub const DEFAULT_INSTALLER_URL: &str =
    "https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install-mac.sh";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DashboardState {
    NotSetUp,
    Stopped { port: u16 },
    Running { port: u16 },
}

impl DashboardState {
    /// The port the dashboard is (or was last set up) on; the default when nothing is set up.
    pub fn port(self) -> u16 {
        match self {
            DashboardState::NotSetUp => DEFAULT_PORT,
            DashboardState::Stopped { port } | DashboardState::Running { port } => port,
        }
    }
}

/// Which tray picture goes with a state: the plain phone when the dashboard is running, the crossed-out one otherwise.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Icon {
    Running,
    Down,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MenuModel {
    pub status: String,
    pub can_open: bool,
    pub can_restart: bool,
    /// The dashboard window can be switched to full screen, which needs a dashboard to show.
    pub full_screen_enabled: bool,
    pub setup_title: &'static str,
    pub icon: Icon,
}

/// The `--port` the installer wrote into the dashboard's launchd definition, or None when there is none.
pub fn port_from_launchd_plist(data: &[u8]) -> Option<u16> {
    let value = plist::Value::from_reader(std::io::Cursor::new(data)).ok()?;
    let args = value.as_dictionary()?.get("ProgramArguments")?.as_array()?;
    let at = args.iter().position(|a| a.as_string() == Some("--port"))?;
    let port: u16 = args.get(at + 1)?.as_string()?.parse().ok()?;
    (port >= 1).then_some(port)
}

pub fn classify(installed: bool, port: u16, answered: bool) -> DashboardState {
    match (installed, answered) {
        (false, _) => DashboardState::NotSetUp,
        (true, true) => DashboardState::Running { port },
        (true, false) => DashboardState::Stopped { port },
    }
}

pub fn menu_model(state: DashboardState) -> MenuModel {
    match state {
        DashboardState::NotSetUp => MenuModel {
            status: "Not set up yet".into(),
            can_open: false,
            can_restart: false,
            full_screen_enabled: false,
            setup_title: "Set up PhoneBotFarm…",
            icon: Icon::Down,
        },
        DashboardState::Stopped { .. } => MenuModel {
            status: "Dashboard isn't running".into(),
            can_open: false,
            can_restart: true,
            full_screen_enabled: false,
            setup_title: "Update PhoneBotFarm…",
            icon: Icon::Down,
        },
        DashboardState::Running { port } => MenuModel {
            status: format!("Dashboard running on port {port}"),
            can_open: true,
            can_restart: true,
            full_screen_enabled: true,
            setup_title: "Update PhoneBotFarm…",
            icon: Icon::Running,
        },
    }
}

/// Where the dashboard window and the browser go. `localhost` is a secure page for the browser's fast video decoder.
pub fn dashboard_url(port: u16) -> String {
    format!("http://localhost:{port}/")
}

/// Whether the dashboard window may show this address: only the dashboard itself, on its own port.
pub fn allows_navigation(address: &url::Url, port: u16) -> bool {
    address.scheme() == "http"
        && matches!(address.host_str(), Some("localhost") | Some("127.0.0.1"))
        && address.port_or_known_default() == Some(port)
        && address.username().is_empty()
        && address.password().is_none()
}

/// Asks the dashboard on this computer whether it is up: GET /api/session answered with 200.
pub fn dashboard_answers(port: u16, timeout: Duration) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, timeout) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let request =
        format!("GET /api/session HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut first = [0u8; 12];
    let mut got = 0;
    while got < first.len() {
        match stream.read(&mut first[got..]) {
            Ok(0) | Err(_) => break,
            Ok(n) => got += n,
        }
    }
    got == first.len() && (&first[..] == b"HTTP/1.0 200" || &first[..] == b"HTTP/1.1 200")
}

/// A string safe inside single quotes in a shell command.
pub fn shell_quote(s: &str) -> String {
    format!("'{}'", s.replace('\'', "'\\''"))
}

/// A string safe inside an AppleScript literal.
pub fn applescript_quote(s: &str) -> String {
    format!("\"{}\"", s.replace('\\', "\\\\").replace('"', "\\\""))
}

/// Restarts the dashboard service. Needs the Mac password, which macOS asks for in its own dialog.
pub fn restart_applescript() -> String {
    format!(
        "do shell script {} with administrator privileges",
        applescript_quote(&format!(
            "/bin/launchctl kickstart -k system/{LAUNCHD_LABEL}"
        ))
    )
}

/// The .command file that Terminal runs to set up or update: the same one-line installer.
pub fn update_command_file(installer_url: &str) -> String {
    format!(
        "#!/bin/bash\n\
         echo \"PhoneBotFarm setup. It will ask for your Mac password when it needs it.\"\n\
         echo\n\
         curl -fsSL {} | bash\n\
         echo\n\
         echo \"Finished. You can close this window.\"\n",
        shell_quote(installer_url)
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;
    use std::thread;

    fn sample_plist(arguments: &[&str]) -> Vec<u8> {
        let strings: String = arguments
            .iter()
            .map(|a| format!("<string>{a}</string>"))
            .collect();
        format!(
            r#"<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Label</key><string>{LAUNCHD_LABEL}</string>
<key>ProgramArguments</key><array>{strings}</array></dict></plist>"#
        )
        .into_bytes()
    }

    #[test]
    fn reads_the_port_from_the_launchd_definition() {
        let args = [
            "/opt/python",
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            "9090",
            "--log-level",
            "warning",
        ];
        assert_eq!(port_from_launchd_plist(&sample_plist(&args)), Some(9090));
    }

    #[test]
    fn no_usable_port_means_no_answer() {
        assert_eq!(
            port_from_launchd_plist(&sample_plist(&["/opt/python", "-m", "uvicorn"])),
            None,
            "no --port"
        );
        assert_eq!(
            port_from_launchd_plist(&sample_plist(&["a", "--port"])),
            None,
            "--port with nothing after it"
        );
        assert_eq!(
            port_from_launchd_plist(&sample_plist(&["a", "--port", "70000"])),
            None,
            "out of range"
        );
        assert_eq!(
            port_from_launchd_plist(&sample_plist(&["a", "--port", "0"])),
            None,
            "zero is not a port"
        );
        assert_eq!(
            port_from_launchd_plist(&sample_plist(&["a", "--port", "http"])),
            None,
            "not a number"
        );
        assert_eq!(port_from_launchd_plist(b"not a plist"), None, "garbage");
    }

    #[test]
    fn the_state_follows_the_definition_and_the_answer() {
        assert_eq!(classify(false, 8080, true), DashboardState::NotSetUp);
        assert_eq!(
            classify(true, 8080, true),
            DashboardState::Running { port: 8080 }
        );
        assert_eq!(
            classify(true, 8081, false),
            DashboardState::Stopped { port: 8081 }
        );
    }

    #[test]
    fn a_state_knows_its_port() {
        assert_eq!(DashboardState::NotSetUp.port(), DEFAULT_PORT);
        assert_eq!(DashboardState::Stopped { port: 9001 }.port(), 9001);
        assert_eq!(DashboardState::Running { port: 9002 }.port(), 9002);
    }

    #[test]
    fn the_menu_offers_only_what_works() {
        let setup = menu_model(DashboardState::NotSetUp);
        assert!(!setup.can_open && !setup.can_restart && setup.setup_title.starts_with("Set up"));
        let down = menu_model(DashboardState::Stopped { port: 8080 });
        assert!(!down.can_open && down.can_restart && down.setup_title.starts_with("Update"));
        let up = menu_model(DashboardState::Running { port: 8080 });
        assert!(up.can_open && up.can_restart && up.status.contains("8080"));
        assert!(up.icon == Icon::Running && down.icon == Icon::Down && setup.icon == Icon::Down);
    }

    #[test]
    fn full_screen_is_offered_only_when_the_dashboard_runs() {
        assert!(!menu_model(DashboardState::NotSetUp).full_screen_enabled);
        assert!(!menu_model(DashboardState::Stopped { port: 8080 }).full_screen_enabled);
        assert!(menu_model(DashboardState::Running { port: 8080 }).full_screen_enabled);
    }

    #[test]
    fn the_dashboard_address_uses_the_port() {
        assert_eq!(dashboard_url(8123), "http://localhost:8123/");
    }

    #[test]
    fn the_window_only_shows_the_dashboard_itself() {
        let ok = |s: &str| allows_navigation(&url::Url::parse(s).unwrap(), 8080);
        assert!(ok("http://localhost:8080/"));
        assert!(ok("http://localhost:8080/phones?x=1#top"));
        assert!(ok("http://127.0.0.1:8080/api/session"));
        assert!(!ok("http://localhost:8081/"), "another port");
        assert!(!ok("https://localhost:8080/"), "another scheme");
        assert!(!ok("http://example.com:8080/"), "another host");
        assert!(!ok("http://localhost.evil.test:8080/"), "a look-alike host");
        assert!(
            !ok("http://user:pw@localhost:8080/"),
            "credentials in the address"
        );
        assert!(!ok("file:///etc/passwd"));
        assert!(!ok("about:blank"));
    }

    /// A one-shot server on a free port that answers with `reply` (or says nothing when `reply` is None).
    fn serve_once(reply: Option<&'static str>, hold: Duration) -> u16 {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        thread::spawn(move || {
            if let Ok((mut s, _)) = listener.accept() {
                let mut buf = [0u8; 256];
                let _ = s.read(&mut buf);
                if let Some(r) = reply {
                    let _ = s.write_all(r.as_bytes());
                }
                thread::sleep(hold);
            }
        });
        port
    }

    #[test]
    fn a_dashboard_that_answers_200_is_running() {
        let port = serve_once(
            Some("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{}"),
            Duration::from_millis(50),
        );
        assert!(dashboard_answers(port, Duration::from_secs(2)));
    }

    #[test]
    fn anything_else_is_not_a_running_dashboard() {
        let port = serve_once(
            Some("HTTP/1.1 500 Internal Server Error\r\n\r\n"),
            Duration::from_millis(50),
        );
        assert!(
            !dashboard_answers(port, Duration::from_secs(2)),
            "a server error"
        );
        let port = serve_once(Some("SSH-2.0-OpenSSH_9.6\r\n"), Duration::from_millis(50));
        assert!(
            !dashboard_answers(port, Duration::from_secs(2)),
            "something that is not http"
        );
        let port = serve_once(None, Duration::from_secs(3));
        let started = std::time::Instant::now();
        assert!(
            !dashboard_answers(port, Duration::from_millis(300)),
            "a server that says nothing"
        );
        assert!(
            started.elapsed() < Duration::from_secs(2),
            "it gives up at the timeout"
        );
        let closed = TcpListener::bind("127.0.0.1:0")
            .unwrap()
            .local_addr()
            .unwrap()
            .port();
        assert!(
            !dashboard_answers(closed, Duration::from_millis(300)),
            "nothing listening"
        );
    }

    #[test]
    fn quoting_for_the_shell_and_applescript() {
        assert_eq!(shell_quote("it's"), "'it'\\''s'");
        assert_eq!(applescript_quote("a\"b\\c"), "\"a\\\"b\\\\c\"");
    }

    #[test]
    fn the_restart_asks_for_administrator_privileges_and_names_the_service() {
        let script = restart_applescript();
        assert!(script.ends_with("with administrator privileges"));
        assert!(script.contains(&format!("system/{LAUNCHD_LABEL}")));
    }

    #[test]
    fn the_update_script_runs_the_installer_from_the_given_address_quoted() {
        let file = update_command_file("https://example.com/i'nstall.sh");
        assert!(file.starts_with("#!/bin/bash"));
        assert!(file.contains("curl -fsSL 'https://example.com/i'\\''nstall.sh' | bash"));
    }
}
