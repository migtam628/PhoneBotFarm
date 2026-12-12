fn main() {
    println!("cargo:rerun-if-env-changed=PF_INSTALLER_URL");
    tauri_build::build()
}
