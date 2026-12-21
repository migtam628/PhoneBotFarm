//! PhoneBotFarm desktop app: a tray icon that shows whether the lab dashboard is running, and a window that shows it.
//! The dashboard itself keeps running as a boot service whether or not this app is open; the app only looks at it.
//! The window is a plain web view of the dashboard: it has no access to this app's commands, and it may only show
//! the dashboard's own address.

use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use phonebotfarm_core as pf;
use tauri::image::Image;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{TrayIcon, TrayIconBuilder};
use tauri::{AppHandle, Manager, RunEvent, Wry};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};
use tauri_plugin_opener::OpenerExt;

// The macOS pictures are black on transparent, which macOS tints to suit the menu bar. A Windows taskbar is dark or
// light and does no tinting, so Windows gets pictures in a colour that shows on both.
#[cfg(not(target_os = "windows"))]
const TRAY_RUNNING: &[u8] = include_bytes!("../icons/tray-running.png");
#[cfg(not(target_os = "windows"))]
const TRAY_DOWN: &[u8] = include_bytes!("../icons/tray-down.png");
#[cfg(target_os = "windows")]
const TRAY_RUNNING: &[u8] = include_bytes!("../icons/tray-running-win.png");
#[cfg(target_os = "windows")]
const TRAY_DOWN: &[u8] = include_bytes!("../icons/tray-down-win.png");
#[cfg(target_os = "macos")]
const INSTALLER_URL: &str = match option_env!("PF_INSTALLER_URL") {
    Some(url) => url,
    None => pf::DEFAULT_INSTALLER_URL,
};
#[cfg(target_os = "windows")]
const INSTALLER_URL: &str = match option_env!("PF_WINDOWS_INSTALLER_URL") {
    Some(url) => url,
    None => pf::DEFAULT_WINDOWS_INSTALLER_URL,
};
const POLL_EVERY: Duration = Duration::from_secs(5);

struct Rows {
    status: MenuItem<Wry>,
    open: MenuItem<Wry>,
    full_screen: MenuItem<Wry>,
    restart: MenuItem<Wry>,
    log: MenuItem<Wry>,
    setup: MenuItem<Wry>,
}

struct Shared {
    state: Mutex<pf::DashboardState>,
    /// Whether the page in the open dashboard window has loaded, and when to load it again if it has not.
    page: Mutex<Option<pf::PageLoad>>,
    /// Where the page's waiting times are measured from.
    started: Instant,
}

impl Shared {
    fn now(&self) -> Duration {
        self.started.elapsed()
    }
}

/// Reads the installer's definition of the dashboard service and asks the dashboard if it is up.
fn read_state() -> pf::DashboardState {
    #[cfg(target_os = "macos")]
    let (installed, port) = match std::fs::read(pf::LAUNCHD_PLIST_PATH) {
        Ok(data) => (
            true,
            pf::port_from_launchd_plist(&data).unwrap_or(pf::DEFAULT_PORT),
        ),
        Err(_) => (false, pf::DEFAULT_PORT),
    };
    // On Windows the installer's launcher script (the one the scheduled task runs) holds the port.
    #[cfg(target_os = "windows")]
    let (installed, port) = match std::env::var("ProgramFiles")
        .ok()
        .map(|dir| pf::windows_launcher_path(&dir))
        .and_then(|path| std::fs::read_to_string(path).ok())
    {
        Some(text) => (
            true,
            pf::port_from_launcher_cmd(&text).unwrap_or(pf::DEFAULT_PORT),
        ),
        None => (false, pf::DEFAULT_PORT),
    };
    // Other systems have no installer definition to read yet, so they look at the default port.
    #[cfg(not(any(target_os = "macos", target_os = "windows")))]
    let (installed, port) = (true, pf::DEFAULT_PORT);
    pf::classify(
        installed,
        port,
        pf::dashboard_answers(port, Duration::from_secs(2)),
    )
}

/// Where the dashboard's output goes on this computer.
fn log_path() -> Option<String> {
    #[cfg(target_os = "windows")]
    return std::env::var("ProgramData")
        .ok()
        .map(|dir| pf::windows_log_path(&dir));
    #[cfg(not(target_os = "windows"))]
    return Some(pf::DASHBOARD_LOG_PATH.to_string());
}

