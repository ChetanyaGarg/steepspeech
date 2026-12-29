"""SteepSpeech — Obsidian glass floating dictation studio & compact pill HUD."""

from __future__ import annotations

import json
import math
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from .audio import copy_to_clipboard, has_auto_paste_tool, open_ffmpeg_pcm_stream, play_cue
from .config import (
    CTL_SOCK,
    ENGINE_BIN,
    active_para_path,
    append_history,
    clear_history,
    discover_all_languages,
    language_name,
    load_config,
    read_history,
    resolve_model_for_lang,
    save_config,
    unpack_model_for_lang,
)
from .daemon import is_daemon_running, send_ctl
from .engine_client import join_words

CSS = b"""
* {
    font-family: "Cantarell", "Noto Sans", sans-serif;
}

window.ss-window {
    background-color: transparent;
}

label.ss-brand {
    color: rgba(245, 247, 252, 0.96);
    font-size: 13.5px;
    font-weight: 700;
    letter-spacing: 0.25px;
}

label.ss-state {
    color: rgba(154, 165, 186, 0.72);
    font-size: 11px;
    font-weight: 500;
}

label.ss-state-rec {
    color: #ff7070;
}

label.ss-state-fin {
    color: #f6c453;
}

label.ss-state-ok {
    color: #5eead4;
}

label.ss-stats {
    color: rgba(148, 160, 184, 0.56);
    font-family: "Noto Sans Mono", "DejaVu Sans Mono", monospace;
    font-size: 10.5px;
}

label.ss-timer {
    color: rgba(235, 240, 248, 0.72);
    font-family: "Noto Sans Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    font-weight: 600;
}

label.ss-pill-preview {
    color: rgba(226, 232, 244, 0.78);
    font-size: 12px;
    font-weight: 500;
}

button.ss-lang-pill {
    background: rgba(255, 255, 255, 0.055);
    color: rgba(238, 242, 250, 0.92);
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 999px;
    padding: 4px 12px;
    font-size: 11.5px;
    font-weight: 600;
    box-shadow: none;
    min-height: 24px;
}

button.ss-lang-pill:hover {
    background: rgba(255, 255, 255, 0.11);
    border-color: rgba(255, 255, 255, 0.18);
}

button.ss-icon-btn {
    background: transparent;
    color: rgba(170, 180, 200, 0.60);
    border: none;
    border-radius: 999px;
    min-width: 26px;
    min-height: 26px;
    padding: 0;
    font-size: 13px;
    box-shadow: none;
}

button.ss-icon-btn:hover {
    background: rgba(255, 255, 255, 0.09);
    color: rgba(246, 248, 252, 0.96);
}

button.ss-win-close:hover {
    background: rgba(239, 68, 68, 0.24);
    color: #ff7b7b;
}

button.ss-ghost {
    background: rgba(255, 255, 255, 0.03);
    color: rgba(196, 206, 224, 0.82);
    border: 1px solid rgba(255, 255, 255, 0.075);
    border-radius: 999px;
    padding: 5px 12px;
    font-size: 11.5px;
    font-weight: 600;
    box-shadow: none;
    min-height: 29px;
}

button.ss-ghost:hover {
    background: rgba(255, 255, 255, 0.09);
    color: #ffffff;
    border-color: rgba(255, 255, 255, 0.16);
}

button.ss-ghost-subtle {
    background: transparent;
    color: rgba(154, 165, 186, 0.66);
    border: none;
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
    box-shadow: none;
    min-height: 24px;
}

button.ss-ghost-subtle:hover {
    background: rgba(255, 255, 255, 0.07);
    color: rgba(242, 245, 252, 0.95);
}

button.ss-record {
    background: #f5f7fc;
    color: #090b10;
    border: none;
    border-radius: 999px;
    padding: 6px 18px;
    font-size: 12px;
    font-weight: 700;
    box-shadow: 0 2px 14px rgba(255, 255, 255, 0.10), 0 4px 16px rgba(0, 0, 0, 0.40);
    min-height: 31px;
}

button.ss-record:hover {
    background: #ffffff;
}

button.ss-record-active {
    background: #ef4444;
    color: #ffffff;
    box-shadow: 0 2px 18px rgba(239, 68, 68, 0.45);
}

button.ss-record-active:hover {
    background: #f65555;
}

button.ss-record-wait {
    background: rgba(246, 196, 83, 0.16);
    color: #f6c453;
    border: 1px solid rgba(246, 196, 83, 0.30);
    box-shadow: none;
}

separator.ss-divider {
    background-color: rgba(255, 255, 255, 0.055);
    min-height: 1px;
}

textview.ss-transcript,
textview.ss-transcript text {
    background-color: transparent;
    color: rgba(245, 247, 252, 0.95);
    font-size: 15.5px;
    caret-color: #f5f7fc;
}

label.ss-placeholder {
    color: rgba(140, 152, 175, 0.42);
    font-size: 15px;
    font-weight: 400;
}

popover.ss-popover {
    background-color: #12151e;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 16px;
    padding: 8px;
    box-shadow: 0 18px 48px rgba(0, 0, 0, 0.65);
}

entry.ss-search {
    background-color: rgba(255, 255, 255, 0.055);
    color: #f4f6fb;
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 10px;
    padding: 5px 10px;
    font-size: 12px;
    caret-color: #f4f6fb;
    box-shadow: none;
}

entry.ss-search:focus {
    border-color: rgba(255, 255, 255, 0.24);
}

label.ss-section {
    color: rgba(138, 150, 174, 0.62);
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.7px;
}

button.ss-pop-item {
    background: transparent;
    color: rgba(232, 237, 246, 0.88);
    border: none;
    border-radius: 9px;
    padding: 6px 10px;
    font-size: 12.5px;
    font-weight: 500;
    box-shadow: none;
}

button.ss-pop-item:hover {
    background: rgba(255, 255, 255, 0.085);
    color: #ffffff;
}

button.ss-pop-item-active {
    background: rgba(255, 255, 255, 0.12);
    color: #ffffff;
    font-weight: 700;
}

button.ss-pop-item-dim {
    color: rgba(170, 182, 204, 0.70);
}

label.ss-badge {
    color: rgba(148, 160, 184, 0.65);
    font-size: 10px;
    font-weight: 600;
}

button.ss-seg {
    background: rgba(255, 255, 255, 0.04);
    color: rgba(186, 196, 214, 0.78);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 8px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
    box-shadow: none;
}

button.ss-seg-active {
    background: #f4f6fa;
    color: #0b0d12;
    border-color: #f4f6fa;
}

box.ss-hist-row {
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 11px;
    padding: 8px 10px;
}

label.ss-hist-meta {
    color: rgba(148, 160, 184, 0.62);
    font-size: 10.5px;
    font-weight: 600;
}

label.ss-hist-text {
    color: rgba(235, 240, 248, 0.92);
    font-size: 12px;
}

label.ss-set-lbl {
    color: rgba(230, 236, 246, 0.90);
    font-size: 12px;
    font-weight: 500;
}

label.ss-set-sub {
    color: rgba(148, 160, 184, 0.58);
    font-size: 10.5px;
}
"""


