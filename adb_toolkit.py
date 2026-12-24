#!/usr/bin/env python3
"""ADB Toolkit -- interface interactive pour Android Debug Bridge.

Prérequis : Python 3.9+ et Android Platform Tools (la commande ``adb`` doit
être accessible depuis le PATH). Activez et autorisez le débogage USB sur le
téléphone, puis lancez ``python adb_toolkit.py``.

Aucun paquet Python externe requis. Les préférences/journaux sont rangés dans
%APPDATA%\\ADBToolkit (ou ~/.config/ADBToolkit), en dehors de ce dossier.

Options utiles :
  python adb_toolkit.py --help
  python adb_toolkit.py --screenshot
  python adb_toolkit.py --backup dcim
  python adb_toolkit.py --info
  python adb_toolkit.py --install app.apk
  python adb_toolkit.py --sim
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

APP_NAME = "ADB Toolkit"
VERSION = "3.0.0"
CONFIG_DIR = Path(os.environ.get("APPDATA") or Path.home() / ".config") / "ADBToolkit"
CONFIG_PATH = CONFIG_DIR / "config.json"
LOG_PATH = CONFIG_DIR / "actions.log"
HISTORY_PATH = CONFIG_DIR / "cmd_history.json"
BACKUP_SOURCES = {
    "1": ("Photos et vidéos (DCIM)", "/sdcard/DCIM/"),
    "2": ("Téléchargements", "/sdcard/Download/"),
    "3": ("WhatsApp", "/sdcard/Android/media/com.whatsapp/WhatsApp/"),
    "4": ("Pictures", "/sdcard/Pictures/"),
    "5": ("Documents", "/sdcard/Documents/"),
    "6": ("Musique", "/sdcard/Music/"),
    "7": ("Films", "/sdcard/Movies/"),
}
DEFAULT_LINKS = {
    "F-Droid": "https://f-droid.org/F-Droid.apk",
}
USER_AGENT = f"ADBToolkit/{VERSION} (+python-urllib)"
DEFAULT_DOWNLOAD_DIR = "Telechargements_APK"
SIMULATE = False
NO_COLOR = False


@dataclass
class CommandResult:
    code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def output(self) -> str:
        return "\n".join(item for item in (self.stdout, self.stderr) if item).strip()


def _enable_vt() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes  # type: ignore
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, mode.value | 0x0004)
    except Exception:
        pass


def color(text: str, code: str) -> str:
    if NO_COLOR or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{code}m{text}\033[0m"


def say(text: str = "", kind: str = "info") -> None:
    prefix = {
        "ok": color("✓", "32"),
        "error": color("Erreur:", "31"),
        "warn": color("Attention:", "33"),
        "info": color("•", "36"),
        "title": color("==", "35"),
    }.get(kind, "")
    line = f"{prefix} {text}".strip()
    print(line)
    log_action(line)


def log_action(text: str) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"[{ts}] {text}\n")
    except Exception:
        pass


def clean_path(value: str) -> Path:
    v = value.strip().strip('"').strip("'")
    # handle PowerShell drag-drop with & 'path'
    if v.startswith("& "):
        v = v[2:].strip().strip('"').strip("'")
    return Path(v)


def load_config() -> dict[str, Any]:
    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as e:
        print(f"Attention: configuration ignorée ({e}).")
        return {}


def save_config(config: dict[str, Any]) -> bool:
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with CONFIG_PATH.open("w", encoding="utf-8") as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
        return True
    except OSError as e:
        say(f"Impossible d'enregistrer la configuration : {e}", "error")
        return False


def load_history() -> list[str]:
    try:
        with HISTORY_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_history(items: list[str]) -> None:
    try:
        HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        with HISTORY_PATH.open("w", encoding="utf-8") as f:
            json.dump(items[-100:], f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def run(command: list[str], timeout: Optional[int] = None) -> CommandResult:
    if SIMULATE:
        print(color("[SIMULATION]", "33"), " ".join(command))
        return CommandResult(0, "(simulation)", "")
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, check=False,
        )
        return CommandResult(completed.returncode, completed.stdout.strip(), completed.stderr.strip())
    except FileNotFoundError:
        return CommandResult(127, "", "La commande adb est introuvable dans le PATH.")
    except subprocess.TimeoutExpired:
        return CommandResult(124, "", "La commande a expiré.")
    except OSError as e:
        return CommandResult(1, "", str(e))


def adb(args: Iterable[str], serial: Optional[str] = None, timeout: Optional[int] = None) -> CommandResult:
    command = ["adb"] + (["-s", serial] if serial else []) + list(args)
    return run(command, timeout)


def show_result(result: CommandResult, success: Optional[str] = None) -> bool:
    if result.ok:
        say(success or result.output or "Commande terminée.", "ok")
        return True
    say(result.output or "La commande a échoué.", "error")
    return False


def run_live(command: list[str], timeout: Optional[int] = None) -> int:
    """Run command streaming output to console (for progress)."""
    if SIMULATE:
        print(color("[SIMULATION]", "33"), " ".join(command))
        return 0
    try:
        proc = subprocess.run(command, timeout=timeout)
        return proc.returncode
    except FileNotFoundError:
        say("La commande adb est introuvable dans le PATH.", "error")
        return 127
    except subprocess.TimeoutExpired:
        say("La commande a expiré.", "error")
        return 124
    except OSError as e:
        say(str(e), "error")
        return 1


def check_adb() -> bool:
    if not shutil.which("adb"):
        say("ADB est introuvable. Installe Android Platform Tools puis ajoute-le au PATH.", "error")
        return False
    return show_result(adb(["version"], timeout=10), "ADB est prêt.")


def devices(include_unavailable: bool = False) -> list[tuple[str, str]]:
    result = adb(["devices", "-l"])
    if not result.ok:
        # fallback
        result = adb(["devices"])
    if not result.ok:
        say(result.output or "Impossible de lister les appareils.", "error")
        return []
    entries = []
    for line in result.stdout.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 2 and (include_unavailable or fields[1] == "device"):
            entries.append((fields[0], fields[1]))
    return entries


def choose_device(current: Optional[str] = None) -> Optional[str]:
    available = devices()
    serials = [s for s, _ in available]
    if not available:
        say("Aucun appareil autorisé n'est connecté.", "error")
        return None
    if current in serials:
        return current
    if len(available) == 1:
        return available[0][0]
    print("\nAppareils disponibles :")
    for n, (serial, state) in enumerate(available, 1):
        print(f"  {n}. {serial} ({state})")
    while True:
        answer = input("Numéro de l'appareil (Entrée pour annuler) : ").strip()
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(available):
            return available[int(answer) - 1][0]
        say("Choix invalide.", "error")


def pause() -> None:
    input(color("\nAppuyez sur Entrée pour continuer...", "90"))


def prompt_folder(label: str, default: str = "", create: bool = False) -> Optional[Path]:
    suffix = f" [{default}]" if default else ""
    raw = input(f"{label}{suffix} : ").strip()
    folder = clean_path(raw) if raw else (Path(default) if default else None)
    if not folder:
        return None
    try:
        if create:
            folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        say(f"Impossible de créer le dossier : {e}", "error")
        return None
    if not folder.is_dir():
        say("Dossier introuvable.", "error")
        return None
    return folder


def confirm(prompt: str, default_no: bool = True) -> bool:
    suffix = " [o/N] : " if default_no else " [O/n] : "
    ans = input(prompt + suffix).strip().lower()
    if default_no:
        return ans in {"o", "oui", "y", "yes"}
    return ans not in {"n", "non", "no"}


# ------------------------- Connexion -------------------------

def connect() -> None:
    address = input("Adresse IP:PORT (ex. 192.168.1.50:5555) : ").strip()
    if not address:
        return
    if not re.fullmatch(r"[^\s:]+:\d{1,5}", address):
        say("Format attendu : adresse-ip:port.", "error")
        return
    result = adb(["connect", address], timeout=15)
    out = result.output.lower()
    if result.ok and ("connected to" in out or "already connected" in out):
        say(result.output, "ok")
    else:
        say(result.output or "Échec de la connexion.", "error")


def pair_device() -> None:
    ip = input("Adresse IP:PORT du pairage (ex. 192.168.1.50:37123) : ").strip()
    if not ip:
        return
    code = input("Code d'appairage : ").strip()
    if not code:
        return
    if SIMULATE:
        print(color("[SIMULATION]", "33"), f"adb pair {ip} {code}")
        return
    # pair can prompt; run live
    rc = run_live(["adb", "pair", ip, code], timeout=60)
    if rc == 0:
        say("Appairage terminé.", "ok")
    else:
        say("Échec de l'appairage.", "error")


def wifi_via_usb(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    port = input("Port TCP/IP [5555] : ").strip() or "5555"
    if not port.isdigit():
        say("Port invalide.", "error")
        return
    say("Passage en mode TCP/IP...", "info")
    result = adb(["-s", serial, "tcpip", port], timeout=15)
    if result.ok:
        say(result.output or f"Mode TCP/IP activé sur le port {port}.", "ok")
        # try to get device ip
        ip = get_device_ip(serial)
        if ip:
            say(f"IP détectée : {ip}. Vous pouvez maintenant: adb connect {ip}:{port}", "info")
            if confirm("Se connecter maintenant en Wi-Fi ?", default_no=False):
                r2 = adb(["connect", f"{ip}:{port}"], timeout=15)
                out = r2.output.lower()
                if r2.ok and ("connected to" in out or "already connected" in out):
                    say(r2.output, "ok")
                else:
                    say(r2.output or "Échec de connexion Wi-Fi.", "error")
    else:
        show_result(result)


def detect_mdns() -> None:
    say("Recherche d'appareils sur le réseau local (mDNS)...", "info")
    result = adb(["mdns", "services"], timeout=15)
    if result.ok:
        if result.output:
            print("\n" + result.output)
        else:
            say("Aucun service mDNS trouvé.", "warn")
    else:
        show_result(result)


def manage_favorites(config: dict[str, Any]) -> Optional[str]:
    while True:
        favorites = config.get("favorites", [])
        print(color("\nAppareils favoris", "36"))
        if not favorites:
            print("  (aucun)")
        else:
            for i, fav in enumerate(favorites, 1):
                print(f"  {i}. {fav.get('name','?')}  ({fav.get('ip','?')})")
        print("\n  [A] Ajouter  [S] Supprimer  [C] Connecter  Entrée=retour")
        choice = input("Choix : ").strip().lower()
        if not choice:
            return None
        if choice == "a":
            name = input("Nom (ex. Redmi-Tailscale) : ").strip()
            ip = input("Adresse IP:PORT : ").strip()
            if name and ip:
                favorites.append({"name": name, "ip": ip})
                config["favorites"] = favorites
                save_config(config)
                say("Favori ajouté.", "ok")
            else:
                say("Nom et IP requis.", "error")
        elif choice == "s":
            idx = input("Numéro à supprimer : ").strip()
            if idx.isdigit() and 1 <= int(idx) <= len(favorites):
                removed = favorites.pop(int(idx) - 1)
                config["favorites"] = favorites
                save_config(config)
                say(f"« {removed.get('name')} » supprimé.", "ok")
            else:
                say("Choix invalide.", "error")
        elif choice == "c":
            idx = input("Numéro à connecter : ").strip()
            if idx.isdigit() and 1 <= int(idx) <= len(favorites):
                fav = favorites[int(idx) - 1]
                ip = fav.get("ip", "")
                say(f"Connexion à {ip}...", "info")
                result = adb(["connect", ip], timeout=15)
                out = result.output.lower()
                if result.ok and ("connected to" in out or "already connected" in out):
                    say(result.output, "ok")
                    return ip
                show_result(result)
            else:
                say("Choix invalide.", "error")


def reconnect_last(config: dict[str, Any]) -> Optional[str]:
    last = config.get("last_serial") or config.get("last_wifi")
    if not last:
        say("Aucun dernier appareil mémorisé.", "warn")
        return None
    say(f"Tentative de reconnexion à {last}...", "info")
    # if looks like ip:port, connect
    if re.fullmatch(r"[^\s:]+:\d{1,5}", str(last)):
        result = adb(["connect", str(last)], timeout=15)
        out = result.output.lower()
        if result.ok and ("connected to" in out or "already connected" in out):
            say(result.output, "ok")
            return str(last)
        show_result(result)
        return None
    # else just check if present
    avail = [s for s, _ in devices()]
    if last in avail:
        say(f"Appareil {last} déjà connecté.", "ok")
        return str(last)
    say("Appareil USB non détecté. Branchez-le ou utilisez la connexion Wi-Fi.", "warn")
    return None


def list_devices() -> None:
    found = devices(include_unavailable=True)
    if not found:
        say("Aucun appareil ADB détecté.", "warn")
        return
    print("\nAppareils ADB :")
    for serial, state in found:
        mark = color("prêt", "32") if state == "device" else color(state, "33")
        print(f"  - {serial} ({mark})")


def get_device_ip(serial: str) -> Optional[str]:
    # try wlan0 then generic
    for cmd in (["shell", "ip", "-f", "inet", "addr", "show", "wlan0"],
                ["shell", "ip", "route"]):
        r = adb(cmd, serial, timeout=10)
        if r.ok and r.stdout:
            m = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)", r.stdout)
            if m:
                return m.group(1)
    # fallback getprop
    r = adb(["shell", "getprop", "dhcp.wlan0.ipaddress"], serial, timeout=10)
    if r.ok and r.stdout.strip():
        return r.stdout.strip()
    return None


def open_shell(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    say("Shell Android ouvert. Tapez 'exit' pour revenir au menu.")
    try:
        subprocess.run(["adb", "-s", serial, "shell"])
    except OSError as e:
        say(str(e), "error")


def device_info(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    props = {
        "Modèle": "ro.product.model", "Fabricant": "ro.product.manufacturer",
        "Android": "ro.build.version.release", "SDK": "ro.build.version.sdk",
        "Correctif sécurité": "ro.build.version.security_patch",
        "ABI": "ro.product.cpu.abi", "Build": "ro.build.display.id",
        "Série": "ro.serialno",
    }
    print(f"\nInformations — {serial}")
    for label, prop in props.items():
        r = adb(["shell", "getprop", prop], serial, timeout=10)
        print(f"  {label}: {r.stdout.strip() or 'inconnu'}")
    ip = get_device_ip(serial)
    if ip:
        print(f"  IP Wi-Fi: {ip}")


# ------------------------- Apps -------------------------

def list_packages(serial: str, mode: str = "user") -> list[str]:
    args = ["shell", "pm", "list", "packages"]
    if mode == "user":
        args.append("-3")
    elif mode == "system":
        args.append("-s")
    elif mode == "disabled":
        args.append("-d")
    r = adb(args, serial, timeout=30)
    pkgs = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("package:"):
            pkgs.append(line.split(":", 1)[1].strip())
    return sorted(pkgs)


def apps_menu(selected: Optional[str], config: dict[str, Any]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    while True:
        print(color("\n=== Applications ===", "36"))
        print("  1. Lister/chercher les applis")
        print("  2. Désinstaller une appli")
        print("  3. Forcer l'arrêt")
        print("  4. Vider les données")
        print("  5. Désactiver une appli (bloatware)")
        print("  6. Réactiver une appli")
        print("  7. Extraire l'APK d'une appli")
        print("  8. Permissions d'une appli")
        print("  9. Installer un APK (avec choix permissions)")
        print(" 10. Installer APKs en morceaux (.apks/.xapk/.apkm)")
        print(" 11. Infos utilisation / arrière-plan")
        print(" 12. Vider le cache d'une appli")
        print(" 13. Sauvegarder la liste des applis")
        print(" 14. Exporter permissions sensibles (caméra/micro/position)")
        print(" 15. Restreindre/autoriser activité arrière-plan")
        print(" 16. Optimiser compilation des applis")
        print(" 17. Ouvrir paramètres applis par défaut")
        print("  0. Retour")
        c = input("Choix : ").strip()
        if c == "0" or c == "":
            return
        if c == "1":
            q = input("Filtre (vide = toutes, 'sys' = système, 'all' = tout) : ").strip().lower()
            mode = "all"
            if q == "sys":
                mode = "system"; q = ""
            elif q == "":
                mode = "user"
            pkgs = list_packages(serial, mode)
            if q and q not in {"sys", "all"}:
                pkgs = [p for p in pkgs if q in p.lower()]
            print(f"\n{len(pkgs)} application(s) :")
            for p in pkgs[:300]:
                print("  -", p)
            if len(pkgs) > 300:
                print(f"  ... ({len(pkgs)-300} de plus)")
        elif c == "2":
            pkg = input("Nom du package Ã  désinstaller : ").strip()
            if pkg and confirm(f"Désinstaller {pkg} ?", True):
                show_result(adb(["uninstall", pkg], serial, timeout=60))
        elif c == "3":
            pkg = input("Package Ã  forcer Ã  s'arrêter : ").strip()
            if pkg and confirm(f"Forcer l'arrêt de {pkg} ?", True):
                show_result(adb(["shell", "am", "force-stop", pkg], serial))
        elif c == "4":
            pkg = input("Package Ã  vider (données) : ").strip()
            if pkg and confirm(f"Vider les données de {pkg} ? (irréversible)", True):
                show_result(adb(["shell", "pm", "clear", pkg], serial))
        elif c == "5":
            pkg = input("Package Ã  désactiver : ").strip()
            if pkg and confirm(f"Désactiver {pkg} ?", True):
                r = adb(["shell", "pm", "disable-user", "--user", "0", pkg], serial)
                if not r.ok:
                    r = adb(["shell", "pm", "disable", pkg], serial)
                show_result(r)
        elif c == "6":
            pkg = input("Package Ã  réactiver : ").strip()
            if pkg:
                show_result(adb(["shell", "pm", "enable", pkg], serial))
        elif c == "7":
            extract_apk(serial)
        elif c == "8":
            manage_permissions(serial)
        elif c == "9":
            install_apk(serial)
        elif c == "10":
            install_split_apk(serial)
        elif c == "11":
            pkg = input("Package (vide = résumé global) : ").strip()
            if pkg:
                r = adb(["shell", "appops", "get", pkg], serial, timeout=30)
                print(r.output or "(aucune info)")
                r2 = adb(["shell", "dumpsys", "usagestats", pkg], serial, timeout=30)
                lines = [l for l in r2.stdout.splitlines() if "lastTimeUsed" in l or "totalTimeInForeground" in l]
                if lines:
                    print("\nUtilisation (extraits):")
                    for l in lines[:20]:
                        print(" ", l.strip())
            else:
                r = adb(["shell", "dumpsys", "usagestats"], serial, timeout=30)
                lines = [l for l in r.stdout.splitlines() if "package=" in l.lower() or "lastTimeUsed" in l][:40]
                print("\n".join(lines) or r.output[:2000])
        elif c == "12":
            pkg = input("Package Ã  vider le cache : ").strip()
            if pkg and confirm(f"Vider le cache de {pkg} ?", True):
                r = adb(["shell", "pm", "clear", "--cache-only", pkg], serial)
                if not r.ok:
                    r = adb(["shell", "pm", "trim-caches", "999G"], serial, timeout=60)
                show_result(r)
        elif c == "13":
            out = prompt_folder("Dossier de destination", "Sauvegarde_Android", create=True)
            if out:
                pkgs = list_packages(serial, "all")
                name = f"packages_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
                p = out / name
                p.write_text("\n".join(pkgs), encoding="utf-8")
                say(f"Liste sauvegardée: {p} ({len(pkgs)} applis)", "ok")
        elif c == "14":
            export_sensitive_permissions(serial)
        elif c == "15":
            pkg = input("Package : ").strip()
            mode = input("Mode (ignore/allow/default) [ignore] : ").strip() or "ignore"
            if pkg:
                show_result(adb(["shell","cmd","appops","set",pkg,"RUN_IN_BACKGROUND",mode], serial))
        elif c == "16":
            say("Compilation (peut prendre longtemps)...", "info")
            mode = input("Mode (speed/profile/speed-profile/everything) [speed] : ").strip() or "speed"
            show_result(adb(["shell","cmd","package","compile","-m",mode,"-a"], serial, timeout=600))
        elif c == "17":
            print("Ouverture des paramètres d'applications par défaut...")
            adb(["shell","am","start","-a","android.settings.HOME_SETTINGS"], serial)
            adb(["shell","am","start","-a","android.settings.MANAGE_DEFAULT_APPS_SETTINGS"], serial)
            say("Réglez navigateur/lanceur par défaut sur le téléphone.", "info")
        else:
            say("Choix invalide.", "error")


def extract_apk(serial: str) -> None:
    pkg = input("Package Ã  extraire : ").strip()
    if not pkg:
        return
    r = adb(["shell", "pm", "path", pkg], serial, timeout=20)
    if not r.ok or not r.stdout:
        say(r.output or "Package introuvable.", "error")
        return
    paths = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("package:"):
            paths.append(line.split(":", 1)[1].strip())
    if not paths:
        say("Aucun chemin APK trouvé.", "error")
        return
    out = prompt_folder("Dossier de destination", "APK_extraits", create=True)
    if not out:
        return
    for p in paths:
        name = f"{pkg}_{Path(p).name}"
        dest = out / name
        rc = run_live(["adb", "-s", serial, "pull", p, str(dest)], timeout=300)
        if rc == 0:
            say(f"Extrait: {dest}", "ok")
        else:
            say(f"Échec extraction: {p}", "error")


def manage_permissions(serial: str) -> None:
    pkg = input("Package : ").strip()
    if not pkg:
        return
    r = adb(["shell", "dumpsys", "package", pkg], serial, timeout=30)
    if not r.ok:
        show_result(r)
        return
    # show requested permissions
    lines = r.stdout.splitlines()
    perms = [l.strip() for l in lines if "permission." in l and ("granted=" in l or l.strip().startswith("android.permission"))]
    print(f"\nPermissions (extraits) pour {pkg}:")
    for l in perms[:80]:
        print(" ", l)
    print("\nActions: [g] accorder  [r] révoquer  [Entrée] retour")
    act = input("Action : ").strip().lower()
    if act not in {"g", "r"}:
        return
    perm = input("Nom complet permission (ex. android.permission.CAMERA) : ").strip()
    if not perm:
        return
    cmd = "grant" if act == "g" else "revoke"
    show_result(adb(["shell", "pm", cmd, pkg, perm], serial, timeout=20))


def install_apk(serial: str) -> None:
    raw = input("Chemin de l'APK : ").strip()
    if not raw:
        return
    apk = clean_path(raw)
    if not apk.is_file() or apk.suffix.lower() != ".apk":
        say("Sélectionnez un fichier .apk existant.", "error")
        return
    grant = confirm("Accorder toutes les permissions (-g) ?", default_no=True)
    args = ["install", "-r"]
    if grant:
        args.append("-g")
    args.append(str(apk))
    show_result(adb(args, serial, timeout=600), f"{apk.name} a été installé.")


def install_split_apk(serial: str) -> None:
    raw = input("Dossier ou fichiers .apks/.xapk/.apkm/.apk (séparés par ;) : ").strip()
    if not raw:
        return
    parts = [clean_path(p) for p in raw.split(";") if p.strip()]
    files: list[Path] = []
    for p in parts:
        if p.is_dir():
            files.extend(sorted(x for x in p.iterdir() if x.suffix.lower() in {".apk", ".apks", ".xapk", ".apkm"}))
        elif p.is_file():
            files.append(p)
    if not files:
        say("Aucun fichier trouvé.", "error")
        return
    # handle .apks/.xapk/.apkm (zip-like)
    apk_files: list[Path] = []
    temp_dir = CONFIG_DIR / "tmp_splits"
    for f in files:
        if f.suffix.lower() in {".apks", ".xapk", ".apkm"}:
            try:
                import zipfile
                temp_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(f, 'r') as z:
                    for name in z.namelist():
                        if name.lower().endswith('.apk'):
                            z.extract(name, temp_dir)
                            apk_files.append(temp_dir / name)
                say(f"Archive extraite: {f.name}", "ok")
            except Exception as e:
                say(f"Impossible d'extraire {f.name}: {e}", "error")
        elif f.suffix.lower() == ".apk":
            apk_files.append(f)
    if not apk_files:
        say("Aucun APK trouvé dans les fichiers fournis.", "error")
        return
    # choose abi-matching apks roughly
    abi = adb(["shell", "getprop", "ro.product.cpu.abi"], serial, timeout=10).stdout.strip()
    if abi:
        say(f"ABI appareil: {abi}", "info")
        filtered = [p for p in apk_files if abi.replace('-', '_') in p.name.lower() or abi in p.name.lower() or "universal" in p.name.lower() or "base" in p.name.lower() or not any(x in p.name.lower() for x in ["arm64","armeabi","x86","x86_64"])]
        if filtered:
            apk_files = filtered
    total_size = sum(p.stat().st_size for p in apk_files if p.exists())
    say(f"Installation de {len(apk_files)} APK(s) ({total_size/1_048_576:.1f} Mo)...", "info")
    cmd = ["adb", "-s", serial, "install-multiple", "-r"]
    if confirm("Accorder toutes les permissions (-g) ?", default_no=True):
        cmd.append("-g")
    cmd.extend(str(p) for p in apk_files)
    rc = run_live(cmd, timeout=900)
    if rc == 0:
        say("Installation multiple terminée.", "ok")
    else:
        say("Échec de l'installation multiple.", "error")
    # cleanup
    try:
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
    except Exception:
        pass



def export_sensitive_permissions(serial: str) -> None:
    out = prompt_folder("Dossier de destination", "Sauvegarde_Android", create=True)
    if not out:
        return
    pkgs = list_packages(serial, "user")
    sensitive = ["CAMERA", "RECORD_AUDIO", "ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION", "READ_CONTACTS", "READ_SMS", "READ_CALL_LOG"]
    rows = []
    for pkg in pkgs:
        r = adb(["shell", "dumpsys", "package", pkg], serial, timeout=15)
        if not r.ok:
            continue
        for line in r.stdout.splitlines():
            line = line.strip()
            for s in sensitive:
                if s in line and "granted=" in line:
                    rows.append(f"{pkg}\t{line}")
    name = f"permissions_sensibles_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    (out / name).write_text("\n".join(rows) or "(aucune trouvée)", encoding="utf-8")
    say(f"Exporté: {out / name}", "ok")


# ------------------------- Files / Backup -------------------------

def push_file(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    raw = input("Fichier ou dossier local : ").strip()
    if not raw:
        return
    local = clean_path(raw)
    if not local.exists():
        say("Chemin local introuvable.", "error")
        return
    remote = input("Destination Android [/sdcard/Download/] : ").strip() or "/sdcard/Download/"
    say("Transfert en cours (progression adb)...", "info")
    rc = run_live(["adb", "-s", serial, "push", str(local), remote], timeout=3600)
    if rc == 0:
        say("Transfert vers Android terminé.", "ok")
    else:
        say("Échec du transfert.", "error")


def pull_file(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    remote = input("Chemin Android (ex. /sdcard/photo.jpg) : ").strip()
    if not remote:
        return
    dest = prompt_folder("Dossier de destination local", "Sauvegarde_Android", create=True)
    if not dest:
        return
    say("Récupération en cours (progression adb)...", "info")
    rc = run_live(["adb", "-s", serial, "pull", remote, str(dest)], timeout=3600)
    if rc == 0:
        say("Récupération terminée.", "ok")
    else:
        say("Échec de la récupération.", "error")


def backup(selected: Optional[str], config: dict[str, Any]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\nÀ sauvegarder :")
    for k, (label, src) in BACKUP_SOURCES.items():
        print(f"  {k}. {label} ({src})")
    print("  C. Dossier personnalisé")
    choice = input("Choix : ").strip().lower()
    custom = None
    if choice == "c":
        custom = input("Chemin Android Ã  sauvegarder : ").strip()
        if not custom:
            return
        label, source = ("Personnalisé", custom)
    elif choice in BACKUP_SOURCES:
        label, source = BACKUP_SOURCES[choice]
    else:
        say("Choix invalide.", "error")
        return

    default = config.get("backup_dir", str(Path.cwd() / "Sauvegarde_Android"))
    dest_root = prompt_folder("Dossier de destination", default, create=True)
    if not dest_root:
        return
    config["backup_dir"] = str(dest_root)
    save_config(config)

    dated = confirm("Créer un sous-dossier daté ?", default_no=False)
    dest = dest_root / _dt.datetime.now().strftime("%Y%m%d_%H%M%S") if dated else dest_root
    dest.mkdir(parents=True, exist_ok=True)

    # incremental option: use adb pull -a? not standard; do local sync by skipping existing (simple)
    incremental = confirm("Mode incrémental (ignorer fichiers déjÃ  présents côté PC) ?", default_no=False)
    say(f"Sauvegarde de « {label} » en cours...", "info")

    if incremental:
        # list files and pull missing ones (best-effort)
        ok = incremental_pull(serial, source, dest)
        if ok:
            say(f"Sauvegarde « {label} » terminée (incrémentale).", "ok")
        else:
            say("Sauvegarde incrémentale terminée avec avertissements.", "warn")
        return

    rc = run_live(["adb", "-s", serial, "pull", source, str(dest)], timeout=7200)
    if rc == 0:
        say(f"Sauvegarde « {label} » terminée.", "ok")
    else:
        say(f"Échec de la sauvegarde de « {label} ».", "error")


def incremental_pull(serial: str, remote: str, local_dest: Path) -> bool:
    # Get file list
    r = adb(["shell", "find", remote, "-type", "f"], serial, timeout=120)
    if not r.ok or not r.stdout.strip():
        # fallback to full pull
        say("Liste des fichiers indisponible, bascule sur pull complet.", "warn")
        return run_live(["adb", "-s", serial, "pull", remote, str(local_dest)], timeout=7200) == 0
    files = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    copied = 0
    skipped = 0
    for f in files:
        rel = f[len(remote):].lstrip("/\\") if f.startswith(remote) else Path(f).name
        local_file = local_dest / Path(remote.rstrip("/\\")).name / rel
        if local_file.exists() and local_file.stat().st_size > 0:
            skipped += 1
            continue
        local_file.parent.mkdir(parents=True, exist_ok=True)
        rc = run_live(["adb", "-s", serial, "pull", f, str(local_file)], timeout=600)
        if rc == 0:
            copied += 1
        else:
            say(f"Échec: {f}", "warn")
    say(f"Incrémental: {copied} copiés, {skipped} déjÃ  présents.", "info")
    return True


def restore_backup(selected: Optional[str], config: dict[str, Any]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    local = prompt_folder("Dossier local Ã  restaurer", config.get("backup_dir", ""), create=False)
    if not local:
        return
    remote = input("Destination sur le téléphone [/sdcard/Restore/] : ").strip() or "/sdcard/Restore/"
    if not confirm(f"Restaurer {local} -> {remote} ?", default_no=True):
        return
    rc = run_live(["adb", "-s", serial, "push", str(local), remote], timeout=7200)
    if rc == 0:
        say("Restauration terminée.", "ok")
    else:
        say("Échec de la restauration.", "error")


def file_explorer(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    cur = "/sdcard/"
    while True:
        print(color(f"\nExplorateur: {cur}", "36"))
        r = adb(["shell", "ls", "-p", cur], serial, timeout=20)
        if not r.ok:
            say(r.output or "Impossible de lister.", "error")
            cur = "/sdcard/"
            continue
        items = [l.strip() for l in r.stdout.splitlines() if l.strip()]
        for i, name in enumerate(items[:200], 1):
            print(f"  {i:>3}. {name}")
        if len(items) > 200:
            print(f"  ... ({len(items)-200} de plus)")
        print("\n  [n] numéro pour entrer/télécharger  [..] parent  [p] pull chemin  [m] mkdir  [d] delete  [q] retour")
        cmd = input("Action : ").strip()
        if cmd.lower() in {"q", ""}:
            return
        if cmd == "..":
            cur = str(Path(cur).parent).replace("\\", "/")
            if not cur.endswith("/"):
                cur += "/"
            if cur == "/":
                cur = "/sdcard/"
            continue
        if cmd.lower() == "p":
            pull_file(serial)
            continue
        if cmd.lower() == "m":
            name = input("Nom du dossier : ").strip()
            if name:
                show_result(adb(["shell", "mkdir", "-p", cur + name], serial))
            continue
        if cmd.lower() == "d":
            name = input("Nom Ã  supprimer (dangereux) : ").strip()
            if name and confirm(f"Supprimer {cur+name} sur le téléphone ?", True):
                show_result(adb(["shell", "rm", "-rf", cur + name], serial))
            continue
        if cmd.isdigit() and 1 <= int(cmd) <= len(items):
            name = items[int(cmd)-1]
            if name.endswith("/"):
                cur = cur + name
            else:
                # offer pull
                dest = prompt_folder("Dossier destination local", "Sauvegarde_Android", create=True)
                if dest:
                    run_live(["adb", "-s", serial, "pull", cur + name, str(dest)], timeout=1800)
        else:
            say("Commande invalide.", "error")


def find_large_files(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    base = input("Dossier Ã  analyser [/sdcard/] : ").strip() or "/sdcard/"
    min_mb = input("Taille min en Mo [50] : ").strip() or "50"
    try:
        min_bytes = int(float(min_mb) * 1024 * 1024)
    except ValueError:
        say("Valeur invalide.", "error")
        return
    say("Recherche en cours...", "info")
    # try find with -size
    r = adb(["shell", "find", base, "-type", "f", "-size", f"+{int(float(min_mb))}M"], serial, timeout=120)
    if r.ok and r.stdout.strip():
        lines = r.stdout.splitlines()[:200]
        print(f"\nFichiers > {min_mb} Mo :")
        for l in lines:
            print("  -", l.strip())
        return
    # fallback: toybox du
    r = adb(["shell", "du", "-a", base], serial, timeout=120)
    if not r.ok:
        say(r.output or "Impossible d'analyser.", "error")
        return
    items = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            size = int(parts[0]) * 1024  # du default KB on some builds; best-effort
            if size >= min_bytes:
                items.append((size, parts[1].strip()))
    items.sort(reverse=True)
    print(f"\nGros fichiers/dossiers (approx):")
    for size, path in items[:50]:
        print(f"  {size/1_048_576:8.1f} Mo  {path}")



# ------------------------- Screen / control -------------------------

def screenshot(selected: Optional[str], config: dict[str, Any]) -> Optional[Path]:
    serial = choose_device(selected)
    if not serial:
        return None
    out = prompt_folder("Dossier de destination", config.get("screenshot_dir", str(Path.cwd() / "Captures")), create=True)
    if not out:
        return None
    config["screenshot_dir"] = str(out)
    save_config(config)
    name = f"screenshot_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    dest = out / name
    # capture to device then pull (more reliable)
    remote = f"/sdcard/{name}"
    r = adb(["shell", "screencap", "-p", remote], serial, timeout=30)
    if not r.ok:
        # fallback: exec-out
        if SIMULATE:
            say(f"[SIMULATION] capture -> {dest}", "info")
            return dest
        try:
            with open(dest, "wb") as f:
                proc = subprocess.run(["adb", "-s", serial, "exec-out", "screencap", "-p"], stdout=f, stderr=subprocess.PIPE)
            if proc.returncode == 0 and dest.stat().st_size > 0:
                say(f"Capture enregistrée: {dest}", "ok")
                return dest
        except Exception as e:
            say(str(e), "error")
        show_result(r)
        return None
    rc = run_live(["adb", "-s", serial, "pull", remote, str(dest)], timeout=60)
    adb(["shell", "rm", "-f", remote], serial, timeout=10)
    if rc == 0:
        say(f"Capture enregistrée: {dest}", "ok")
        return dest
    say("Échec de la capture.", "error")
    return None


def screen_record(selected: Optional[str], config: dict[str, Any]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    dur = input("Durée en secondes (max 180) [20] : ").strip() or "20"
    if not dur.isdigit():
        say("Durée invalide.", "error")
        return
    dur_i = max(1, min(180, int(dur)))
    out = prompt_folder("Dossier de destination", config.get("screenshot_dir", str(Path.cwd() / "Captures")), create=True)
    if not out:
        return
    name = f"record_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
    remote = f"/sdcard/{name}"
    say(f"Enregistrement {dur_i}s... (ne débranchez pas)", "info")
    r = adb(["shell", "screenrecord", "--time-limit", str(dur_i), remote], serial, timeout=dur_i + 30)
    if not r.ok:
        show_result(r)
        return
    dest = out / name
    rc = run_live(["adb", "-s", serial, "pull", remote, str(dest)], timeout=300)
    adb(["shell", "rm", "-f", remote], serial, timeout=10)
    if rc == 0:
        say(f"Vidéo enregistrée: {dest}", "ok")
    else:
        say("Échec récupération vidéo.", "error")


def scrcpy_launch(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    if not shutil.which("scrcpy"):
        say("scrcpy n'est pas installé ou pas dans le PATH. https://github.com/Genymobile/scrcpy", "error")
        return
    say("Lancement de scrcpy...", "info")
    try:
        subprocess.Popen(["scrcpy", "-s", serial])
        say("scrcpy lancé.", "ok")
    except Exception as e:
        say(str(e), "error")


def send_text(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    text = input("Texte Ã  envoyer : ")
    if not text:
        return
    # escape spaces for adb input text
    escaped = text.replace("\\", "\\\\").replace(" ", "%s").replace("&", "\\&").replace("<", "\\<").replace(">", "\\>").replace("(", "\\(").replace(")", "\\)").replace("|", "\\|").replace(";", "\\;").replace("'", "\\'").replace('"', '\\"')
    show_result(adb(["shell", "input", "text", escaped], serial, timeout=30))


def send_key(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    keys = {
        "1": ("Accueil", "3"), "2": ("Retour", "4"), "3": ("Récents", "187"),
        "4": ("Volume +", "24"), "5": ("Volume -", "25"), "6": ("Muet", "164"),
        "7": ("Power", "26"), "8": ("Play/Pause", "85"), "9": ("Suivant", "87"),
        "10": ("Précédent", "88"), "11": ("Entrée", "66"), "12": ("Tab", "61"),
        "13": ("Supprimer", "67"), "14": ("Notification panel", "83"),
    }
    print("\nTouches :")
    for k, (name, code) in keys.items():
        print(f"  {k:>2}. {name} ({code})")
    c = input("Choix : ").strip()
    if c in keys:
        show_result(adb(["shell", "input", "keyevent", keys[c][1]], serial))
    else:
        say("Choix invalide.", "error")


def open_url(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    url = input("URL Ã  ouvrir : ").strip()
    if not url:
        return
    if not re.match(r"^https?://", url):
        url = "https://" + url
    show_result(adb(["shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", url], serial, timeout=20))


# ------------------------- Diagnostics -------------------------

def battery_info(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    r = adb(["shell", "dumpsys", "battery"], serial, timeout=20)
    if not r.ok:
        show_result(r); return
    interesting = ["level", "scale", "temperature", "health", "status", "plugged", "technology", "voltage"]
    print("\nBatterie:")
    for line in r.stdout.splitlines():
        s = line.strip().lower()
        if any(k in s for k in interesting):
            print(" ", line.strip())


def perf_info(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\n--- Mémoire ---")
    r = adb(["shell", "dumpsys", "meminfo"], serial, timeout=30)
    if r.ok:
        lines = r.stdout.splitlines()
        for l in lines[:25]:
            print(" ", l)
    print("\n--- Top processus (CPU) ---")
    r2 = adb(["shell", "top", "-n", "1", "-m", "10"], serial, timeout=30)
    if not r2.ok:
        r2 = adb(["shell", "top", "-n", "1"], serial, timeout=30)
    if r2.ok:
        for l in r2.stdout.splitlines()[:20]:
            print(" ", l)
    else:
        say(r2.output, "warn")


def logcat_export(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    pkg = input("Filtrer par package (vide = tout) : ").strip()
    lines_n = input("Nombre de lignes [500] : ").strip() or "500"
    out = prompt_folder("Dossier de destination", "Logs_Android", create=True)
    if not out:
        return
    name = f"logcat_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    dest = out / name
    if pkg:
        # get pid
        pid_r = adb(["shell", "pidof", "-s", pkg], serial, timeout=10)
        pid = pid_r.stdout.strip().split()[0] if pid_r.ok and pid_r.stdout.strip() else ""
        if pid:
            r = adb(["logcat", "-d", "--pid=" + pid, "-t", lines_n], serial, timeout=60)
        else:
            r = adb(["logcat", "-d", "-t", lines_n], serial, timeout=60)
            say("PID introuvable, logcat non filtré.", "warn")
    else:
        r = adb(["logcat", "-d", "-t", lines_n], serial, timeout=60)
    if not r.ok and not r.stdout:
        show_result(r); return
    dest.write_text(r.stdout, encoding="utf-8", errors="replace")
    say(f"Logcat exporté: {dest}", "ok")


def bugreport(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    out = prompt_folder("Dossier de destination", "Bugreport", create=True)
    if not out:
        return
    say("Génération du bugreport (peut prendre plusieurs minutes)...", "info")
    rc = run_live(["adb", "-s", serial, "bugreport", str(out)], timeout=600)
    if rc == 0:
        say(f"Bugreport enregistré dans {out}", "ok")
    else:
        say("Échec du bugreport.", "error")


def network_info(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\n--- IP / Interfaces ---")
    for cmd in (["shell", "ip", "addr", "show"], ["shell", "ip", "route"]):
        r = adb(cmd, serial, timeout=15)
        if r.ok:
            print(r.stdout)
    print("\n--- Wi-Fi ---")
    r = adb(["shell", "dumpsys", "wifi"], serial, timeout=20)
    if r.ok:
        for l in r.stdout.splitlines():
            if any(k in l.lower() for k in ["ssid", "mnetworkinfo", "current", "ip address", "rssi"]):
                print(" ", l.strip()[:200])
                if "rssi" in l.lower():
                    break
    print("\n--- Connectivité ---")
    r2 = adb(["shell", "dumpsys", "connectivity"], serial, timeout=20)
    if r2.ok:
        for l in r2.stdout.splitlines()[:40]:
            if "active" in l.lower() or "network" in l.lower():
                print(" ", l.strip()[:200])



# ------------------------- System -------------------------

def reboot_menu(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\nRedémarrage:")
    print("  1. Normal")
    print("  2. Recovery")
    print("  3. Bootloader / Fastboot")
    print("  4. Sideload")
    print("  0. Annuler")
    c = input("Choix : ").strip()
    modes = {"1": [], "2": ["recovery"], "3": ["bootloader"], "4": ["sideload"]}
    if c in modes and confirm("Confirmer le redémarrage ?", True):
        show_result(adb(["reboot"] + modes[c], serial, timeout=20))


def system_tweaks(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\nRéglages système (prudence):")
    print("  1. Changer densité (DPI)")
    print("  2. Changer résolution")
    print("  3. Vitesse animations")
    print("  4. Mode sombre ON/OFF")
    print("  5. Délai veille écran")
    print("  6. Rester éveillé en charge")
    print("  7. Réinitialiser densité/résolution/animations")
    print("  0. Retour")
    c = input("Choix : ").strip()
    if c == "1":
        val = input("DPI (ex 420, vide pour reset) : ").strip()
        if val == "":
            show_result(adb(["shell", "wm", "density", "reset"], serial))
        elif val.isdigit():
            show_result(adb(["shell", "wm", "density", val], serial))
    elif c == "2":
        val = input("Résolution (ex 1080x2400, vide pour reset) : ").strip()
        if val == "":
            show_result(adb(["shell", "wm", "size", "reset"], serial))
        else:
            show_result(adb(["shell", "wm", "size", val], serial))
    elif c == "3":
        scale = input("Échelle (0=off, 0.5, 1, 1.5, 2) : ").strip()
        for k in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
            adb(["shell", "settings", "put", "global", k, scale], serial)
        say("Animations mises Ã  jour.", "ok")
    elif c == "4":
        v = input("1=ON, 0=OFF : ").strip()
        cmd = "night" if v == "1" else "off"
        show_result(adb(["shell", "cmd", "uimode", cmd], serial))
    elif c == "5":
        ms = input("Délai en millisecondes (ex 60000) : ").strip()
        if ms.isdigit():
            show_result(adb(["shell", "settings", "put", "system", "screen_off_timeout", ms], serial))
    elif c == "6":
        v = input("1=activer, 0=désactiver : ").strip()
        if v in {"0","1"}:
            show_result(adb(["shell", "settings", "put", "global", "stay_on_while_plugged_in", "7" if v=="1" else "0"], serial))
    elif c == "7":
        adb(["shell", "wm", "density", "reset"], serial)
        adb(["shell", "wm", "size", "reset"], serial)
        for k in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
            adb(["shell", "settings", "put", "global", k, "1"], serial)
        say("Réglages réinitialisés.", "ok")


# ------------------------- Redmi / Termux / Shizuku -------------------------

def redmi_menu(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\nMenu Redmi / MIUI / HyperOS:")
    print("  1. Démarrer Shizuku (si installé)")
    print("  2. Ouvrir réglages 'Installer via USB' / options dev")
    print("  3. Ouvrir Termux")
    print("  4. Ouvrir Termux:API (si installé)")
    print("  5. Donner accès stockage Ã  Termux")
    print("  6. Vérifier/accorder permission notifications (Android 13+)")
    print("  0. Retour")
    c = input("Choix : ").strip()
    if c == "1":
        # common shizuku starter
        r = adb(["shell", "sh", "/sdcard/Android/data/moe.shizuku.privileged.api/start.sh"], serial, timeout=20)
        if not r.ok:
            r = adb(["shell", "am", "start", "-n", "moe.shizuku.privileged.api/.MainActivity"], serial, timeout=20)
        show_result(r, "Commande Shizuku envoyée (vérifiez sur le téléphone).")
    elif c == "2":
        adb(["shell", "am", "start", "-a", "android.settings.APPLICATION_DEVELOPMENT_SETTINGS"], serial)
        say("Ouvre les options développeur. Sur MIUI/HyperOS, active 'Installer via USB' et 'Débogage USB (sécurité)' si besoin.", "info")
    elif c == "3":
        show_result(adb(["shell", "am", "start", "-n", "com.termux/.HomeActivity"], serial))
    elif c == "4":
        show_result(adb(["shell", "am", "start", "-n", "com.termux.api/.activities.TermuxAPIActivity"], serial))
    elif c == "5":
        show_result(adb(["shell", "pm", "grant", "com.termux", "android.permission.READ_EXTERNAL_STORAGE"], serial))
        adb(["shell", "pm", "grant", "com.termux", "android.permission.WRITE_EXTERNAL_STORAGE"], serial)
        say("Si refusé, utilisez 'termux-setup-storage' dans Termux.", "warn")
    elif c == "6":
        pkg = input("Package (ex com.termux) : ").strip() or "com.termux"
        show_result(adb(["shell", "pm", "grant", pkg, "android.permission.POST_NOTIFICATIONS"], serial))


def termux_automation_menu(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\nTermux / Automatisation:")
    print("  1. Désactiver optimisation batterie pour une appli")
    print("  2. Réactiver optimisation batterie")
    print("  3. Accorder permission spéciale (overlay/usage/accessibility settings)")
    print("  4. Enregistrer une macro (taps/swipes)")
    print("  5. Rejouer une macro")
    print("  6. Appliquer un profil (jeu/nuit/demo)")
    print("  0. Retour")
    c = input("Choix : ").strip()
    if c == "1":
        pkg = input("Package (ex com.termux) : ").strip()
        if pkg:
            show_result(adb(["shell", "dumpsys", "deviceidle", "whitelist", f"+{pkg}"], serial))
            say("Demande aussi sur le téléphone si nécessaire (batterie sans restriction).", "warn")
    elif c == "2":
        pkg = input("Package : ").strip()
        if pkg:
            show_result(adb(["shell", "dumpsys", "deviceidle", "whitelist", f"-{pkg}"], serial))
    elif c == "3":
        pkg = input("Package : ").strip()
        print("  a. Accès usage stats")
        print("  b. Affichage par-dessus (overlay)")
        print("  c. Modifier paramètres système")
        print("  d. Accès notifications")
        sub = input("Choix : ").strip().lower()
        actions = {
            "a": ("android.settings.USAGE_ACCESS_SETTINGS", None),
            "b": ("android.settings.action.MANAGE_OVERLAY_PERMISSION", pkg),
            "c": ("android.settings.action.MANAGE_WRITE_SETTINGS", pkg),
            "d": ("android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS", None),
        }
        if sub in actions:
            action, pkg_param = actions[sub]
            cmd = ["shell", "am", "start", "-a", action]
            if pkg_param:
                cmd += ["-d", f"package:{pkg_param}"]
            show_result(adb(cmd, serial))
        else:
            say("Choix invalide.", "error")
    elif c == "4":
        record_macro()
    elif c == "5":
        play_macro(serial)
    elif c == "6":
        apply_profile(serial)


def record_macro() -> None:
    name = input("Nom de la macro : ").strip()
    if not name:
        return
    print("Saisissez des actions. Types: tap x y | swipe x1 y1 x2 y2 ms | key KEYCODE | text HELLO | sleep MS | done")
    actions = []
    while True:
        line = input("macro> ").strip()
        if not line or line.lower() == "done":
            break
        actions.append(line)
    macros = load_config()
    m = macros.get("macros", {})
    m[name] = actions
    macros["macros"] = m
    save_config(macros)
    say(f"Macro '{name}' enregistrée ({len(actions)} actions).", "ok")


def play_macro(serial: str) -> None:
    cfg = load_config()
    macros = cfg.get("macros", {})
    if not macros:
        say("Aucune macro enregistrée.", "warn")
        return
    names = list(macros.keys())
    for i, n in enumerate(names, 1):
        print(f"  {i}. {n} ({len(macros[n])} actions)")
    c = input("Choix : ").strip()
    if not (c.isdigit() and 1 <= int(c) <= len(names)):
        return
    actions = macros[names[int(c)-1]]
    for a in actions:
        parts = a.split()
        if not parts:
            continue
        if parts[0] == "tap" and len(parts) == 3:
            adb(["shell", "input", "tap", parts[1], parts[2]], serial)
        elif parts[0] == "swipe" and len(parts) >= 5:
            adb(["shell", "input", "swipe"] + parts[1:6], serial)
        elif parts[0] == "key" and len(parts) == 2:
            adb(["shell", "input", "keyevent", parts[1]], serial)
        elif parts[0] == "text" and len(parts) >= 2:
            txt = a.split(" ", 1)[1].replace(" ", "%s")
            adb(["shell", "input", "text", txt], serial)
        elif parts[0] == "sleep" and len(parts) == 2:
            try: time.sleep(int(parts[1])/1000)
            except Exception: pass
        else:
            say(f"Action ignorée: {a}", "warn")
    say("Macro terminée.", "ok")


def apply_profile(serial: str) -> None:
    print("Profils: 1. Jeu  2. Nuit  3. Démo  4. Normal")
    c = input("Choix : ").strip()
    if c == "1":
        for k in ("window_animation_scale","transition_animation_scale","animator_duration_scale"):
            adb(["shell","settings","put","global",k,"0"], serial)
        adb(["shell","cmd","notification","set_dnd","on"], serial)
        say("Profil Jeu appliqué (animations off, DND on).", "ok")
    elif c == "2":
        adb(["shell","cmd","uimode","night","yes"], serial)
        adb(["shell","settings","put","system","screen_brightness","20"], serial)
        say("Profil Nuit appliqué.", "ok")
    elif c == "3":
        adb(["shell","settings","put","global","stay_on_while_plugged_in","7"], serial)
        adb(["shell","settings","put","system","screen_off_timeout","600000"], serial)
        adb(["shell","cmd","notification","set_dnd","on"], serial)
        say("Profil Démo appliqué (écran éveillé, DND).", "ok")
    elif c == "4":
        for k in ("window_animation_scale","transition_animation_scale","animator_duration_scale"):
            adb(["shell","settings","put","global",k,"1"], serial)
        adb(["shell","cmd","notification","set_dnd","off"], serial)
        adb(["shell","cmd","uimode","night","no"], serial)
        say("Profil Normal appliqué.", "ok")



# ------------------------- Network -------------------------

def network_menu(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\nRéseau:")
    print("  1. Infos réseau")
    print("  2. Activer/Désactiver Wi-Fi")
    print("  3. Activer/Désactiver données mobiles")
    print("  4. Activer/Désactiver Bluetooth")
    print("  5. Mode avion ON/OFF (attention: peut couper ADB Wi-Fi)")
    print("  6. DNS privé")
    print("  7. Proxy HTTP")
    print("  8. Port forwarding (adb forward)")
    print("  9. Reverse (adb reverse)")
    print(" 10. Test latence / débit (ping)")
    print("  0. Retour")
    c = input("Choix : ").strip()
    if c == "1":
        network_info(serial)
    elif c == "2":
        v = input("enable/disable : ").strip().lower()
        if v in {"enable","disable"}: show_result(adb(["shell","svc","wifi",v], serial))
    elif c == "3":
        v = input("enable/disable : ").strip().lower()
        if v in {"enable","disable"}: show_result(adb(["shell","svc","data",v], serial))
    elif c == "4":
        v = input("enable/disable : ").strip().lower()
        if v in {"enable","disable"}:
            show_result(adb(["shell","cmd","bluetooth_manager",v], serial))
    elif c == "5":
        v = input("1=ON, 0=OFF : ").strip()
        if v == "1":
            if not confirm("Le mode avion peut couper ADB Wi-Fi. Continuer ?", True): return
            adb(["shell","settings","put","global","airplane_mode_on","1"], serial)
            show_result(adb(["shell","am","broadcast","-a","android.intent.action.AIRPLANE_MODE","--ez","state","true"], serial))
        elif v == "0":
            adb(["shell","settings","put","global","airplane_mode_on","0"], serial)
            show_result(adb(["shell","am","broadcast","-a","android.intent.action.AIRPLANE_MODE","--ez","state","false"], serial))
    elif c == "6":
        host = input("Hostname DNS privé (vide = off, ex dns.adguard-dns.com) : ").strip()
        if host == "":
            adb(["shell","settings","put","global","private_dns_mode","off"], serial)
            say("DNS privé désactivé.", "ok")
        else:
            adb(["shell","settings","put","global","private_dns_mode","hostname"], serial)
            show_result(adb(["shell","settings","put","global","private_dns_specifier",host], serial))
    elif c == "7":
        host = input("Proxy host:port (vide = retirer) : ").strip()
        if host == "":
            show_result(adb(["shell","settings","put","global","http_proxy",":0"], serial))
        else:
            show_result(adb(["shell","settings","put","global","http_proxy",host], serial))
    elif c == "8":
        local = input("Port local (PC) : ").strip()
        remote = input("Port distant (téléphone) : ").strip()
        if local and remote:
            show_result(adb(["forward", f"tcp:{local}", f"tcp:{remote}"], serial))
    elif c == "9":
        remote = input("Port distant (téléphone) : ").strip()
        local = input("Port local (PC) : ").strip()
        if local and remote:
            show_result(adb(["reverse", f"tcp:{remote}", f"tcp:{local}"], serial))
    elif c == "10":
        host = input("Hôte Ã  ping [8.8.8.8] : ").strip() or "8.8.8.8"
        count = input("Nombre de paquets [5] : ").strip() or "5"
        r = adb(["shell", "ping", "-c", count, host], serial, timeout=60)
        print(r.output or r.stderr)


# ------------------------- Remote control / Data -------------------------

def remote_menu(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\nContrôle Ã  distance:")
    print("  1. Lecture/Pause média")
    print("  2. Piste suivante / précédente")
    print("  3. Volume +/- / muet")
    print("  4. Luminosité + / -")
    print("  5. Ouvrir URL")
    print("  6. Préparer SMS")
    print("  7. Lancer appel")
    print("  8. Créer alarme / minuteur")
    print("  9. Faire sonner le téléphone")
    print(" 10. Lire l'écran (UI dump) et cliquer par texte")
    print("  0. Retour")
    c = input("Choix : ").strip()
    if c == "1": adb(["shell","input","keyevent","85"], serial)
    elif c == "2":
        d = input("n=suivante, p=précédente : ").strip().lower()
        adb(["shell","input","keyevent","87" if d=="n" else "88"], serial)
    elif c == "3":
        d = input("+/-/m : ").strip()
        key = "24" if d=="+" else "25" if d=="-" else "164"
        adb(["shell","input","keyevent",key], serial)
    elif c == "4":
        d = input("+/- : ").strip()
        # adjust via settings brightness
        cur = adb(["shell","settings","get","system","screen_brightness"], serial).stdout.strip()
        try: val = int(cur)
        except: val = 128
        val = max(0, min(255, val + (20 if d=="+" else -20)))
        adb(["shell","settings","put","system","screen_brightness",str(val)], serial)
        say(f"Luminosité: {val}", "ok")
    elif c == "5": open_url(serial)
    elif c == "6":
        num = input("Numéro : ").strip()
        body = input("Message : ").strip()
        adb(["shell","am","start","-a","android.intent.action.SENDTO","-d",f"sms:{num}","--es","sms_body",body], serial)
        say("SMS préparé (Ã  envoyer sur le téléphone).", "ok")
    elif c == "7":
        num = input("Numéro : ").strip()
        adb(["shell","am","start","-a","android.intent.action.DIAL","-d",f"tel:{num}"], serial)
    elif c == "8":
        print("  a. Alarme  b. Minuteur")
        sub = input("Choix : ").strip().lower()
        if sub == "a":
            h = input("Heure (0-23) : ").strip(); m = input("Minute : ").strip()
            msg = input("Label : ").strip() or "Alarme"
            adb(["shell","am","start","-a","android.intent.action.SET_ALARM","--ei","android.intent.extra.alarm.HOUR",h,"--ei","android.intent.extra.alarm.MINUTES",m,"--es","android.intent.extra.alarm.MESSAGE",msg,"--ez","android.intent.extra.alarm.SKIP_UI","false"], serial)
        else:
            sec = input("Secondes : ").strip() or "60"
            msg = input("Label : ").strip() or "Minuteur"
            adb(["shell","am","start","-a","android.intent.action.SET_TIMER","--ei","android.intent.extra.alarm.LENGTH",sec,"--es","android.intent.extra.alarm.MESSAGE",msg,"--ez","android.intent.extra.alarm.SKIP_UI","false"], serial)
    elif c == "9":
        say("Ouverture de la sonnerie... (le téléphone doit être accessible)", "info")
        # best effort: open find my device sound via intent or max volume alarm
        adb(["shell","media","volume","--stream","3","--set","15"], serial)
        adb(["shell","am","start","-a","android.intent.action.VIEW","-d","https://www.google.com/android/find"], serial)
    elif c == "10":
        ui_dump_click(serial)


def ui_dump_click(serial: str) -> None:
    text = input("Texte du bouton Ã  chercher : ").strip()
    if not text:
        return
    remote = "/sdcard/_uidump.xml"
    r = adb(["shell","uiautomator","dump",remote], serial, timeout=20)
    if not r.ok:
        show_result(r); return
    local = CONFIG_DIR / "uidump.xml"
    run_live(["adb","-s",serial,"pull",remote,str(local)], timeout=20)
    adb(["shell","rm","-f",remote], serial)
    if not local.exists():
        say("Dump UI introuvable.", "error"); return
    xml = local.read_text(encoding="utf-8", errors="replace")
    # find bounds for text
    pattern = re.compile(r'text="([^"]*%s[^"]*)"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"' % re.escape(text), re.IGNORECASE)
    m = pattern.search(xml)
    if not m:
        # try content-desc
        pattern2 = re.compile(r'content-desc="([^"]*%s[^"]*)"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"' % re.escape(text), re.IGNORECASE)
        m = pattern2.search(xml)
    if not m:
        say("Texte introuvable Ã  l'écran.", "warn"); return
    x1,y1,x2,y2 = map(int, m.groups()[-4:])
    x = (x1+x2)//2; y=(y1+y2)//2
    say(f"Clic sur ({x},{y}) pour '{m.group(1)}'", "info")
    adb(["shell","input","tap",str(x),str(y)], serial)


def data_menu(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\nDonnées (certaines peuvent être bloquées par MIUI/Android):")
    print("  1. Exporter contacts (content provider)")
    print("  2. Exporter SMS")
    print("  3. Exporter journal d'appels")
    print("  4. Trier photos sauvegardées par date (dossier local)")
    print("  5. Détecter doublons photos (dossier local)")
    print("  6. Libérer espace (vider Download/Trash best-effort)")
    print("  0. Retour")
    c = input("Choix : ").strip()
    if c in {"1","2","3"}:
        out = prompt_folder("Dossier destination", "Exports_Android", create=True)
        if not out: return
        if c == "1":
            r = adb(["shell","content","query","--uri","content://contacts/phones/","--projection","display_name:number"], serial, timeout=60)
        elif c == "2":
            r = adb(["shell","content","query","--uri","content://sms/","--projection","address:date:body"], serial, timeout=60)
        else:
            r = adb(["shell","content","query","--uri","content://call_log/calls/","--projection","number:date:duration:type"], serial, timeout=60)
        name = { "1":"contacts.txt","2":"sms.txt","3":"calls.txt"}[c]
        dest = out / f"{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}_{name}"
        dest.write_text(r.output or r.stderr, encoding="utf-8", errors="replace")
        say(f"Export: {dest} (si vide, Android/MIUI a bloqué l'accès)", "warn" if not r.stdout else "ok")
    elif c == "4":
        sort_photos_local()
    elif c == "5":
        find_duplicate_photos()
    elif c == "6":
        cleanup_phone(serial)


def sort_photos_local() -> None:
    folder = prompt_folder("Dossier photos local", "", create=False)
    if not folder: return
    moved = 0
    for p in folder.rglob("*"):
        if not p.is_file(): continue
        if p.suffix.lower() not in {".jpg",".jpeg",".png",".heic",".mp4",".mov",".webp"}: continue
        ts = p.stat().st_mtime
        d = _dt.datetime.fromtimestamp(ts)
        dest = folder / f"{d.year:04d}" / f"{d.month:02d}"
        if dest in p.parents: continue
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / p.name
        if target.exists(): continue
        shutil.move(str(p), str(target))
        moved += 1
    say(f"Tri terminé. {moved} fichier(s) déplacés.", "ok")


def find_duplicate_photos() -> None:
    folder = prompt_folder("Dossier local Ã  analyser", "", create=False)
    if not folder: return
    say("Analyse des doublons (hash SHA-256)...", "info")
    seen: dict[str, Path] = {}
    dupes: list[tuple[Path, Path]] = []
    for p in folder.rglob("*"):
        if not p.is_file(): continue
        h = hashlib.sha256()
        try:
            with p.open('rb') as f:
                for chunk in iter(lambda: f.read(1024*1024), b''):
                    h.update(chunk)
        except Exception:
            continue
        digest = h.hexdigest()
        if digest in seen:
            dupes.append((p, seen[digest]))
        else:
            seen[digest] = p
    if not dupes:
        say("Aucun doublon trouvé.", "ok"); return
    print(f"\n{len(dupes)} doublon(s) trouvés:")
    for a,b in dupes[:100]:
        print(f"  - {a}\n    == {b}")
    if confirm("Supprimer les doublons (garder le premier) ?", True):
        for a,_ in dupes:
            try: a.unlink(); 
            except Exception: pass
        say("Doublons supprimés.", "ok")


def cleanup_phone(serial: str) -> None:
    targets = ["/sdcard/Download/.thumbnails", "/sdcard/Android/data/*/cache"]
    print("Nettoyage prudent (cache apps via adb):")
    if confirm("Vider les caches des applis (pm trim-caches) ?", True):
        show_result(adb(["shell","pm","trim-caches","999999999999"], serial, timeout=60))
    say("Pour les photos/dossiers, utilisez l'explorateur ou la sauvegarde puis suppression manuelle.", "info")



# ------------------------- Notifications -------------------------

def notifications_menu(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    print("\nNotifications:")
    print("  1. Lister notifications actives (dumpsys)")
    print("  2. Surveiller notifications en direct (logcat)")
    print("  3. Envoyer une notification sur le téléphone")
    print("  4. Activer/Désactiver Ne pas déranger")
    print("  0. Retour")
    c = input("Choix : ").strip()
    if c == "1":
        pkg = input("Filtrer par package (vide = tous) : ").strip().lower()
        r = adb(["shell","dumpsys","notification","--noredact"], serial, timeout=30)
        if not r.ok:
            show_result(r); return
        lines = []
        capture = False
        for line in r.stdout.splitlines():
            l = line.strip()
            if "NotificationRecord" in l or "pkg=" in l or "android.title=" in l or "android.text=" in l:
                if not pkg or pkg in l.lower():
                    lines.append(l[:300])
        print(f"\nNotifications (extraits):")
        for l in lines[:120]:
            print(" ", l)
        if not lines:
            print("  (aucune trouvée ou accès limité)")
    elif c == "2":
        say("Surveillance en direct (Ctrl+C pour arrêter)...", "info")
        cmd = ["adb","-s",serial,"logcat","-v","brief"]
        if SIMULATE:
            print(color("[SIMULATION]", "33"), " ".join(cmd)); return
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            assert proc.stdout
            for line in proc.stdout:
                if "Notification" in line or "notify" in line.lower():
                    print(line.rstrip()[:400])
        except KeyboardInterrupt:
            print()
        finally:
            try: proc.terminate()
            except Exception: pass
    elif c == "3":
        title = input("Titre : ").strip() or "ADB Toolkit"
        text = input("Message : ").strip() or "Hello"
        # Android cmd notification post (Android 8+)
        show_result(adb(["shell","cmd","notification","post","-S","bigtext","-t",title,"adbtoolkit",text], serial))
    elif c == "4":
        v = input("1=ON, 0=OFF : ").strip()
        show_result(adb(["shell","cmd","notification","set_dnd", "on" if v=="1" else "off"], serial))


# ------------------------- Health report / comfort -------------------------

def health_report(selected: Optional[str], config: dict[str, Any]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    say("Collecte des infos...", "info")
    model = adb(["shell","getprop","ro.product.model"], serial).stdout.strip()
    android = adb(["shell","getprop","ro.build.version.release"], serial).stdout.strip()
    batt = adb(["shell","dumpsys","battery"], serial).stdout
    storage = adb(["shell","df","-h","/data"], serial).stdout
    mem = adb(["shell","cat","/proc/meminfo"], serial).stdout
    net = get_device_ip(serial) or "?"
    now = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # extract battery level
    level = re.search(r"level:\s*(\d+)", batt)
    level_v = level.group(1) if level else "?"

    # save history point
    hist = config.get("health_history", [])
    hist.append({"ts": now, "battery": level_v})
    config["health_history"] = hist[-200:]
    save_config(config)

    rows = "".join(f"<tr><td>{h['ts']}</td><td>{h['battery']}%</td></tr>" for h in hist[-30:])
    html = f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Rapport santé - {model}</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:24px;background:#f6f7fb;color:#1b1f24}}
.card{{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:16px;margin-bottom:16px;box-shadow:0 1px 2px rgba(0,0,0,.04)}}
h1,h2{{margin:0 0 12px}} pre{{white-space:pre-wrap;background:#f3f4f6;padding:12px;border-radius:8px;overflow:auto}}
table{{border-collapse:collapse;width:100%}} td,th{{border-bottom:1px solid #eee;padding:8px;text-align:left}}
.badge{{display:inline-block;padding:4px 10px;border-radius:999px;background:#e8f5e9;color:#1b5e20;font-weight:600}}
</style></head><body>
<h1>Rapport santé ADB Toolkit</h1>
<p class="badge">Généré le {now}</p>
<div class="card"><h2>Appareil</h2><p><b>Modèle:</b> {model}<br><b>Android:</b> {android}<br><b>Série:</b> {serial}<br><b>IP:</b> {net}</p></div>
<div class="card"><h2>Batterie</h2><pre>{batt.strip()}</pre></div>
<div class="card"><h2>Stockage</h2><pre>{storage.strip()}</pre></div>
<div class="card"><h2>Mémoire</h2><pre>{chr(10).join(mem.splitlines()[:20])}</pre></div>
<div class="card"><h2>Historique batterie (local)</h2><table><tr><th>Date</th><th>Niveau</th></tr>{rows}</table></div>
</body></html>"""
    out = prompt_folder("Dossier de destination", "Rapports_Android", create=True)
    if not out: return
    dest = out / f"rapport_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
    dest.write_text(html, encoding="utf-8")
    say(f"Rapport HTML: {dest}", "ok")
    try:
        if os.name == "nt":
            os.startfile(str(dest))  # type: ignore
    except Exception:
        pass


