"""What AINGEL can do on the computer. Each action returns the sentence AINGEL says afterwards."""

import io
import json
import math
import os
import re
import subprocess
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

from PIL import ImageGrab

from . import win

NO_WINDOW = 0x08000000
ACTIONS = [
    "describe_screen", "describe_image", "open_website", "search_web", "play_video", "control_media", "read_page",
    "click_on_page", "browser_navigate", "open_app", "window_control", "type_text", "press_keys", "click_on_screen",
    "find_file", "system_control",
]


def plain(text):
    text = unicodedata.normalize("NFD", str(text).lower())
    return re.sub(r"\s+", " ", "".join(c for c in text if unicodedata.category(c) != "Mn")).strip(" .!?¿¡,")


def open_target(target):
    os.startfile(target)


# ---------- web ----------

SITES = [
    (r"you ?tube", "https://www.youtube.com/", "YouTube"),
    (r"gmail|correo( de google)?|mi correo", "https://mail.google.com/", "Gmail"),
    (r"outlook|hotmail", "https://outlook.live.com/mail/", "Outlook"),
    (r"google", "https://www.google.com/", "Google"),
    (r"(google )?(maps|mapas)", "https://www.google.com/maps", "Google Maps"),
    (r"(google )?(noticias|news)", "https://news.google.com/?hl=es-419&gl=EC&ceid=EC:es-419", "Google Noticias"),
    (r"facebook", "https://www.facebook.com/", "Facebook"),
    (r"instagram", "https://www.instagram.com/", "Instagram"),
    (r"whatsapp( web)?|wasap", "https://web.whatsapp.com/", "WhatsApp Web"),
    (r"twitter|x", "https://x.com/", "X"),
    (r"tik ?tok", "https://www.tiktok.com/", "TikTok"),
    (r"netflix", "https://www.netflix.com/", "Netflix"),
    (r"spotify", "https://open.spotify.com/", "Spotify"),
    (r"wikipedia|wiki", "https://es.wikipedia.org/", "Wikipedia"),
    (r"amazon", "https://www.amazon.com/", "Amazon"),
    (r"mercado ?libre", "https://www.mercadolibre.com.ec/", "Mercado Libre"),
    (r"linkedin", "https://www.linkedin.com/", "LinkedIn"),
    (r"el universo", "https://www.eluniverso.com/", "El Universo"),
    (r"el comercio", "https://www.elcomercio.com/", "El Comercio"),
    (r"primicias", "https://www.primicias.ec/", "Primicias"),
    (r"(el )?iess", "https://www.iess.gob.ec/", "IESS"),
    (r"(el )?sri", "https://www.sri.gob.ec/", "SRI"),
]


def site_url(spoken):
    s = re.sub(r"^(la |el )?(pagina|sitio|web)( de| del)? ", "", plain(spoken))
    for pattern, url, name in SITES:
        if re.fullmatch(pattern, s):
            return url, name
    host = s.replace(" ", "")
    if re.fullmatch(r"(https?://)?[a-z0-9-]+(\.[a-z0-9-]+)+(/\S*)?", host):
        return (host if host.startswith("http") else "https://" + host), re.sub(r"^https?://|/$", "", host)
    return "https://www.google.com/search?q=" + urllib.parse.quote(spoken), spoken


def youtube_first(query):
    """The first real video for a search, read from YouTube's results page (no ads, no shorts, no mixes)."""
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query) + "&hl=es&gl=EC"
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
                                                   "Accept-Language": "es-419,es;q=0.9"})
    with urllib.request.urlopen(request, timeout=15) as response:
        html = response.read().decode("utf-8", "replace")
    for match in re.finditer(r'"videoRenderer":\{"videoId":"([\w-]{11})".{0,4000}?"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', html):
        return match.group(1), json.loads('"' + match.group(2) + '"')
    match = re.search(r'"videoId":"([\w-]{11})"', html)
    return (match.group(1), query) if match else (None, None)


# ---------- programs ----------

APP_ALIASES = {
    "bloc de notas": ["notepad", "bloc de notas"], "notas": ["notepad", "bloc de notas"],
    "calculadora": ["calculator", "calculadora"], "explorador": ["explorador de archivos", "file explorer"],
    "explorador de archivos": ["explorador de archivos", "file explorer"], "mis archivos": ["explorador de archivos", "file explorer"],
    "configuracion": ["configuración", "settings"], "ajustes": ["configuración", "settings"],
    "navegador": ["google chrome", "microsoft edge"], "chrome": ["google chrome"], "edge": ["microsoft edge"],
    "word": ["word"], "excel": ["excel"], "powerpoint": ["powerpoint"], "camara": ["cámara", "camera"],
    "fotos": ["fotos", "photos"], "correo": ["outlook", "correo", "mail"], "reloj": ["reloj", "clock", "alarmas"],
    "alarma": ["reloj", "clock", "alarmas"], "paint": ["paint"], "terminal": ["terminal", "windows powershell"],
    "tienda": ["microsoft store"], "musica": ["spotify", "reproductor multimedia", "media player"],
}
SPECIAL_APPS = {"explorador de archivos": "explorer.exe", "file explorer": "explorer.exe", "configuración": "ms-settings:", "settings": "ms-settings:"}


