"""The voice loop: Alt+Shift+A (or the Start menu icon) → beep → the person talks → AINGEL acts and answers aloud."""

import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import winsound

from . import api, win
from .actions import ACTIONS, NO_WINDOW, Runner

YES = re.compile(r"^(s[ií]|dale|hazlo|confirmo|claro|ok|okay|de acuerdo|yes|sure|go ahead|correcto|por favor)(?=$|[\s,.!])", re.I)
LISTEN_EVENT = "Local\\AINGELListen"
STOP_EVENT = "Local\\AINGELStop"
HOTKEY_LISTEN = 1


def beep_start():
    winsound.Beep(880, 90)
    winsound.Beep(1320, 90)


def beep_end():
    winsound.Beep(1100, 80)
    winsound.Beep(700, 90)


class Assistant:
    def __init__(self, token):
        self.client = api.Client(token)
        self.history = []
        self.busy = threading.Lock()
        self.stop_audio = threading.Event()
        self.stop_recording = threading.Event()
        self.recording = False
        self.local_voice = None
        self.runner = Runner(self.client, self.ask, self.say)

    # ---------- voice out ----------
    def say(self, text):
        text = (text or "").strip()
        if not text:
            return
        self.stop_audio.clear()
        for chunk in chunks(text):
            if self.stop_audio.is_set():
                return
            try:
                audio = self.client.voice(chunk)
            except api.ApiError:
                audio = None
            if audio:
                path = os.path.join(tempfile.gettempdir(), f"aingel-voz-{os.getpid()}.mp3")
                with open(path, "wb") as f:
                    f.write(audio)
                win.play_mp3(path, self.stop_audio)
            else:
                say_local(chunk, self.stop_audio)

    # ---------- voice in ----------
    def listen(self):
        self.stop_recording.clear()
        self.recording = True
        try:
            beep_start()
            wav = win.record(self.stop_recording)
        finally:
            self.recording = False
        beep_end()
        if not wav:
            return ""
        try:
            return self.client.transcribe(wav).strip()
        except api.ApiError as error:
            self.say(problem(error))
            return None

    def ask(self, question):
        self.say(question + " Di sí para confirmar.")
        answer = self.listen() or ""
        return bool(YES.match(answer.strip()))

    # ---------- one turn ----------
    def turn(self):
        if not self.busy.acquire(blocking=False):
            return
        try:
            follow = True
            while follow:
                text = self.listen()
                if text is None:
                    return
                if not text:
                    self.say("No te escuché.")
                    return
                if re.fullmatch(r"(gracias|nada|olv[ií]dalo|cancela(r)?|ya est[aá]|silencio)[.!]*", text.strip(), re.I):
                    winsound.Beep(600, 120)
                    return
                answer = self.reply(text)
                self.say(answer)
                # A question back («¿Qué video quieres que ponga?») keeps listening without the shortcut.
                follow = answer.rstrip().endswith("?") and not self.stop_audio.is_set()
        finally:
            self.busy.release()

    def reply(self, text):
        _, window = win.foreground()
        try:
            result = self.client.converse(text, ACTIONS, self.history[-10:], window[:200])
        except api.ApiError as error:
            return problem(error)
        action = result.get("action")
        answer = result.get("text", "")
        if action:
            try:
                answer = self.runner.run(action, answer)
            except api.ApiError as error:
                answer = problem(error)
            except Exception:  # noqa: BLE001 - a failed action must never close the agent
                answer = "No pude hacerlo."
        self.history += [{"role": "user", "text": text[:1000]}, {"role": "assistant", "text": (answer or "")[:1000]}]
        self.history = self.history[-12:]
        return answer

    # ---------- shortcut ----------
    def pressed(self):
        if self.recording:
            self.stop_recording.set()  # second press: «ya terminé de hablar»
        elif self.busy.locked():
            self.stop_audio.set()  # pressed while AINGEL talks: stop and listen again
            threading.Thread(target=self._after_stop, daemon=True).start()
        else:
            threading.Thread(target=self.turn, daemon=True).start()

    def _after_stop(self):
        for _ in range(100):
            if not self.busy.locked():
                break
            time.sleep(0.05)
        self.turn()


def chunks(text, size=1100):
    parts, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if len(current) + len(sentence) + 1 > size and current:
            parts.append(current)
            current = ""
        current = (current + " " + sentence).strip()[:size]
    return parts + ([current] if current else [])


def problem(error):
    code = getattr(error, "code", "")
    if code == "offline":
        return "No tengo conexión a internet."
    if code in ("extension_token_invalid", "not_authenticated") or getattr(error, "status", 0) == 401:
        return "Tengo que conectarme de nuevo a tu cuenta. Abre AINGEL desde el menú Inicio."
    if "rate" in code or getattr(error, "status", 0) == 429:
        return "Estoy recibiendo muchas solicitudes. Intenta en un minuto."
    return "No pude responder. Intenta otra vez."