fn apply(app: &AppHandle, rows: &Rows, tray: &TrayIcon<Wry>, state: pf::DashboardState) {
    let model = pf::menu_model(state);
    // restarting and updating are done with macOS tools (osascript, Terminal) or Windows ones (PowerShell)
    let can_manage = cfg!(any(target_os = "macos", target_os = "windows"));
    let _ = rows.status.set_text(&model.status);
    let _ = rows.open.set_enabled(model.can_open);
    let _ = rows.full_screen.set_enabled(model.full_screen_enabled);
    label_full_screen(app, rows);
    let _ = rows.restart.set_enabled(model.can_restart && can_manage);
    let _ = rows.setup.set_enabled(can_manage);
    let _ = rows.setup.set_text(model.setup_title);
    let _ = rows
        .log
        .set_enabled(log_path().is_some_and(|path| std::path::Path::new(&path).exists()));
    let bytes = if model.icon == pf::Icon::Running {
        TRAY_RUNNING
    } else {
        TRAY_DOWN
    };
    if let Ok(image) = Image::from_bytes(bytes) {
        let _ = tray.set_icon_templated(Some(image));
    }
}

/// Names the row for what it will do: the window may have been put in or out of full screen by its own green button.
fn label_full_screen(app: &AppHandle, rows: &Rows) {
    let on = app
        .get_webview_window("dashboard")
        .and_then(|window| window.is_fullscreen().ok())
        .unwrap_or(false);
    let _ = rows.full_screen.set_text(if on {
        "Exit full screen"
    } else {
        "Full screen"
    });
}

fn alert(app: &AppHandle, title: &str, detail: &str) {
    app.dialog()
        .message(detail)
        .title(title)
        .kind(MessageDialogKind::Error)
        .blocking_show();
}

/// Moves an open dashboard window to the dashboard's current address when it is somewhere else, for example after
/// the installer was run again with another port. Does nothing when there is no window or it is already right.
fn follow_port(app: &AppHandle, port: u16) {
    let Some(window) = app.get_webview_window("dashboard") else {
        return;
    };
    let right_place = window
        .url()
        .map(|now| pf::allows_navigation(&now, port))
        .unwrap_or(false);
    if !right_place {
        if let Ok(address) = pf::dashboard_url(port).parse::<tauri::Url>() {
            let _ = window.navigate(address);
        }
    }
}

/// Loads the dashboard into the open window again, whatever the window thinks it is showing. A page that could not be
/// reached leaves the window blank and nothing else will ever ask it to load again.
fn load_again(app: &AppHandle, port: u16) {
    let Some(window) = app.get_webview_window("dashboard") else {
        return;
    };
    if let Ok(address) = pf::dashboard_url(port).parse::<tauri::Url>() {
        let _ = window.navigate(address);
    }
}

fn open_dashboard(app: &AppHandle, shared: &Arc<Shared>, port: u16, full_screen: bool) {
    if let Some(window) = app.get_webview_window("dashboard") {
        // A window whose page never loaded (the dashboard was restarting when it opened) tries again when it is asked
        // for; a window that works is only brought forward. The check of the dashboard is off the menu's thread.
        let app = app.clone();
        let shared = shared.clone();
        std::thread::spawn(move || {
            let up = pf::dashboard_answers(port, Duration::from_secs(2));
            let again = shared
                .page
                .lock()
                .unwrap()
                .as_mut()
                .is_some_and(|page| page.reopen(up, shared.now()));
            if again {
                load_again(&app, port);
            } else {
                follow_port(&app, port);
            }
        });
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
        return;
    }
    let Ok(address) = pf::dashboard_url(port).parse::<tauri::Url>() else {
        return;
    };
    // Built off the menu's thread: creating a window from inside an event handler can stall on Windows.
    let app = app.clone();
    let shared = shared.clone();
    tauri::async_runtime::spawn(async move {
        let for_navigation = shared.clone();
        let for_load = shared.clone();
        // Whether the dashboard answers as the window starts loading decides whether its "finished" can be believed.
        let up = tauri::async_runtime::spawn_blocking(move || {
            pf::dashboard_answers(port, Duration::from_secs(2))
        })
        .await
        .unwrap_or(false);
        *shared.page.lock().unwrap() = Some(pf::PageLoad::opened(shared.now(), up));
        let built = tauri::WebviewWindowBuilder::new(
            &app,
            "dashboard",
            tauri::WebviewUrl::External(address),
        )
        .title("PhoneBotFarm")
        .inner_size(1360.0, 860.0)
        .min_inner_size(480.0, 600.0)
        .fullscreen(full_screen)
        // The dashboard's own address, on whatever port it is on now (not the port it had when the window opened).
        .on_navigation(move |to| {
            pf::allows_navigation(to, for_navigation.state.lock().unwrap().port())
        })
        // The page only counts as loaded once it says so (macOS says nothing at all when the dashboard could not be
        // reached; Windows says "finished" for the error page too, so PageLoad believes it only if the dashboard
        // answered both when the load began and when it finished).
        .on_page_load(move |_window, payload| {
            if !matches!(payload.event(), tauri::webview::PageLoadEvent::Finished) {
                return;
            }
            let port = for_load.state.lock().unwrap().port();
            if !pf::allows_navigation(payload.url(), port) {
                return;
            }
            let for_load = for_load.clone();
            std::thread::spawn(move || {
                let up = pf::dashboard_answers(port, Duration::from_secs(2));
                if let Some(page) = for_load.page.lock().unwrap().as_mut() {
                    page.finished(up);
                }
            });
        })
        .build();
        match built {
            Ok(window) => {
                let _ = window.set_focus();
            }
            Err(error) => alert(&app, "The dashboard window didn't open", &error.to_string()),
        }
    });
}

