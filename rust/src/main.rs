use std::env;
use std::fs;
use std::io::{self, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};

const VERSION: &str = env!("CARGO_PKG_VERSION");
const REPO: &str = "BEGY02300/adb-toolkit";

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() > 1 {
        match args[1].as_str() {
            "--version" | "-V" => { println!("ADB Toolkit (Rust) v{}", VERSION); return; }
            "--help" | "-h" => { print_help(); return; }
            "--self-update" => { if let Err(e) = self_update() { eprintln!("Erreur mise à jour: {e}"); std::process::exit(1); } return; }
            "--list-devices" => { adb(&["devices", "-l"]); return; }
            "--info" => { device_info(); return; }
            "--screenshot" => { screenshot(); return; }
            "--backup" => { let t = args.get(2).map(|s| s.as_str()).unwrap_or("dcim"); backup(t); return; }
            _ => { eprintln!("Option inconnue: {} (voir --help)", args[1]); std::process::exit(1); }
        }
    }
    interactive_menu();
}

fn print_help() {
    println!("ADB Toolkit (Rust) v{}", VERSION);
    println!("Usage: adb-toolkit [--help|--version|--self-update|--list-devices|--info|--screenshot|--backup <dcim|downloads|whatsapp>]");
    println!();
    println!("  --self-update   Télécharge et installe la dernière version depuis GitHub Releases");
    println!("  --list-devices  Liste les appareils ADB");
    println!("  --info          Infos appareil");
    println!("  --screenshot    Capture d'écran");
    println!("  --backup TYPE   Sauvegarde rapide (dcim/downloads/whatsapp)");
}

fn adb(args: &[&str]) -> i32 {
    let status = Command::new("adb").args(args).status();
    match status {
        Ok(s) => s.code().unwrap_or(1),
        Err(e) => { eprintln!("Impossible d'exécuter adb: {e}"); 127 }
    }
}

fn adb_output(args: &[&str]) -> String {
    let out = Command::new("adb").args(args).output();
    match out {
        Ok(o) => String::from_utf8_lossy(&o.stdout).trim().to_string(),
        Err(_) => String::new(),
    }
}

fn prompt(label: &str) -> String {
    print!("{}", label);
    io::stdout().flush().ok();
    let mut s = String::new();
    io::stdin().read_line(&mut s).ok();
    s.trim().to_string()
}

fn choose_device() -> Option<String> {
    let out = adb_output(&["devices"]);
    let mut devs = vec![];
    for line in out.lines().skip(1) {
        let parts: Vec<&str> = line.split_whitespace().collect();
        if parts.len() >= 2 && parts[1] == "device" { devs.push(parts[0].to_string()); }
    }
    if devs.is_empty() { eprintln!("Aucun appareil détecté."); return None; }
    if devs.len() == 1 { return Some(devs[0].clone()); }
    for (i,d) in devs.iter().enumerate() { println!("  {}. {}", i+1, d); }
    let c = prompt("Numéro: ");
    c.parse::<usize>().ok().and_then(|n| devs.get(n-1).cloned())
}

fn device_info() {
    let Some(serial) = choose_device() else { return; };
    for (label, prop) in [
        ("Modèle","ro.product.model"), ("Fabricant","ro.product.manufacturer"),
        ("Android","ro.build.version.release"), ("SDK","ro.build.version.sdk"),
        ("ABI","ro.product.cpu.abi"),
    ] {
        let v = adb_output(&["-s", &serial, "shell", "getprop", prop]);
        println!("{}: {}", label, if v.is_empty(){"?"} else {&v});
    }
}

fn screenshot() {
    let Some(serial) = choose_device() else { return; };
    let name = format!("screenshot_{}.png", chrono_like());
    let remote = format!("/sdcard/{}", name);
    let code = adb(&["-s", &serial, "shell", "screencap", "-p", &remote]);
    if code != 0 { eprintln!("Échec capture."); return; }
    let code2 = adb(&["-s", &serial, "pull", &remote, &name]);
    adb(&["-s", &serial, "shell", "rm", "-f", &remote]);
    if code2 == 0 { println!("Capture: {}", name); }
}

