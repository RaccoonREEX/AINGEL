"""The AINGEL server, seen from the agent: pairing, speech to text, conversation, voice and screenshots."""

import json
import logging
import os
import platform
import sys
import uuid
import urllib.error
import urllib.request
import winreg

from . import win

try:
    from ._build import SERVER as BUILT_SERVER  # written by build.ps1
except ImportError:
    BUILT_SERVER = "http://127.0.0.1:5173"

KEY = r"Software\AINGEL"
VERSION = "0.1.0"


def app_dir():
    return os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))


def server():
    """--server, AINGEL_SERVER, server.txt next to the program, or the address it was built for."""
    for i, arg in enumerate(sys.argv):
        if arg == "--server" and i + 1 < len(sys.argv):
            return sys.argv[i + 1].rstrip("/")
    if os.environ.get("AINGEL_SERVER"):
        return os.environ["AINGEL_SERVER"].rstrip("/")
    path = os.path.join(app_dir(), "server.txt")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            value = f.read().strip()
        if value.startswith(("http://", "https://")):
            return value.rstrip("/")
    return BUILT_SERVER.rstrip("/")


class ApiError(Exception):
    def __init__(self, code, status=0):
        super().__init__(code)
        self.code, self.status = code, status


# ---------- token, per Windows user ----------

def load_token():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            data, _ = winreg.QueryValueEx(key, "Token")
            server_of_token, _ = winreg.QueryValueEx(key, "Server")
        if server_of_token != server():
            return None
        return win.unprotect(bytes(data)).decode()
    except (OSError, ValueError):
        return None


def save_token(token, profile_name=""):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
        winreg.SetValueEx(key, "Token", 0, winreg.REG_BINARY, win.protect(token.encode()))
        winreg.SetValueEx(key, "Server", 0, winreg.REG_SZ, server())
        winreg.SetValueEx(key, "Profile", 0, winreg.REG_SZ, profile_name)


def forget_token():
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
    except OSError:
        pass


def get_flag(name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def set_flag(name, value):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))


# ---------- HTTP ----------

class Client:
    def __init__(self, token=None):
        self.base = server() + "/api/v1/"
        self.token = token

    def _request(self, method, path, body=None, content_type=None, timeout=60, raw=False):
        headers = {"User-Agent": f"AINGEL-Windows/{VERSION}", "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read()
        except urllib.error.HTTPError as error:
            try:
                body = json.loads(error.read() or b"{}")
                code = (body.get("error") or body.get("detail") or f"http_{error.code}") if isinstance(body, dict) else f"http_{error.code}"
            except ValueError:
                code = f"http_{error.code}"
            raise ApiError(code, error.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            logging.error("sin conexión con %s: %r", self.base, error, exc_info=True)
            raise ApiError("offline") from None
        return data if raw else json.loads(data or b"{}")

    def get(self, path, **kwargs):
        return self._request("GET", path, **kwargs)

    def post_json(self, path, payload, **kwargs):
        return self._request("POST", path, json.dumps(payload).encode(), "application/json", **kwargs)

    def post_files(self, path, fields, files, **kwargs):
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in fields.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        for name, (filename, mime, data) in files.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                         f"Content-Type: {mime}\r\n\r\n".encode() + data + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        return self._request("POST", path, b"".join(parts), f"multipart/form-data; boundary={boundary}", **kwargs)

    # pairing
    def pair_start(self):
        return self.post_json("agent/pair/start/", {"name": platform.node() or "PC"})

    def pair_poll(self, device_code):
        return self.post_json("agent/pair/poll/", {"device_code": device_code})

    def config(self):
        return self.get("agent/config/", timeout=15)

    # after pairing
    def hello(self):
        return self.get("ext/hello/", timeout=15)

    def transcribe(self, wav):
        return self.post_files("ext/transcribe/", {}, {"audio": ("voz.wav", "audio/wav", wav)}, timeout=40).get("text", "")

    def converse(self, text, actions, history, window):
        return self.post_json("ext/converse/", {"text": text, "actions": actions, "history": history, "window": window}, timeout=60)

    def voice(self, text):
        return self.post_json("ext/voice/", {"text": text}, timeout=40, raw=True)

    def look(self, jpeg, kind="screen", focus="", target=""):
        fields = {"kind": kind, "focus": focus, "target": target}
        return self.post_files("ext/look/", fields, {"image": ("pantalla.jpg", "image/jpeg", jpeg)}, timeout=70)