/// Switches the dashboard window into or out of full screen, opening it in full screen when it is closed. The page
/// notices the window filling the screen and turns on its full-screen layout by itself (it cannot call this app).
fn toggle_full_screen(app: &AppHandle, shared: &Arc<Shared>, port: u16) {
    if let Some(window) = app.get_webview_window("dashboard") {
        let on = window.is_fullscreen().unwrap_or(false);
        follow_port(app, port);
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_fullscreen(!on);
        let _ = window.set_focus();
        return;
    }
    open_dashboard(app, shared, port, true);
}

#[cfg(target_os = "macos")]
fn restart_dashboard(app: AppHandle) {
    std::thread::spawn(move || {
        match std::process::Command::new("/usr/bin/osascript")
            .arg("-e")
            .arg(pf::restart_applescript())
            .output()
        {
            Ok(done) if done.status.success() => {}
            Ok(done) => {
                let text = String::from_utf8_lossy(&done.stderr).to_string();
                // Cancelling the password dialog is not an error worth a message.
                if !text.contains("User canceled") {
                    alert(&app, "The dashboard didn't restart", &text);
                }
            }
            Err(error) => alert(&app, "The dashboard didn't restart", &error.to_string()),
        }
    });
}

/// Runs the one-line installer in Terminal, where it can show its progress and ask for the Mac password.
#[cfg(target_os = "macos")]
fn set_up_or_update(app: &AppHandle) {
    use std::os::unix::fs::PermissionsExt;
    let file = std::env::temp_dir().join("PhoneBotFarm-setup.command");
    let result = std::fs::write(&file, pf::update_command_file(INSTALLER_URL))
        .and_then(|_| std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o755)))
        .and_then(|_| {
            std::process::Command::new("/usr/bin/open")
                .arg(&file)
                .spawn()
                .map(|_| ())
        });
    if let Err(error) = result {
        alert(app, "Couldn't start the setup", &error.to_string());
    }
}

/// Runs a script as administrator through PowerShell. Windows asks for permission in its own prompt, as macOS asks for
/// the password; saying no is not an error.
#[cfg(target_os = "windows")]
fn run_as_administrator(
    app: AppHandle,
    script: String,
    window: pf::ElevatedWindow,
    failed: &'static str,
) {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    std::thread::spawn(move || {
        let shell = std::env::var("SystemRoot")
            .map(|root| format!(r"{root}\System32\WindowsPowerShell\v1.0\powershell.exe"))
            .unwrap_or_else(|_| "powershell.exe".into());
        let outcome = std::process::Command::new(shell)
            .args(["-NoProfile", "-NonInteractive", "-Command"])
            .arg(pf::elevated_powershell(&script, window))
            .creation_flags(CREATE_NO_WINDOW)
            .output();
        match outcome {
            Ok(done) if done.status.success() => {}
            Ok(done) => {
                let text = String::from_utf8_lossy(&done.stderr).to_string();
                if !pf::permission_prompt_was_cancelled(&text) {
                    alert(&app, failed, &text);
                }
            }
            Err(error) => alert(&app, failed, &error.to_string()),
        }
    });
}

#[cfg(target_os = "windows")]
fn restart_dashboard(app: AppHandle) {
    run_as_administrator(
        app,
        pf::windows_restart_script(),
        pf::ElevatedWindow::Hidden,
        "The dashboard didn't restart",
    );
}

/// Runs the one-line installer in an administrator PowerShell window, where it can show its progress.
#[cfg(target_os = "windows")]
fn set_up_or_update(app: &AppHandle) {
    run_as_administrator(
        app.clone(),
        pf::windows_update_script(INSTALLER_URL),
        pf::ElevatedWindow::Shown,
        "Couldn't start the setup",
    );
}