class Apps:
    def __init__(self):
        self.items, self.loaded = [], 0.0
        threading.Thread(target=self.refresh, daemon=True).start()

    def refresh(self):
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
                                 capture_output=True, timeout=30, creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
            data = json.loads(out or "[]")
            self.items = [(d["Name"], d["AppID"]) for d in (data if isinstance(data, list) else [data]) if d.get("Name") and d.get("AppID")]
            self.loaded = time.monotonic()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    def find(self, spoken):
        if not self.items or time.monotonic() - self.loaded > 600:
            self.refresh()
        wanted = plain(re.sub(r"^(el|la|los|las|un|una|mi|programa|aplicacion|app)\s+", "", plain(spoken)))
        names = [wanted] + APP_ALIASES.get(wanted, [])
        best, score = None, 0
        for name, app_id in self.items:
            have = plain(name)
            for i, want in enumerate(names):
                want = plain(want)
                s = 100 if have == want else 80 if have.startswith(want + " ") or have.endswith(" " + want) else 60 if want in have else (
                    40 if all(w in have.split() for w in want.split()) else 0)
                s -= i  # the words the person said win over aliases
                if s > score and len(want) > 1:
                    best, score = (name, app_id), s
        if best:
            return best
        for exe in [EXE_NAMES.get(plain(n), plain(n).replace(" ", "") + ".exe") for n in names]:
            path = app_path(exe)
            if path:
                return os.path.splitext(exe)[0].capitalize(), path
        for want in names:
            if plain(want) in SPECIAL_APPS:
                return want, SPECIAL_APPS[plain(want)]
        return None


EXE_NAMES = {"chrome": "chrome.exe", "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe",
             "firefox": "firefox.exe", "brave": "brave.exe", "word": "winword.exe", "excel": "excel.exe", "powerpoint": "powerpnt.exe"}


def app_path(exe):
    """Programs registered in «App Paths» (Chrome, Office…) even without a Start menu entry."""
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + exe) as key:
                path = winreg.QueryValue(key, None).strip('"')
                if os.path.exists(path):
                    return path
        except OSError:
            continue
    return None


def launch(app_id):
    if os.path.isabs(app_id):
        subprocess.Popen([app_id], creationflags=NO_WINDOW)
    elif app_id.endswith(":") or (app_id.endswith(".exe") and "\\" not in app_id):
        subprocess.Popen(["explorer.exe", app_id] if app_id.endswith(":") else [app_id], creationflags=NO_WINDOW)
    else:
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id], creationflags=NO_WINDOW)


# ---------- files ----------

STOP = {"mi", "mis", "el", "la", "los", "las", "un", "una", "de", "del", "que", "se", "llama", "archivo", "documento", "carpeta", "foto", "fotos", "imagen", "video", "cancion"}
KINDS = {"foto": (".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif"), "imagen": (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"),
         "video": (".mp4", ".mov", ".mkv", ".avi"), "cancion": (".mp3", ".m4a", ".wav", ".flac"),
         "documento": (".docx", ".doc", ".pdf", ".txt", ".odt", ".xlsx", ".pptx")}
FOLDERS = {"Desktop": "Escritorio", "Documents": "Documentos", "Downloads": "Descargas", "Pictures": "Imágenes", "Music": "Música", "Videos": "Videos"}


def find_files(spoken, limit=40000):
    words = plain(spoken).split()
    kinds = tuple(ext for w in words for ext in KINDS.get(w, ()))
    terms = [w for w in words if w not in STOP] or words
    home = os.path.expanduser("~")
    roots = []
    for base in (home, os.path.join(home, "OneDrive")):
        roots += [(os.path.join(base, f), label) for f, label in FOLDERS.items() if os.path.isdir(os.path.join(base, f))]
    found, seen = [], 0
    for root, label in roots:
        for path, dirs, files in os.walk(root):
            depth = path[len(root):].count(os.sep)
            dirs[:] = [d for d in dirs if not d.startswith((".", "$")) and d not in ("node_modules", "AppData") and depth < 5]
            for name in files:
                seen += 1
                stem, ext = os.path.splitext(name)
                have = plain(re.sub(r"[_\-.]+", " ", stem))
                hits = sum(1 for t in terms if t in have)
                if hits:
                    score = hits * 10 + (5 if kinds and ext.lower() in kinds else 0) + (3 if have == " ".join(terms) else 0)
                    found.append((score, os.path.getmtime(os.path.join(path, name)), os.path.join(path, name), name, label))
            if seen > limit:
                break
    found.sort(key=lambda f: (-f[0], -f[1]))
    return found


# ---------- screen ----------

def screenshot(region=None, max_side=1600):
    """JPEG of the main screen (or a window), and the factor to turn its pixels back into screen pixels."""
    image = ImageGrab.grab(bbox=region) if region else ImageGrab.grab()
    scale = max(image.size) / max_side if max(image.size) > max_side else 1.0
    if scale > 1:
        image = image.resize((round(image.width / scale), round(image.height / scale)))
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=82)
    return out.getvalue(), scale, image.size


