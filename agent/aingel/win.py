"""Windows through ctypes: keyboard, mouse, windows, hotkey, microphone, MP3 playback, DPAPI. No extra packages."""

import array
import ctypes as C
import io
import math
import os
import threading
import time
import wave
from ctypes import wintypes as W

user32 = C.WinDLL("user32", use_last_error=True)
kernel32 = C.WinDLL("kernel32", use_last_error=True)
winmm = C.WinDLL("winmm")
crypt32 = C.WinDLL("crypt32")

# ---------- process ----------

def dpi_aware():
    try:
        user32.SetProcessDpiAwarenessContext(C.c_void_p(-4))  # per-monitor v2: screenshots and clicks share pixels
    except (AttributeError, OSError):
        try:
            user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def is_admin():
    try:
        return bool(C.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def run_as_admin(exe, args):
    """UAC prompt; True when Windows started the elevated copy."""
    return C.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 1) > 32


kernel32.CreateMutexW.restype = W.HANDLE
kernel32.OpenProcess.restype = W.HANDLE
kernel32.LocalFree.argtypes = [C.c_void_p]
kernel32.CreateEventW.restype = W.HANDLE
kernel32.OpenEventW.restype = W.HANDLE


def single_instance(name):
    handle = kernel32.CreateMutexW(None, False, name)
    return handle if C.get_last_error() != 183 else None  # ERROR_ALREADY_EXISTS


def named_event(name):
    return kernel32.CreateEventW(None, False, False, name)


def signal_event(name):
    handle = kernel32.OpenEventW(0x0002, False, name)  # EVENT_MODIFY_STATE
    if handle:
        kernel32.SetEvent(handle)
        kernel32.CloseHandle(handle)
        return True
    return False


def wait_event(handle, ms):
    return kernel32.WaitForSingleObject(handle, ms) == 0


def message_box(text, title="AINGEL", flags=0x40):
    user32.MessageBoxW(None, text, title, flags | 0x10000)  # MB_SETFOREGROUND


# ---------- hotkey and message loop ----------

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 1, 2, 4, 0x4000
WM_HOTKEY, WM_APP = 0x0312, 0x8000


def register_hotkey(ident, mods, vk):
    return bool(user32.RegisterHotKey(None, ident, mods | MOD_NOREPEAT, vk))


def thread_id():
    return kernel32.GetCurrentThreadId()


def post_to_thread(tid, message, wparam=0):
    user32.PostThreadMessageW(tid, message, wparam, 0)


def message_loop(handler):
    msg = W.MSG()
    while user32.GetMessageW(C.byref(msg), None, 0, 0) > 0:
        if handler(msg.message, msg.wParam) is False:
            break


# ---------- keyboard ----------

ULONG_PTR = C.c_size_t


class KEYBDINPUT(C.Structure):
    _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD), ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(C.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(C.Structure):
    _fields_ = [("type", W.DWORD), ("u", _INPUTUNION)]


KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 1, 2, 4
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0xA3, 0xA5}

VK = {
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "intro": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "espacio": 0x20,
    "backspace": 0x08, "borrar": 0x08, "delete": 0x2E, "supr": 0x2E,
    "up": 0x26, "arriba": 0x26, "down": 0x28, "abajo": 0x28, "left": 0x25, "izquierda": 0x25, "right": 0x27, "derecha": 0x27,
    "home": 0x24, "inicio": 0x24, "end": 0x23, "fin": 0x23, "pageup": 0x21, "pagedown": 0x22, "insert": 0x2D,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    "play_pause": 0xB3, "next_track": 0xB0, "prev_track": 0xB1, "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD,
}


def _send(inputs):
    array_type = INPUT * len(inputs)
    user32.SendInput(len(inputs), array_type(*inputs), C.sizeof(INPUT))


def _key(vk, up=False):
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)
    return INPUT(1, _INPUTUNION(ki=KEYBDINPUT(vk, 0, flags, 0, 0)))


def press(*names):
    """press("ctrl", "c"): holds the first ones and taps the last, like a person."""
    codes = [VK[n] for n in names]
    _send([_key(v) for v in codes] + [_key(v, True) for v in reversed(codes)])
    time.sleep(0.05)


def tap(name, times=1):
    for _ in range(times):
        press(name)


