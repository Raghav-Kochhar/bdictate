"""Hotkey dictation with Cohere Transcribe 2 on CUDA, and reading selected text aloud with Phonon.

Hold the hotkey to record until you let go, or tap it to start and tap again
to stop. The verbatim transcript is put on the clipboard and pasted into the
focused window with Ctrl+V; a recording with no speech pastes NO_SPEECH instead.
Every dictation is kept as data/<id>.wav plus one line in
data/transcripts.jsonl, for fine-tuning later.

To correct the latest transcript, fix the pasted text in place, select it and
press the correct hotkey: it is saved to data/corrections.jsonl.

Press the speak hotkey to read the selected text aloud, and press it again to
stop. A thin glow around the screen edges shows when it is recording (rose),
transcribing (indigo), speaking (teal) and when a correction was saved (green),
alongside the beeps.

Usage: dictate.py [--hotkey ctrl+space] [--correct-hotkey ctrl+alt+c] [--speak-hotkey ctrl+alt+space]
                  [--voice Easton] [--model models/<file>.gguf] [--tts-model models/<folder>] [--language en]
"""

import argparse
import ctypes
import json
import logging
import queue
import threading
import time
import wave
import winsound
from ctypes import wintypes as wt
from datetime import datetime
from pathlib import Path

import numpy as np
import ptts
import sounddevice as sd
import transcribe_cpp as tc

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
VOICES = ROOT / "models" / "phonon-voices"  # local voice catalog, so loading never needs the network
RATE = 16000
NO_SPEECH = "[no speech detected]"
GLOW_COLORS = {
    "recording": (244, 63, 94),
    "transcribing": (99, 102, 241),
    "speaking": (20, 184, 166),
    "saved": (34, 197, 94),
    "failed": (120, 113, 108),
}
GLOW_WIDTH = 10  # pixels at 100% display scaling
MAX_RECORDING_SECONDS = 600  # a tap-started recording that was forgotten stops itself
HOLD_SECONDS = 0.4  # held at least this long: stop on release; a shorter tap keeps recording until the next press
TTS_THREADS = 4  # Phonon's default of one thread per core is slower for a single stream
log = logging.getLogger("dictate")

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalLock.restype = wt.LPVOID
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
user32.SetClipboardData.restype = wt.HANDLE
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.GetClipboardData.restype = wt.HANDLE
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardSequenceNumber.restype = wt.DWORD
user32.OpenClipboard.argtypes = [wt.HWND]
user32.CreateWindowExW.restype = wt.HWND
user32.CreateWindowExW.argtypes = [
    wt.DWORD,
    wt.LPCWSTR,
    wt.LPCWSTR,
    wt.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wt.HWND,
    wt.HMENU,
    wt.HINSTANCE,
    wt.LPVOID,
]
user32.GetDC.restype = wt.HDC
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.UpdateLayeredWindow.argtypes = [
    wt.HWND,
    wt.HDC,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wt.HDC,
    ctypes.c_void_p,
    wt.COLORREF,
    ctypes.c_void_p,
    wt.DWORD,
]
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.CreateDIBSection.argtypes = [
    wt.HDC,
    ctypes.c_void_p,
    wt.UINT,
    ctypes.POINTER(ctypes.c_void_p),
    wt.HANDLE,
    wt.DWORD,
]
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]

MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
NAMED_KEYS = {
    "space": 0x20,
    "enter": 0x0D,
    "tab": 0x09,
    "pause": 0x13,
    "scrolllock": 0x91,
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
}
WM_HOTKEY, WM_TIMER, PM_REMOVE = 0x0312, 0x0113, 0x1
DICTATE, SPEAK, CORRECT = 1, 2, 3  # hotkey ids
VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN, VK_V, VK_INSERT = 0x11, 0x10, 0x12, 0x5B, 0x5C, 0x56, 0x2D
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x2
# Windows keeps clipboard content that carries this format out of the clipboard history and cloud sync.
CF_NO_HISTORY = user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
INPUT_KEYBOARD, KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 1, 0x1, 0x2


def parse_hotkey(spec: str) -> tuple[int, int]:
    *mods, key = spec.lower().split("+")
    unknown = [m for m in mods if m not in MODIFIERS]
    if unknown:
        raise ValueError(f"unknown modifier(s) {unknown}; use {sorted(MODIFIERS)}")
    if key in NAMED_KEYS:
        vk = NAMED_KEYS[key]
    elif len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key.upper())
    else:
        raise ValueError(f"unknown key {key!r}")
    return sum(MODIFIERS[m] for m in mods) | MOD_NOREPEAT, vk


