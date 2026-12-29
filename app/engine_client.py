"""Client and event transcript accumulator for steepspeech-engine."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any


def join_words(words: list[dict[str, Any]]) -> str:
    """Format tinyasr word objects into clean text, honoring `join: true`."""
    parts: list[str] = []
    for w in words:
        t = w.get("text", "")
        if not t:
            continue
        if not parts:
            parts.append(t)
        elif w.get("join") or t in {"\n", "\n\n"}:
            parts.append(t)
        elif parts[-1].endswith("\n"):
            parts.append(t)
        else:
            parts.append(" " + t)
    return "".join(parts).strip()


class TranscriptState:
    """Accumulates commit / replace / partial events from a tinyasr live session."""

    def __init__(self) -> None:
        self.committed: list[dict[str, Any]] = []
        self.partial_open: list[dict[str, Any]] = []
        self.partial_tail: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.committed.clear()
        self.partial_open.clear()
        self.partial_tail.clear()

    def apply_events(self, events: list[dict[str, Any]]) -> None:
        for ev in events:
            etype = ev.get("type")
            if etype == "commit":
                words = ev.get("words") or []
                self.committed.extend(words)
                self.partial_open.clear()
                self.partial_tail.clear()
            elif etype == "replace":
                self.committed = list(ev.get("words") or [])
                self.partial_open.clear()
                self.partial_tail.clear()
            elif etype == "partial":
                self.partial_open = list(ev.get("open") or [])
                self.partial_tail = list(ev.get("tail") or [])

    @property
    def committed_text(self) -> str:
        return join_words(self.committed)

    @property
    def live_text(self) -> str:
        all_words = list(self.committed) + list(self.partial_open) + list(self.partial_tail)
        return join_words(all_words)


class EngineClient:
    """Synchronous line-protocol client for `steepspeech-engine --server`."""

    def __init__(self, sock_path: str | Path) -> None:
        self.sock_path = str(sock_path)
        self.sock: socket.socket | None = None
        self.rfile: Any = None

    def connect(self) -> None:
        self.close()
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(self.sock_path)
        self.sock = s
        self.rfile = s.makefile("rb")

    def close(self) -> None:
        try:
            if self.rfile is not None:
                self.rfile.close()
        finally:
            self.rfile = None
        try:
            if self.sock is not None:
                self.sock.close()
        finally:
            self.sock = None

    def _send_line(self, line: str) -> None:
        assert self.sock is not None
        self.sock.sendall((line + "\n").encode("utf-8"))

    def _recv_json(self) -> dict[str, Any]:
        assert self.rfile is not None
        raw = self.rfile.readline()
        if not raw:
            raise ConnectionError("Engine closed connection")
        return json.loads(raw.decode("utf-8"))

    def ping(self) -> bool:
        self._send_line("PING")
        return self._recv_json().get("event") == "pong"

    def info(self) -> dict[str, Any]:
        self._send_line("INFO")
        return self._recv_json()

    def reload(self, model_path: str, vad_path: str, para_path: str = "") -> dict[str, Any]:
        self._send_line(f"RELOAD {model_path}|{vad_path}|{para_path}")
        return self._recv_json()

    def session_start(self, lang: str, beam: int = 4) -> dict[str, Any]:
        self._send_line(f"SESSION_START {lang} {beam}")
        return self._recv_json()

    def send_audio(self, pcm_s16: bytes, is_file: bool = False) -> list[dict[str, Any]]:
        assert self.sock is not None
        cmd = "FILE_AUDIO" if is_file else "AUDIO"
        self.sock.sendall(f"{cmd} {len(pcm_s16)}\n".encode("ascii") + pcm_s16)
        msgs: list[dict[str, Any]] = []
        while True:
            msg = self._recv_json()
            ev = msg.get("event")
            if ev == "ack":
                break
            msgs.append(msg)
            if ev == "error":
                break
        return msgs

    def session_finish(self) -> list[dict[str, Any]]:
        self._send_line("SESSION_FINISH")
        msgs: list[dict[str, Any]] = []
        while True:
            msg = self._recv_json()
            ev = msg.get("event")
            msgs.append(msg)
            if ev in ("done", "error"):
                break
        return msgs

    def file_start(self, lang: str, beam: int = 4) -> dict[str, Any]:
        self._send_line(f"FILE_START {lang} {beam}")
        return self._recv_json()

    def file_finish(self) -> list[dict[str, Any]]:
        self._send_line("FILE_FINISH")
        msgs: list[dict[str, Any]] = []
        while True:
            msg = self._recv_json()
            ev = msg.get("event")
            msgs.append(msg)
            if ev in ("done", "error"):
                break
        return msgs

    def quit(self) -> None:
        try:
            self._send_line("QUIT")
            self._recv_json()
        except Exception:
            pass
        self.close()