class Runner:
    """Runs one action from the conversation. `ask` speaks a question and returns the spoken answer."""

    def __init__(self, client, ask, say):
        self.client, self.ask, self.say = client, ask, say
        self.apps = Apps()

    def run(self, action, model_text):
        name, args = action["name"], action.get("arguments", {})
        method = getattr(self, "do_" + name, None)
        if not method:
            return model_text or "Eso todavía no lo puedo hacer en la computadora."
        return method(**args)

    # -- screen --
    def do_describe_screen(self, focus="", **_):
        jpeg, _, _ = screenshot()
        return self.client.look(jpeg, "screen", focus=focus).get("text") or "No pude ver la pantalla."

    def do_describe_image(self, focus="", psychological=False, **_):
        hwnd, _ = win.foreground()
        left, top, right, bottom = win.window_rect(hwnd) if hwnd else (0, 0, 0, 0)
        region = (max(0, left), max(0, top), right, bottom) if right - left > 200 and bottom - top > 200 else None
        jpeg, _, _ = screenshot(region)
        result = self.client.look(jpeg, "drawing", focus=focus)
        return result.get("text") or "No encontré una imagen en la ventana de enfrente."

    def do_read_page(self, question="", **_):
        jpeg, _, _ = screenshot()
        focus = question or "Lee en voz alta lo importante de la página o documento que está abierto: título y texto principal."
        return self.client.look(jpeg, "screen", focus=focus).get("text") or "No pude leer la pantalla."

    def do_click_on_screen(self, target, **_):
        foreground, _ = win.foreground()
        if not foreground:
            return "No hay una ventana enfrente."
        jpeg, scale, (width, height) = screenshot()
        matches = self.client.look(jpeg, target=target).get("matches") or []
        if not matches:
            return f"No encontré «{target}» en la pantalla."
        box = matches[0].get("box_2d") if isinstance(matches[0], dict) else None
        if (not isinstance(box, list) or len(box) != 4
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1000 for v in box)
                or box[0] >= box[2] or box[1] >= box[3]):
            return "No pude ubicar el elemento con seguridad."
        x = (box[1] + box[3]) / 2000 * width * scale
        y = (box[0] + box[2]) / 2000 * height * scale
        # Any click could submit or delete something, even when its requested label seems harmless.
        if not self.ask(f"¿Presiono «{target}»?"):
            return "No lo presioné."
        if win.foreground()[0] != foreground:
            return "La ventana cambió; no presioné nada."
        win.click(x, y)
        return f"Listo, presioné «{target}»."

    do_click_on_page = do_click_on_screen

    # -- web --
    def do_open_website(self, site, **_):
        url, name = site_url(site)
        open_target(url)
        return f"Abrí {name}. ¿Qué video quieres que ponga?" if "youtube.com" in url else f"Abrí {name}."

    def do_search_web(self, query, where="google", **_):
        url = ("https://www.youtube.com/results?search_query=" if where == "youtube" else "https://www.google.com/search?q=") + urllib.parse.quote(query)
        open_target(url)
        return f"Busqué «{query}»."

    def do_play_video(self, query, **_):
        try:
            video, title = youtube_first(query)
        except OSError:
            video, title = None, None
        if not video:
            open_target("https://www.youtube.com/results?search_query=" + urllib.parse.quote(query))
            return f"Abrí los resultados de «{query}» en YouTube."
        open_target(f"https://www.youtube.com/watch?v={video}")
        return f"Pongo «{title}»."

    def do_control_media(self, command, **_):
        keys = {"pause": ("play_pause", "Pausado."), "play": ("play_pause", "Sigue."), "next": ("next_track", "Siguiente."),
                "previous": ("prev_track", "Anterior."), "mute": ("mute", "Silenciado."), "unmute": ("mute", "Con sonido.")}
        if command in keys:
            win.press(keys[command][0])
            return keys[command][1]
        if command in ("louder", "quieter"):
            win.tap("volume_up" if command == "louder" else "volume_down", 5)
            return "Más fuerte." if command == "louder" else "Más bajo."
        if command in ("forward", "rewind"):
            win.press("l" if command == "forward" else "j")  # YouTube: 10 seconds
            return "Adelanté." if command == "forward" else "Retrocedí."
        if command == "skip_ad":
            return self.do_click_on_screen("botón Omitir anuncio")
        return "No conozco ese control."

    def do_browser_navigate(self, command, **_):
        keys = {"back": (("alt", "left"), "Regresé."), "forward": (("alt", "right"), "Avancé."), "reload": (("f5",), "Recargué."),
                "close": (("ctrl", "w"), "Cerré la pestaña.")}
        combo, said = keys[command]
        win.press(*combo)
        return said

    # -- programs and windows --
    def do_open_app(self, name, **_):
        found = self.apps.find(name)
        if not found:
            return f"No encontré un programa llamado «{name}»."
        launch(found[1])
        return f"Abrí {found[0]}."

    def do_window_control(self, command, app="", **_):
        if command == "switch":
            wanted = plain(app)
            exe_alias = {"word": "winword.exe", "excel": "excel.exe", "powerpoint": "powerpnt.exe", "chrome": "chrome.exe", "edge": "msedge.exe",
                         "explorador": "explorer.exe", "bloc de notas": "notepad.exe", "navegador": "chrome.exe"}
            for hwnd, title, exe in win.top_windows():
                if wanted and (wanted in plain(title) or exe == exe_alias.get(wanted, "-") or wanted.replace(" ", "") + ".exe" == exe):
                    win.bring_to_front(hwnd)
                    return f"Estás en {title}."
            return f"No hay una ventana abierta de {app}."
        hwnd, title = win.foreground()
        if not hwnd:
            return "No hay una ventana enfrente."
        if command == "close":
            win.close_window(hwnd)
            return f"Cerré {title}." if title else "Cerré la ventana."
        win.show_window(hwnd, 6 if command == "minimize" else 3)
        return "Minimicé la ventana." if command == "minimize" else "Maximicé la ventana."

    def do_type_text(self, text, **_):
        foreground, _ = win.foreground()
        if not foreground or not self.ask("¿Escribo el texto en la ventana actual?"):
            return "No escribí nada."
        if win.foreground()[0] != foreground:
            return "La ventana cambió; no escribí nada."
        win.type_text(text)
        return "Escrito."

    def do_press_keys(self, keys, **_):
        parts = keys.lower().split("+")
        if any(p not in win.VK for p in parts):
            return "No conozco esa tecla."
        foreground, _ = win.foreground()
        if not foreground or not self.ask(f"¿Presiono {keys} en la ventana actual?"):
            return "No presioné ninguna tecla."
        if win.foreground()[0] != foreground:
            return "La ventana cambió; no presioné ninguna tecla."
        win.press(*parts)
        return "Hecho."

    def do_find_file(self, name, **_):
        found = find_files(name)
        if not found:
            return f"No encontré un archivo que se llame «{name}»."
        _, _, path, filename, label = found[0]
        open_target(path)
        others = len(found) - 1
        return f"Abrí «{os.path.splitext(filename)[0]}», de {label}." + (f" Hay {others} archivos más parecidos." if others > 1 else "")

    def do_system_control(self, command, **_):
        if command == "battery":
            percent, plugged = win.battery()
            if percent is None:
                return "Esta computadora no tiene batería, está conectada a la corriente."
            return f"La batería está al {percent} por ciento" + (", y cargando." if plugged else ".")
        if command == "lock":
            win.lock()
            return "Bloqueé la computadora."
        questions = {"sleep": "¿Suspendo la computadora?", "shutdown": "¿Apago la computadora?", "restart": "¿Reinicio la computadora?"}
        if not self.ask(questions[command]):
            return "No hice nada."
        if command == "sleep":
            self.say("Suspendo la computadora.")
            win.sleep_pc()
            return ""
        subprocess.Popen(["shutdown", "/s" if command == "shutdown" else "/r", "/t", "10"], creationflags=NO_WINDOW)
        return "La apago en diez segundos." if command == "shutdown" else "La reinicio en diez segundos."