def hotkey_held(mods: int, vk: int) -> bool:
    """True while the key and every modifier of the hotkey are down."""

    def down(*vks: int) -> bool:
        return any(user32.GetAsyncKeyState(k) & 0x8000 for k in vks)

    needed = [(VK_MENU,), (VK_CONTROL,), (VK_SHIFT,), (VK_LWIN, VK_RWIN)]
    return down(vk) and all(down(*keys) for bit, keys in zip((1, 2, 4, 8), needed, strict=True) if mods & bit)


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        # MOUSEINPUT is the largest member; pad so sizeof(INPUT) matches Windows.
        _fields_ = [("ki", KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]

    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def open_clipboard() -> None:
    for _ in range(20):  # another app may hold the clipboard for a moment
        if user32.OpenClipboard(None):
            return
        time.sleep(0.025)
    raise OSError("could not open the clipboard")


def get_clipboard() -> str | None:
    open_clipboard()
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        try:
            return ctypes.wstring_at(kernel32.GlobalLock(handle))
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def set_clipboard(text: str, *, history: bool = True) -> None:
    contents = {CF_UNICODETEXT: ctypes.create_unicode_buffer(text)}
    if not history:
        contents[CF_NO_HISTORY] = ctypes.create_unicode_buffer("")  # only its presence matters
    open_clipboard()
    try:
        user32.EmptyClipboard()
        for fmt, data in contents.items():
            size = ctypes.sizeof(data)
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
            ctypes.memmove(kernel32.GlobalLock(handle), data, size)
            kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(fmt, handle):
                raise ctypes.WinError(ctypes.get_last_error())
    finally:
        user32.CloseClipboard()


def press_ctrl(vk: int, flags: int = 0) -> None:
    """Send Ctrl+<vk> to the focused window."""
    # Wait until no modifier is held, however long that takes. Ctrl+V with Alt held is a different shortcut, and
    # if Ctrl is held to record the next dictation, the Ctrl release sent below would end that recording.
    while any(user32.GetAsyncKeyState(k) & 0x8000 for k in (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN)):
        time.sleep(0.01)
    keys = [(VK_CONTROL, 0), (vk, flags), (vk, flags | KEYEVENTF_KEYUP), (VK_CONTROL, KEYEVENTF_KEYUP)]
    inputs = (INPUT * len(keys))(*(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=k, dwFlags=f)) for k, f in keys))
    if user32.SendInput(len(keys), inputs, ctypes.sizeof(INPUT)) != len(keys):
        raise ctypes.WinError(ctypes.get_last_error())


def paste() -> None:
    press_ctrl(VK_V)


def copy_selection() -> str:
    """Copy the focused window's selection and return it, then put the previous clipboard text back."""
    before = get_clipboard()
    seq = user32.GetClipboardSequenceNumber()
    # Ctrl+Insert rather than Ctrl+C: in a terminal with nothing selected, Ctrl+C would interrupt the running command.
    press_ctrl(VK_INSERT, KEYEVENTF_EXTENDEDKEY)
    deadline = time.monotonic() + 0.5
    while user32.GetClipboardSequenceNumber() == seq:  # unchanged: nothing was selected
        if time.monotonic() > deadline:
            return ""
        time.sleep(0.01)
    text = get_clipboard() or ""
    if before is not None:
        set_clipboard(before, history=False)  # it may be a password that its app had kept out of the history
    return text


def default_device(kind: str) -> int:
    """Index of the Windows Sound Mapper for "input" or "output", which PortAudio lists first.

    Windows points it at the default device each time it is opened. PortAudio's own default is
    fixed at startup, so it would miss a headset connected later.
    """
    return next(d["index"] for d in sd.query_devices() if d[f"max_{kind}_channels"])


def beep(freq: int) -> None:
    threading.Thread(target=winsound.Beep, args=(freq, 70), daemon=True).start()