def free_command(config: dict[str, Any]) -> None:
    hist = load_history()
    favs = config.get("cmd_favorites", [])
    print("\nCommande ADB libre. Préfixe 'adb' ajouté automatiquement si absent.")
    print("  !h = historique  !f = favoris  !s <nom> = sauver favori dernière cmd  Entrée=retour")
    last = ""
    while True:
        raw = input("adb> ").strip()
        if not raw:
            return
        if raw == "!h":
            for i, h in enumerate(hist[-20:], 1): print(f"  {i}. {h}")
            continue
        if raw == "!f":
            for i, h in enumerate(favs, 1): print(f"  {i}. {h}")
            if favs:
                sel = input("Numéro Ã  exécuter (Entrée=non) : ").strip()
                if sel.isdigit() and 1 <= int(sel) <= len(favs):
                    raw = favs[int(sel)-1]
                else:
                    continue
            else:
                continue
        if raw.startswith("!s "):
            name = raw[3:].strip()
            if last:
                favs.append(last)
                config["cmd_favorites"] = favs[-50:]
                save_config(config)
                say("Commande sauvegardée en favori.", "ok")
            continue
        parts = raw.split()
        if parts[0].lower() == "adb":
            parts = parts[1:]
        cmd = ["adb"] + parts
        last = " ".join(parts)
        hist.append(last)
        save_history(hist)
        say("Commande: " + " ".join(cmd), "info")
        rc = run_live(cmd, timeout=300)
        if rc != 0:
            say(f"Code retour: {rc}", "warn")


