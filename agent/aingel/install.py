"""AINGEL-Setup.exe: installs AINGEL for every user of the computer (administrator), starts it with Windows, adds it to the
Start menu and to «Agregar o quitar programas», and asks Chrome, Edge and Brave to install the AINGEL extension from
the AINGEL server (signed .crx, like Atalaya).
It stores nothing about the person: the account and its data live in AINGEL on the web."""

import ctypes as C
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import winreg

from . import api, win
from .actions import NO_WINDOW

NAME = "AINGEL"
EXE = "AINGEL.exe"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\AINGEL"
POLICIES = [r"SOFTWARE\Policies\Google\Chrome", r"SOFTWARE\Policies\Microsoft\Edge", r"SOFTWARE\Policies\BraveSoftware\Brave"]
EDGE_STORE = "https://edge.microsoft.com/extensionwebstorebase/v1/crx"


def machine_dir():
    return os.path.join(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles", r"C:\Program Files"), NAME)


def user_dir():
    return os.path.join(os.environ["LOCALAPPDATA"], "Programs", NAME)


def start_menu(machine):
    base = os.environ["ProgramData"] if machine else os.environ["APPDATA"]
    return os.path.join(base, r"Microsoft\Windows\Start Menu\Programs")


def installed_here():
    here = os.path.normcase(os.path.dirname(sys.executable))
    return here in (os.path.normcase(machine_dir()), os.path.normcase(user_dir()))


def shortcut(path, target, args="", description=""):
    script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); $s.TargetPath=$env:TGT; $s.Arguments=$env:ARGS; "
              "$s.Description=$env:DESC; $s.IconLocation=$env:TGT+',0'; $s.Save()")
    env = {**os.environ, "LNK": path, "TGT": target, "ARGS": args, "DESC": description}
    subprocess.run(["powershell", "-NoProfile", "-Command", script], env=env, creationflags=NO_WINDOW, timeout=30)


def stop_running():
    subprocess.run(["taskkill", "/f", "/im", EXE], capture_output=True, creationflags=NO_WINDOW)


def domain_joined():
    """Chrome and Edge accept extensions from outside their stores only on computers joined to a domain."""
    name, status = C.c_wchar_p(), C.c_int()
    if C.windll.netapi32.NetGetJoinInformation(None, C.byref(name), C.byref(status)) != 0:
        return False
    C.windll.netapi32.NetApiBufferFree(name)
    return status.value == 3  # NetSetupDomainName


def _valid_id(value):
    return isinstance(value, str) and len(value) == 32 and value.isalpha() and value.islower()


def extension_config():
    """{policy path: (id, update URL)} for each browser, or {} when there is nothing that browser would accept.
    Store sources (Chrome Web Store, Edge Add-ons) work on any computer; this server's update.xml (like Atalaya)
    only on computers joined to a domain."""
    try:
        with urllib.request.urlopen(api.server() + "/api/v1/agent/config/", timeout=10) as response:
            config = json.loads(response.read())
    except (OSError, ValueError) as error:
        logging.error("configuración de la extensión no disponible: %r", error)
        return {}
    ext_id, update = config.get("extension_id", ""), config.get("extension_update", "")
    if not _valid_id(ext_id) or not isinstance(update, str):
        return {}
    in_domain = domain_joined()
    entries = {}
    if update.startswith("https://clients2.google.com/") or (update.startswith("/") and in_domain):
        url = update if update.startswith("https://") else api.server() + update
        entries[POLICIES[0]] = entries[POLICIES[2]] = (ext_id, url)  # Chrome and Brave
        if in_domain:
            entries[POLICIES[1]] = (ext_id, url)
    edge_id = config.get("edge_extension_id", "")
    if _valid_id(edge_id):
        entries[POLICIES[1]] = (edge_id, EDGE_STORE)
    return entries


def _values(key):
    values, i = {}, 0
    while True:
        try:
            name, value, _ = winreg.EnumValue(key, i)
        except OSError:
            return values
        values[name] = value
        i += 1


def add_extension_policy(entries):
    """Chrome, Edge and Brave install the AINGEL extension by themselves, and the extension reads which server to use
    from its own policy (needs admin)."""
    flags = winreg.KEY_ALL_ACCESS | winreg.KEY_WOW64_64KEY
    for policy, (ext_id, update_url) in entries.items():
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, policy + r"\ExtensionInstallForcelist", 0, flags) as key:
            values = _values(key)
            mine = [name for name, value in values.items() if str(value).startswith(ext_id + ";")]
            slot = mine[0] if mine else next(str(n) for n in range(1, 1000) if str(n) not in values)
            winreg.SetValueEx(key, slot, 0, winreg.REG_SZ, f"{ext_id};{update_url}")
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, policy + rf"\3rdparty\extensions\{ext_id}\policy", 0, flags) as key:
            winreg.SetValueEx(key, "server", 0, winreg.REG_SZ, api.server())


def remove_extension_policy():
    for ext_id in filter(_valid_id, get_installed_extension().split(",")):
        _remove_extension(ext_id)


def _remove_extension(ext_id):
    flags = winreg.KEY_ALL_ACCESS | winreg.KEY_WOW64_64KEY
    for policy in POLICIES:
        try:
            with winreg.OpenKeyEx(winreg.HKEY_LOCAL_MACHINE, policy + r"\ExtensionInstallForcelist", 0, flags) as key:
                for name, value in _values(key).items():
                    if str(value).startswith(ext_id + ";"):
                        winreg.DeleteValue(key, name)
        except OSError:
            pass
        for sub in (rf"\3rdparty\extensions\{ext_id}\policy", rf"\3rdparty\extensions\{ext_id}"):
            try:
                winreg.DeleteKeyEx(winreg.HKEY_LOCAL_MACHINE, policy + sub, winreg.KEY_WOW64_64KEY, 0)
            except OSError:
                pass