def _rounded_rect(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2.0, h / 2.0)
    cr.new_sub_path()
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.arc(x + w - r, y + r, r, 1.5 * math.pi, 2.0 * math.pi)
    cr.arc(x + w - r, y + h - r, r, 0.0, 0.5 * math.pi)
    cr.arc(x + r, y + h - r, r, 0.5 * math.pi, math.pi)
    cr.close_path()


class AmbientCard(Gtk.EventBox):
    """Obsidian glass card painted in Cairo with a state-reactive ambient radial aura."""

    def __init__(self) -> None:
        super().__init__()
        self.set_visible_window(False)
        self.set_app_paintable(True)
        self.state = "idle"
        self.phase = 0.0
        self.level = 0.0
        self.ok_flash = 0.0
        self.radius = 22.0
        self.connect("draw", self._on_draw)

    def tick(self) -> None:
        self.phase += 0.06
        if self.ok_flash > 0:
            self.ok_flash = max(0.0, self.ok_flash - 0.03)
        self.level *= 0.86
        self.queue_draw()

    def _on_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        alloc = self.get_allocation()
        w, h = float(alloc.width), float(alloc.height)
        pad = 2.0
        x, y, cw, ch = pad, pad, w - 2 * pad, h - 2 * pad

        # Base dark obsidian vertical gradient
        _rounded_rect(cr, x, y, cw, ch, self.radius)
        grad = cairo.LinearGradient(0, y, 0, y + ch)
        grad.add_color_stop_rgba(0.0, 0.055, 0.063, 0.088, 0.97)
        grad.add_color_stop_rgba(1.0, 0.035, 0.040, 0.058, 0.985)
        cr.set_source(grad)
        cr.fill_preserve()

        # Subtle state-reactive ambient aura radiating from the bottom edge
        cr.save()
        cr.clip()
        pulse = 0.5 + 0.5 * math.sin(self.phase * 1.9)
        if self.state == "recording":
            strength = 0.14 + 0.12 * pulse + 0.16 * self.level
            rg = cairo.RadialGradient(cw * 0.5, ch * 1.05, 10, cw * 0.5, ch * 1.05, max(cw, ch) * 0.72)
            rg.add_color_stop_rgba(0.0, 0.95, 0.28, 0.30, strength)
            rg.add_color_stop_rgba(1.0, 0.95, 0.28, 0.30, 0.0)
            cr.set_source(rg)
            cr.paint()
        elif self.state == "finalizing":
            strength = 0.13 + 0.08 * pulse
            rg = cairo.RadialGradient(cw * 0.5, ch * 1.05, 10, cw * 0.5, ch * 1.05, max(cw, ch) * 0.65)
            rg.add_color_stop_rgba(0.0, 0.96, 0.74, 0.28, strength)
            rg.add_color_stop_rgba(1.0, 0.96, 0.74, 0.28, 0.0)
            cr.set_source(rg)
            cr.paint()
        elif self.ok_flash > 0.0:
            rg = cairo.RadialGradient(cw * 0.5, ch * 1.02, 10, cw * 0.5, ch * 1.02, max(cw, ch) * 0.62)
            rg.add_color_stop_rgba(0.0, 0.28, 0.90, 0.78, 0.18 * self.ok_flash)
            rg.add_color_stop_rgba(1.0, 0.28, 0.90, 0.78, 0.0)
            cr.set_source(rg)
            cr.paint()
        else:
            rg = cairo.RadialGradient(cw * 0.18, 0.0, 10, cw * 0.18, 0.0, max(cw, ch) * 0.85)
            rg.add_color_stop_rgba(0.0, 0.38, 0.56, 0.98, 0.065)
            rg.add_color_stop_rgba(1.0, 0.38, 0.56, 0.98, 0.0)
            cr.set_source(rg)
            cr.paint()
        cr.restore()

        # Hairline specular glass border
        _rounded_rect(cr, x + 0.5, y + 0.5, cw - 1.0, ch - 1.0, self.radius)
        bgrad = cairo.LinearGradient(0, y, 0, y + ch)
        if self.state == "recording":
            bgrad.add_color_stop_rgba(0.0, 1.0, 0.52, 0.52, 0.26)
            bgrad.add_color_stop_rgba(1.0, 1.0, 0.30, 0.30, 0.16)
        else:
            bgrad.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.14)
            bgrad.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.06)
        cr.set_line_width(1.0)
        cr.set_source(bgrad)
        cr.stroke()
        return False