def show_log() -> None:
    if not LOG_PATH.exists():
        say("Aucun journal pour le moment.", "warn"); return
    lines = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
    print(color("\n--- Journal des actions (80 dernières) ---", "36"))
    for l in lines:
        print(l)



# ------------------------- Downloads (improved) -------------------------

def is_http_url(value: str) -> bool:
    parsed = urllib.parse.urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def http_open(url: str, timeout: int = 30, accept: str = "*/*"):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    return urllib.request.urlopen(request, timeout=timeout)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_github(url: str, allow_prerelease: bool = False, choose_version: bool = False) -> Optional[list[tuple[str, str]]]:
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        return None
    if len(parts) >= 4 and parts[2] == "releases" and parts[3] == "download":
        return None
    if len(parts) >= 3 and parts[2] in {"archive", "raw", "blob"}:
        return None
    owner, repo = parts[0], re.sub(r"\.git$", "", parts[1])
    if choose_version or allow_prerelease:
        api = f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=10"
    else:
        api = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    try:
        with http_open(api, accept="application/vnd.github+json") as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            say(f"Aucune release publiée pour {owner}/{repo}.", "error")
        elif e.code in {403, 429}:
            say("Limite de l'API GitHub atteinte, réessayez plus tard.", "error")
        else:
            say(f"GitHub a répondu HTTP {e.code}.", "error")
        return []
    except Exception as e:
        say(f"Impossible de contacter GitHub : {e}", "error")
        return []

    release = None
    if isinstance(data, list):
        releases = [r for r in data if isinstance(r, dict)]
        if not allow_prerelease:
            releases = [r for r in releases if not r.get("prerelease")]
        if not releases:
            say("Aucune release correspondante.", "warn")
            return []
        if choose_version:
            print("\nReleases disponibles:")
            for i, r in enumerate(releases[:10], 1):
                tag = r.get("tag_name", "?")
                pre = " (pre-release)" if r.get("prerelease") else ""
                print(f"  {i}. {tag}{pre}")
            c = input("Choix : ").strip()
            if c.isdigit() and 1 <= int(c) <= len(releases[:10]):
                release = releases[int(c)-1]
            else:
                return []
        else:
            release = releases[0]
    elif isinstance(data, dict):
        release = data
    else:
        return []

    assets = release.get("assets", []) if isinstance(release, dict) else []
    found = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name", ""))
        url_dl = str(asset.get("browser_download_url", ""))
        if name.lower().endswith(".apk") and is_http_url(url_dl):
            found.append((name, url_dl))
    if not found:
        say(f"La release de {owner}/{repo} ne contient aucun APK.", "warn")
    return found


