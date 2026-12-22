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
    session_answers(&mut stream, &format!("127.0.0.1:{port}"), timeout)
}

/// On a connection that is open: GET /api/session, and whether the answer is 200.
fn session_answers(stream: &mut TcpStream, host_header: &str, timeout: Duration) -> bool {
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let request =
        format!("GET /api/session HTTP/1.0\r\nHost: {host_header}\r\nConnection: close\r\n\r\n");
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

// ---- Windows: the same things, found and done the Windows way (install.ps1 is where the names come from) ----

/// The scheduled task install.ps1 registers to start the dashboard at boot.
pub const WINDOWS_TASK_NAME: &str = "PhoneBotFarm Dashboard";
/// Under %ProgramFiles%: the launcher the task runs. It holds the dashboard's `--port`.
pub const WINDOWS_LAUNCHER_RELATIVE: &str = r"PhoneBotFarm\app\dashboard\run-dashboard.cmd";
/// Under %ProgramData%: where the launcher appends the dashboard's output.
pub const WINDOWS_LOG_RELATIVE: &str = r"PhoneBotFarm\logs\dashboard.log";
pub const DEFAULT_WINDOWS_INSTALLER_URL: &str =
    "https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.ps1";

fn under(root: &str, relative: &str) -> String {
    format!("{}\\{relative}", root.trim_end_matches('\\'))
}

pub fn windows_launcher_path(program_files: &str) -> String {
    under(program_files, WINDOWS_LAUNCHER_RELATIVE)
}

pub fn windows_log_path(program_data: &str) -> String {
    under(program_data, WINDOWS_LOG_RELATIVE)
}

/// The `--port` in the line of the launcher that starts the dashboard (the one that runs uvicorn), or None.
pub fn port_from_launcher_cmd(text: &str) -> Option<u16> {
    let line = text.lines().find(|line| line.contains("uvicorn"))?;
    let mut words = line.split_whitespace();
    words.find(|word| *word == "--port")?;
    let port: u16 = words.next()?.parse().ok()?;
    (port >= 1).then_some(port)
}

/// A string safe inside single quotes in PowerShell.
pub fn powershell_quote(s: &str) -> String {
    format!("'{}'", s.replace('\'', "''"))
}

/// Standard base64 with padding (RFC 4648), which is all PowerShell's -EncodedCommand needs.
fn base64(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let block = (u32::from(chunk[0]) << 16)
            | (u32::from(*chunk.get(1).unwrap_or(&0)) << 8)
            | u32::from(*chunk.get(2).unwrap_or(&0));
        for (i, shift) in [18, 12, 6, 0].into_iter().enumerate() {
            if i <= chunk.len() {
                out.push(DIGITS[(block >> shift & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

/// A script as PowerShell's -EncodedCommand wants it (UTF-16, little-endian, base64), so nothing in it needs
/// quoting on the way through a command line.
pub fn encode_powershell_command(script: &str) -> String {
    let bytes: Vec<u8> = script
        .encode_utf16()
        .flat_map(|unit| unit.to_le_bytes())
        .collect();
    base64(&bytes)
}

/// Restarts the dashboard: ends its scheduled task (Task Scheduler ends what the task started too), then starts it.
pub fn windows_restart_script() -> String {
    let task = powershell_quote(WINDOWS_TASK_NAME);
    format!(
        "Stop-ScheduledTask -TaskName {task} -ErrorAction SilentlyContinue\r\n\
         Start-Sleep -Seconds 2\r\n\
         Start-ScheduledTask -TaskName {task}\r\n"
    )
}

/// What the elevated window runs to set up or update: the same one-line installer, then waits for a key.
pub fn windows_update_script(installer_url: &str) -> String {
    format!(
        "Write-Host 'PhoneBotFarm setup. It will ask before it changes anything.'\r\n\
         Write-Host ''\r\n\
         & ([scriptblock]::Create((irm {})))\r\n\
         Write-Host ''\r\n\
         Read-Host 'Press Enter to close this window'\r\n",
        powershell_quote(installer_url)
    )
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ElevatedWindow {
    Hidden,
    Shown,
}

/// A PowerShell command that runs `script` in a second PowerShell as administrator. Windows asks the person to allow
/// it in its own prompt, as macOS asks for the password. The installer's window is shown so its progress can be read.
pub fn elevated_powershell(script: &str, window: ElevatedWindow) -> String {
    let hidden = if window == ElevatedWindow::Hidden {
        " -WindowStyle Hidden"
    } else {
        ""
    };
    format!(
        "$ErrorActionPreference = 'Stop'; Start-Process -FilePath powershell.exe -Verb RunAs{hidden} \
         -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-EncodedCommand','{}'",
        encode_powershell_command(script)
    )
}

/// PowerShell's message when the person says no to Windows's permission prompt. That is not a failure to report.
pub fn permission_prompt_was_cancelled(error_text: &str) -> bool {
    error_text.to_lowercase().contains("canceled by the user")
}

/// How long the window waits for its page to finish loading before it tries again.
pub const LOAD_PATIENCE: Duration = Duration::from_secs(10);
/// How many times in all the window loads its page (the first load counts) before it gives up until something changes.
pub const MAX_LOAD_TRIES: u32 = 5;

/// Whether the dashboard window's page has loaded, and when to load it again if it has not.
///
/// A window that is opened while the dashboard is restarting (an update does that) loads once, finds nothing there and
/// stays blank for good, because nothing asks it to load again. This is the rule for asking: while the page has not
/// finished loading and the dashboard answers, try again every `LOAD_PATIENCE`, at most `MAX_LOAD_TRIES` times in all;
/// when the dashboard comes back after being down, or when the person chooses Open dashboard, start again at once with
/// a fresh set of tries. A page that has loaded is left alone. Times are measured from any fixed start, by the caller.
///
/// "Finished" from the web view is believed only when the dashboard answered both when the load began and when it
/// finished: Windows says "finished" for its error page too, and a dashboard that comes back a moment after a failed
/// load must not make the error page look like the dashboard.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PageLoad {
    loaded: bool,
    tries: u32,
    last_try: Duration,
    dashboard_was_up: bool,
    /// The dashboard answered when the current load began.
    answered_at_start: bool,
}

impl PageLoad {
    /// A window was just opened (its first load is under way).
    pub fn opened(now: Duration, dashboard_up: bool) -> Self {
        PageLoad {
            loaded: false,
            tries: 1,
            last_try: now,
            dashboard_was_up: dashboard_up,
            answered_at_start: dashboard_up,
        }
    }

    /// The web view says the page finished loading; `dashboard_up` is whether the dashboard answers just now.
    pub fn finished(&mut self, dashboard_up: bool) {
        if dashboard_up && self.answered_at_start {
            self.loaded = true;
        }
    }

    /// Called every time the dashboard is looked at. True when the window should load its page again now.
    pub fn watch(&mut self, dashboard_up: bool, now: Duration) -> bool {
        let came_back = dashboard_up && !self.dashboard_was_up;
        self.dashboard_was_up = dashboard_up;
        if self.loaded || !dashboard_up {
            return false;
        }
        if came_back {
            self.tries = 0;
        } else if self.tries >= MAX_LOAD_TRIES || now < self.last_try + LOAD_PATIENCE {
            return false;
        }
        self.tries += 1;
        self.last_try = now;
        self.answered_at_start = true;
        true
    }

    /// The person chose Open dashboard on a window that is already there; `dashboard_up` is whether the dashboard
    /// answers just now. True when its page should load again now.
    pub fn reopen(&mut self, dashboard_up: bool, now: Duration) -> bool {
        if self.loaded || !dashboard_up {
            return false;
        }
        self.tries = 1;
        self.last_try = now;
        self.answered_at_start = true;
        true
    }
}

// ---- The dashboard on another computer: a lab host with a monitor of its own, watched from this one ----

/// The dashboard of another computer: an http or https address with a host and nothing else. It is the only place the
/// window may show, so it is checked once, here, and the rest of the app trusts it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RemoteHost {
    address: url::Url,
}

/// An address on this network. Plain http is for these only: the dashboard's password would otherwise cross the
/// internet in the clear. Names are limited to ones with no dot and ones ending in .local; any other name (pf-host.lan,
/// a Tailscale name) needs https, or the computer's numeric address.
fn on_this_network(host: url::Host<&str>) -> bool {
    match host {
        url::Host::Ipv4(ip) => {
            ip.is_private()
                || ip.is_loopback()
                || ip.is_link_local()
                // 100.64.0.0/10: what Tailscale hands out
                || (ip.octets()[0] == 100 && ip.octets()[1] & 0xC0 == 64)
        }
        url::Host::Ipv6(ip) => {
            let first = ip.segments()[0];
            ip.is_loopback() || first & 0xFE00 == 0xFC00 || first & 0xFFC0 == 0xFE80
        }
        url::Host::Domain(name) => {
            let name = name.trim_end_matches('.');
            !name.contains('.') || name.ends_with(".local")
        }
    }
}

/// Whether a bare address (no scheme) has `:80` written out. The parser drops http's own port 80, so a typed `:80` and
/// no port at all look the same afterwards; https has a different default (443), so it keeps a typed 80.
fn typed_port_80(bare: &str) -> bool {
    url::Url::parse(&format!("https://{bare}"))
        .ok()
        .and_then(|address| address.port())
        == Some(80)
}

/// What a person typed as the other computer's address. `192.168.1.50` or `pf-host.local` mean http on the
/// dashboard's own port (8080); an address with `http://` or `https://` in front means what a browser would take it to
/// mean. Anything but a plain address is refused with a reason a person can act on.
pub fn parse_remote_address(text: &str) -> Result<RemoteHost, String> {
    let typed = text.trim();
    if typed.is_empty() {
        return Err("There is no address.".into());
    }
    let has_scheme = typed.contains("://");
    let full = if has_scheme {
        typed.to_string()
    } else {
        format!("http://{typed}")
    };
    let mut address = url::Url::parse(&full).map_err(|why| {
        format!("\"{typed}\" isn't an address the app can use ({why}). Try something like 192.168.1.50:8080.")
    })?;
    if !matches!(address.scheme(), "http" | "https") {
        return Err(format!(
            "\"{typed}\": only http:// and https:// addresses work."
        ));
    }
    if !address.host_str().is_some_and(|host| !host.is_empty()) {
        return Err(format!("\"{typed}\" has no computer name in it."));
    }
    if !address.username().is_empty() || address.password().is_some() {
        return Err(format!(
            "\"{typed}\": leave the user name and password out; the dashboard asks for them itself."
        ));
    }
    if address.path() != "/" || address.query().is_some() || address.fragment().is_some() {
        return Err(format!(
            "\"{typed}\": give only the computer and its port, with nothing after them."
        ));
    }
    if address.port() == Some(0) {
        return Err(format!("\"{typed}\": 0 is not a port."));
    }
    if !has_scheme && address.port().is_none() && !typed_port_80(typed) {
        let _ = address.set_port(Some(DEFAULT_PORT));
    }
    if address.scheme() == "http" && !address.host().is_some_and(on_this_network) {
        return Err(format!(
            "\"{typed}\" isn't on this network, so plain http would send the dashboard's password across the internet. \
             Use an https:// address, or this network's own address for the computer (like 192.168.1.50:8080)."
        ));
    }
    Ok(RemoteHost { address })
}

impl RemoteHost {
    /// The address the window opens.
    pub fn url(&self) -> String {
        self.address.as_str().to_string()
    }

    /// The computer's name as a person would say it: `192.168.1.50:8080`, or `lab.example.com` for a standard port.
    pub fn label(&self) -> String {
        let host = self.address.host_str().unwrap_or_default();
        match self.address.port() {
            Some(port) => format!("{host}:{port}"),
            None => host.to_string(),
        }
    }

    /// Whether the window may show this address: any page of this computer's dashboard, and nothing else.
    pub fn allows_navigation(&self, to: &url::Url) -> bool {
        to.scheme() == self.address.scheme()
            && to.host_str() == self.address.host_str()
            && to.port_or_known_default() == self.address.port_or_known_default()
            && to.username().is_empty()
            && to.password().is_none()
    }
}

/// Asks the dashboard on another computer whether it is up. An http dashboard is asked the same question as one on
/// this computer (GET /api/session answered with 200); an https one is only checked for an open port, because checking
/// its certificate would take a TLS library this app doesn't carry. Looking up a name can take a long time on a bad
/// network and cannot be given a timeout, so it is done on a thread this function stops waiting for.
pub fn remote_answers(host: &RemoteHost, timeout: Duration) -> bool {
    let host = host.clone();
    let (tell, hear) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = tell.send(remote_answers_now(&host, timeout));
    });
    hear.recv_timeout(timeout.saturating_mul(2))
        .unwrap_or(false)
}

fn remote_answers_now(host: &RemoteHost, timeout: Duration) -> bool {
    let Ok(addresses) = host.address.socket_addrs(|| None) else {
        return false;
    };
    for addr in addresses {
        let Ok(mut stream) = TcpStream::connect_timeout(&addr, timeout) else {
            continue;
        };
        if host.address.scheme() == "https" {
            return true;
        }
        // the `Host:` line says what a browser's would: the name, and the port when it is not the standard one
        return session_answers(&mut stream, &host.label(), timeout);
    }
    false
}

/// What the file that names the dashboard's computer says.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum AddressSetting {
    /// No address: the dashboard is on this computer.
    ThisComputer,
    Other(RemoteHost),
    /// The file has something in it the app can't use. It never falls back to this computer: a person who typed an
    /// address wants to be told it didn't work, not to be shown a different dashboard.
    Invalid {
        entered: String,
        reason: String,
    },
}

fn decode_text(bytes: &[u8]) -> Result<String, String> {
    fn utf16(rest: &[u8], big_endian: bool) -> Result<String, String> {
        if rest.len() & 1 == 1 {
            return Err("The file ends in the middle of a character.".into());
        }
        let units: Vec<u16> = rest
            .chunks_exact(2)
            .map(|pair| {
                if big_endian {
                    u16::from_be_bytes([pair[0], pair[1]])
                } else {
                    u16::from_le_bytes([pair[0], pair[1]])
                }
            })
            .collect();
        String::from_utf16(&units).map_err(|_| "The file isn't plain text.".to_string())
    }
    if let Some(rest) = bytes.strip_prefix(&[0xFF, 0xFE]) {
        utf16(rest, false)
    } else if let Some(rest) = bytes.strip_prefix(&[0xFE, 0xFF]) {
        utf16(rest, true)
    } else {
        let rest = bytes.strip_prefix(&[0xEF, 0xBB, 0xBF]).unwrap_or(bytes);
        String::from_utf8(rest.to_vec())
            .map_err(|_| "The file isn't plain text. Save it as plain text (UTF-8).".to_string())
    }
}

/// Reads the file: blank lines and lines starting with `#` are remarks, and the one line left is the address.
pub fn parse_address_file(bytes: &[u8]) -> AddressSetting {
    let text = match decode_text(bytes) {
        Ok(text) => text,
        Err(reason) => {
            return AddressSetting::Invalid {
                entered: String::new(),
                reason,
            }
        }
    };
    let lines: Vec<&str> = text
        .lines()
        .map(str::trim)
        .filter(|line| !line.is_empty() && !line.starts_with('#'))
        .collect();
    match lines.as_slice() {
        [] => AddressSetting::ThisComputer,
        [one] => match parse_remote_address(one) {
            Ok(host) => AddressSetting::Other(host),
            Err(reason) => AddressSetting::Invalid {
                entered: (*one).to_string(),
                reason,
            },
        },
        [first, ..] => AddressSetting::Invalid {
            entered: (*first).to_string(),
            reason: "There is more than one address in the file. Keep one, and start the others with # to leave them out."
                .into(),
        },
    }
}

/// The file the app creates for a person to edit: all remarks, so it changes nothing until an address is typed in it.
pub fn address_file_template() -> String {
    "# Which computer's dashboard does PhoneBotFarm show?\n\
     #\n\
     # Leave this file as it is (every line starting with #) to show the dashboard on THIS computer.\n\
     #\n\
     # To show the dashboard of another computer on your network, such as the lab host with the wall monitor,\n\
     # type its address on a line of its own, then save the file. The app notices within a few seconds.\n\
     # For example:\n\
     #\n\
     #   192.168.1.50:8080\n\
     #   pf-host.local:8080\n\
     #   https://lab.example.com\n\
     #\n\
     # Plain http works for addresses on your own network: numbers like 192.168.x.x, 10.x.x.x, 172.16-31.x.x or\n\
     # Tailscale's 100.64-127.x.x, and names with no dot or ending in .local. Anything else needs https://.\n\
     # Without a port, 8080 (the dashboard's own) is used. Keep one address; put # in front of the others.\n"
        .to_string()
}

/// Where the window shows the dashboard.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Target {
    Here { port: u16 },
    There(RemoteHost),
}

impl Target {
    pub fn url(&self) -> String {
        match self {
            Target::Here { port } => dashboard_url(*port),
            Target::There(host) => host.url(),
        }
    }

    pub fn allows(&self, to: &url::Url) -> bool {
        match self {
            Target::Here { port } => allows_navigation(to, *port),
            Target::There(host) => host.allows_navigation(to),
        }
    }

    pub fn answers(&self, timeout: Duration) -> bool {
        match self {
            Target::Here { port } => dashboard_answers(*port, timeout),
            Target::There(host) => remote_answers(host, timeout),
        }
    }

    pub fn window_title(&self) -> String {
        match self {
            Target::Here { .. } => "PhoneBotFarm".into(),
            Target::There(host) => format!("PhoneBotFarm - {}", host.label()),
        }
    }
}

/// Which dashboard the app is looking at, and what it found.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Place {
    Here(DashboardState),
    There {
        host: RemoteHost,
        up: bool,
    },
    /// The file names an address the app can't use.
    Unusable {
        reason: String,
    },
}

impl Place {
    pub fn menu_model(&self) -> MenuModel {
        match self {
            Place::Here(state) => menu_model(*state),
            Place::There { host, up } => MenuModel {
                status: if *up {
                    format!("Dashboard on {} is running", host.label())
                } else {
                    format!("Can't reach the dashboard on {}", host.label())
                },
                can_open: *up,
                // restarting is done on the computer that runs the dashboard
                can_restart: false,
                full_screen_enabled: *up,
                setup_title: "Update PhoneBotFarm on this computer…",
                icon: if *up { Icon::Running } else { Icon::Down },
            },
            Place::Unusable { .. } => MenuModel {
                // the menu is narrow: the reason is shown in a dialog when the person opens the file
                status: "Dashboard address can't be used".into(),
                can_open: false,
                can_restart: false,
                full_screen_enabled: false,
                setup_title: "Update PhoneBotFarm on this computer…",
                icon: Icon::Down,
            },
        }
    }

    /// Whether there is a dashboard to show right now.
    pub fn is_up(&self) -> bool {
        match self {
            Place::Here(state) => matches!(state, DashboardState::Running { .. }),
            Place::There { up, .. } => *up,
            Place::Unusable { .. } => false,
        }
    }

    /// Where the window belongs, when the settings say. An open window is left where it is when there is none.
    pub fn target(&self) -> Option<Target> {
        match self {
            Place::Here(state) => Some(Target::Here { port: state.port() }),
            Place::There { host, .. } => Some(Target::There(host.clone())),
            Place::Unusable { .. } => None,
        }
    }
}

#[cfg(test)]
mod tests {
    // ---- Windows ----

    #[test]
    fn reads_the_port_from_the_windows_launcher() {
        let launcher = "@echo off\r\n\
rem Started at boot by the 'PhoneBotFarm Dashboard' scheduled task, on --port 1234 of nothing.\r\n\
cd /d \"C:\\ProgramData\\PhoneBotFarm\\state\"\r\n\
\"C:\\Python312\\python.exe\" -P -m uvicorn app.main:app --app-dir \"C:\\Program Files\\PhoneBotFarm\\app\\dashboard\\server\" --host 0.0.0.0 --port 9090 --no-server-header --log-level warning >> \"C:\\ProgramData\\PhoneBotFarm\\logs\\dashboard.log\" 2>&1\r\n";
        assert_eq!(port_from_launcher_cmd(launcher), Some(9090));
        assert_eq!(
            port_from_launcher_cmd("python -m uvicorn app.main:app --port 8080"),
            Some(8080),
            "no line ending needed"
        );
    }

    #[test]
    fn a_windows_launcher_without_a_usable_port_gives_none() {
        for text in [
            "",
            "@echo off\r\nrem --port 9090 is only a remark\r\n",
            "python -m uvicorn app.main:app --host 0.0.0.0",
            "python -m uvicorn app.main:app --port",
            "python -m uvicorn app.main:app --port 0",
            "python -m uvicorn app.main:app --port 65536",
            "python -m uvicorn app.main:app --port eighty",
        ] {
            assert_eq!(port_from_launcher_cmd(text), None, "{text:?}");
        }
    }

    #[test]
    fn the_windows_paths_sit_under_program_files_and_program_data() {
        assert_eq!(
            windows_launcher_path(r"C:\Program Files"),
            r"C:\Program Files\PhoneBotFarm\app\dashboard\run-dashboard.cmd"
        );
        assert_eq!(
            windows_launcher_path(r"C:\Program Files\"),
            r"C:\Program Files\PhoneBotFarm\app\dashboard\run-dashboard.cmd",
            "a trailing backslash does not double up"
        );
        assert_eq!(
            windows_log_path(r"C:\ProgramData"),
            r"C:\ProgramData\PhoneBotFarm\logs\dashboard.log"
        );
    }

    #[test]
    fn quoting_for_powershell() {
        assert_eq!(powershell_quote("it's"), "'it''s'");
        assert_eq!(powershell_quote("a b"), "'a b'");
    }

    #[test]
    fn base64_matches_the_published_examples() {
        // RFC 4648 section 10
        for (plain, coded) in [
            ("", ""),
            ("f", "Zg=="),
            ("fo", "Zm8="),
            ("foo", "Zm9v"),
            ("foob", "Zm9vYg=="),
            ("fooba", "Zm9vYmE="),
            ("foobar", "Zm9vYmFy"),
        ] {
            assert_eq!(base64(plain.as_bytes()), coded);
        }
    }

    #[test]
    fn a_powershell_command_is_sent_as_utf16_base64() {
        // PowerShell's -EncodedCommand is UTF-16LE: "A" is 41 00 and "x" is 78 00.
        assert_eq!(encode_powershell_command("A"), "QQA=");
        assert_eq!(encode_powershell_command("x"), "eAA=");
        // outside the basic plane takes two UTF-16 units
        assert_eq!(encode_powershell_command("\u{1F4F1}"), "Pdjx3A==");
    }

    #[test]
    fn the_windows_restart_stops_and_starts_the_dashboards_scheduled_task() {
        let script = windows_restart_script();
        assert!(script.contains(&format!(
            "Stop-ScheduledTask -TaskName '{WINDOWS_TASK_NAME}'"
        )));
        assert!(script.contains(&format!(
            "Start-ScheduledTask -TaskName '{WINDOWS_TASK_NAME}'"
        )));
        let stop = script.find("Stop-ScheduledTask").unwrap();
        let start = script.find("Start-ScheduledTask").unwrap();
        assert!(stop < start, "stop first, then start");
    }

    #[test]
    fn the_windows_update_runs_the_installer_from_the_given_address_quoted_and_waits_for_a_key() {
        let script = windows_update_script("https://example.com/i'nstall.ps1");
        assert!(script.contains("irm 'https://example.com/i''nstall.ps1'"));
        assert!(script.contains("[scriptblock]::Create("));
        assert!(
            script
                .trim_end()
                .ends_with("Read-Host 'Press Enter to close this window'"),
            "the window stays open so the result can be read"
        );
    }

    #[test]
    fn the_elevated_launcher_asks_windows_for_administrator_rights() {
        let hidden = elevated_powershell("x", ElevatedWindow::Hidden);
        assert!(hidden.contains("-Verb RunAs"));
        assert!(hidden.contains("-WindowStyle Hidden"));
        assert!(hidden.contains("'-EncodedCommand','eAA='"));
        assert!(hidden.contains("'-NoProfile'"));
        let shown = elevated_powershell("x", ElevatedWindow::Shown);
        assert!(shown.contains("-Verb RunAs"));
        assert!(
            !shown.contains("-WindowStyle"),
            "the installer's progress is meant to be seen"
        );
        assert!(shown.contains("'-ExecutionPolicy','Bypass'"));
    }

    #[test]
    fn cancelling_the_windows_permission_prompt_is_not_an_error() {
        assert!(permission_prompt_was_cancelled(
            "Start-Process : This command cannot be run due to the error: The operation was canceled by the user."
        ));
        assert!(permission_prompt_was_cancelled(
            "... was CANCELED by the user"
        ));
        assert!(!permission_prompt_was_cancelled("Access is denied"));
    }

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

    // ---- a window whose page never loaded ----

    fn secs(n: u64) -> Duration {
        Duration::from_secs(n)
    }

    #[test]
    fn a_page_that_finished_loading_is_never_tried_again() {
        let mut page = PageLoad::opened(secs(0), true);
        page.finished(true);
        assert!(!page.watch(true, secs(60)));
        assert!(!page.watch(false, secs(120)));
        assert!(
            !page.watch(true, secs(180)),
            "the dashboard coming back does not reload a page that is fine"
        );
        assert!(
            !page.reopen(true, secs(200)),
            "Open dashboard on a working window only brings it forward"
        );
    }

    #[test]
    fn a_page_that_has_not_loaded_is_tried_again_after_the_patience_and_not_before() {
        let mut page = PageLoad::opened(secs(0), true);
        assert!(
            !page.watch(true, LOAD_PATIENCE - secs(1)),
            "a slow page gets time to finish"
        );
        assert!(page.watch(true, LOAD_PATIENCE));
        assert!(
            !page.watch(true, LOAD_PATIENCE + secs(1)),
            "the patience starts again after each try"
        );
        assert!(page.watch(true, LOAD_PATIENCE * 2));
    }

    #[test]
    fn the_tries_are_bounded() {
        let mut page = PageLoad::opened(secs(0), true);
        let mut retries = 0;
        for round in 1..=100 {
            if page.watch(true, LOAD_PATIENCE * round) {
                retries += 1;
            }
        }
        assert_eq!(
            retries,
            MAX_LOAD_TRIES - 1,
            "the first load was the first try"
        );
    }

    #[test]
    fn a_page_that_loads_on_a_retry_stops_being_retried() {
        let mut page = PageLoad::opened(secs(0), true);
        assert!(page.watch(true, LOAD_PATIENCE));
        page.finished(true);
        assert!(!page.watch(true, LOAD_PATIENCE * 3));
    }

    #[test]
    fn nothing_is_tried_while_the_dashboard_is_down() {
        let mut page = PageLoad::opened(secs(0), true);
        assert!(!page.watch(false, LOAD_PATIENCE * 5));
        assert!(!page.watch(false, LOAD_PATIENCE * 6));
    }

    #[test]
    fn the_dashboard_coming_back_tries_at_once_with_a_fresh_set_of_tries() {
        let mut page = PageLoad::opened(secs(0), true);
        for round in 1..=100 {
            page.watch(true, LOAD_PATIENCE * round); // all the tries used up
        }
        assert!(!page.watch(true, LOAD_PATIENCE * 101));
        assert!(!page.watch(false, LOAD_PATIENCE * 102)); // it went down...
        assert!(
            page.watch(true, LOAD_PATIENCE * 102 + secs(1)),
            "...and when it answers again the page is tried at once"
        );
        assert!(
            !page.watch(true, LOAD_PATIENCE * 102 + secs(2)),
            "once, not on every look"
        );
    }

    #[test]
    fn a_window_opened_while_the_dashboard_was_down_tries_when_it_comes_up() {
        let mut page = PageLoad::opened(secs(0), false);
        assert!(!page.watch(false, secs(5)));
        assert!(page.watch(true, secs(10)));
    }

    #[test]
    fn open_dashboard_on_a_page_that_has_not_loaded_loads_it_at_once_with_fresh_tries() {
        let mut page = PageLoad::opened(secs(0), true);
        for round in 1..=100 {
            page.watch(true, LOAD_PATIENCE * round);
        }
        assert!(!page.watch(true, LOAD_PATIENCE * 101), "out of tries");
        let now = LOAD_PATIENCE * 102;
        assert!(page.reopen(true, now), "asking again is answered");
        assert!(
            !page.watch(true, now + secs(1)),
            "and the patience starts from that try"
        );
        assert!(page.watch(true, now + LOAD_PATIENCE));
    }

    #[test]
    fn open_dashboard_does_nothing_while_the_dashboard_does_not_answer() {
        let mut page = PageLoad::opened(secs(0), true);
        assert!(!page.reopen(false, secs(5)));
    }

    #[test]
    fn a_finish_while_the_dashboard_does_not_answer_is_not_believed() {
        let mut page = PageLoad::opened(secs(0), true);
        page.finished(false); // Windows says "finished" for its error page too
        assert!(
            page.watch(true, LOAD_PATIENCE),
            "the page is still tried again"
        );
    }

    #[test]
    fn a_page_that_started_while_the_dashboard_was_down_is_not_believed_when_it_finishes() {
        // The dashboard was down when the window loaded, so the window shows an error page; the dashboard came back
        // before the check that follows the page's "finished", and that check must not be taken as proof.
        let mut page = PageLoad::opened(secs(0), false);
        page.finished(true);
        assert!(
            page.watch(true, secs(5)),
            "it comes back, so the page is loaded again"
        );
        page.finished(true);
        assert!(
            !page.watch(true, secs(60)),
            "and that load, which began with the dashboard answering, is believed"
        );
    }

    #[test]
    fn a_page_loaded_again_by_a_retry_is_only_believed_if_the_dashboard_answered_when_it_began() {
        let mut page = PageLoad::opened(secs(0), true);
        assert!(!page.watch(false, secs(3)));
        assert!(page.watch(true, secs(8)), "back up: loaded again");
        page.finished(true);
        assert!(!page.watch(true, secs(60)));
    }

    // ---- the dashboard on another computer ----

    fn remote(text: &str) -> RemoteHost {
        parse_remote_address(text)
            .unwrap_or_else(|why| panic!("{text:?} should be fine, but: {why}"))
    }

    fn refused(text: &str) -> String {
        match parse_remote_address(text) {
            Ok(host) => panic!("{text:?} should be refused, but gave {}", host.url()),
            Err(why) => why,
        }
    }

    #[test]
    fn a_bare_address_is_http_on_the_dashboards_own_port() {
        assert_eq!(remote("192.168.1.50").url(), "http://192.168.1.50:8080/");
        assert_eq!(remote("pf-host").url(), "http://pf-host:8080/");
        assert_eq!(remote("pf-host.local").url(), "http://pf-host.local:8080/");
    }

    #[test]
    fn a_port_you_type_is_kept() {
        assert_eq!(
            remote("192.168.1.50:9090").url(),
            "http://192.168.1.50:9090/"
        );
        assert_eq!(
            remote("http://192.168.1.50:9090").url(),
            "http://192.168.1.50:9090/"
        );
        assert_eq!(
            remote("http://pf-host.local:8080/").url(),
            "http://pf-host.local:8080/"
        );
        assert_eq!(
            remote("http://192.168.1.50").url(),
            "http://192.168.1.50/",
            "a scheme you type means you want what a browser would do: port 80"
        );
        assert_eq!(remote("[fd12::1]:8080").url(), "http://[fd12::1]:8080/");
    }

    #[test]
    fn a_bare_address_with_port_80_typed_out_stays_on_port_80() {
        // The parser drops http's own port 80 from the address, so "no port" and "port 80 typed" look the same
        // unless the typed text is looked at: the first means the dashboard's 8080, the second means 80.
        for typed in [
            "192.168.1.50:80",
            "pf-host:80",
            "pf-host.local:80",
            "[fd12::1]:80",
        ] {
            assert_eq!(
                remote(typed).address.port_or_known_default(),
                Some(80),
                "{typed} was asked for on port 80"
            );
        }
        assert_eq!(
            remote("192.168.1.50").address.port_or_known_default(),
            Some(8080),
            "no port at all is still the dashboard's own"
        );
    }

    #[test]
    fn https_works_for_any_host() {
        assert_eq!(
            remote("https://lab.example.com").url(),
            "https://lab.example.com/"
        );
        assert_eq!(
            remote("https://lab.example.com:8443/").url(),
            "https://lab.example.com:8443/"
        );
        assert_eq!(remote("https://8.8.8.8").url(), "https://8.8.8.8/");
    }

    #[test]
    fn spaces_and_capitals_do_not_matter() {
        assert_eq!(
            remote("  HTTP://PF-Host.LOCAL:8080  ").url(),
            "http://pf-host.local:8080/"
        );
    }

    #[test]
    fn plain_http_is_for_this_network_only() {
        for fine in [
            "10.0.0.5",
            "172.16.0.1",
            "172.31.255.254",
            "192.168.0.1",
            "127.0.0.1",
            "169.254.1.1",
            "100.64.0.1",
            "100.127.255.255",
            "[::1]",
            "[fd12::1]",
            "[fe80::1]",
            "localhost",
            "pf-host",
            "pf-host.local",
        ] {
            assert!(
                parse_remote_address(fine).is_ok(),
                "{fine} is on this network"
            );
        }
        for public in [
            "8.8.8.8",
            "172.32.0.1",
            "100.128.0.1",
            "100.63.255.255",
            "192.169.0.1",
            "[2001:db8::1]",
            "lab.example.com",
            "pf-host.lan",
            "pf-host.tail1234.ts.net",
        ] {
            let why = refused(public);
            assert!(
                why.contains("https"),
                "{public}: the message points to https, got: {why}"
            );
            let secure = format!("https://{public}");
            assert!(parse_remote_address(&secure).is_ok(), "{secure}");
        }
    }

    #[test]
    fn things_that_are_not_a_dashboard_address_are_refused() {
        for bad in [
            "",
            "   ",
            "http://",
            "ftp://192.168.1.5",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "mailto:me@example.com",
            "http://user:pw@192.168.1.5:8080",
            "http://192.168.1.5:8080/admin",
            "http://192.168.1.5:8080/?a=1",
            "http://192.168.1.5:8080/#top",
            "http://192.168.1.5:99999",
            "http://192.168.1.5:0",
            "http://pf host:8080",
            "192.168.1.5 # the wall box",
            "http://192.168.1.5:8080 http://192.168.1.6:8080",
        ] {
            let why = refused(bad);
            assert!(!why.is_empty(), "{bad:?} has a reason");
        }
    }

    #[test]
    fn the_window_stays_on_the_computer_it_was_pointed_at() {
        let host = remote("http://192.168.1.50:8080");
        let ok = |s: &str| host.allows_navigation(&url::Url::parse(s).unwrap());
        assert!(ok("http://192.168.1.50:8080/"));
        assert!(ok("http://192.168.1.50:8080/phones?x=1#top"));
        assert!(!ok("http://192.168.1.51:8080/"), "another computer");
        assert!(!ok("http://192.168.1.50:8081/"), "another port");
        assert!(!ok("https://192.168.1.50:8080/"), "another scheme");
        assert!(
            !ok("http://192.168.1.50.evil.test:8080/"),
            "a look-alike host"
        );
        assert!(
            !ok("http://192.168.1.50:8080@evil.test/"),
            "an address that is really another host"
        );
        assert!(
            !ok("http://user:pw@192.168.1.50:8080/"),
            "credentials in the address"
        );
        assert!(!ok("file:///etc/passwd"));
        assert!(!ok("about:blank"));
        let secure = remote("https://lab.example.com");
        assert!(secure.allows_navigation(&url::Url::parse("https://lab.example.com/x").unwrap()));
        assert!(
            secure.allows_navigation(&url::Url::parse("https://lab.example.com:443/x").unwrap())
        );
        assert!(!secure.allows_navigation(&url::Url::parse("http://lab.example.com/x").unwrap()));
    }

    #[test]
    fn a_computer_is_named_the_way_a_person_would_say_it() {
        assert_eq!(remote("192.168.1.50").label(), "192.168.1.50:8080");
        assert_eq!(remote("pf-host.local:9090").label(), "pf-host.local:9090");
        assert_eq!(remote("https://lab.example.com").label(), "lab.example.com");
        assert_eq!(remote("[fd12::1]").label(), "[fd12::1]:8080");
    }

    // The file the person edits.

    fn setting(text: &str) -> AddressSetting {
        parse_address_file(text.as_bytes())
    }

    #[test]
    fn no_address_means_this_computer() {
        assert_eq!(setting(""), AddressSetting::ThisComputer);
        assert_eq!(setting("\n\n  \r\n"), AddressSetting::ThisComputer);
        assert_eq!(
            setting("# only a remark\n   # and another\n"),
            AddressSetting::ThisComputer
        );
        assert_eq!(
            setting(&address_file_template()),
            AddressSetting::ThisComputer,
            "the file the app creates changes nothing until an address is typed in it"
        );
    }

    #[test]
    fn one_address_among_the_remarks_is_the_dashboard_computer() {
        let text = "# which computer\n\n  192.168.1.50:8080  \n# end\n";
        assert_eq!(
            setting(text),
            AddressSetting::Other(remote("192.168.1.50:8080"))
        );
    }

    #[test]
    fn what_notepad_and_textedit_write_is_understood() {
        let mut with_bom = vec![0xEF, 0xBB, 0xBF];
        with_bom.extend_from_slice(b"# remark\r\n192.168.1.50\r\n");
        assert_eq!(
            parse_address_file(&with_bom),
            AddressSetting::Other(remote("192.168.1.50"))
        );
        let utf16: Vec<u8> = [0xFEFFu16]
            .into_iter()
            .chain("# remark\r\npf-host.local\r\n".encode_utf16())
            .flat_map(|unit| unit.to_le_bytes())
            .collect();
        assert_eq!(
            parse_address_file(&utf16),
            AddressSetting::Other(remote("pf-host.local"))
        );
        let utf16_be: Vec<u8> = [0xFEFFu16]
            .into_iter()
            .chain("pf-host.local".encode_utf16())
            .flat_map(|unit| unit.to_be_bytes())
            .collect();
        assert_eq!(
            parse_address_file(&utf16_be),
            AddressSetting::Other(remote("pf-host.local"))
        );
    }

    #[test]
    fn a_file_that_cannot_be_read_says_so_and_never_means_this_computer() {
        assert!(matches!(
            parse_address_file(&[0xFF, 0x00, 0xC3, 0x28]),
            AddressSetting::Invalid { .. }
        ));
        assert!(
            matches!(
                parse_address_file(&[0xFF, 0xFE, 0x41]),
                AddressSetting::Invalid { .. }
            ),
            "half a UTF-16 unit"
        );
    }

    #[test]
    fn a_bad_address_in_the_file_is_reported_with_what_was_typed() {
        let AddressSetting::Invalid { entered, reason } =
            setting("# remark\nhttp://8.8.8.8:8080\n")
        else {
            panic!("a public address over plain http is refused");
        };
        assert_eq!(entered, "http://8.8.8.8:8080");
        assert!(reason.contains("https"), "{reason}");
    }

    #[test]
    fn two_addresses_are_not_guessed_between() {
        let AddressSetting::Invalid { reason, .. } = setting("192.168.1.50\n192.168.1.51\n") else {
            panic!("two addresses");
        };
        assert!(
            reason.contains('#'),
            "it says how to leave one out: {reason}"
        );
    }

    // The dashboard's answer.

    /// A one-shot server that keeps what it was asked.
    fn serve_and_keep(reply: &'static str) -> (u16, std::sync::mpsc::Receiver<String>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let (sent, kept) = std::sync::mpsc::channel();
        thread::spawn(move || {
            if let Ok((mut s, _)) = listener.accept() {
                let mut buf = [0u8; 1024];
                let got = s.read(&mut buf).unwrap_or(0);
                let _ = sent.send(String::from_utf8_lossy(&buf[..got]).to_string());
                let _ = s.write_all(reply.as_bytes());
                thread::sleep(Duration::from_millis(50));
            }
        });
        (port, kept)
    }

    #[test]
    fn another_computers_dashboard_that_answers_200_is_running() {
        let (port, kept) = serve_and_keep("HTTP/1.1 200 OK\r\n\r\n{}");
        let host = remote(&format!("http://127.0.0.1:{port}"));
        assert!(remote_answers(&host, Duration::from_secs(2)));
        let asked = kept.recv_timeout(Duration::from_secs(2)).unwrap();
        assert!(
            asked.starts_with("GET /api/session HTTP/1.0\r\n"),
            "{asked}"
        );
        assert!(
            asked.contains(&format!("Host: 127.0.0.1:{port}\r\n")),
            "{asked}"
        );
    }

    #[test]
    fn another_computers_dashboard_that_does_not_answer_is_not_running() {
        let (port, _kept) = serve_and_keep("HTTP/1.1 500 Internal Server Error\r\n\r\n");
        assert!(!remote_answers(
            &remote(&format!("http://127.0.0.1:{port}")),
            Duration::from_secs(2)
        ));
        let closed = TcpListener::bind("127.0.0.1:0")
            .unwrap()
            .local_addr()
            .unwrap()
            .port();
        assert!(!remote_answers(
            &remote(&format!("http://127.0.0.1:{closed}")),
            Duration::from_millis(300)
        ));
        let started = std::time::Instant::now();
        assert!(
            !remote_answers(
                &remote("http://no-such-computer.local:1"),
                Duration::from_millis(300)
            ),
            "a name that does not exist"
        );
        assert!(
            started.elapsed() < Duration::from_secs(5),
            "it gives up in good time"
        );
    }

    #[test]
    fn an_https_dashboard_is_only_checked_for_an_open_port() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        assert!(remote_answers(
            &remote(&format!("https://127.0.0.1:{port}")),
            Duration::from_secs(2)
        ));
        drop(listener);
        assert!(!remote_answers(
            &remote(&format!("https://127.0.0.1:{port}")),
            Duration::from_millis(300)
        ));
    }

    // What the tray shows and where the window goes.

    #[test]
    fn this_computer_is_shown_as_before() {
        for state in [
            DashboardState::NotSetUp,
            DashboardState::Stopped { port: 8080 },
            DashboardState::Running { port: 9001 },
        ] {
            assert_eq!(Place::Here(state).menu_model(), menu_model(state));
        }
    }

    #[test]
    fn another_computers_dashboard_is_named_and_cannot_be_restarted_from_here() {
        let host = remote("192.168.1.50");
        let up = Place::There {
            host: host.clone(),
            up: true,
        }
        .menu_model();
        assert!(
            up.status.contains("192.168.1.50:8080") && up.status.contains("running"),
            "{}",
            up.status
        );
        assert!(up.can_open && up.full_screen_enabled && up.icon == Icon::Running);
        assert!(
            !up.can_restart,
            "restarting is done on the computer that runs it"
        );
        let down = Place::There { host, up: false }.menu_model();
        assert!(
            down.status.contains("192.168.1.50:8080") && down.status.contains("reach"),
            "{}",
            down.status
        );
        assert!(
            !down.can_open
                && !down.full_screen_enabled
                && !down.can_restart
                && down.icon == Icon::Down
        );
        assert!(
            up.setup_title.contains("this computer") && down.setup_title.contains("this computer"),
            "the setup row says it is about this computer, not the one on the wall"
        );
    }

    #[test]
    fn an_address_that_cannot_be_used_is_shown_in_the_menu_and_opens_nothing() {
        let place = Place::Unusable {
            reason: "http://8.8.8.8 needs https".into(),
        };
        let model = place.menu_model();
        assert!(model.status.contains("can't be used"), "{}", model.status);
        assert!(
            model.status.len() < 50,
            "a menu line is short: {}",
            model.status
        );
        assert!(
            !model.can_open
                && !model.can_restart
                && !model.full_screen_enabled
                && model.icon == Icon::Down
        );
        assert!(!place.is_up() && place.target().is_none());
    }

    #[test]
    fn the_window_goes_where_the_place_says() {
        let here = Place::Here(DashboardState::Running { port: 9001 });
        assert!(here.is_up());
        assert_eq!(here.target(), Some(Target::Here { port: 9001 }));
        assert_eq!(
            Place::Here(DashboardState::NotSetUp).target(),
            Some(Target::Here { port: DEFAULT_PORT })
        );
        assert!(!Place::Here(DashboardState::Stopped { port: 9001 }).is_up());
        let there = Place::There {
            host: remote("192.168.1.50:9090"),
            up: true,
        };
        assert!(there.is_up());
        assert_eq!(
            there.target(),
            Some(Target::There(remote("192.168.1.50:9090")))
        );
        assert!(!Place::There {
            host: remote("192.168.1.50"),
            up: false
        }
        .is_up());
    }

    #[test]
    fn a_target_has_an_address_a_rule_and_a_title() {
        let here = Target::Here { port: 8123 };
        assert_eq!(here.url(), "http://localhost:8123/");
        assert!(here.allows(&url::Url::parse("http://localhost:8123/x").unwrap()));
        assert!(!here.allows(&url::Url::parse("http://192.168.1.50:8123/").unwrap()));
        assert_eq!(here.window_title(), "PhoneBotFarm");
        let there = Target::There(remote("192.168.1.50"));
        assert_eq!(there.url(), "http://192.168.1.50:8080/");
        assert!(there.allows(&url::Url::parse("http://192.168.1.50:8080/x").unwrap()));
        assert!(!there.allows(&url::Url::parse("http://localhost:8080/").unwrap()));
        assert_eq!(there.window_title(), "PhoneBotFarm - 192.168.1.50:8080");
    }

    #[test]
    fn the_file_the_app_creates_explains_itself() {
        let text = address_file_template();
        assert!(text.lines().any(|line| line.starts_with('#')));
        assert!(text.contains("192.168.1.50:8080"), "an example");
        assert!(text.contains("https"), "says when https is needed");
        assert!(!text
            .lines()
            .any(|line| !line.trim().is_empty() && !line.trim_start().starts_with('#')));
    }
}
