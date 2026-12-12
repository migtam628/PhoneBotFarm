// A release build on Windows is a window app, not a console app.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    phonebotfarm_desktop::run()
}