def pick_assets(assets: list[tuple[str, str]], prefer_abi: str = "") -> list[tuple[str, str]]:
    if len(assets) <= 1:
        return assets
    # auto-pick by ABI
    if prefer_abi:
        abi_norm = prefer_abi.lower().replace("-", "_")
        matches = [a for a in assets if abi_norm in a[0].lower() or "universal" in a[0].lower() or "arm64" in a[0].lower() and "arm64" in abi_norm]
        if len(matches) == 1:
            say(f"APK sélectionné automatiquement pour {prefer_abi}: {matches[0][0]}", "ok")
            return matches
    print("\nPlusieurs APK disponibles :")
    for n, (name, _) in enumerate(assets, 1):
        print(f"  {n}. {name}")
    while True:
        ans = input("Numéro (t=tous, Entrée=annuler) : ").strip().lower()
        if not ans:
            return []
        if ans == "t":
            return assets
        if ans.isdigit() and 1 <= int(ans) <= len(assets):
            return [assets[int(ans)-1]]
        say("Choix invalide.", "error")


def filename_from_response(response, url: str) -> str:
    header = response.headers.get("Content-Disposition", "") or ""
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", header, re.IGNORECASE)
    name = urllib.parse.unquote(m.group(1)) if m else ""
    if not name:
        name = urllib.parse.unquote(Path(urllib.parse.urlparse(response.geturl() or url).path).name)
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    if not name:
        name = "telechargement"
    if not Path(name).suffix:
        name += ".apk"
    return name