def say_local(text, stop=None):
    """Windows' own voice: used before pairing and when the AINGEL voice is not available."""
    script = ("[Console]::InputEncoding=[Text.Encoding]::UTF8; Add-Type -AssemblyName System.Speech; "
              "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$v=$s.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -like 'es-*'}|select -First 1; "
              "if($v){$s.SelectVoice($v.VoiceInfo.Name)}; $s.Rate=0; $s.Speak([Console]::In.ReadToEnd())")
    try:
        process = subprocess.Popen(["powershell", "-NoProfile", "-Command", script], stdin=subprocess.PIPE, creationflags=NO_WINDOW)
        process.stdin.write(text.encode("utf-8"))
        process.stdin.close()
        while process.poll() is None:
            if stop is not None and stop.is_set():
                process.kill()
                break
            time.sleep(0.05)
    except OSError:
        pass


# ---------- pairing ----------

def pair():
    client = api.Client()
    try:
        start = client.pair_start()
    except api.ApiError:
        say_local("No pude conectarme a AINGEL. Revisa el internet y vuelve a abrir AINGEL.")
        return None
    url = api.server() + start["path"]
    if not getattr(sys, "frozen", False):
        print("pairing:", url, flush=True)
    webbrowser.open(url)
    code = " ".join(start["user_code"])
    threading.Thread(target=win.message_box, args=(
        f"Para conectar esta computadora, abre AINGEL en el navegador con tu cuenta y presiona «Conectar».\n\nCódigo: {start['user_code']}\n\n{url}",),
        daemon=True).start()
    say_local(f"Abrí AINGEL en el navegador. Inicia sesión y presiona Conectar. El código es {code}.")
    deadline = time.monotonic() + start.get("expires_in", 600)
    while time.monotonic() < deadline:
        time.sleep(start.get("interval", 2))
        try:
            result = client.pair_poll(start["device_code"])
        except api.ApiError as error:
            if error.status == 404:
                break
            continue
        if result.get("token"):
            api.save_token(result["token"], result.get("name", ""))
            return result
    say_local("El código venció. Abre AINGEL otra vez desde el menú Inicio.")
    return None


def main():
    win.dpi_aware()
    if "--stop" in sys.argv:
        win.signal_event(STOP_EVENT)
        return
    if "--forget" in sys.argv:
        api.forget_token()
    mutex = win.single_instance("Local\\AINGELAgent")
    if not mutex:
        win.signal_event(LISTEN_EVENT)  # already running: opening it again means «escúchame»
        return
    listen_event, stop_event = win.named_event(LISTEN_EVENT), win.named_event(STOP_EVENT)

    token = api.load_token()
    welcome = None
    if not token:
        paired = pair()
        if not paired:
            return
        token, welcome = paired["token"], paired.get("name", "")
    assistant = Assistant(token)
    try:
        assistant.client.hello()
    except api.ApiError as error:
        if error.status in (401, 403, 404):
            api.forget_token()
            say_local("Tengo que conectarme de nuevo a tu cuenta.")
            paired = pair()
            if not paired:
                return
            assistant = Assistant(paired["token"])
            welcome = paired.get("name", "")

    main_thread = win.thread_id()
    hotkey = win.register_hotkey(HOTKEY_LISTEN, win.MOD_ALT | win.MOD_SHIFT, ord("A")) or win.register_hotkey(
        HOTKEY_LISTEN, win.MOD_CONTROL | win.MOD_ALT, ord("A"))
    shortcut = "Alt, Shift y A" if hotkey else "el icono de AINGEL en el menú Inicio"

    if welcome is not None:
        threading.Thread(target=assistant.say, args=(f"Listo, {welcome}. Estoy en tu computadora. Cuando quieras pedirme algo, presiona {shortcut}.",), daemon=True).start()
        api.set_flag("Told", "1")
    elif not api.get_flag("Told") or "--hello" in sys.argv:
        threading.Thread(target=assistant.say, args=(f"AINGEL está listo. Presiona {shortcut} para hablarme.",), daemon=True).start()
        api.set_flag("Told", "1")

    def watch_events():
        while True:
            if win.wait_event(stop_event, 200):
                win.post_to_thread(main_thread, 0x0012)  # WM_QUIT
                return
            if win.wait_event(listen_event, 0):
                win.post_to_thread(main_thread, win.WM_APP)

    threading.Thread(target=watch_events, daemon=True).start()
    if "--listen" in sys.argv:
        win.post_to_thread(main_thread, win.WM_APP)

    def handle(message, wparam):
        if (message == win.WM_HOTKEY and wparam == HOTKEY_LISTEN) or message == win.WM_APP:
            assistant.pressed()

    win.message_loop(handle)
    assistant.stop_audio.set()
