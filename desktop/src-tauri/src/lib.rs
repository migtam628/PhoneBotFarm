//! PhoneBotFarm desktop app: a tray icon that shows whether the lab dashboard is running, and a window that shows it.
//! The dashboard itself keeps running as a boot service whether or not this app is open; the app only looks at it.
//! The window is a plain web view of the dashboard: it has no access to this app's commands, and it may only show
//! the dashboard's own address: on this computer, or on the one other computer named in the address file.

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
    /// Which dashboard is being watched (this computer's or another one's) and what was found there.
    place: Mutex<pf::Place>,
    /// Where the window belongs. It keeps its last value while the address file can't be used.
    target: Mutex<pf::Target>,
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

/// The file that says which computer's dashboard to show: the app's own settings folder. A person edits it.
fn address_file_path(app: &AppHandle) -> Option<std::path::PathBuf> {
    app.path()
        .app_config_dir()
        .ok()
        .map(|dir| dir.join("dashboard-address.txt"))
}

/// Reads the address file, then looks at the dashboard it names (or this computer's, when it names none).
fn read_place(app: &AppHandle) -> pf::Place {
    let setting = match address_file_path(app).map(std::fs::read) {
        None => pf::AddressSetting::ThisComputer,
        Some(Ok(bytes)) => pf::parse_address_file(&bytes),
        Some(Err(error)) if error.kind() == std::io::ErrorKind::NotFound => {
            pf::AddressSetting::ThisComputer
        }
        Some(Err(error)) => pf::AddressSetting::Invalid {
            entered: String::new(),
            reason: format!("The address file can't be read: {error}"),
        },
    };
    match setting {
        pf::AddressSetting::ThisComputer => pf::Place::Here(read_state()),
        pf::AddressSetting::Other(host) => {
            let up = pf::remote_answers(&host, Duration::from_secs(2));
            pf::Place::There { host, up }
        }
        pf::AddressSetting::Invalid { reason, .. } => pf::Place::Unusable { reason },
    }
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

fn apply(app: &AppHandle, rows: &Rows, tray: &TrayIcon<Wry>, place: &pf::Place) {
    let model = place.menu_model();
    // restarting and updating are done with macOS tools (osascript, Terminal) or Windows ones (PowerShell)
    let can_manage = cfg!(any(target_os = "macos", target_os = "windows"));
    let _ = rows.status.set_text(&model.status);
    let _ = rows.open.set_enabled(model.can_open);
    let _ = rows.full_screen.set_enabled(model.full_screen_enabled);
    label_full_screen(app, rows);
    let _ = rows.restart.set_enabled(model.can_restart && can_manage);
    let _ = rows.setup.set_enabled(can_manage);
    let _ = rows.setup.set_text(model.setup_title);
    // the log is this computer's; another computer's dashboard keeps its own
    let here = matches!(place, pf::Place::Here(_));
    let _ = rows
        .log
        .set_enabled(here && log_path().is_some_and(|path| std::path::Path::new(&path).exists()));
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
/// the installer was run again with another port, or the address file was changed. Does nothing when there is no
/// window or it is already right. `up` is whether the dashboard answers just now.
///
/// A window sent somewhere else starts a new page of its own: what the old computer's page said ("loaded") must not
/// stand for the new one, or a load that fails on the new computer would never be tried again.
fn follow_target(app: &AppHandle, shared: &Shared, target: &pf::Target, up: bool) {
    let Some(window) = app.get_webview_window("dashboard") else {
        return;
    };
    let right_place = window.url().map(|now| target.allows(&now)).unwrap_or(false);
    if !right_place {
        if let Ok(address) = target.url().parse::<tauri::Url>() {
            *shared.page.lock().unwrap() = Some(pf::PageLoad::opened(shared.now(), up));
            let _ = window.set_title(&target.window_title());
            let _ = window.navigate(address);
        }
    }
}

/// Loads the dashboard into the open window again, whatever the window thinks it is showing. A page that could not be
/// reached leaves the window blank and nothing else will ever ask it to load again.
fn load_again(app: &AppHandle, target: &pf::Target) {
    let Some(window) = app.get_webview_window("dashboard") else {
        return;
    };
    if let Ok(address) = target.url().parse::<tauri::Url>() {
        let _ = window.navigate(address);
    }
}

fn open_dashboard(app: &AppHandle, shared: &Arc<Shared>, target: pf::Target, full_screen: bool) {
    if let Some(window) = app.get_webview_window("dashboard") {
        // A window whose page never loaded (the dashboard was restarting when it opened) tries again when it is asked
        // for; a window that works is only brought forward. The check of the dashboard is off the menu's thread.
        let app = app.clone();
        let shared = shared.clone();
        std::thread::spawn(move || {
            let up = target.answers(Duration::from_secs(2));
            let again = shared
                .page
                .lock()
                .unwrap()
                .as_mut()
                .is_some_and(|page| page.reopen(up, shared.now()));
            if again {
                load_again(&app, &target);
            } else {
                follow_target(&app, &shared, &target, up);
            }
        });
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
        return;
    }
    let Ok(address) = target.url().parse::<tauri::Url>() else {
        return;
    };
    // Built off the menu's thread: creating a window from inside an event handler can stall on Windows.
    let app = app.clone();
    let shared = shared.clone();
    tauri::async_runtime::spawn(async move {
        let for_navigation = shared.clone();
        let for_load = shared.clone();
        // Whether the dashboard answers as the window starts loading decides whether its "finished" can be believed.
        let title = target.window_title();
        let up =
            tauri::async_runtime::spawn_blocking(move || target.answers(Duration::from_secs(2)))
                .await
                .unwrap_or(false);
        *shared.page.lock().unwrap() = Some(pf::PageLoad::opened(shared.now(), up));
        let built = tauri::WebviewWindowBuilder::new(
            &app,
            "dashboard",
            tauri::WebviewUrl::External(address),
        )
        .title(title)
        .inner_size(1360.0, 860.0)
        .min_inner_size(480.0, 600.0)
        .fullscreen(full_screen)
        // The dashboard's own address, wherever it is now (not where it was when the window opened).
        .on_navigation(move |to| for_navigation.target.lock().unwrap().allows(to))
        // The page only counts as loaded once it says so (macOS says nothing at all when the dashboard could not be
        // reached; Windows says "finished" for the error page too, so PageLoad believes it only if the dashboard
        // answered both when the load began and when it finished).
        .on_page_load(move |_window, payload| {
            if !matches!(payload.event(), tauri::webview::PageLoadEvent::Finished) {
                return;
            }
            let target = for_load.target.lock().unwrap().clone();
            if !target.allows(payload.url()) {
                return;
            }
            let for_load = for_load.clone();
            std::thread::spawn(move || {
                let up = target.answers(Duration::from_secs(2));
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
fn toggle_full_screen(app: &AppHandle, shared: &Arc<Shared>, target: pf::Target) {
    if let Some(window) = app.get_webview_window("dashboard") {
        let on = window.is_fullscreen().unwrap_or(false);
        // The menu offers full screen only while the dashboard answers.
        follow_target(app, shared, &target, true);
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_fullscreen(!on);
        let _ = window.set_focus();
        return;
    }
    open_dashboard(app, shared, target, true);
}

/// Opens the address file in the person's text editor, making it first (all remarks) when there is none. When the file
/// holds an address the app can't use, the reason is shown first: the menu line is too short for it.
fn open_address_file(app: &AppHandle, shared: &Arc<Shared>) {
    let reason = match &*shared.place.lock().unwrap() {
        pf::Place::Unusable { reason } => Some(reason.clone()),
        _ => None,
    };
    let app = app.clone();
    std::thread::spawn(move || {
        if let Some(reason) = reason {
            alert(&app, "The dashboard address can't be used", &reason);
        }
        let Some(path) = address_file_path(&app) else {
            alert(&app, "Couldn't find the settings folder", "");
            return;
        };
        if !path.exists() {
            let made = path
                .parent()
                .map_or(Ok(()), std::fs::create_dir_all)
                .and_then(|_| std::fs::write(&path, pf::address_file_template()));
            if let Err(error) = made {
                alert(&app, "Couldn't make the address file", &error.to_string());
                return;
            }
        }
        if let Err(error) = app
            .opener()
            .open_path(path.to_string_lossy().to_string(), None::<&str>)
        {
            alert(&app, "Couldn't open the address file", &error.to_string());
        }
    });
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
        place: Mutex::new(pf::Place::Here(pf::DashboardState::NotSetUp)),
        target: Mutex::new(pf::Target::Here {
            port: pf::DEFAULT_PORT,
        }),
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
            let address =
                MenuItem::with_id(app, "address", "Dashboard computer…", true, None::<&str>)?;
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
                    &address,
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
                        let place = on_click.place.lock().unwrap().clone();
                        if let (true, Some(target)) = (place.is_up(), place.target()) {
                            open_dashboard(app, &on_click, target, false);
                        }
                    }
                    "fullscreen" => {
                        let place = on_click.place.lock().unwrap().clone();
                        if let (true, Some(target)) = (place.is_up(), place.target()) {
                            toggle_full_screen(app, &on_click, target);
                            label_full_screen(app, &rows_for_menu);
                        }
                    }
                    "address" => open_address_file(app, &on_click),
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
                let place = read_place(&handle);
                // The window's rules change before anything is shown, so a page can't slip through the old ones.
                if let Some(target) = place.target() {
                    *watcher.target.lock().unwrap() = target;
                }
                *watcher.place.lock().unwrap() = place.clone();
                apply(&handle, &rows, &tray, &place);
                let target = watcher.target.lock().unwrap().clone();
                let up = place.is_up();
                if up {
                    follow_target(&handle, &watcher, &target, true);
                }
                // An open window whose page never loaded is loaded again while the dashboard answers: when it
                // comes back after a restart, and every so often after that, a few times.
                if handle.get_webview_window("dashboard").is_some() {
                    let again = watcher
                        .page
                        .lock()
                        .unwrap()
                        .as_mut()
                        .is_some_and(|page| page.watch(up, watcher.now()));
                    if again && up {
                        load_again(&handle, &target);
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