def unique_path(folder: Path, name: str) -> Path:
    target = folder / name
    c = 1
    while target.exists():
        target = folder / f"{Path(name).stem} ({c}){Path(name).suffix}"
        c += 1
    return target


def download_file(url: str, folder: Path, name: Optional[str] = None, expected_sha256: str = "") -> Optional[Path]:
    partial: Optional[Path] = None
    try:
        with http_open(url, timeout=30) as response:
            filename = name or filename_from_response(response, url)
            target = unique_path(folder, re.sub(r'[\\/:*?"<>|]', "_", filename))
            partial = target.with_name(target.name + ".part")
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            print(f"Téléchargement : {target.name}")
            with partial.open("wb") as f:
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        pct = done * 100 // total
                        print(f"\r  {done/1_048_576:7.1f} / {total/1_048_576:.1f} Mo ({pct}%)", end="", flush=True)
                    else:
                        print(f"\r  {done/1_048_576:7.1f} Mo", end="", flush=True)
            print()
        if total and done != total:
            raise OSError("téléchargement incomplet")
        if target.suffix.lower() == ".apk":
            with partial.open("rb") as f:
                if f.read(2) != b"PK":
                    partial.unlink(missing_ok=True)
                    say("Ce lien ne mène pas Ã  un vrai APK.", "error")
                    return None
        digest = sha256_file(partial)
        say(f"SHA-256: {digest}", "info")
        if expected_sha256 and expected_sha256.lower() != digest.lower():
            partial.unlink(missing_ok=True)
            say("Empreinte SHA-256 invalide ! Fichier supprimé.", "error")
            return None
        partial.replace(target)
        say(f"Enregistré : {target}", "ok")
        return target
    except urllib.error.HTTPError as e:
        say(f"Le serveur a répondu HTTP {e.code}.", "error")
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        say(f"Échec du téléchargement : {e}", "error")
    except KeyboardInterrupt:
        print(); say("Téléchargement annulé.", "warn")
    if partial is not None:
        try: partial.unlink(missing_ok=True)
        except OSError: pass
    return None