def type_text(text):
    for ch in text.replace("\r", ""):
        if ch == "\n":
            press("enter")
            continue
        units = ch.encode("utf-16-le")
        codes = [int.from_bytes(units[i:i + 2], "little") for i in range(0, len(units), 2)]
        _send([INPUT(1, _INPUTUNION(ki=KEYBDINPUT(0, c, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, 0))) for c in codes for up in (False, True)])
        time.sleep(0.004)


# ---------- mouse ----------

def click(x, y):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    _send([INPUT(0, _INPUTUNION(mi=MOUSEINPUT(0, 0, 0, 0x0002, 0, 0))), INPUT(0, _INPUTUNION(mi=MOUSEINPUT(0, 0, 0, 0x0004, 0, 0)))])


# ---------- windows ----------

user32.GetForegroundWindow.restype = W.HWND
EnumProc = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


def window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = C.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def window_exe(hwnd):
    pid = W.DWORD()
    user32.GetWindowThreadProcessId(hwnd, C.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = W.DWORD(520)
        buffer = C.create_unicode_buffer(520)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, C.byref(size)):
            return os.path.basename(buffer.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def foreground():
    hwnd = user32.GetForegroundWindow()
    return hwnd, (window_title(hwnd) if hwnd else "")


def window_rect(hwnd):
    rect = W.RECT()
    user32.GetWindowRect(hwnd, C.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def top_windows():
    """Visible windows on the taskbar, front to back: (hwnd, title, exe)."""
    found = []

    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4) and user32.GetWindowTextLengthW(hwnd):  # no owner
            cloaked = W.DWORD()
            C.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, C.byref(cloaked), 4)  # DWMWA_CLOAKED: hidden store apps
            title = window_title(hwnd)
            if not cloaked.value and title != "Program Manager":
                found.append((hwnd, title, window_exe(hwnd)))
        return True

    user32.EnumWindows(EnumProc(visit), 0)
    return found