class WaveformWidget(Gtk.DrawingArea):
    """Silky Cairo capsule waveform reacting to real microphone RMS audio levels."""

    def __init__(self, num_bars: int = 18, width: int = 132, height: int = 28) -> None:
        super().__init__()
        self.num_bars = num_bars
        self.levels = [0.0] * num_bars
        self.target_level = 0.0
        self.state = "idle"
        self.phase = 0.0
        self.set_size_request(width, height)
        self.connect("draw", self._on_draw)

    def push_level(self, level: float) -> None:
        self.target_level = max(0.0, min(1.0, float(level)))

    def set_state(self, state: str) -> None:
        self.state = state
        if state != "recording":
            self.target_level = 0.0

    def tick(self) -> None:
        self.phase += 0.25
        if self.state == "recording":
            self.levels.pop(0)
            ripple = 0.82 + 0.34 * math.sin(self.phase * 2.1)
            self.levels.append(max(0.09, min(1.0, self.target_level * ripple)))
            self.target_level *= 0.85
        else:
            self.levels = [v * 0.82 for v in self.levels]
        self.queue_draw()

    def _on_draw(self, _w: Gtk.Widget, cr: cairo.Context) -> bool:
        alloc = self.get_allocation()
        w, h = float(alloc.width), float(alloc.height)
        cy = h / 2.0
        bar_w = 3.0
        gap = (w - self.num_bars * bar_w) / max(1, self.num_bars - 1)
        mid = (self.num_bars - 1) / 2.0

        for i in range(self.num_bars):
            x = i * (bar_w + gap)
            dist = abs(i - mid) / max(1.0, mid)
            env = 1.0 - 0.56 * dist * dist

            if self.state == "recording":
                val = max(0.14, self.levels[i] * env)
                bh = 4.0 + val * (h - 6.0)
                cr.set_source_rgba(1.0, 0.42, 0.42, 0.52 + 0.48 * val)
            elif self.state == "finalizing":
                wave = 0.5 + 0.5 * math.sin(self.phase * 1.6 - i * 0.46)
                bh = 4.0 + wave * 12.0 * env
                cr.set_source_rgba(0.96, 0.77, 0.33, 0.42 + 0.52 * wave)
            else:
                wave = 0.5 + 0.5 * math.sin(self.phase * 0.42 - i * 0.32)
                bh = 3.0 + wave * 3.8 * env
                cr.set_source_rgba(0.72, 0.78, 0.90, 0.22 + 0.14 * wave)

            _rounded_rect(cr, x, cy - bh / 2.0, bar_w, bh, bar_w / 2.0)
            cr.fill()
        return False