def download_urls(urls: list[str], selected: Optional[str], config: dict[str, Any]) -> None:
    folder = prompt_folder("Dossier de téléchargement", config.get("download_dir", str(Path.cwd() / DEFAULT_DOWNLOAD_DIR)), create=True)
    if not folder:
        return
    config["download_dir"] = str(folder)
    save_config(config)

    # detect device ABI for smart selection
    prefer_abi = ""
    serial = selected
    if not serial:
        devs = devices()
        if len(devs) == 1:
            serial = devs[0][0]
    if serial:
        prefer_abi = adb(["shell","getprop","ro.product.cpu.abi"], serial, timeout=10).stdout.strip()

    allow_pre = confirm("Inclure les préversions GitHub ?", default_no=True)
    choose_ver = confirm("Choisir une version précise (GitHub) ?", default_no=True)
    verify_sha = input("SHA-256 attendu (vide = ignorer) : ").strip()

    downloaded: list[Path] = []
    for url in urls:
        if not is_http_url(url):
            say(f"Lien ignoré (http/https attendu) : {url}", "error")
            continue
        print(f"\n→ {url}")
        assets = resolve_github(url, allow_prerelease=allow_pre, choose_version=choose_ver)
        if assets is None:
            path = download_file(url, folder, expected_sha256=verify_sha)
            if path: downloaded.append(path)
            continue
        for name, asset_url in pick_assets(assets, prefer_abi=prefer_abi):
            path = download_file(asset_url, folder, name, expected_sha256=verify_sha if len(assets) == 1 else "")
            if path: downloaded.append(path)

    apks = [p for p in downloaded if p.suffix.lower() == ".apk"]
    say(f"{len(downloaded)} fichier(s) téléchargé(s).", "ok" if downloaded else "warn")
    if not apks:
        return
    if not confirm("Installer maintenant sur l'appareil ?", default_no=False):
        return
    serial = choose_device(selected)
    if serial:
        grant = confirm("Accorder toutes les permissions (-g) ?", default_no=True)
        failures = 0
        for i, apk in enumerate(apks, 1):
            print(f"[{i}/{len(apks)}] {apk.name}")
            args = ["install", "-r"] + (["-g"] if grant else []) + [str(apk)]
            r = adb(args, serial, timeout=600)
            if r.ok: say("Installé.", "ok")
            else:
                failures += 1; say(r.output or "Échec.", "error")
        say("Installation terminée." if not failures else f"Terminé avec {failures} échec(s).", "ok" if not failures else "warn")