def bring_to_front(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    press("alt")  # Windows lets the process that last had input change the foreground window
    user32.SetForegroundWindow(hwnd)


def show_window(hwnd, command):
    user32.ShowWindow(hwnd, command)  # 6 minimize, 3 maximize


def close_window(hwnd):
    user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: the program can still ask to save


# ---------- system ----------

class SYSTEM_POWER_STATUS(C.Structure):
    _fields_ = [("ACLineStatus", C.c_ubyte), ("BatteryFlag", C.c_ubyte), ("BatteryLifePercent", C.c_ubyte),
                ("SystemStatusFlag", C.c_ubyte), ("BatteryLifeTime", W.DWORD), ("BatteryFullLifeTime", W.DWORD)]


def battery():
    status = SYSTEM_POWER_STATUS()
    kernel32.GetSystemPowerStatus(C.byref(status))
    percent = None if status.BatteryLifePercent == 255 or status.BatteryFlag & 128 else status.BatteryLifePercent
    return percent, status.ACLineStatus == 1


def lock():
    user32.LockWorkStation()


def sleep_pc():
    C.WinDLL("powrprof").SetSuspendState(False, False, False)


# ---------- microphone (waveIn, 16 kHz mono) ----------

class WAVEFORMATEX(C.Structure):
    _fields_ = [("wFormatTag", W.WORD), ("nChannels", W.WORD), ("nSamplesPerSec", W.DWORD), ("nAvgBytesPerSec", W.DWORD),
                ("nBlockAlign", W.WORD), ("wBitsPerSample", W.WORD), ("cbSize", W.WORD)]


class WAVEHDR(C.Structure):
    _fields_ = [("lpData", C.c_void_p), ("dwBufferLength", W.DWORD), ("dwBytesRecorded", W.DWORD), ("dwUser", ULONG_PTR),
                ("dwFlags", W.DWORD), ("dwLoops", W.DWORD), ("lpNext", C.c_void_p), ("reserved", ULONG_PTR)]


winmm.waveInOpen.argtypes = [C.POINTER(W.HANDLE), W.UINT, C.POINTER(WAVEFORMATEX), ULONG_PTR, ULONG_PTR, W.DWORD]
for _name in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
    getattr(winmm, _name).argtypes = [W.HANDLE, C.POINTER(WAVEHDR), W.UINT]
for _name in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
    getattr(winmm, _name).argtypes = [W.HANDLE]

RATE = 16000
CHUNK = RATE // 10 * 2  # 100 ms of 16-bit samples


class MicrophoneError(Exception):
    pass


def _rms(chunk):
    samples = array.array("h", chunk)
    if not samples:
        return 0
    step = max(1, len(samples) // 400)
    picked = samples[::step]
    return math.sqrt(sum(s * s for s in picked) / len(picked))


def record(stop: threading.Event, max_seconds=15.0, wait_seconds=7.0, silence_seconds=1.3):
    """Records until the person stops talking (or `stop` is set). Returns WAV bytes, or None when nobody spoke."""
    fmt = WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)
    handle = W.HANDLE()
    if winmm.waveInOpen(C.byref(handle), 0xFFFFFFFF, C.byref(fmt), 0, 0, 0):
        raise MicrophoneError("no_microphone")
    buffers = [C.create_string_buffer(CHUNK) for _ in range(8)]
    headers = [WAVEHDR(C.cast(b, C.c_void_p), CHUNK, 0, 0, 0, 0, None, 0) for b in buffers]
    size = C.sizeof(WAVEHDR)
    frames, levels = [], []
    spoke, quiet, started = False, 0.0, time.monotonic()
    try:
        for h in headers:
            winmm.waveInPrepareHeader(handle, C.byref(h), size)
            winmm.waveInAddBuffer(handle, C.byref(h), size)
        winmm.waveInStart(handle)
        index = 0
        while not stop.is_set():
            h = headers[index]
            while not h.dwFlags & 1 and not stop.is_set():  # WHDR_DONE
                time.sleep(0.01)
            if stop.is_set():
                break
            chunk = C.string_at(h.lpData, h.dwBytesRecorded)
            winmm.waveInUnprepareHeader(handle, C.byref(h), size)
            h.dwFlags = 0
            winmm.waveInPrepareHeader(handle, C.byref(h), size)
            winmm.waveInAddBuffer(handle, C.byref(h), size)
            index = (index + 1) % len(headers)
            frames.append(chunk)
            level = _rms(chunk)
            levels.append(level)
            floor = sorted(levels[:6])[len(levels[:6]) // 2] if levels else 0
            loud = level > max(420, floor * 3.2)
            if loud:
                spoke, quiet = True, 0.0
            elif spoke:
                quiet += 0.1
            elapsed = time.monotonic() - started
            if (spoke and quiet >= silence_seconds) or elapsed >= max_seconds or (not spoke and elapsed >= wait_seconds):
                break
    finally:
        winmm.waveInReset(handle)
        for h in headers:
            winmm.waveInUnprepareHeader(handle, C.byref(h), size)
        winmm.waveInClose(handle)
    if not spoke and not stop.is_set():
        return None
    if not frames:
        return None
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(frames))
    return out.getvalue()


# ---------- MP3 playback (MCI) ----------

winmm.mciSendStringW.argtypes = [W.LPCWSTR, W.LPWSTR, W.UINT, W.HANDLE]


def _mci(command):
    buffer = C.create_unicode_buffer(128)
    winmm.mciSendStringW(command, buffer, 128, None)
    return buffer.value


def play_mp3(path, stop: threading.Event):
    alias = f"aingel{threading.get_ident()}"
    _mci(f'open "{path}" type mpegvideo alias {alias}')
    try:
        _mci(f"play {alias}")
        time.sleep(0.15)
        while not stop.is_set() and _mci(f"status {alias} mode") == "playing":
            time.sleep(0.05)
    finally:
        _mci(f"stop {alias}")
        _mci(f"close {alias}")


# ---------- DPAPI (the token is readable only by this Windows user) ----------

class DATA_BLOB(C.Structure):
    _fields_ = [("cbData", W.DWORD), ("pbData", C.POINTER(C.c_char))]


def _blob(data):
    buffer = C.create_string_buffer(data, len(data))
    return DATA_BLOB(len(data), C.cast(buffer, C.POINTER(C.c_char))), buffer


def protect(data: bytes) -> bytes:
    source, _keep = _blob(data)
    out = DATA_BLOB()
    if not crypt32.CryptProtectData(C.byref(source), "AINGEL", None, None, None, 0x1, C.byref(out)):
        raise OSError("dpapi")
    try:
        return C.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def unprotect(data: bytes) -> bytes:
    source, _keep = _blob(data)
    out = DATA_BLOB()
    if not crypt32.CryptUnprotectData(C.byref(source), None, None, None, None, 0x1, C.byref(out)):
        raise OSError("dpapi")
    try:
        return C.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)