class Dictation:
    def __init__(self, model_path: Path, language: str):
        self.model_name = model_path.name
        self.language = language
        t = time.perf_counter()
        self.model = tc.Model(model_path, backend="cuda")
        self.session = self.model.session()
        self.session.run(memoryview(np.zeros(RATE, dtype=np.float32)), language=language, timestamps="none")  # warm-up
        log.info(
            "loaded %s on %s in %.0f ms",
            model_path.name,
            self.model.device.description,
            (time.perf_counter() - t) * 1000,
        )
        self.chunks: list[bytes] = []
        self.stream: sd.RawInputStream | None = None
        self.started_at = 0.0
        self.jobs: queue.Queue[tuple[str, datetime, bytes]] = queue.Queue()
        self.failed_at = 0.0
        self.saved_at = 0.0
        threading.Thread(target=self._worker, daemon=True).start()

    def start(self) -> None:
        self.chunks = []
        self.started_at = time.monotonic()
        stream = sd.RawInputStream(
            device=default_device("input"),
            samplerate=RATE,
            channels=1,
            dtype="int16",
            callback=self._on_audio,
        )
        stream.start()
        self.stream = stream  # only once it runs: a set stream means a recording is in progress

    def _on_audio(self, data, *_) -> None:
        if not self.chunks:  # signal only now: a Bluetooth headset sends its first audio about 1 s after the start
            beep(880)
            log.info("recording")
        self.chunks.append(bytes(data))

    def stop(self) -> None:
        assert self.stream is not None
        try:
            self.stream.stop()
            self.stream.close()
        finally:  # e.g. the microphone was unplugged: still save what was recorded
            self.stream = None
            beep(440)
            audio = b"".join(self.chunks)
            now = datetime.now()
            rec_id = now.strftime("%Y%m%d-%H%M%S-%f")[:-3]
            # Saved before transcribing, so a crash in the model cannot lose the recording.
            with wave.open(str(DATA / f"{rec_id}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(audio)
            self.jobs.put((rec_id, now, audio))

    def _worker(self) -> None:
        while True:
            job = self.jobs.get()
            try:
                self._transcribe(*job)
            except Exception:
                self.failed_at = time.monotonic()
                log.exception("dictation failed")
            finally:
                self.jobs.task_done()

    def _transcribe(self, rec_id: str, now: datetime, audio: bytes) -> None:
        pcm16 = np.frombuffer(audio, dtype=np.int16)
        audio_s = len(pcm16) / RATE
        t = time.perf_counter()
        # memoryview: the library reads any float32 buffer, but its type hint does not list numpy arrays.
        pcm = memoryview(pcm16.astype(np.float32) / 32768)
        text = (
            self.session.run(pcm, language=self.language, timestamps="none", transcript_style="verbatim").text
            if len(pcm16)
            else ""
        )
        inference_ms = (time.perf_counter() - t) * 1000
        # Saved before the clipboard and paste, which can fail if another app holds the clipboard.
        with (DATA / "transcripts.jsonl").open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "id": rec_id,
                        "created": now.isoformat(timespec="milliseconds"),
                        "audio": f"{rec_id}.wav",
                        "audio_s": round(audio_s, 3),
                        "text": text,
                        "model": self.model_name,
                        "language": self.language,
                        "inference_ms": round(inference_ms),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        log.info("%s: %.1f s audio -> %d chars in %.0f ms", rec_id, audio_s, len(text), inference_ms)
        set_clipboard(text or NO_SPEECH)
        paste()

    def correct(self) -> None:
        threading.Thread(target=self._correct, daemon=True).start()

    def _correct(self) -> None:
        """Save the selected text as the corrected transcript of the latest dictation."""
        try:
            text = copy_selection().strip()
            if not text:
                log.info("correction: nothing selected")
                self.failed_at = time.monotonic()
                return
            last = json.loads((DATA / "transcripts.jsonl").read_text(encoding="utf-8").splitlines()[-1])
            with (DATA / "corrections.jsonl").open("a", encoding="utf-8") as f:
                record = {
                    "id": last["id"],
                    "audio": last["audio"],
                    "text": text,
                    "original": last["text"],
                    "corrected": datetime.now().isoformat(timespec="milliseconds"),
                }
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            self.saved_at = time.monotonic()
            beep(660)
            log.info("correction saved for %s", last["id"])
        except Exception:
            self.failed_at = time.monotonic()
            log.exception("saving the correction failed")


class Speaker:
    def __init__(self, model: Path, voice: str):
        t = time.perf_counter()
        ptts.set_num_threads(TTS_THREADS)
        self.tts = ptts.TTS(str(model), lang="en", quant="q8", voice_catalog=VOICES)
        self.voice = voice
        self.tts.synth("Ready.", voice=voice)  # warm-up; also loads the voice
        log.info("loaded %s with voice %s in %.0f ms", model.name, voice, (time.perf_counter() - t) * 1000)
        self.thread: threading.Thread | None = None
        self.cancel = threading.Event()
        self.failed_at = 0.0

    @property
    def active(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def toggle(self) -> None:
        if self.active:
            self.stop()
            return
        self.cancel.clear()
        self.thread = threading.Thread(target=self._speak, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.cancel.set()

    def _speak(self) -> None:
        try:
            text = copy_selection().strip()
            if not text:
                log.info("speak: nothing selected")
                self.failed_at = time.monotonic()
                return
            t = time.perf_counter()
            first_ms = None
            block = self.tts.sample_rate // 10  # write 0.1 s at a time so a stop takes effect quickly
            with (
                sd.OutputStream(
                    device=default_device("output"), samplerate=self.tts.sample_rate, channels=1, dtype="float32"
                ) as out,
                self.tts.stream(text, voice=self.voice) as audio,
            ):
                for pcm in audio:
                    if first_ms is None:
                        first_ms = (time.perf_counter() - t) * 1000
                    for i in range(0, len(pcm), block):
                        if self.cancel.is_set():
                            out.abort()  # drop the buffered audio instead of playing it out
                            log.info("speak: stopped after %d chars", len(text))
                            return
                        out.write(pcm[i : i + block])
            log.info("spoke %d chars, first audio after %.0f ms", len(text), first_ms or 0)
        except Exception:
            self.failed_at = time.monotonic()
            log.exception("speaking failed")


class Glow:
    """A soft coloured glow along the edges of the primary screen, fading inward.

    It is a full-screen layered window drawn with per-pixel alpha, so only the
    edges are visible. It ignores the mouse and never takes focus, so the paste
    still goes to the window you were typing in.
    """

    def __init__(self):
        WS_POPUP = 0x80000000
        WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = (
            0x8,
            0x20,
            0x80,
            0x80000,
            0x08000000,
        )
        self.hwnd = user32.CreateWindowExW(
            WS_EX_TOPMOST | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE,
            "Static",
            None,
            WS_POPUP,
            0,
            0,
            0,
            0,
            None,
            None,
            None,
            None,
        )
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self.screen_dc = user32.GetDC(None)
        self.mem_dc = gdi32.CreateCompatibleDC(self.screen_dc)
        self.size = wt.SIZE(0, 0)
        self.bitmaps: dict[str, int] = {}
        self.shown = None
        self._fit_screen()

    def _fit_screen(self) -> None:
        """Redraw the bitmaps if the screen size changed (resolution or monitor change)."""
        w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        if (w, h) == (self.size.cx, self.size.cy):
            return
        self.size = wt.SIZE(w, h)
        width = GLOW_WIDTH * user32.GetDpiForSystem() / 96
        dist = np.minimum(
            np.minimum(np.arange(h), np.arange(h)[::-1])[:, None], np.minimum(np.arange(w), np.arange(w)[::-1])[None, :]
        )
        self.alpha = (np.clip(1 - dist / width, 0, 1) ** 2 * 230).astype(np.float32)
        old = self.bitmaps
        self.bitmaps = {state: self._bitmap(rgb) for state, rgb in GLOW_COLORS.items()}
        for bitmap in old.values():
            gdi32.DeleteObject(bitmap)

    def _bitmap(self, rgb: tuple[int, int, int]) -> int:
        # Top-down 32-bit BGRA with premultiplied alpha, as UpdateLayeredWindow expects.
        header = (ctypes.c_uint32 * 10)(40, self.size.cx, (-self.size.cy) & 0xFFFFFFFF, 1 | (32 << 16))
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(self.screen_dc, header, 0, ctypes.byref(bits), None, 0)
        bgra = np.empty((self.size.cy, self.size.cx, 4), dtype=np.uint8)
        for i, c in enumerate(reversed(rgb)):
            bgra[..., i] = self.alpha * c / 255
        bgra[..., 3] = self.alpha
        ctypes.memmove(bits, bgra.ctypes.data, bgra.nbytes)
        return bitmap

    def show(self, state: str | None) -> None:
        if state == self.shown:
            return
        self.shown = state
        SW_HIDE, SW_SHOWNOACTIVATE, ULW_ALPHA = 0, 4, 2
        if state is None:
            user32.ShowWindow(self.hwnd, SW_HIDE)
            return
        self._fit_screen()
        gdi32.SelectObject(self.mem_dc, self.bitmaps[state])
        blend = ctypes.c_uint32(0x01FF0000)  # AC_SRC_OVER, constant alpha 255, AC_SRC_ALPHA
        user32.UpdateLayeredWindow(
            self.hwnd,
            self.screen_dc,
            ctypes.byref(wt.POINT(0, 0)),
            ctypes.byref(self.size),
            self.mem_dc,
            ctypes.byref(wt.POINT(0, 0)),
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)


def current_state(d: Dictation, s: Speaker) -> str | None:
    if d.stream is not None and d.chunks:
        return "recording"
    if d.jobs.unfinished_tasks:
        return "transcribing"
    if s.active and not s.cancel.is_set():
        return "speaking"
    if time.monotonic() - d.saved_at < 1.5:
        return "saved"
    if time.monotonic() - max(d.failed_at, s.failed_at) < 3:
        return "failed"
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hotkey", default="ctrl+space")
    parser.add_argument("--correct-hotkey", default="ctrl+alt+c")
    parser.add_argument("--speak-hotkey", default="ctrl+alt+space")
    parser.add_argument("--voice", default="Easton", help="a Phonon voice name, e.g. Easton, Zoey, Reuben")
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "cohere-transcribe-2.0-Q8_0.gguf")
    parser.add_argument("--tts-model", type=Path, default=ROOT / "models" / "phonon-13.3m-en")
    parser.add_argument("--language", default="en")
    args = parser.parse_args()

    DATA.mkdir(exist_ok=True)
    logging.basicConfig(
        filename=ROOT / "dictate.log",
        level=logging.INFO,
        encoding="utf-8",
        format="%(asctime)s %(levelname)s %(message)s",
    )
    # Registering first also keeps a second copy from starting: the hotkey is already taken.
    for hotkey_id, spec in ((DICTATE, args.hotkey), (SPEAK, args.speak_hotkey), (CORRECT, args.correct_hotkey)):
        try:
            if not user32.RegisterHotKey(None, hotkey_id, *parse_hotkey(spec)):
                raise ctypes.WinError(ctypes.get_last_error())
        except (ValueError, OSError) as e:
            error = f"could not register {spec}: {e}"
            log.error(error)
            raise SystemExit(error) from None  # also printed when run from a console; exit code 1
    # Measure the screen in physical pixels.
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    glow = Glow()
    dictation = Dictation(args.model, args.language)
    speaker = Speaker(args.tts_model, args.voice)
    # Windows reports only the hotkey press, so a timer watches for its release.
    user32.SetTimer(None, 0, 25, None)
    msg = wt.MSG()
    # Drop hotkey presses made while loading: the key is long released, so they would start a recording nobody expects.
    while user32.PeekMessageW(ctypes.byref(msg), None, WM_HOTKEY, WM_HOTKEY, PM_REMOVE):
        pass
    log.info(
        "ready: hold %s to dictate, or tap it to start and stop; %s saves a correction; %s reads the selection",
        args.hotkey,
        args.correct_hotkey,
        args.speak_hotkey,
    )
    mods, vk = parse_hotkey(args.hotkey)
    pressed_at = None  # set while the press that started a recording is still held
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        try:
            if msg.message == WM_HOTKEY and msg.wParam == CORRECT:
                dictation.correct()
            elif msg.message == WM_HOTKEY and msg.wParam == SPEAK:
                if dictation.stream is None:
                    speaker.toggle()
            elif msg.message == WM_HOTKEY:
                if dictation.stream is None:
                    speaker.stop()  # its audio would be recorded
                    dictation.start()
                    pressed_at = time.monotonic()
                else:
                    dictation.stop()
                    pressed_at = None
            elif msg.message == WM_TIMER and not msg.hWnd:
                # Letting go of a modifier counts too: Space alone would then repeat into the focused window.
                if pressed_at is not None and not hotkey_held(mods, vk):
                    if time.monotonic() - pressed_at >= HOLD_SECONDS:
                        dictation.stop()
                    pressed_at = None
                if dictation.stream is not None and time.monotonic() - dictation.started_at > MAX_RECORDING_SECONDS:
                    log.info("stopping after %d s", MAX_RECORDING_SECONDS)
                    dictation.stop()
                    pressed_at = None
                glow.show(current_state(dictation, speaker))
            else:
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            dictation.failed_at = time.monotonic()
            log.exception("hotkey handling failed")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("startup failed")  # pythonw has no console to show it
        raise