FDROID_CATEGORIES = {
    "Internet": [
        ("org.mozilla.fennec_fdroid", "Fennec (Firefox)"),
        ("org.torproject.torbrowser", "Tor Browser"),
        ("com.duckduckgo.mobile.android", "DuckDuckGo Browser"),
        ("de.marmaro.krt.ffupdater", "FFUpdater"),
        ("org.chromium.chrome", "Chromium"),
    ],
    "Messagerie": [
        ("org.telegram.messenger", "Telegram (FOSS)"),
        ("org.thoughtcrime.securesms", "Signal"),
        ("eu.siacs.conversations", "Conversations (XMPP)"),
        ("im.vector.app", "Element"),
        ("org.briarproject.briar.android", "Briar"),
    ],
    "Multimédia": [
        ("org.videolan.vlc", "VLC"),
        ("org.schabi.newpipe", "NewPipe"),
        ("com.fox2code.mmm", "Fox's Magisk Module Manager"),
        ("io.github.muntashirakon.Music", "Metro Music"),
        ("org.jellyfin.mobile", "Jellyfin"),
    ],
    "Système / Utilitaires": [
        ("com.termux", "Termux"),
        ("com.termux.api", "Termux:API"),
        ("moe.shizuku.privileged.api", "Shizuku"),
        ("org.fdroid.fdroid", "F-Droid"),
        ("com.looker.droidify", "Droid-ify"),
        ("eu.darken.sdmse", "SD Maid 2/SE"),
        ("com.machiav3lli.backup", "Neo Backup"),
        ("net.gsantner.markor", "Markor"),
    ],
    "Sécurité / Vie privée": [
        ("com.beemdevelopment.aegis", "Aegis (2FA)"),
        ("org.keepassdx", "KeePassDX"),
        ("com.kunzisoft.keepass.libre", "KeePassDX (Libre)"),
        ("net.ivpn.client", "IVPN"),
        ("org.protonvpn.android", "ProtonVPN"),
    ],
    "Développement": [
        ("com.termux", "Termux"),
        ("com.itsaky.androidide", "AndroidIDE"),
        ("org.godotengine.editor.v4", "Godot Editor"),
    ],
    "Fichiers / Réseau": [
        ("com.github.catfriend1.syncthingandroid", "Syncthing-Fork"),
        ("org.nextcloud.client", "Nextcloud"),
        ("com.owncloud.android", "ownCloud"),
        ("org.amoradi.syncopoli", "Syncopoli"),
    ],
}

def fdroid_download_package(pkg: str, selected: Optional[str], config: dict[str, Any]) -> None:
    pkg = pkg.strip()
    if not pkg:
        return
    api = f"https://f-droid.org/api/v1/packages/{urllib.parse.quote(pkg)}"
    say(f"Récupération info F-Droid pour {pkg}...", "info")
    try:
        with http_open(api, accept="application/json") as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as e:
        say(f"Impossible de récupérer le package F-Droid: {e}", "error")
        return
    suggested = data.get("suggestedVersionCode")
    packages = data.get("packages", [])
    chosen = None
    if suggested:
        for p in packages:
            if p.get("versionCode") == suggested:
                chosen = p
                break
    if not chosen and packages:
        chosen = packages[0]
    if not chosen:
        say("Aucune version trouvée.", "error")
        return
    vcode = chosen.get("versionCode")
    vname = chosen.get("versionName", "?")
    apk_name = f"{pkg}_{vcode}.apk"
    url = f"https://f-droid.org/repo/{apk_name}"
    say(f"Version: {vname} (code {vcode})", "ok")
    download_urls([url], selected, config)


def fdroid_browser(selected: Optional[str], config: dict[str, Any]) -> None:
    while True:
        print(color("\n=== F-Droid (par catégories) ===", "36"))
        cats = list(FDROID_CATEGORIES.keys())
        for i, cat in enumerate(cats, 1):
            print(f"  {i}. {cat}")
        print("  S. Rechercher / entrer un nom de package")
        print("  0. Retour")
        c = input("Choix : ").strip().lower()
        if c in {"0", ""}:
            return
        if c == "s":
            pkg = input("Nom du package (ex: org.mozilla.fennec_fdroid) : ").strip()
            if pkg:
                fdroid_download_package(pkg, selected, config)
            continue
        if c.isdigit() and 1 <= int(c) <= len(cats):
            cat = cats[int(c)-1]
            apps = FDROID_CATEGORIES[cat]
            print(color(f"\n--- {cat} ---", "36"))
            for i, (pkg, label) in enumerate(apps, 1):
                print(f"  {i}. {label} ({pkg})")
            print("  0. Retour")
            a = input("Choix : ").strip()
            if a.isdigit() and 1 <= int(a) <= len(apps):
                fdroid_download_package(apps[int(a)-1][0], selected, config)
        else:
            say("Choix invalide.", "error")


def download_links(selected: Optional[str], config: dict[str, Any]) -> None:
    print("\nCollez un ou plusieurs liens (séparés par un espace) :")
    print("  - lien direct vers un .apk")
    print("  - lien de dépôt GitHub (le dernier APK est trouvé automatiquement)")
    urls = input("Lien(s) : ").replace(",", " ").split()
    if urls:
        download_urls(urls, selected, config)


def saved_links(config: dict[str, Any]) -> dict[str, str]:
    links = config.get("links")
    return {str(k): str(v) for k, v in links.items()} if isinstance(links, dict) else {}


def link_catalog(selected: Optional[str], config: dict[str, Any]) -> None:
    while True:
        custom = saved_links(config)
        catalog = {**DEFAULT_LINKS, **custom}
        names = list(catalog)
        print(color("\nCatalogue de liens APK", "36"))
        for n, name in enumerate(names, 1):
            origin = "" if name in custom else " (inclus)"
            print(f"  {n}. {name}{origin}\n     {catalog[name]}")
        print("\n  Numéro(s)=télécharger (ex 1 3)  a=ajouter  s=supprimer  u=check updates GitHub  Entrée=retour")
        ans = input("Choix : ").strip().lower()
        if not ans:
            return
        if ans == "a":
            name = input("Nom : ").strip()
            url = input("Lien (direct ou dépôt GitHub) : ").strip()
            if not name or not is_http_url(url):
                say("Nom et lien http/https requis.", "error"); continue
            custom[name] = url
            config["links"] = custom
            save_config(config)
            say(f"« {name} » ajouté.", "ok")
        elif ans == "s":
            name = input("Nom exact Ã  supprimer : ").strip()
            if name in custom:
                del custom[name]; config["links"] = custom; save_config(config)
                say(f"« {name} » supprimé.", "ok")
            elif name in DEFAULT_LINKS:
                say("Ce lien est inclus dans le script et ne peut pas être supprimé.", "warn")
            else:
                say("Nom introuvable.", "error")
        elif ans == "u":
            check_catalog_updates(catalog)
        else:
            nums = ans.replace(",", " ").split()
            if not all(x.isdigit() and 1 <= int(x) <= len(names) for x in nums):
                say("Choix invalide.", "error"); continue
            download_urls([catalog[names[int(x)-1]] for x in nums], selected, config)
            return


def check_catalog_updates(catalog: dict[str, str]) -> None:
    print("\nVérification des releases GitHub...")
    for name, url in catalog.items():
        parsed = urllib.parse.urlparse(url)
        if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
            continue
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) < 2:
            continue
        owner, repo = parts[0], re.sub(r"\.git$", "", parts[1])
        api = f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
        try:
            with http_open(api, accept="application/vnd.github+json") as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            tag = data.get("tag_name", "?")
            pub = data.get("published_at", "?")
            say(f"{name}: dernière release {tag} ({pub})", "ok")
        except Exception as e:
            say(f"{name}: impossible de vérifier ({e})", "warn")


def configure(config: dict[str, Any]) -> None:
    print(f"\nConfiguration : {CONFIG_PATH}")
    print(f"Dossier APK : {config.get('apk_dir', 'non défini')}")
    print(f"Dossier sauvegarde : {config.get('backup_dir', 'non défini')}")
    print(f"Dossier téléchargements : {config.get('download_dir', 'non défini')}")
    print(f"Dossier captures : {config.get('screenshot_dir', 'non défini')}")
    print(f"Couleurs : {'désactivées' if config.get('no_color') else 'activées'}")
    print(f"Simulation : {'activée' if config.get('simulate') else 'désactivée'}")
    if confirm("Modifier le dossier APK ?", True):
        f = prompt_folder("Nouveau dossier APK"); 
        if f: config["apk_dir"] = str(f)
    if confirm("Modifier le dossier de sauvegarde ?", True):
        raw = input("Nouveau dossier de sauvegarde : ").strip()
        if raw: config["backup_dir"] = str(clean_path(raw))
    if confirm("Modifier le dossier de téléchargements ?", True):
        raw = input("Nouveau dossier de téléchargements : ").strip()
        if raw: config["download_dir"] = str(clean_path(raw))
    if confirm("Basculer couleurs on/off ?", True):
        config["no_color"] = not bool(config.get("no_color"))
    if confirm("Basculer mode simulation ?", True):
        config["simulate"] = not bool(config.get("simulate"))
    save_config(config)
    say("Configuration enregistrée.", "ok")


# ------------------------- Menus -------------------------

def menu_device(selected: Optional[str], config: dict[str, Any]) -> Optional[str]:
    while True:
        print(color("\n=== Connexion / Appareil ===", "36"))
        print("  1. Connecter Wi-Fi (IP:PORT)")
        print("  2. Appairage sans fil (adb pair)")
        print("  3. Passage en Wi-Fi via USB (tcpip 5555)")
        print("  4. Détection automatique (mDNS)")
        print("  5. Lister les appareils")
        print("  6. Choisir l'appareil actif")
        print("  7. Gérer favoris (nom + IP)")
        print("  8. Reconnecter dernier appareil")
        print("  9. Ouvrir shell Android")
        print(" 10. Infos appareil")
        print(" 11. Redémarrer serveur ADB")
        print(" 12. Déconnecter")
        print("  0. Retour")
        c = input("Choix : ").strip()
        if c == "0" or c == "": return selected
        if c == "1": connect()
        elif c == "2": pair_device()
        elif c == "3": wifi_via_usb(selected)
        elif c == "4": detect_mdns()
        elif c == "5": list_devices()
        elif c == "6":
            d = choose_device(selected)
            if d:
                selected = d
                config["last_serial"] = d
                save_config(config)
                say(f"Appareil actif: {selected}", "ok")
        elif c == "7":
            r = manage_favorites(config)
            if r: selected = r; config["last_serial"] = r; save_config(config)
        elif c == "8":
            r = reconnect_last(config)
            if r: selected = r
        elif c == "9": open_shell(selected)
        elif c == "10": device_info(selected)
        elif c == "11": restart_adb()
        elif c == "12": disconnect()
        else: say("Choix invalide.", "error")


def menu_files(selected: Optional[str], config: dict[str, Any]) -> None:
    while True:
        print(color("\n=== Fichiers / Sauvegarde ===", "36"))
        print("  1. Explorateur de fichiers Android")
        print("  2. Push (PC -> Android)")
        print("  3. Pull (Android -> PC)")
        print("  4. Sauvegarde (datée / incrémentale / perso)")
        print("  5. Restauration vers le téléphone")
        print("  6. Recherche des gros fichiers")
        print("  0. Retour")
        c = input("Choix : ").strip()
        if c in {"0",""}: return
        if c == "1": file_explorer(selected)
        elif c == "2": push_file(selected)
        elif c == "3": pull_file(selected)
        elif c == "4": backup(selected, config)
        elif c == "5": restore_backup(selected, config)
        elif c == "6": find_large_files(selected)
        else: say("Choix invalide.", "error")


def menu_screen(selected: Optional[str], config: dict[str, Any]) -> None:
    while True:
        print(color("\n=== Écran / Contrôle ===", "36"))
        print("  1. Capture d'écran")
        print("  2. Enregistrement vidéo")
        print("  3. Miroir (scrcpy)")
        print("  4. Envoyer du texte")
        print("  5. Envoyer une touche")
        print("  6. Ouvrir une URL")
        print("  0. Retour")
        c = input("Choix : ").strip()
        if c in {"0",""}: return
        if c == "1": screenshot(selected, config)
        elif c == "2": screen_record(selected, config)
        elif c == "3": scrcpy_launch(selected)
        elif c == "4": send_text(selected)
        elif c == "5": send_key(selected)
        elif c == "6": open_url(selected)
        else: say("Choix invalide.", "error")