pub fn run() {
    let shared = Arc::new(Shared {
        state: Mutex::new(pf::DashboardState::NotSetUp),
        page: Mutex::new(None),
        started: Instant::now(),
    });
    let for_setup = shared.clone();

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_dialog::init())
        .setup(move |app| {
            // No Dock icon: this is a menu-bar app, like the dashboard service it watches.
            #[cfg(target_os = "macos")]
            app.set_activation_policy(tauri::ActivationPolicy::Accessory);

            let start = pf::menu_model(pf::DashboardState::NotSetUp);
            let rows = Arc::new(Rows {
                status: MenuItem::with_id(app, "status", "Checking…", false, None::<&str>)?,
                open: MenuItem::with_id(app, "open", "Open dashboard", false, Some("CmdOrCtrl+O"))?,
                full_screen: MenuItem::with_id(
                    app,
                    "fullscreen",
                    "Full screen",
                    false,
                    None::<&str>,
                )?,
                restart: MenuItem::with_id(
                    app,
                    "restart",
                    "Restart dashboard…",
                    false,
                    None::<&str>,
                )?,
                log: MenuItem::with_id(app, "log", "Show log", false, None::<&str>)?,
                setup: MenuItem::with_id(app, "setup", start.setup_title, false, None::<&str>)?,
            });
            let quit =
                MenuItem::with_id(app, "quit", "Quit PhoneBotFarm", true, Some("CmdOrCtrl+Q"))?;
            let menu = Menu::with_items(
                app,
                &[
                    &rows.status,
                    &rows.open,
                    &rows.full_screen,
                    &PredefinedMenuItem::separator(app)?,
                    &rows.restart,
                    &rows.log,
                    &PredefinedMenuItem::separator(app)?,
                    &rows.setup,
                    &PredefinedMenuItem::separator(app)?,
                    &quit,
                ],
            )?;

            let on_click = for_setup.clone();
            let handle = app.handle().clone();
            let rows_for_menu = rows.clone();
            let tray = TrayIconBuilder::with_id("main")
                .icon_templated(Image::from_bytes(TRAY_DOWN)?)
                .tooltip("PhoneBotFarm")
                .menu(&menu)
                .show_menu_on_left_click(true)
                .on_menu_event(move |app, event| match event.id().as_ref() {
                    "open" => {
                        let state = *on_click.state.lock().unwrap();
                        if let pf::DashboardState::Running { port } = state {
                            open_dashboard(app, &on_click, port, false);
                        }
                    }
                    "fullscreen" => {
                        let state = *on_click.state.lock().unwrap();
                        if let pf::DashboardState::Running { port } = state {
                            toggle_full_screen(app, &on_click, port);
                            label_full_screen(app, &rows_for_menu);
                        }
                    }
                    #[cfg(any(target_os = "macos", target_os = "windows"))]
                    "restart" => restart_dashboard(app.clone()),
                    "log" => {
                        if let Some(path) = log_path() {
                            let _ = app.opener().open_path(path, None::<&str>);
                        }
                    }
                    #[cfg(any(target_os = "macos", target_os = "windows"))]
                    "setup" => set_up_or_update(app),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .build(app)?;

            // Watch the dashboard: every few seconds, read its definition, ask it if it is up, update the menu.
            let watcher = shared.clone();
            std::thread::spawn(move || loop {
                let state = read_state();
                *watcher.state.lock().unwrap() = state;
                apply(&handle, &rows, &tray, state);
                if let pf::DashboardState::Running { port } = state {
                    follow_port(&handle, port);
                }
                // An open window whose page never loaded is loaded again while the dashboard answers: when it
                // comes back after a restart, and every so often after that, a few times.
                if handle.get_webview_window("dashboard").is_some() {
                    let up = matches!(state, pf::DashboardState::Running { .. });
                    let again = watcher
                        .page
                        .lock()
                        .unwrap()
                        .as_mut()
                        .is_some_and(|page| page.watch(up, watcher.now()));
                    if let (true, pf::DashboardState::Running { port }) = (again, state) {
                        load_again(&handle, port);
                    }
                }
                std::thread::sleep(POLL_EVERY);
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("PhoneBotFarm couldn't start");

    app.run(|_app, event| {
        // Closing the window must not quit a menu-bar app.
        if let RunEvent::ExitRequested { api, code, .. } = event {
            if code.is_none() {
                api.prevent_exit();
            }
        }
    });
}