def get_installed_extension():
    try:
        with winreg.OpenKeyEx(winreg.HKEY_LOCAL_MACHINE, UNINSTALL, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            return winreg.QueryValueEx(key, "AingelExtension")[0]
    except OSError:
        return ""


def install(machine):
    if not getattr(sys, "frozen", False):
        raise OSError("solo el programa compilado se instala")
    target_dir = machine_dir() if machine else user_dir()
    hive = winreg.HKEY_LOCAL_MACHINE if machine else winreg.HKEY_CURRENT_USER
    stop_running()
    os.makedirs(target_dir, exist_ok=True)
    target = os.path.join(target_dir, EXE)
    shutil.copy2(sys.executable, target)
    with open(os.path.join(target_dir, "server.txt"), "w", encoding="utf-8") as f:
        f.write(api.server())
    flags = winreg.KEY_ALL_ACCESS | winreg.KEY_WOW64_64KEY
    with winreg.CreateKeyEx(hive, RUN, 0, flags) as key:
        winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{target}"')
    menu = start_menu(machine)
    shortcut(os.path.join(menu, "AINGEL.lnk"), target, "--listen", "Hablar con AINGEL")
    shortcut(os.path.join(menu, "Detener AINGEL.lnk"), target, "--stop", "Detener AINGEL")
    extension = extension_config() if machine else {}
    ext = ",".join(sorted({ext_id for ext_id, _ in extension.values()}))
    if machine:
        try:
            remove_extension_policy()  # what an earlier version set (for example, one the browsers now block)
        except OSError:
            pass
    with winreg.CreateKeyEx(hive, UNINSTALL, 0, flags) as key:
        for name, value in {"DisplayName": "AINGEL", "DisplayVersion": api.VERSION, "Publisher": "Mapatech Studio",
                            "DisplayIcon": target, "InstallLocation": target_dir, "UninstallString": f'"{target}" --uninstall',
                            "URLInfoAbout": api.server(), "AingelExtension": ext}.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
    if extension:
        try:
            add_extension_policy(extension)
        except OSError:
            pass
    return target


def uninstall():
    machine = os.path.normcase(os.path.dirname(sys.executable)) == os.path.normcase(machine_dir())
    if machine and not win.is_admin():
        win.run_as_admin(sys.executable, "--uninstall")
        return
    stop_running_others()
    hive = winreg.HKEY_LOCAL_MACHINE if machine else winreg.HKEY_CURRENT_USER
    if machine:
        remove_extension_policy()
    for path in (RUN,):
        try:
            with winreg.OpenKeyEx(hive, path, 0, winreg.KEY_ALL_ACCESS | winreg.KEY_WOW64_64KEY) as key:
                winreg.DeleteValue(key, NAME)
        except OSError:
            pass
    try:
        winreg.DeleteKeyEx(hive, UNINSTALL, winreg.KEY_WOW64_64KEY, 0)
    except OSError:
        pass
    menu = start_menu(machine)
    for name in ("AINGEL.lnk", "Detener AINGEL.lnk"):
        try:
            os.remove(os.path.join(menu, name))
        except OSError:
            pass
    api.forget_token()
    folder = os.path.dirname(sys.executable)
    # The running program cannot delete itself: a hidden script keeps trying until it has closed.
    script = os.path.join(tempfile.gettempdir(), "aingel-quitar.cmd")
    lines = ["@echo off", "chcp 65001 >nul", "for /l %%i in (1,1,90) do (", "  ping 127.0.0.1 -n 2 >nul",
             f'  rmdir /s /q "{folder}" 2>nul', f'  if not exist "{folder}" goto done', ")", ":done", 'del "%~f0"']
    with open(script, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")
    subprocess.Popen(["cmd", "/c", script], creationflags=NO_WINDOW, cwd=tempfile.gettempdir())
    win.message_box("AINGEL se quitó de esta computadora. Tu cuenta sigue en la web.")


def stop_running_others():
    me = os.getpid()
    subprocess.run(["taskkill", "/f", "/im", EXE, "/fi", f"PID ne {me}"], capture_output=True, creationflags=NO_WINDOW)


def start_as_user(target):
    """From the elevated installer, start AINGEL as the signed-in person (not as administrator)."""
    subprocess.Popen(["explorer.exe", target], creationflags=NO_WINDOW)


def setup():
    """AINGEL-Setup.exe without arguments: ask for administrator rights and install for the whole computer."""
    if "--install" in sys.argv:
        machine = "--user" not in sys.argv
        try:
            target = install(machine)
        except OSError as error:
            win.message_box(f"No pude instalar AINGEL: {error}", flags=0x10)
            return
        if machine:
            start_as_user(target)
        else:
            subprocess.Popen([target], creationflags=NO_WINDOW)
        return
    if win.is_admin():
        start_as_user(install(True))
        return
    passthrough = " ".join(f'"{a}"' for a in sys.argv[1:])
    if win.run_as_admin(sys.executable, ("--install " + passthrough).strip()):
        return
    # Without administrator rights: install only for this Windows user (no browser policies).
    target = install(False)
    subprocess.Popen([target], creationflags=NO_WINDOW)