def menu_diagnostics(selected: Optional[str], config: dict[str, Any]) -> None:
    while True:
        print(color("\n=== Diagnostic ===", "36"))
        print("  1. Batterie")
        print("  2. RAM / CPU / top processus")
        print("  3. Logcat (export)")
        print("  4. Bugreport")
        print("  5. Infos réseau")
        print("  6. Rapport santé HTML")
        print("  0. Retour")
        c = input("Choix : ").strip()
        if c in {"0",""}: return
        if c == "1": battery_info(selected)
        elif c == "2": perf_info(selected)
        elif c == "3": logcat_export(selected)
        elif c == "4": bugreport(selected)
        elif c == "5": network_info(selected)
        elif c == "6": health_report(selected, config)
        else: say("Choix invalide.", "error")


def menu_system(selected: Optional[str]) -> None:
    while True:
        print(color("\n=== Système / Redmi / Termux ===", "36"))
        print("  1. Redémarrage (normal/recovery/bootloader)")
        print("  2. Réglages (DPI, résolution, animations, sombre, veille)")
        print("  3. Menu Redmi / MIUI / HyperOS")
        print("  4. Termux / Automatisation / Profils")
        print("  0. Retour")
        c = input("Choix : ").strip()
        if c in {"0",""}: return
        if c == "1": reboot_menu(selected)
        elif c == "2": system_tweaks(selected)
        elif c == "3": redmi_menu(selected)
        elif c == "4": termux_automation_menu(selected)
        else: say("Choix invalide.", "error")


def menu_more(selected: Optional[str], config: dict[str, Any]) -> None:
    while True:
        print(color("\n=== Plus ===", "36"))
        print("  1. Réseau (toggles, DNS, proxy, forward/reverse, ping)")
        print("  2. Contrôle Ã  distance (média, SMS, appel, alarme, sonnerie, UI)")
        print("  3. Données (contacts/SMS/appels, tri photos, doublons)")
        print("  4. Notifications")
        print("  5. Commande ADB libre (historique/favoris)")
        print("  6. Voir le journal des actions")
        print("  7. Mode simulation ON/OFF")
        print("  0. Retour")
        c = input("Choix : ").strip()
        if c in {"0",""}: return
        if c == "1": network_menu(selected)
        elif c == "2": remote_menu(selected)
        elif c == "3": data_menu(selected)
        elif c == "4": notifications_menu(selected)
        elif c == "5": free_command(config)
        elif c == "6": show_log()
        elif c == "7":
            global SIMULATE
            SIMULATE = not SIMULATE
            config["simulate"] = SIMULATE
            save_config(config)
            say(f"Mode simulation: {'ON' if SIMULATE else 'OFF'}", "ok")
        else: say("Choix invalide.", "error")



def disk_usage(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    r = adb(["shell", "df", "-h"], serial, timeout=20)
    if r.ok:
        print("\nEspace disque:\n" + r.stdout)
    else:
        show_result(r)


def restart_adb() -> None:
    stopped = adb(["kill-server"], timeout=15)
    started = adb(["start-server"], timeout=15)
    if stopped.ok and started.ok:
        say("Serveur ADB redémarré.", "ok")
    else:
        show_result(started)


def disconnect() -> None:
    addr = input("Adresse Ã  déconnecter (Entrée = toutes) : ").strip()
    show_result(adb(["disconnect", addr] if addr else ["disconnect"], timeout=15), "Déconnexion effectuée.")


def install_apk_flow(selected: Optional[str]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    install_apk(serial)


def install_folder_flow(selected: Optional[str], config: dict[str, Any]) -> None:
    serial = choose_device(selected)
    if not serial:
        return
    folder = prompt_folder("Dossier contenant les APK", config.get("apk_dir", ""))
    if not folder:
        return
    apks = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".apk")
    if not apks:
        say("Aucun APK trouvé.", "warn"); return
    config["apk_dir"] = str(folder); save_config(config)
    grant = confirm("Accorder toutes les permissions (-g) ?", default_no=True)
    failures = 0
    for i, apk in enumerate(apks, 1):
        print(f"[{i}/{len(apks)}] {apk.name}")
        args = ["install","-r"] + (["-g"] if grant else []) + [str(apk)]
        r = adb(args, serial, timeout=600)
        if r.ok: say("Installé.", "ok")
        else: failures += 1; say(r.output or "Échec.", "error")
    say("Terminé." if not failures else f"Terminé avec {failures} échec(s).", "ok" if not failures else "warn")


# ------------------------- Main menu -------------------------

def print_banner(selected: Optional[str], config: dict[str, Any]) -> None:
    sim = color(" [SIMULATION]", "33") if SIMULATE else ""
    title = f"{APP_NAME} v{VERSION}{sim}"
    sub = "Toolkit ADB complet — menu par catégories"
    status = f"Appareil: {selected or 'auto'}"
    width = 72
    border = "+" + "-" * (width + 2) + "+"
    def line(t=""):
        print(f"| {t:<{width}} |")
    print(border)
    line(title.center(width))
    line(sub.center(width))
    line(status[:width])
    print(border)
    items = [
        ("1", "Connexion / Appareil (pair, Wi-Fi, favoris, mDNS)"),
        ("2", "Applications (liste, désinstall, extraction, permissions)"),
        ("3", "Fichiers / Sauvegarde (explorateur, push/pull, restore)"),
        ("4", "Écran / Contrôle (capture, vidéo, scrcpy, touches)"),
        ("5", "Diagnostic (batterie, RAM, logcat, bugreport, rapport)"),
        ("6", "Système / Redmi / Termux / Automatisation"),
        ("7", "Réseau / Contrôle distant / Données / Notifications"),
        ("8", "Téléchargements APK (GitHub, SHA-256, catalogue)"),
        ("9", "Outils & confort (config, commande libre, journal, sim)"),
        ("0", "Quitter"),
    ]
    for k, label in items:
        line(f"  {k}. {label}")
    print(border)


def self_update_script() -> int:
    url = "https://raw.githubusercontent.com/BEGY02300/adb-toolkit/main/adb_toolkit.py"
    print("Téléchargement de la dernière version depuis GitHub...")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
        text = data.decode("utf-8")
        if "ADB Toolkit" not in text or "def main" not in text:
            print("Contenu téléchargé invalide.")
            return 1
        target = Path(__file__).resolve()
        backup = target.with_suffix('.py.bak')
        if target.exists():
            shutil.copy2(target, backup)
        target.write_text(text, encoding="utf-8")
        print(f"Mise à jour installée: {target}")
        print(f"Sauvegarde: {backup}")
        return 0
    except Exception as e:
        print(f"Erreur mise à jour: {e}")
        return 1


def main() -> int:
    global SIMULATE, NO_COLOR
    _enable_vt()
    args = parse_args()
    config = load_config()
    if getattr(args, 'self_update', False):
        return self_update_script()
    NO_COLOR = bool(config.get("no_color")) or args.no_color
    SIMULATE = bool(config.get("simulate")) or args.sim

    # drag-and-drop APK: if first arg is a file path
    if args.apk:
        if not check_adb():
            return 1
        serial = choose_device(None)
        if not serial:
            return 1
        apk = clean_path(args.apk)
        if apk.exists() and apk.suffix.lower() == ".apk":
            grant = confirm(f"Installer {apk.name} ? Accorder permissions (-g) ?", default_no=True)
            cmd_args = ["install","-r"] + (["-g"] if grant else []) + [str(apk)]
            r = adb(cmd_args, serial, timeout=600)
            show_result(r, f"{apk.name} installé.")
            return 0 if r.ok else 1
        # if it's a link
        if is_http_url(args.apk):
            download_urls([args.apk], serial, config)
            return 0

    # non-interactive modes
    if args.screenshot or args.backup or args.info or args.list_devices:
        if not check_adb():
            return 1
        selected = args.serial or config.get("last_serial")
        if args.list_devices:
            list_devices(); return 0
        if args.info:
            device_info(selected); return 0
        if args.screenshot:
            screenshot(selected, config); return 0
        if args.backup:
            # quick backup by key/name
            serial = choose_device(selected)
            if not serial: return 1
            key = args.backup.strip().lower()
            mapping = {"dcim":"1","photos":"1","download":"2","downloads":"2","whatsapp":"3"}
            choice = mapping.get(key, key)
            if choice in BACKUP_SOURCES:
                label, source = BACKUP_SOURCES[choice]
                dest_root = Path(config.get("backup_dir", str(Path.cwd() / "Sauvegarde_Android")))
                dest = dest_root / _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                dest.mkdir(parents=True, exist_ok=True)
                rc = run_live(["adb","-s",serial,"pull",source,str(dest)], timeout=7200)
                return 0 if rc == 0 else 1
            say("Backup inconnu. Utilisez dcim/downloads/whatsapp ou 1/2/3.", "error")
            return 1

    if not check_adb():
        return 1

    selected: Optional[str] = None
    last_serial = config.get("last_serial")
    if last_serial:
        avail = devices()
        if any(s == last_serial for s, _ in avail):
            selected = last_serial
            say(f"Dernier appareil détecté: {selected}", "ok")
        else:
            # try reconnect wifi
            if re.fullmatch(r"[^\s:]+:\d{1,5}", str(last_serial)):
                r = adb(["connect", str(last_serial)], timeout=10)
                if r.ok and "connected to" in r.output.lower():
                    selected = str(last_serial)
                    say(f"Reconnecté Ã  {selected}", "ok")

    while True:
        try:
            if not args.no_clear:
                os.system("cls" if os.name == "nt" else "clear")
            print_banner(selected, config)
            choice = input("\nVotre choix : ").strip()
            if choice == "0":
                say("Fermeture du toolkit. À bientôt !")
                return 0
            elif choice == "1":
                selected = menu_device(selected, config) or selected
            elif choice == "2":
                apps_menu(selected, config)
            elif choice == "3":
                menu_files(selected, config)
            elif choice == "4":
                menu_screen(selected, config)
            elif choice == "5":
                menu_diagnostics(selected, config)
            elif choice == "6":
                menu_system(selected)
            elif choice == "7":
                menu_more(selected, config)
            elif choice == "8":
                while True:
                    print(color("\n=== Téléchargements APK ===", "36"))
                    print("  1. Télécharger depuis un lien (auto)")
                    print("  2. Catalogue de liens")
                    print("  3. F-Droid par catégories")
                    print("  0. Retour")
                    c = input("Choix : ").strip()
                    if c == "1": download_links(selected, config)
                    elif c == "2": link_catalog(selected, config)
                    elif c == "3": fdroid_browser(selected, config)
                    elif c in {"0",""}: break
            elif choice == "9":
                while True:
                    print(color("\n=== Outils & confort ===", "36"))
                    print("  1. Configuration")
                    print("  2. Commande ADB libre")
                    print("  3. Journal des actions")
                    print("  4. Mode simulation ON/OFF")
                    print("  5. Redémarrer serveur ADB")
                    print("  6. Espace disque téléphone")
                    print("  0. Retour")
                    c = input("Choix : ").strip()
                    if c == "1": configure(config); NO_COLOR = bool(config.get("no_color")); SIMULATE = bool(config.get("simulate"))
                    elif c == "2": free_command(config)
                    elif c == "3": show_log()
                    elif c == "4":
                        SIMULATE = not SIMULATE; config["simulate"]=SIMULATE; save_config(config); say(f"Simulation: {'ON' if SIMULATE else 'OFF'}", "ok")
                    elif c == "5": restart_adb()
                    elif c == "6": disk_usage(selected)
                    elif c in {"0",""}: break
            else:
                say("Choix invalide.", "error")
            pause()
        except (KeyboardInterrupt, EOFError):
            print()
            say("Action annulée. Retour au menu.")
            try: pause()
            except Exception: return 0


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="ADB Toolkit - interface interactive pour ADB.", epilog="Glissez un APK sur le script pour l'installer.")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    p.add_argument("--no-clear", action="store_true", help="ne pas effacer l'écran")
    p.add_argument("--no-color", action="store_true", help="désactiver les couleurs")
    p.add_argument("--sim", action="store_true", help="mode simulation (n'exécute pas adb)")
    p.add_argument("--screenshot", action="store_true", help="prendre une capture et quitter")
    p.add_argument("--backup", metavar="TYPE", help="sauvegarde rapide (dcim|downloads|whatsapp) et quitter")
    p.add_argument("--info", action="store_true", help="afficher infos appareil et quitter")
    p.add_argument("--list-devices", action="store_true", help="lister appareils et quitter")
    p.add_argument("--serial", help="serial/IP de l'appareil cible")
    p.add_argument("apk", nargs="?", help="APK Ã  installer (drag-and-drop) ou URL")
    p.add_argument("--self-update", action="store_true", help="mettre à jour le script depuis GitHub")
    return p.parse_args()


if __name__ == "__main__":
    sys.exit(main())

