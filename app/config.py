"""Configuration, paths, model discovery, and history helpers for SteepSpeech."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
ENGINE_BIN = ROOT_DIR / "bin" / "steepspeech-engine"


def _detect_tinyasr_dir() -> Path:
    env = os.environ.get("TINYASR_DIR")
    if env:
        return Path(env).expanduser()
    sibling = ROOT_DIR.parent / "tinyasr"
    if sibling.exists():
        return sibling
    return Path("/home/chetanya/test/telegram/tinyasr")


DEFAULT_TINYASR_DIR = _detect_tinyasr_dir()
DEFAULT_MODELS_DIR = DEFAULT_TINYASR_DIR / "models"

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "steepspeech"
CONFIG_PATH = CONFIG_DIR / "config.json"

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "steepspeech"
HISTORY_PATH = DATA_DIR / "history.jsonl"

RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/tmp/steepspeech-{os.getuid()}"))
ENGINE_SOCK = RUNTIME_DIR / "steepspeech-engine.sock"
CTL_SOCK = RUNTIME_DIR / "steepspeech-ctl.sock"

DEFAULT_CONFIG: dict[str, Any] = {
    "models_dir": str(DEFAULT_MODELS_DIR),
    "vad_path": str(DEFAULT_MODELS_DIR / "silero_vad.onnx"),
    "para_path": str(DEFAULT_MODELS_DIR / "tinypar.tpar"),
    "language": "en",
    "threads": 4,
    "beam": 4,
    "auto_copy": True,
    "auto_paste": False,
    "sound_cues": True,
    "notifications": True,
    "compact_mode": False,
    "shortcut": "<Super><Shift>space",
    "audio_backend": "auto",  # auto | pw-record | parecord | arecord
}


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(user, dict):
                cfg.update(user)
        except Exception:
            pass
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def ensure_runtime_dir() -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)


def discover_models(models_dir: str | Path) -> dict[str, str]:
    """Return mapping of language code -> .tzf path for all uncompressed models."""
    mdir = Path(models_dir)
    lang_map: dict[str, str] = {}
    if not mdir.exists():
        return lang_map
    for tzf in sorted(mdir.glob("*.tzf")):
        # Model filenames are dash-separated language codes (e.g. en-es-it-pt.tzf).
        parts = tzf.stem.split("-")
        for code in parts:
            if code and code not in lang_map:
                lang_map[code.lower()] = str(tzf)
    return lang_map


def resolve_model_for_lang(cfg: dict[str, Any], lang: str) -> tuple[str, str]:
    """Resolve (model_path, normalized_lang) for a requested language code."""
    lang_l = lang.lower().strip()
    lang_map = discover_models(cfg["models_dir"])
    if lang_l in lang_map:
        return lang_map[lang_l], lang_l
    if lang_map:
        # Fallback to first available model/lang
        first_lang, first_path = next(iter(lang_map.items()))
        return first_path, first_lang
    raise FileNotFoundError(f"No .tzf models found in {cfg['models_dir']}")


LANGUAGE_NAMES: dict[str, str] = {
    "af": "Afrikaans",
    "am": "Amharic",
    "ar": "Arabic",
    "as": "Assamese",
    "az": "Azerbaijani",
    "ba": "Bashkir",
    "be": "Belarusian",
    "bg": "Bulgarian",
    "bn": "Bengali",
    "bs": "Bosnian",
    "cs": "Czech",
    "da": "Danish",
    "de": "German",
    "el": "Greek",
    "en": "English",
    "es": "Spanish",
    "et": "Estonian",
    "fa": "Persian",
    "fi": "Finnish",
    "fr": "French",
    "gu": "Gujarati",
    "he": "Hebrew",
    "hi": "Hindi",
    "hr": "Croatian",
    "hu": "Hungarian",
    "hy": "Armenian",
    "id": "Indonesian",
    "is": "Icelandic",
    "it": "Italian",
    "ja": "Japanese",
    "ka": "Georgian",
    "kk": "Kazakh",
    "km": "Khmer",
    "kn": "Kannada",
    "ko": "Korean",
    "ku": "Kurdish",
    "ky": "Kyrgyz",
    "lo": "Lao",
    "lt": "Lithuanian",
    "lv": "Latvian",
    "mk": "Macedonian",
    "ml": "Malayalam",
    "mn": "Mongolian",
    "mr": "Marathi",
    "ms": "Malay",
    "my": "Burmese",
    "nl": "Dutch",
    "no": "Norwegian",
    "or": "Odia",
    "pa": "Punjabi",
    "pl": "Polish",
    "pt": "Portuguese",
    "ro": "Romanian",
    "ru": "Russian",
    "si": "Sinhala",
    "sk": "Slovak",
    "sl": "Slovenian",
    "sq": "Albanian",
    "sr": "Serbian",
    "sv": "Swedish",
    "ta": "Tamil",
    "te": "Telugu",
    "tg": "Tajik",
    "th": "Thai",
    "tk": "Turkmen",
    "tr": "Turkish",
    "uk": "Ukrainian",
    "ur": "Urdu",
    "uz": "Uzbek",
    "vi": "Vietnamese",
    "yue": "Cantonese",
    "zh": "Chinese",
}


def language_name(code: str) -> str:
    """Return human-readable full language name for a tinyasr code."""
    c = (code or "").strip().lower()
    if c in LANGUAGE_NAMES:
        return LANGUAGE_NAMES[c]
    base = c.split("-")[0]
    if base in LANGUAGE_NAMES:
        return LANGUAGE_NAMES[base]
    return code.upper() if code else "Unknown"


def active_para_path(cfg: dict[str, Any]) -> str:
    p = cfg.get("para_path", "")
    if p and Path(p).exists():
        return str(p)
    return ""


def discover_all_languages(models_dir: str | Path) -> list[dict[str, Any]]:
    """Return metadata for every language in both unpacked (.tzf) and packed (.tzf.gz) models."""
    mdir = Path(models_dir)
    if not mdir.exists():
        return []
    installed_map = discover_models(mdir)
    entries: dict[str, dict[str, Any]] = {}
    for code, path in installed_map.items():
        entries[code] = {
            "code": code,
            "name": language_name(code),
            "installed": True,
            "model_path": path,
            "gz_path": "",
            "size_mb": round(Path(path).stat().st_size / (1024 * 1024), 1),
        }
    for gz in sorted(mdir.glob("*.tzf.gz")):
        stem = gz.name[:-7]  # strip .tzf.gz
        size_mb = round(gz.stat().st_size / (1024 * 1024), 1)
        for code in stem.split("-"):
            c = code.strip().lower()
            if not c or c in entries:
                continue
            entries[c] = {
                "code": c,
                "name": language_name(c),
                "installed": False,
                "model_path": str(mdir / f"{stem}.tzf"),
                "gz_path": str(gz),
                "size_mb": size_mb,
            }
    return sorted(entries.values(), key=lambda e: (not e["installed"], e["name"].lower()))


def unpack_model_for_lang(models_dir: str | Path, code: str) -> str:
    """Decompress the .tzf.gz model containing `code` and return its .tzf path."""
    import gzip
    import shutil

    c = code.strip().lower()
    for item in discover_all_languages(models_dir):
        if item["code"] == c:
            if item["installed"]:
                return item["model_path"]
            gz_path = Path(item["gz_path"])
            out_path = Path(item["model_path"])
            tmp_path = out_path.with_suffix(".tzf.tmp")
            with gzip.open(gz_path, "rb") as src, tmp_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            tmp_path.replace(out_path)
            return str(out_path)
    raise FileNotFoundError(f"No model found for language '{code}'")


def clear_history() -> None:
    if HISTORY_PATH.exists():
        HISTORY_PATH.unlink(missing_ok=True)


def append_history(text: str, lang: str, duration_s: float = 0.0, source: str = "mic") -> None:
    text = text.strip()
    if not text:
        return
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "lang": lang,
        "duration_s": round(duration_s, 2),
        "source": source,
        "text": text,
    }
    with HISTORY_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_history(limit: int = 30) -> list[dict[str, Any]]:
    if not HISTORY_PATH.exists():
        return []
    lines = HISTORY_PATH.read_text(encoding="utf-8").splitlines()
    out: list[dict[str, Any]] = []
    for line in reversed(lines[-limit:]):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out