class StatusDot(Gtk.DrawingArea):
    """Subtle luminous status indicator."""

    def __init__(self) -> None:
        super().__init__()
        self.state = "idle"
        self.phase = 0.0
        self.set_size_request(14, 14)
        self.connect("draw", self._on_draw)

    def set_state(self, state: str) -> None:
        self.state = state
        self.queue_draw()

    def tick(self) -> None:
        self.phase += 0.22
        self.queue_draw()

    def _on_draw(self, _w: Gtk.Widget, cr: cairo.Context) -> bool:
        cx, cy = 7.0, 7.0
        if self.state == "recording":
            p = 0.5 + 0.5 * math.sin(self.phase)
            cr.set_source_rgba(0.96, 0.32, 0.32, 0.18 + 0.24 * p)
            cr.arc(cx, cy, 4.8 + 2.0 * p, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(1.0, 0.38, 0.38, 1.0)
            cr.arc(cx, cy, 3.6, 0, 2 * math.pi)
            cr.fill()
        elif self.state == "finalizing":
            cr.set_source_rgba(0.96, 0.77, 0.33, 0.24)
            cr.arc(cx, cy, 5.5, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(0.96, 0.77, 0.33, 1.0)
            cr.arc(cx, cy, 3.4, 0, 2 * math.pi)
            cr.fill()
        else:
            cr.set_source_rgba(0.37, 0.92, 0.83, 0.18)
            cr.arc(cx, cy, 5.0, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(0.37, 0.92, 0.83, 0.92)
            cr.arc(cx, cy, 3.0, 0, 2 * math.pi)
            cr.fill()
        return False


class SteepSpeechGUI(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(title="SteepSpeech")
        self.cfg = load_config()
        self.state = "idle"
        self.current_lang = self.cfg.get("language", "en").lower()
        self.compact = bool(self.cfg.get("compact_mode", False))
        self.running = True
        self.sub_sock: socket.socket | None = None
        self.rec_started_at = 0.0
        self.copy_reset_id: int | None = None

        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_app_paintable(True)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.get_style_context().add_class("ss-window")

        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.set_visual(visual)

        icon_path = Path(__file__).resolve().parent / "steepspeech.svg"
        if icon_path.exists():
            try:
                self.set_icon_from_file(str(icon_path))
            except Exception:
                pass

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.card = AmbientCard()
        self.card.connect("button-press-event", self._on_drag_start)
        self.card.set_border_width(6)
        self.add(self.card)

        self.root_stack = Gtk.Stack()
        self.root_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.root_stack.set_transition_duration(180)
        self.card.add(self.root_stack)

        self._build_studio_view()
        self._build_pill_view()

        self.connect("key-press-event", self._on_key_press)
        self.connect("destroy", self._on_destroy)

        self._apply_mode(self.compact, save=False)
        GLib.timeout_add(45, self._anim_tick)
        threading.Thread(target=self._connect_and_subscribe, daemon=True).start()

    # ── Studio View ──────────────────────────────────────────────────────────
    def _build_studio_view(self) -> None:
        studio = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.root_stack.add_named(studio, "studio")

        # Top header
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        top.set_margin_start(18)
        top.set_margin_end(12)
        top.set_margin_top(14)
        top.set_margin_bottom(12)
        studio.pack_start(top, False, False, 0)

        self.dot = StatusDot()
        self.dot.set_valign(Gtk.Align.CENTER)
        top.pack_start(self.dot, False, False, 0)

        brand_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        brand = Gtk.Label(label="SteepSpeech")
        brand.set_xalign(0)
        brand.get_style_context().add_class("ss-brand")
        self.status_lbl = Gtk.Label(label="Warming up…")
        self.status_lbl.set_xalign(0)
        self.status_lbl.get_style_context().add_class("ss-state")
        brand_col.pack_start(brand, False, False, 0)
        brand_col.pack_start(self.status_lbl, False, False, 0)
        top.pack_start(brand_col, True, True, 0)

        self.lang_btn = Gtk.Button(label=f"{language_name(self.current_lang)}  ▾")
        self.lang_btn.get_style_context().add_class("ss-lang-pill")
        self.lang_btn.set_valign(Gtk.Align.CENTER)
        self.lang_btn.set_tooltip_text("Switch or enable language (Ctrl+K)")
        self.lang_btn.connect("clicked", self._on_open_lang_popover)
        top.pack_start(self.lang_btn, False, False, 2)

        compact_btn = Gtk.Button(label="⤡")
        compact_btn.get_style_context().add_class("ss-icon-btn")
        compact_btn.set_tooltip_text("Compact Floating Pill (Ctrl+M)")
        compact_btn.connect("clicked", lambda *_: self._apply_mode(True))
        top.pack_start(compact_btn, False, False, 0)

        settings_btn = Gtk.Button(label="⚙")
        settings_btn.get_style_context().add_class("ss-icon-btn")
        settings_btn.set_tooltip_text("Settings & Hotkey")
        settings_btn.connect("clicked", self._on_open_settings_popover)
        top.pack_start(settings_btn, False, False, 0)

        min_btn = Gtk.Button(label="–")
        min_btn.get_style_context().add_class("ss-icon-btn")
        min_btn.set_tooltip_text("Minimize")
        min_btn.connect("clicked", lambda *_: self.iconify())
        top.pack_start(min_btn, False, False, 0)

        close_btn = Gtk.Button(label="×")
        close_btn.get_style_context().add_class("ss-icon-btn")
        close_btn.get_style_context().add_class("ss-win-close")
        close_btn.set_tooltip_text("Close")
        close_btn.connect("clicked", lambda *_: self.destroy())
        top.pack_start(close_btn, False, False, 0)

        sep1 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep1.get_style_context().add_class("ss-divider")
        studio.pack_start(sep1, False, False, 0)

        # Transcript hero canvas
        overlay = Gtk.Overlay()
        overlay.set_margin_start(20)
        overlay.set_margin_end(20)
        overlay.set_margin_top(16)
        overlay.set_margin_bottom(8)
        studio.pack_start(overlay, True, True, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(145)
        self.textview = Gtk.TextView()
        self.textview.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.textview.set_pixels_above_lines(3)
        self.textview.set_pixels_below_lines(3)
        self.textview.get_style_context().add_class("ss-transcript")
        self.buf = self.textview.get_buffer()
        self.tag_committed = self.buf.create_tag(
            "committed", foreground="#f5f7fc", style=Pango.Style.NORMAL
        )
        self.tag_partial = self.buf.create_tag(
            "partial", foreground="#8b96ad", style=Pango.Style.ITALIC
        )
        self.buf.connect("changed", self._update_placeholder)
        scroll.add(self.textview)
        overlay.add(scroll)

        shortcut = self.cfg.get("shortcut", "<Super><Shift>space")
        self.placeholder = Gtk.Label(
            label=f"Speak naturally. Press Record or {shortcut} to start…"
        )
        self.placeholder.set_xalign(0)
        self.placeholder.set_yalign(0)
        self.placeholder.set_line_wrap(True)
        self.placeholder.get_style_context().add_class("ss-placeholder")
        self.placeholder.set_sensitive(False)
        overlay.add_overlay(self.placeholder)

        # Subtle stats / clear row
        meta_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        meta_row.set_margin_start(20)
        meta_row.set_margin_end(16)
        meta_row.set_margin_bottom(8)
        studio.pack_start(meta_row, False, False, 0)

        self.stats_lbl = Gtk.Label(label="")
        self.stats_lbl.set_xalign(0)
        self.stats_lbl.get_style_context().add_class("ss-stats")
        meta_row.pack_start(self.stats_lbl, True, True, 0)

        self.clear_btn = Gtk.Button(label="Clear")
        self.clear_btn.get_style_context().add_class("ss-ghost-subtle")
        self.clear_btn.connect("clicked", lambda *_: self._set_text(""))
        self.clear_btn.set_no_show_all(True)
        meta_row.pack_start(self.clear_btn, False, False, 0)

        sep2 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep2.get_style_context().add_class("ss-divider")
        studio.pack_start(sep2, False, False, 0)

        # Bottom dock
        dock = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        dock.set_margin_start(18)
        dock.set_margin_end(18)
        dock.set_margin_top(12)
        dock.set_margin_bottom(14)
        studio.pack_start(dock, False, False, 0)

        self.waveform = WaveformWidget(num_bars=18, width=124, height=28)
        self.waveform.set_valign(Gtk.Align.CENTER)
        dock.pack_start(self.waveform, False, False, 0)

        self.timer_lbl = Gtk.Label(label="")
        self.timer_lbl.get_style_context().add_class("ss-timer")
        self.timer_lbl.set_valign(Gtk.Align.CENTER)
        dock.pack_start(self.timer_lbl, False, False, 2)

        dock.pack_start(Gtk.Box(), True, True, 0)

        file_btn = Gtk.Button(label="File")
        file_btn.get_style_context().add_class("ss-ghost")
        file_btn.set_tooltip_text("Transcribe an audio or video file")
        file_btn.connect("clicked", self._on_transcribe_file)
        dock.pack_start(file_btn, False, False, 0)

        self.hist_btn = Gtk.Button(label="History")
        self.hist_btn.get_style_context().add_class("ss-ghost")
        self.hist_btn.set_tooltip_text("Recent dictations (Ctrl+H)")
        self.hist_btn.connect("clicked", self._on_open_history_popover)
        dock.pack_start(self.hist_btn, False, False, 0)

        self.copy_btn = Gtk.Button(label="Copy")
        self.copy_btn.get_style_context().add_class("ss-ghost")
        self.copy_btn.set_tooltip_text("Copy transcript (Ctrl+Shift+C)")
        self.copy_btn.connect("clicked", self._on_copy)
        dock.pack_start(self.copy_btn, False, False, 0)

        self.rec_btn = Gtk.Button(label="●  Record")
        self.rec_btn.get_style_context().add_class("ss-record")
        self.rec_btn.set_tooltip_text("Start / stop dictation (Ctrl+R)")
        self.rec_btn.connect("clicked", self._on_toggle)
        dock.pack_start(self.rec_btn, False, False, 0)

    # ── Compact Floating Pill View ───────────────────────────────────────────
    def _build_pill_view(self) -> None:
        pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        pill.set_margin_start(14)
        pill.set_margin_end(10)
        pill.set_margin_top(10)
        pill.set_margin_bottom(10)
        self.root_stack.add_named(pill, "pill")

        self.pill_dot = StatusDot()
        self.pill_dot.set_valign(Gtk.Align.CENTER)
        pill.pack_start(self.pill_dot, False, False, 0)

        self.pill_wave = WaveformWidget(num_bars=12, width=72, height=24)
        self.pill_wave.set_valign(Gtk.Align.CENTER)
        pill.pack_start(self.pill_wave, False, False, 0)

        self.pill_preview = Gtk.Label(label=language_name(self.current_lang))
        self.pill_preview.set_xalign(0)
        self.pill_preview.set_ellipsize(Pango.EllipsizeMode.START)
        self.pill_preview.get_style_context().add_class("ss-pill-preview")
        pill.pack_start(self.pill_preview, True, True, 2)

        expand_btn = Gtk.Button(label="⤢")
        expand_btn.get_style_context().add_class("ss-icon-btn")
        expand_btn.set_tooltip_text("Expand Studio (Ctrl+M)")
        expand_btn.connect("clicked", lambda *_: self._apply_mode(False))
        pill.pack_start(expand_btn, False, False, 0)

        self.pill_rec_btn = Gtk.Button(label="●  Rec")
        self.pill_rec_btn.get_style_context().add_class("ss-record")
        self.pill_rec_btn.connect("clicked", self._on_toggle)
        pill.pack_start(self.pill_rec_btn, False, False, 0)

    def _apply_mode(self, compact: bool, save: bool = True) -> None:
        self.compact = compact
        if compact:
            self.card.radius = 999.0
            self.root_stack.set_visible_child_name("pill")
            self.resize(410, 64)
        else:
            self.card.radius = 22.0
            self.root_stack.set_visible_child_name("studio")
            self.resize(580, 345)
        if save:
            self.cfg["compact_mode"] = compact
            save_config(self.cfg)
            self._sync_config_to_daemon({"compact_mode": compact})

    # ── Events & Interaction ─────────────────────────────────────────────────
    def _on_drag_start(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if event.button == 1 and event.type == Gdk.EventType.BUTTON_PRESS:
            self.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
            return True
        return False

    def _on_key_press(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        key = event.keyval
        if ctrl and key in (Gdk.KEY_r, Gdk.KEY_R):
            self._on_toggle(self.rec_btn)
            return True
        if ctrl and key in (Gdk.KEY_k, Gdk.KEY_K):
            if self.compact:
                self._apply_mode(False)
            self._on_open_lang_popover(self.lang_btn)
            return True
        if ctrl and key in (Gdk.KEY_h, Gdk.KEY_H):
            if self.compact:
                self._apply_mode(False)
            self._on_open_history_popover(self.hist_btn)
            return True
        if ctrl and key in (Gdk.KEY_m, Gdk.KEY_M):
            self._apply_mode(not self.compact)
            return True
        if ctrl and shift and key in (Gdk.KEY_c, Gdk.KEY_C):
            self._on_copy(self.copy_btn)
            return True
        if key == Gdk.KEY_Escape and self.state == "recording":
            self._on_toggle(self.rec_btn)
            return True
        return False

    def _update_placeholder(self, _buf: Gtk.TextBuffer | None = None) -> None:
        has_text = self.buf.get_char_count() > 0
        self.placeholder.set_visible(not has_text)
        self.clear_btn.set_visible(has_text)

    def _anim_tick(self) -> bool:
        if not self.running:
            return False
        self.card.tick()
        self.waveform.tick()
        self.pill_wave.tick()
        self.dot.tick()
        self.pill_dot.tick()
        if self.state == "recording" and self.rec_started_at > 0:
            elapsed = int(time.monotonic() - self.rec_started_at)
            self.timer_lbl.set_text(f"{elapsed // 60:02d}:{elapsed % 60:02d}")
        return True

    def _apply_state(
        self,
        state: str,
        lang: str | None = None,
        msg: str | None = None,
        ok_style: bool = False,
    ) -> None:
        self.state = state
        if lang:
            self.current_lang = lang.lower()
            self.lang_btn.set_label(f"{language_name(self.current_lang)}  ▾")

        self.card.state = state
        self.waveform.set_state(state)
        self.pill_wave.set_state(state)
        self.dot.set_state(state)
        self.pill_dot.set_state(state)

        sctx = self.status_lbl.get_style_context()
        for cls in ("ss-state-rec", "ss-state-fin", "ss-state-ok"):
            sctx.remove_class(cls)
        for btn in (self.rec_btn, self.pill_rec_btn):
            bc = btn.get_style_context()
            bc.remove_class("ss-record-active")
            bc.remove_class("ss-record-wait")

        if state == "recording":
            if self.rec_started_at == 0.0:
                self.rec_started_at = time.monotonic()
            sctx.add_class("ss-state-rec")
            self.rec_btn.get_style_context().add_class("ss-record-active")
            self.pill_rec_btn.get_style_context().add_class("ss-record-active")
            self.rec_btn.set_label("■  Stop")
            self.pill_rec_btn.set_label("■  Stop")
            self.status_lbl.set_text(msg or f"Listening · {language_name(self.current_lang)}")
            self.pill_preview.set_text("Listening…")
            self.stats_lbl.set_text("")
        elif state == "finalizing":
            sctx.add_class("ss-state-fin")
            self.rec_btn.get_style_context().add_class("ss-record-wait")
            self.pill_rec_btn.get_style_context().add_class("ss-record-wait")
            self.rec_btn.set_label("Refining…")
            self.pill_rec_btn.set_label("…")
            self.status_lbl.set_text("Refining transcript…")
            self.pill_preview.set_text("Refining…")
        else:
            self.rec_started_at = 0.0
            self.timer_lbl.set_text("")
            if ok_style:
                sctx.add_class("ss-state-ok")
                self.card.ok_flash = 1.0
            self.rec_btn.set_label("●  Record")
            self.pill_rec_btn.set_label("●  Rec")
            self.status_lbl.set_text(msg or f"Ready · {language_name(self.current_lang)}")
            if not self.buf.get_char_count():
                self.pill_preview.set_text(language_name(self.current_lang))

    def _set_text(self, text: str) -> None:
        self.buf.set_text("")
        if text:
            it = self.buf.get_start_iter()
            self.buf.insert_with_tags(it, text, self.tag_committed)
            self.pill_preview.set_text(text.replace("\n", " "))
        else:
            self.stats_lbl.set_text("")
            self.pill_preview.set_text(language_name(self.current_lang))
        self._update_placeholder()

    def _set_live_text(self, committed: str, partial: str) -> None:
        self.buf.set_text("")
        it = self.buf.get_end_iter()
        if committed:
            self.buf.insert_with_tags(it, committed, self.tag_committed)
        if partial:
            if committed:
                it = self.buf.get_end_iter()
                self.buf.insert_with_tags(it, " ", self.tag_partial)
            it = self.buf.get_end_iter()
            self.buf.insert_with_tags(it, partial, self.tag_partial)
        combined = f"{committed} {partial}".strip() if committed and partial else (committed or partial)
        if combined:
            self.pill_preview.set_text(combined.replace("\n", " "))
        self._update_placeholder()

    def _on_toggle(self, _btn: Gtk.Button) -> None:
        def worker() -> None:
            try:
                send_ctl("TOGGLE", timeout=15.0)
            except Exception as exc:
                GLib.idle_add(self._apply_state, "idle", None, f"Error: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    # ── Searchable Full-Name Language Picker (75+ Languages) ─────────────────
    def _on_open_lang_popover(self, btn: Gtk.Button) -> None:
        pop = Gtk.Popover.new(btn)
        pop.get_style_context().add_class("ss-popover")
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        root.set_size_request(255, 340)
        pop.add(root)

        search = Gtk.SearchEntry()
        search.set_placeholder_text("Search 75+ languages…")
        search.get_style_context().add_class("ss-search")
        root.pack_start(search, False, False, 0)

        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        sc.add(list_box)
        root.pack_start(sc, True, True, 0)

        all_langs = discover_all_languages(self.cfg["models_dir"])

        def populate(query: str = "") -> None:
            for child in list_box.get_children():
                list_box.remove(child)
            q = query.strip().lower()
            filtered = [
                it for it in all_langs
                if not q or q in it["name"].lower() or q in it["code"].lower()
            ]
            ready = [it for it in filtered if it["installed"]]
            packed = [it for it in filtered if not it["installed"]]

            if ready:
                hdr = Gtk.Label(label=f"READY  ·  {len(ready)}")
                hdr.set_xalign(0)
                hdr.set_margin_start(6)
                hdr.set_margin_top(4)
                hdr.get_style_context().add_class("ss-section")
                list_box.pack_start(hdr, False, False, 0)
                for it in ready:
                    list_box.pack_start(self._make_lang_row(it, pop), False, False, 0)

            if packed:
                hdr = Gtk.Label(label=f"AVAILABLE TO ENABLE  ·  {len(packed)}")
                hdr.set_xalign(0)
                hdr.set_margin_start(6)
                hdr.set_margin_top(10)
                hdr.get_style_context().add_class("ss-section")
                list_box.pack_start(hdr, False, False, 0)
                for it in packed:
                    list_box.pack_start(self._make_lang_row(it, pop), False, False, 0)

            list_box.show_all()

        search.connect("search-changed", lambda e: populate(e.get_text()))
        populate()
        root.show_all()
        pop.popup()
        search.grab_focus()

    def _make_lang_row(self, item: dict[str, Any], pop: Gtk.Popover) -> Gtk.Button:
        code = item["code"]
        name = item["name"]
        installed = item["installed"]
        active = code == self.current_lang

        btn = Gtk.Button()
        btn.get_style_context().add_class("ss-pop-item")
        if active:
            btn.get_style_context().add_class("ss-pop-item-active")
        elif not installed:
            btn.get_style_context().add_class("ss-pop-item-dim")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        prefix = "✓  " if active else "    "
        lbl = Gtk.Label(label=f"{prefix}{name}")
        lbl.set_xalign(0)
        row.pack_start(lbl, True, True, 0)

        badge_text = "" if installed else f"Enable · {item['size_mb']:.0f} MB"
        if badge_text:
            badge = Gtk.Label(label=badge_text)
            badge.get_style_context().add_class("ss-badge")
            row.pack_start(badge, False, False, 0)

        btn.add(row)
        btn.connect("clicked", self._on_select_lang, code, name, installed, pop)
        return btn

    def _on_select_lang(
        self, _btn: Gtk.Button, code: str, name: str, installed: bool, pop: Gtk.Popover
    ) -> None:
        pop.popdown()
        if code == self.current_lang and installed:
            return

        def worker() -> None:
            try:
                if not installed:
                    GLib.idle_add(self.status_lbl.set_text, f"Enabling {name}…")
                    unpack_model_for_lang(self.cfg["models_dir"], code)
                GLib.idle_add(self.status_lbl.set_text, f"Loading {name}…")
                res = send_ctl(f"SET_LANG {code}", timeout=30.0)
                if not res.get("ok"):
                    GLib.idle_add(self.status_lbl.set_text, res.get("error", "Switch failed"))
            except Exception as exc:
                GLib.idle_add(self.status_lbl.set_text, f"Error: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    # ── Settings Popover ─────────────────────────────────────────────────────
    def _sync_config_to_daemon(self, patch: dict[str, Any]) -> None:
        def worker() -> None:
            try:
                send_ctl(f"UPDATE_CONFIG {json.dumps(patch)}", timeout=4.0)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_open_settings_popover(self, btn: Gtk.Button) -> None:
        pop = Gtk.Popover.new(btn)
        pop.get_style_context().add_class("ss-popover")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_size_request(265, -1)
        box.set_border_width(6)
        pop.add(box)

        # Accuracy segmented selector
        acc_hdr = Gtk.Label(label="ACCURACY")
        acc_hdr.set_xalign(0)
        acc_hdr.get_style_context().add_class("ss-section")
        box.pack_start(acc_hdr, False, False, 0)

        seg_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        cur_beam = int(self.cfg.get("beam", 4))
        seg_buttons: list[tuple[int, Gtk.Button]] = []
        for label, beam_val in [("Fast", 1), ("Balanced", 4), ("Max", 8)]:
            sb = Gtk.Button(label=label)
            sb.get_style_context().add_class("ss-seg")
            if cur_beam == beam_val:
                sb.get_style_context().add_class("ss-seg-active")
            seg_buttons.append((beam_val, sb))
            seg_row.pack_start(sb, True, True, 0)

        def pick_beam(_b: Gtk.Button, val: int) -> None:
            self.cfg["beam"] = val
            save_config(self.cfg)
            self._sync_config_to_daemon({"beam": val})
            for bv, sb in seg_buttons:
                sc = sb.get_style_context()
                if bv == val:
                    sc.add_class("ss-seg-active")
                else:
                    sc.remove_class("ss-seg-active")

        for bv, sb in seg_buttons:
            sb.connect("clicked", pick_beam, bv)
        box.pack_start(seg_row, False, False, 0)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep.get_style_context().add_class("ss-divider")
        box.pack_start(sep, False, False, 0)

        paste_tool = has_auto_paste_tool()
        toggles = [
            ("auto_copy", "Auto-copy to clipboard", "Ready to paste immediately"),
            (
                "auto_paste",
                "Auto-paste into app",
                f"Uses {paste_tool}" if paste_tool else "Install wtype or ydotool",
            ),
            ("sound_cues", "Subtle sound cues", "Soft chime on start & stop"),
            ("notifications", "Desktop notifications", "Show status when minimized"),
        ]
        for key, title, sub in toggles:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            t = Gtk.Label(label=title)
            t.set_xalign(0)
            t.get_style_context().add_class("ss-set-lbl")
            s = Gtk.Label(label=sub)
            s.set_xalign(0)
            s.get_style_context().add_class("ss-set-sub")
            col.pack_start(t, False, False, 0)
            col.pack_start(s, False, False, 0)
            row.pack_start(col, True, True, 0)

            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_active(bool(self.cfg.get(key, False)))

            def on_sw(switch: Gtk.Switch, _pspec: Any, k: str = key) -> None:
                val = switch.get_active()
                self.cfg[k] = val
                save_config(self.cfg)
                self._sync_config_to_daemon({k: val})

            sw.connect("notify::active", on_sw)
            row.pack_start(sw, False, False, 0)
            box.pack_start(row, False, False, 0)

        sep2 = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        sep2.get_style_context().add_class("ss-divider")
        box.pack_start(sep2, False, False, 0)

        hk_btn = Gtk.Button(label=f"Enable Hotkey  ({self.cfg.get('shortcut', '<Super><Shift>space')})")
        hk_btn.get_style_context().add_class("ss-ghost")

        def on_hk(_b: Gtk.Button) -> None:
            def worker() -> None:
                try:
                    subprocess.run([sys.argv[0], "install-shortcut"], check=True)
                    GLib.idle_add(hk_btn.set_label, "Hotkey Installed ✓")
                except Exception as exc:
                    GLib.idle_add(self.status_lbl.set_text, f"Hotkey error: {exc}")

            threading.Thread(target=worker, daemon=True).start()

        hk_btn.connect("clicked", on_hk)
        box.pack_start(hk_btn, False, False, 0)

        box.show_all()
        pop.popup()

    # ── History Popover ──────────────────────────────────────────────────────
    def _on_open_history_popover(self, btn: Gtk.Button) -> None:
        pop = Gtk.Popover.new(btn)
        pop.get_style_context().add_class("ss-popover")
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        root.set_size_request(365, 290)
        pop.add(root)

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        search = Gtk.SearchEntry()
        search.set_placeholder_text("Search history…")
        search.get_style_context().add_class("ss-search")
        top_row.pack_start(search, True, True, 0)
        clr_btn = Gtk.Button(label="Clear all")
        clr_btn.get_style_context().add_class("ss-ghost-subtle")
        top_row.pack_start(clr_btn, False, False, 0)
        root.pack_start(top_row, False, False, 0)

        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sc.add(list_box)
        root.pack_start(sc, True, True, 0)

        def populate(query: str = "") -> None:
            for c in list_box.get_children():
                list_box.remove(c)
            items = read_history(limit=50)
            q = query.strip().lower()
            if q:
                items = [
                    it for it in items
                    if q in it.get("text", "").lower() or q in language_name(it.get("lang", "")).lower()
                ]
            if not items:
                empty = Gtk.Label(label="No matching dictations.")
                empty.get_style_context().add_class("ss-hist-meta")
                empty.set_margin_top(28)
                list_box.pack_start(empty, False, False, 0)
            else:
                for it in items:
                    row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                    row.get_style_context().add_class("ss-hist-row")
                    hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                    txt = it.get("text", "")
                    wc = len(txt.split())
                    meta = Gtk.Label(
                        label=f"{language_name(it.get('lang', ''))}  ·  {wc}w  ·  {it.get('ts', '')[-8:]}"
                    )
                    meta.set_xalign(0)
                    meta.get_style_context().add_class("ss-hist-meta")
                    hdr.pack_start(meta, True, True, 0)

                    lbtn = Gtk.Button(label="Load")
                    lbtn.get_style_context().add_class("ss-ghost-subtle")
                    lbtn.connect("clicked", lambda _b, t=txt: (self._set_text(t), pop.popdown()))
                    hdr.pack_start(lbtn, False, False, 0)

                    cbtn = Gtk.Button(label="Copy")
                    cbtn.get_style_context().add_class("ss-ghost-subtle")
                    cbtn.connect("clicked", lambda _b, t=txt: (copy_to_clipboard(t), pop.popdown()))
                    hdr.pack_start(cbtn, False, False, 0)
                    row.pack_start(hdr, False, False, 0)

                    body = Gtk.Label(label=txt)
                    body.set_xalign(0)
                    body.set_line_wrap(True)
                    body.set_max_width_chars(44)
                    body.get_style_context().add_class("ss-hist-text")
                    row.pack_start(body, False, False, 0)
                    list_box.pack_start(row, False, False, 0)
            list_box.show_all()

        clr_btn.connect("clicked", lambda *_: (clear_history(), populate(search.get_text())))
        search.connect("search-changed", lambda e: populate(e.get_text()))
        populate()
        root.show_all()
        pop.popup()

    # ── Transcribe Audio / Video File ────────────────────────────────────────
    def _on_transcribe_file(self, _btn: Gtk.Button) -> None:
        dlg = Gtk.FileChooserDialog(
            title="Select Audio or Video File",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dlg.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            "Transcribe", Gtk.ResponseType.OK,
        )
        flt = Gtk.FileFilter()
        flt.set_name("Audio & Video")
        for pat in ("*.mp3", "*.wav", "*.m4a", "*.ogg", "*.flac", "*.opus", "*.webm", "*.mp4", "*.mkv"):
            flt.add_pattern(pat)
        dlg.add_filter(flt)
        resp = dlg.run()
        chosen = dlg.get_filename()
        dlg.destroy()
        if resp != Gtk.ResponseType.OK or not chosen:
            return

        def worker() -> None:
            GLib.idle_add(self._apply_state, "finalizing", None, f"Transcribing {Path(chosen).name}…")
            t0 = time.monotonic()
            try:
                model_path, norm_lang = resolve_model_for_lang(self.cfg, self.current_lang)
                para_path = active_para_path(self.cfg)
                cmd = [
                    str(ENGINE_BIN),
                    "--model", model_path,
                    "--vad", self.cfg["vad_path"],
                    "--lang", norm_lang,
                    "--threads", str(self.cfg.get("threads", 4)),
                    "--beam", str(self.cfg.get("beam", 4)),
                    "--file-stdin",
                ]
                if para_path:
                    cmd.extend(["--para", para_path])
                ff = open_ffmpeg_pcm_stream(chosen)
                eng = subprocess.Popen(cmd, stdin=ff.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                assert ff.stdout is not None
                ff.stdout.close()
                words: list[dict[str, Any]] = []
                assert eng.stdout is not None
                for raw in eng.stdout:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    m = json.loads(line)
                    if m.get("event") == "words":
                        words.extend(m.get("data") or [])
                eng.wait()
                ff.wait()
                text = join_words(words)
                elapsed = time.monotonic() - t0
                if text:
                    append_history(text, norm_lang, duration_s=elapsed, source=f"file:{Path(chosen).name}")
                    if self.cfg.get("auto_copy", True):
                        copy_to_clipboard(text)
                    if self.cfg.get("sound_cues", True):
                        play_cue("done")
                    wc = len(text.split())
                    GLib.idle_add(self._set_text, text)
                    GLib.idle_add(self.stats_lbl.set_text, f"{wc} words  ·  {elapsed:.1f}s  ·  {Path(chosen).name}")
                    GLib.idle_add(self._apply_state, "idle", norm_lang, "Transcribed & copied", True)
                else:
                    GLib.idle_add(self._apply_state, "idle", norm_lang, "No speech found in file")
            except Exception as exc:
                GLib.idle_add(self._apply_state, "idle", None, f"Error: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    # ── Copy ─────────────────────────────────────────────────────────────────
    def _on_copy(self, _btn: Gtk.Button) -> None:
        start, end = self.buf.get_bounds()
        text = self.buf.get_text(start, end, False).strip()
        if not text:
            return
        if copy_to_clipboard(text):
            self.copy_btn.set_label("Copied ✓")
            self.card.ok_flash = 0.85
            if self.copy_reset_id is not None:
                GLib.source_remove(self.copy_reset_id)
            self.copy_reset_id = GLib.timeout_add(1600, self._reset_copy_btn)

    def _reset_copy_btn(self) -> bool:
        self.copy_btn.set_label("Copy")
        self.copy_reset_id = None
        return False

    # ── Daemon IPC ───────────────────────────────────────────────────────────
    def _ensure_daemon(self) -> None:
        if is_daemon_running():
            return
        GLib.idle_add(self.status_lbl.set_text, "Warming up engine…")
        subprocess.Popen(
            [sys.argv[0], "daemon"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        for _ in range(40):
            if is_daemon_running():
                return
            time.sleep(0.25)

    def _connect_and_subscribe(self) -> None:
        while self.running:
            try:
                self._ensure_daemon()
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(str(CTL_SOCK))
                s.sendall(b"SUBSCRIBE\n")
                self.sub_sock = s
                rfile = s.makefile("rb")
                for raw in rfile:
                    if not self.running:
                        break
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    msg = json.loads(line)
                    GLib.idle_add(self._handle_event, msg)
            except Exception:
                if self.running:
                    GLib.idle_add(self._apply_state, "idle", None, "Reconnecting…")
                    time.sleep(1.5)

    def _handle_event(self, msg: dict[str, Any]) -> None:
        ev = msg.get("event")
        if ev is None and "state" in msg:
            self._apply_state(msg.get("state", "idle"), msg.get("lang"))
            if msg.get("last_text"):
                self._set_text(msg["last_text"])
            return
        if ev == "level":
            lv = float(msg.get("level", 0.0))
            self.waveform.push_level(lv)
            self.pill_wave.push_level(lv)
            self.card.level = max(self.card.level, lv)
        elif ev == "state":
            self._apply_state(msg.get("state", "idle"), msg.get("lang"))
        elif ev == "partial":
            if "committed" in msg or "partial" in msg:
                self._set_live_text(msg.get("committed", ""), msg.get("partial", ""))
            else:
                self._set_text(msg.get("text", ""))
        elif ev == "final":
            text = msg.get("text", "")
            if text:
                self._set_text(text)
                wc = msg.get("words") or len(text.split())
                wpm = msg.get("wpm") or 0
                dur = msg.get("duration_s", 0)
                parts = [f"{wc} word{'s' if wc != 1 else ''}"]
                if wpm > 0:
                    parts.append(f"{wpm} WPM")
                parts.append(f"{dur:.1f}s")
                self.stats_lbl.set_text("  ·  ".join(parts))
                note = "Copied to clipboard" if msg.get("copied") else "Transcribed"
                self._apply_state("idle", msg.get("lang"), note, ok_style=True)
            else:
                self._apply_state("idle", msg.get("lang"), "No speech detected")
        elif ev == "lang":
            lang = msg.get("lang", "")
            self._apply_state("idle", lang, f"Ready · {language_name(lang)}")
        elif ev == "error":
            self.status_lbl.set_text(f"Error: {msg.get('message', '')}")

    def _on_destroy(self, _win: Gtk.Window) -> None:
        self.running = False
        if self.sub_sock is not None:
            try:
                self.sub_sock.close()
            except Exception:
                pass
        Gtk.main_quit()


def run_gui() -> int:
    win = SteepSpeechGUI()
    win.show_all()
    win._update_placeholder()
    Gtk.main()
    return 0
