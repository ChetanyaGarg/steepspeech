"""Audio capture, clipboard, auto-paste, and notification helpers."""

from __future__ import annotations

import math
import os
import shutil
import struct
import subprocess
import wave
from pathlib import Path
from typing import Optional

from .config import RUNTIME_DIR, ensure_runtime_dir


def has_auto_paste_tool() -> str | None:
    for tool in ("wtype", "ydotool", "xdotool"):
        if shutil.which(tool):
            return tool
    return None


def _ensure_cue_wav(kind: str) -> Path | None:
    """Synthesize a crisp, subtle audio cue WAV once and cache in runtime dir."""
    ensure_runtime_dir()
    out = RUNTIME_DIR / f"steepspeech-cue-{kind}.wav"
    if out.exists():
        return out
    sr = 24000
    specs = {
        "start": [(523.25, 0.06, 0.14), (698.46, 0.09, 0.13)],   # C5 -> F5 gentle lift
        "stop": [(622.25, 0.06, 0.12), (466.16, 0.09, 0.11)],    # Eb5 -> Bb4 soft drop
        "done": [(783.99, 0.11, 0.10)],                          # G5 subtle tick
    }
    tones = specs.get(kind)
    if not tones:
        return None
    frames = bytearray()
    for freq, dur, amp in tones:
        n = int(sr * dur)
        for i in range(n):
            t = i / sr
            # Smooth attack and exponential release for zero clicks.
            env = min(1.0, i / (sr * 0.006)) * math.exp(-t * 16.0)
            val = math.sin(2.0 * math.pi * freq * t) * amp * env
            frames += struct.pack("<h", int(max(-1.0, min(1.0, val)) * 32767))
    try:
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(bytes(frames))
        return out
    except Exception:
        return None


def play_cue(kind: str) -> None:
    wav = _ensure_cue_wav(kind)
    if wav is None:
        return
    for player in ("pw-play", "paplay", "aplay"):
        if shutil.which(player):
            try:
                cmd = [player, str(wav)] if player != "aplay" else ["aplay", "-q", str(wav)]
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except Exception:
                continue


def detect_recorder(preferred: str = "auto") -> list[str]:
    """Return command list that streams 16 kHz mono s16le raw PCM to stdout."""
    if preferred != "auto":
        candidates = [preferred]
    else:
        candidates = ["pw-record", "parecord", "arecord"]

    for tool in candidates:
        if shutil.which(tool):
            if tool == "pw-record":
                return [
                    "pw-record",
                    "--rate", "16000",
                    "--channels", "1",
                    "--format", "s16",
                    "--latency", "80ms",
                    "-",
                ]
            if tool == "parecord":
                return [
                    "parecord",
                    "--raw",
                    "--format=s16le",
                    "--rate=16000",
                    "--channels=1",
                    "--latency-msec=80",
                ]
            if tool == "arecord":
                return [
                    "arecord",
                    "-q",
                    "-f", "S16_LE",
                    "-r", "16000",
                    "-c", "1",
                    "-t", "raw",
                ]
    raise RuntimeError("No audio recorder found (need pw-record, parecord, or arecord)")


def copy_to_clipboard(text: str) -> bool:
    """Copy text to Wayland or X11 clipboard."""
    if not text:
        return False
    data = text.encode("utf-8")
    is_wayland = bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"
    if is_wayland and shutil.which("wl-copy"):
        try:
            subprocess.run(["wl-copy", "--type", "text/plain;charset=utf-8"], input=data, check=True, timeout=3)
            return True
        except Exception:
            pass
    if shutil.which("xclip"):
        try:
            subprocess.run(["xclip", "-selection", "clipboard"], input=data, check=True, timeout=3)
            return True
        except Exception:
            pass
    if shutil.which("xsel"):
        try:
            subprocess.run(["xsel", "--clipboard", "--input"], input=data, check=True, timeout=3)
            return True
        except Exception:
            pass
    return False


def auto_paste(text: str) -> bool:
    """Optionally type or paste text into the currently focused window."""
    if not text:
        return False
    if shutil.which("wtype"):
        try:
            subprocess.run(["wtype", "--", text], check=True, timeout=5)
            return True
        except Exception:
            pass
    if shutil.which("ydotool"):
        try:
            # Send Ctrl+V via ydotool after clipboard copy
            subprocess.run(["ydotool", "key", "29:1", "47:1", "47:0", "29:0"], check=True, timeout=3)
            return True
        except Exception:
            pass
    if shutil.which("xdotool"):
        try:
            subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], check=True, timeout=3)
            return True
        except Exception:
            pass
    return False


def notify(title: str, body: str, urgency: str = "low", timeout_ms: int = 2500) -> None:
    if not shutil.which("notify-send"):
        return
    try:
        subprocess.Popen(
            [
                "notify-send",
                "-a", "SteepSpeech",
                "-u", urgency,
                "-t", str(timeout_ms),
                title,
                body,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def open_ffmpeg_pcm_stream(audio_path: str) -> subprocess.Popen[bytes]:
    """Decode any audio/video file to 16 kHz mono s16le PCM stdout via ffmpeg."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is required for file transcription")
    return subprocess.Popen(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel", "error",
            "-i", audio_path,
            "-f", "s16le",
            "-acodec", "pcm_s16le",
            "-ac", "1",
            "-ar", "16000",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