fn backup(kind: &str) {
    let Some(serial) = choose_device() else { return; };
    let src = match kind {
        "dcim" | "photos" => "/sdcard/DCIM/",
        "downloads" | "download" => "/sdcard/Download/",
        "whatsapp" => "/sdcard/Android/media/com.whatsapp/WhatsApp/",
        _ => { eprintln!("Type inconnu. Utilisez dcim/downloads/whatsapp"); return; }
    };
    let dest = format!("Sauvegarde_Android/{}", chrono_like());
    fs::create_dir_all(&dest).ok();
    let status = Command::new("adb").args(["-s", &serial, "pull", src, &dest]).status();
    match status {
        Ok(s) if s.success() => println!("Sauvegarde terminée: {}", dest),
        _ => eprintln!("Échec sauvegarde."),
    }
}

fn chrono_like() -> String {
    // simple timestamp without chrono dep
    use std::time::{SystemTime, UNIX_EPOCH};
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs();
    format!("{}", secs)
}

fn interactive_menu() {
    println!("ADB Toolkit (Rust) v{} - menu minimal", VERSION);
    println!("(Version complète: script Python. Cette version Rust fournit le CLI + auto-update.)");
    loop {
        println!("\n1. Lister appareils\n2. Infos appareil\n3. Capture écran\n4. Sauvegarde (dcim)\n5. Self-update\n0. Quitter");
        let c = prompt("Choix: ");
        match c.as_str() {
            "1" => { adb(&["devices", "-l"]); }
            "2" => device_info(),
            "3" => screenshot(),
            "4" => backup("dcim"),
            "5" => { if let Err(e) = self_update() { eprintln!("Erreur: {e}"); } }
            "0" => break,
            _ => println!("Choix invalide"),
        }
    }
}

#[derive(serde::Deserialize)]
struct GhRelease { tag_name: String, assets: Vec<GhAsset> }
#[derive(serde::Deserialize)]
struct GhAsset { name: String, browser_download_url: String }

fn self_update() -> Result<(), String> {
    println!("Recherche de mise à jour...");
    let client = reqwest::blocking::Client::builder().user_agent("adb-toolkit-updater").build().map_err(|e| e.to_string())?;
    let url = format!("https://api.github.com/repos/{}/releases/latest", REPO);
    let rel: GhRelease = client.get(&url).send().map_err(|e| e.to_string())?.error_for_status().map_err(|e| e.to_string())?.json().map_err(|e| e.to_string())?;
    let latest = rel.tag_name.trim_start_matches('v');
    let current = VERSION;
    println!("Version actuelle: {} / dernière: {}", current, latest);
    let cur = semver::Version::parse(current).map_err(|e| e.to_string())?;
    let lat = semver::Version::parse(latest).unwrap_or(cur.clone());
    if lat <= cur { println!("Déjà à jour."); return Ok(()); }

    let target = target_name();
    let asset = rel.assets.iter().find(|a| a.name.contains(&target)).ok_or_else(|| format!("Aucun binaire pour {} dans la release", target))?;
    println!("Téléchargement: {}", asset.name);
    let bytes = client.get(&asset.browser_download_url).send().map_err(|e| e.to_string())?.error_for_status().map_err(|e| e.to_string())?.bytes().map_err(|e| e.to_string())?;
    let tmp = std::env::temp_dir().join(&asset.name);
    fs::write(&tmp, &bytes).map_err(|e| e.to_string())?;

    // if archive .zip/.tar.gz we just save it; else replace self
    let name = asset.name.to_lowercase();
    if name.ends_with(".exe") || !name.contains('.') || name.ends_with("-linux") || name.ends_with("-macos") {
        self_replace::self_replace(&tmp).map_err(|e| e.to_string())?;
        let _ = fs::remove_file(&tmp);
        println!("Mise à jour installée. Relancez l'application.");
    } else {
        println!("Archive téléchargée: {}. Extrayez-la pour terminer la mise à jour.", tmp.display());
    }
    Ok(())
}

fn target_name() -> String {
    let os = env::consts::OS;
    let arch = env::consts::ARCH;
    format!("{}-{}", os, arch)
}
