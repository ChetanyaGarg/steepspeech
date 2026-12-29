"""Background daemon for SteepSpeech: keeps tinyasr warm and manages live dictation."""

from __future__ import annotations

import json
import math
import os
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .audio import auto_paste, copy_to_clipboard, detect_recorder, notify, play_cue
from .config import (
    CTL_SOCK,
    ENGINE_BIN,
    ENGINE_SOCK,
    active_para_path,
    append_history,
    discover_models,
    ensure_runtime_dir,
    language_name,
    load_config,
    resolve_model_for_lang,
    save_config,
)
from .engine_client import EngineClient, TranscriptState, join_words


class SteepSpeechDaemon:
    def __init__(self) -> None:
        self.cfg = load_config()
        self.lock = threading.RLock()
        self.engine_proc: subprocess.Popen[bytes] | None = None
        self.engine: EngineClient | None = None
        self.loaded_model: str = ""
        self.loaded_langs: list[str] = []
        self.current_lang: str = self.cfg.get("language", "en")

        self.state: str = "idle"  # idle | recording | finalizing
        self.last_text: str = ""
        self.rec_proc: subprocess.Popen[bytes] | None = None
        self.rec_thread: threading.Thread | None = None
        self.stop_rec_evt = threading.Event()
        self.rec_start_time: float = 0.0
        self.transcript = TranscriptState()

        self.subscribers: list[socket.socket] = []
        self.sub_lock = threading.Lock()
        self.running = True

    def _broadcast(self, payload: dict[str, Any]) -> None:
        data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        dead: list[socket.socket] = []
        with self.sub_lock:
            for s in self.subscribers:
                try:
                    s.sendall(data)
                except Exception:
                    dead.append(s)
            for s in dead:
                try:
                    s.close()
                except Exception:
                    pass
                self.subscribers.remove(s)

    def _set_state(self, new_state: str, extra: dict[str, Any] | None = None) -> None:
        self.state = new_state
        msg: dict[str, Any] = {
            "event": "state",
            "state": new_state,
            "lang": self.current_lang,
        }
        if extra:
            msg.update(extra)
        self._broadcast(msg)

    def _start_engine(self) -> None:
        ensure_runtime_dir()
        model_path, norm_lang = resolve_model_for_lang(self.cfg, self.current_lang)
        self.current_lang = norm_lang
        vad_path = self.cfg["vad_path"]
        para_path = active_para_path(self.cfg)
        threads = int(self.cfg.get("threads", 4))
        beam = int(self.cfg.get("beam", 4))

        if not ENGINE_BIN.exists():
            raise FileNotFoundError(f"Engine binary not found: {ENGINE_BIN}. Run make / install.sh first.")

        try:
            ENGINE_SOCK.unlink(missing_ok=True)
        except Exception:
            pass

        cmd = [
            str(ENGINE_BIN),
            "--model", model_path,
            "--vad", vad_path,
            "--lang", self.current_lang,
            "--threads", str(threads),
            "--beam", str(beam),
            "--server", str(ENGINE_SOCK),
        ]
        if para_path:
            cmd.extend(["--para", para_path])

        self.engine_proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        assert self.engine_proc.stdout is not None
        ready_line = self.engine_proc.stdout.readline()
        if not ready_line:
            err = self.engine_proc.stderr.read().decode("utf-8", errors="replace") if self.engine_proc.stderr else ""
            raise RuntimeError(f"steepspeech-engine failed to start: {err.strip()}")
        info = json.loads(ready_line.decode("utf-8"))
        if info.get("event") != "ready":
            raise RuntimeError(f"Unexpected engine startup message: {info}")

        self.loaded_model = info.get("model", model_path)
        self.loaded_langs = list(info.get("langs") or [])

        self.engine = EngineClient(ENGINE_SOCK)
        self.engine.connect()

    def _ensure_model_for_lang(self, lang: str) -> None:
        model_path, norm_lang = resolve_model_for_lang(self.cfg, lang)
        self.current_lang = norm_lang
        self.cfg["language"] = norm_lang
        save_config(self.cfg)
        if self.loaded_model != model_path:
            assert self.engine is not None
            vad_path = self.cfg["vad_path"]
            para_path = active_para_path(self.cfg)
            res = self.engine.reload(model_path, vad_path, para_path)
            if res.get("event") == "error":
                raise RuntimeError(res.get("message", "model reload failed"))
            self.loaded_model = res.get("model", model_path)
            self.loaded_langs = list(res.get("langs") or [])

    def start_recording(self) -> dict[str, Any]:
        with self.lock:
            if self.state != "idle":
                return {"ok": False, "state": self.state, "error": f"Busy ({self.state})"}
            if self.engine is None:
                return {"ok": False, "error": "Engine not ready"}

            try:
                self._ensure_model_for_lang(self.current_lang)
                beam = int(self.cfg.get("beam", 4))
                res = self.engine.session_start(self.current_lang, beam=beam)
                if res.get("event") == "error":
                    return {"ok": False, "error": res.get("message", "session_start failed")}
                rec_cmd = detect_recorder(self.cfg.get("audio_backend", "auto"))
                self.rec_proc = subprocess.Popen(
                    rec_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
            except Exception as exc:
                self._set_state("idle")
                return {"ok": False, "error": str(exc)}

            self.transcript.reset()
            self.stop_rec_evt.clear()
            self.rec_start_time = time.monotonic()
            self._set_state("recording")
            if self.cfg.get("sound_cues", True):
                play_cue("start")
            if self.cfg.get("notifications", True):
                notify(f"Listening · {language_name(self.current_lang)}", "Speak now… trigger hotkey again to stop.", "low", 1800)

            self.rec_thread = threading.Thread(target=self._record_loop, daemon=True)
            self.rec_thread.start()
            return {"ok": True, "state": "recording", "lang": self.current_lang}

    def _record_loop(self) -> None:
        proc = self.rec_proc
        if proc is None or proc.stdout is None:
            return
        chunk_bytes = 3200  # 100 ms of 16 kHz mono s16le (1600 samples * 2 bytes)
        try:
            while not self.stop_rec_evt.is_set():
                data = proc.stdout.read(chunk_bytes)
                if not data:
                    break
                # Ensure even byte count for int16 samples
                if len(data) % 2 == 1:
                    data = data[:-1]
                if not data:
                    continue
                # Compute normalized RMS audio level (0..1) for live waveform
                try:
                    samples = struct.unpack(f"<{len(data)//2}h", data)
                    step = max(1, len(samples) // 64)
                    subset = samples[::step]
                    rms = math.sqrt(sum(s * s for s in subset) / max(1, len(subset))) / 32768.0
                    level = min(1.0, rms * 5.2)
                    self._broadcast({"event": "level", "level": round(level, 3)})
                except Exception:
                    pass
                with self.lock:
                    if self.engine is None or self.state != "recording":
                        break
                    msgs = self.engine.send_audio(data, is_file=False)
                for m in msgs:
                    if m.get("event") == "events":
                        self.transcript.apply_events(m.get("data") or [])
                        partial_words = list(self.transcript.partial_open) + list(self.transcript.partial_tail)
                        self._broadcast({
                            "event": "partial",
                            "committed": self.transcript.committed_text,
                            "partial": join_words(partial_words),
                            "text": self.transcript.live_text,
                            "lang": self.current_lang,
                        })
        except Exception as exc:
            self._broadcast({"event": "error", "message": str(exc)})
        finally:
            self._finalize_recording()

    def _finalize_recording(self) -> None:
        with self.lock:
            if self.state == "idle":
                return
            self._set_state("finalizing")
            if self.cfg.get("sound_cues", True):
                play_cue("stop")
            duration_s = max(0.0, time.monotonic() - self.rec_start_time)

            proc = self.rec_proc
            self.rec_proc = None
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=1.5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

            final_text = ""
            if self.engine is not None:
                try:
                    msgs = self.engine.session_finish()
                    for m in msgs:
                        if m.get("event") == "final_events":
                            self.transcript.apply_events(m.get("data") or [])
                    final_text = self.transcript.committed_text or self.transcript.live_text
                except Exception as exc:
                    self._broadcast({"event": "error", "message": str(exc)})

            self.last_text = final_text
            if final_text:
                word_count = len(final_text.split())
                wpm = round((word_count / duration_s) * 60) if duration_s >= 1.0 else 0
                append_history(final_text, self.current_lang, duration_s=duration_s, source="mic")
                copied = False
                if self.cfg.get("auto_copy", True):
                    copied = copy_to_clipboard(final_text)
                if self.cfg.get("auto_paste", False):
                    auto_paste(final_text)
                if self.cfg.get("sound_cues", True):
                    play_cue("done")
                if self.cfg.get("notifications", True):
                    preview = final_text if len(final_text) <= 120 else final_text[:117] + "…"
                    title = "Copied to clipboard" if copied else "Transcribed"
                    notify(title, preview, "normal", 3000)
                self._broadcast({
                    "event": "final",
                    "text": final_text,
                    "lang": self.current_lang,
                    "duration_s": round(duration_s, 2),
                    "words": word_count,
                    "wpm": wpm,
                    "copied": copied,
                })
            else:
                if self.cfg.get("notifications", True):
                    notify("SteepSpeech", "No speech detected.", "low", 1800)
                self._broadcast({
                    "event": "final",
                    "text": "",
                    "lang": self.current_lang,
                    "duration_s": round(duration_s, 2),
                    "copied": False,
                })

            self._set_state("idle")

    def stop_recording(self) -> dict[str, Any]:
        with self.lock:
            if self.state != "recording":
                return {"ok": False, "state": self.state, "error": "Not recording"}
            self.stop_rec_evt.set()
            if self.rec_proc is not None:
                try:
                    self.rec_proc.terminate()
                except Exception:
                    pass
            t = self.rec_thread
        if t is not None:
            t.join(timeout=8.0)
        return {"ok": True, "state": self.state, "text": self.last_text}

    def toggle(self) -> dict[str, Any]:
        if self.state == "recording":
            return self.stop_recording()
        if self.state == "idle":
            return self.start_recording()
        return {"ok": False, "state": self.state, "error": "Finalizing previous recording"}

    def status(self) -> dict[str, Any]:
        all_langs = sorted(discover_models(self.cfg["models_dir"]).keys())
        return {
            "ok": True,
            "state": self.state,
            "lang": self.current_lang,
            "loaded_model": os.path.basename(self.loaded_model) if self.loaded_model else "",
            "loaded_langs": self.loaded_langs,
            "available_langs": all_langs,
            "last_text": self.last_text,
            "pid": os.getpid(),
        }

    def set_lang(self, lang: str) -> dict[str, Any]:
        with self.lock:
            if self.state != "idle":
                return {"ok": False, "error": "Stop recording before switching language"}
            try:
                self._ensure_model_for_lang(lang)
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            self._broadcast({"event": "lang", "lang": self.current_lang, "loaded_model": os.path.basename(self.loaded_model)})
            return {"ok": True, "lang": self.current_lang, "loaded_model": os.path.basename(self.loaded_model)}

    def _handle_ctl_client(self, conn: socket.socket) -> None:
        try:
            rfile = conn.makefile("rb")
            line = rfile.readline().decode("utf-8", errors="replace").strip()
            rfile.close()
        except Exception:
            conn.close()
            return

        if line == "SUBSCRIBE":
            # Send initial status snapshot and keep socket open for live events.
            init = (json.dumps(self.status(), ensure_ascii=False) + "\n").encode("utf-8")
            try:
                conn.sendall(init)
            except Exception:
                conn.close()
                return
            with self.sub_lock:
                self.subscribers.append(conn)
            return

        resp: dict[str, Any]
        if line == "STATUS":
            resp = self.status()
        elif line == "TOGGLE":
            resp = self.toggle()
        elif line == "START":
            resp = self.start_recording()
        elif line == "STOP":
            resp = self.stop_recording()
        elif line.startswith("SET_LANG "):
            resp = self.set_lang(line[9:].strip())
        elif line.startswith("UPDATE_CONFIG "):
            try:
                patch = json.loads(line[14:].strip())
                if isinstance(patch, dict):
                    with self.lock:
                        allowed = {"beam", "auto_copy", "auto_paste", "sound_cues", "notifications", "compact_mode", "shortcut"}
                        for k, v in patch.items():
                            if k in allowed:
                                self.cfg[k] = v
                        save_config(self.cfg)
                    resp = {"ok": True, "config": {k: self.cfg.get(k) for k in allowed}}
                else:
                    resp = {"ok": False, "error": "Invalid config patch"}
            except Exception as exc:
                resp = {"ok": False, "error": str(exc)}
        elif line == "QUIT":
            resp = {"ok": True, "bye": True}
            self.running = False
        else:
            resp = {"ok": False, "error": f"Unknown command: {line}"}

        try:
            conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
        except Exception:
            pass
        finally:
            conn.close()

    def serve(self) -> int:
        ensure_runtime_dir()
        signal.signal(signal.SIGINT, lambda *_: setattr(self, "running", False))
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "running", False))

        print(f"[steepspeech] Loading tinyasr model for '{self.current_lang}'…", flush=True)
        self._start_engine()
        print(
            f"[steepspeech] Ready. Model={os.path.basename(self.loaded_model)} "
            f"langs={self.loaded_langs} ctl={CTL_SOCK}",
            flush=True,
        )

        CTL_SOCK.unlink(missing_ok=True)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(CTL_SOCK))
        srv.listen(16)
        srv.settimeout(0.5)

        try:
            while self.running:
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(target=self._handle_ctl_client, args=(conn,), daemon=True).start()
        finally:
            self.shutdown()
            srv.close()
            CTL_SOCK.unlink(missing_ok=True)
        return 0

    def shutdown(self) -> None:
        self.stop_rec_evt.set()
        if self.rec_proc is not None:
            try:
                self.rec_proc.terminate()
            except Exception:
                pass
        if self.engine is not None:
            self.engine.quit()
            self.engine = None
        if self.engine_proc is not None:
            try:
                self.engine_proc.terminate()
                self.engine_proc.wait(timeout=2.0)
            except Exception:
                try:
                    self.engine_proc.kill()
                except Exception:
                    pass
            self.engine_proc = None
        ENGINE_SOCK.unlink(missing_ok=True)
        with self.sub_lock:
            for s in self.subscribers:
                try:
                    s.close()
                except Exception:
                    pass
            self.subscribers.clear()


def send_ctl(cmd: str, timeout: float = 10.0) -> dict[str, Any]:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(str(CTL_SOCK))
        s.sendall((cmd + "\n").encode("utf-8"))
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
            if b"\n" in chunk:
                break
        if not data:
            return {"ok": False, "error": "Empty response from daemon"}
        return json.loads(data.decode("utf-8"))
    finally:
        s.close()


def is_daemon_running() -> bool:
    try:
        res = send_ctl("STATUS", timeout=1.5)
        return bool(res.get("ok"))
    except Exception:
        return False
