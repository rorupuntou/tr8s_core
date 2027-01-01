"""Non-blocking external MIDI controller listener & LED driver for Arturia BeatStep.

Translates incoming Note-On pad hits and rotary encoder CC messages from an
Arturia BeatStep (in CNTRL / Control Mode) into immutable `Command` objects
enqueued onto `SequencerEngine.submit()`, and drives the BeatStep's 3-color
pad LEDs (OFF / RED / BLUE / PINK) via Arturia SysEx for dark-club visibility.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import mido

from tr8s_core.commands import (
    Command,
    MutateAcid,
    MutateDrums,
    SetBpm,
    SetDensity,
    SetGlobalCC,
    SetSection,
    SetSwing,
    SetVelocityScale,
    ToggleAcidMute,
    ToggleMute,
    TogglePartB,
    TogglePolyMute,
    ToggleSynthMute,
    TriggerFillNow,
    TriggerMacro,
    Undo,
)
from tr8s_core.engine import EngineSnapshot
from tr8s_core.tr8s_map import Instrument

DEFAULT_MIDI_IN_HINT = "BeatStep"

# Arturia BeatStep hardware LED color bytes (2-diode Red + Blue matrix).
LED_OFF = 0x00
LED_RED = 0x01
LED_BLUE = 0x10
LED_PINK = 0x11

# Pads that flash pink briefly on press to confirm momentary action triggers.
_MOMENTARY_FLASH_PADS: frozenset[int] = frozenset({5, 6, 7, 13, 14, 15, 16})


def build_beatstep_led_sysex(pad_1based: int, color: int) -> tuple[int, ...]:
    """Build Arturia BeatStep SysEx payload (without F0/F7) to set a pad's LED color."""
    if not (1 <= pad_1based <= 16):
        raise ValueError(f"pad_1based must be in 1..16, got {pad_1based}")
    pad_id = 0x70 + (pad_1based - 1)
    return (0x00, 0x20, 0x6B, 0x7F, 0x42, 0x02, 0x00, 0x10, pad_id, color)


def list_input_ports() -> list[str]:
    """Return all available ALSA/rtmidi MIDI input port names."""
    return list(mido.get_input_names())


def resolve_input_port_name(port_hint: str, available: list[str] | None = None) -> str | None:
    """Return the first MIDI input port matching `port_hint` case-insensitively, or None."""
    ports = available if available is not None else list_input_ports()
    needle = port_hint.lower()
    for name in ports:
        if needle in name.lower():
            return name
    return None


def resolve_output_port_name(port_hint: str, available: list[str] | None = None) -> str | None:
    """Return the first MIDI output port matching `port_hint` case-insensitively, or None."""
    ports = available if available is not None else list(mido.get_output_names())
    needle = port_hint.lower()
    for name in ports:
        if needle in name.lower():
            return name
    return None


def note_to_beatstep_pad(note: int) -> int | None:
    """Map a BeatStep pad MIDI note to 1-based pad index (1..16).

    Supports both common BeatStep Control Mode factory presets:
    - MPC layout: top row (Pads 1..8) = notes 44..51, bottom row (Pads 9..16) = notes 36..43.
    - Chromatic layout: Pads 1..16 = notes 60..75.
    """
    if 44 <= note <= 51:
        return (note - 44) + 1
    if 36 <= note <= 43:
        return (note - 36) + 9
    if 60 <= note <= 75:
        return (note - 60) + 1
    return None


def translate_beatstep_message(
    msg: mido.Message,
    *,
    on_next_track: Callable[[], Command] | None = None,
) -> Command | None:
    """Translate a single mido input message from BeatStep into a SequencerEngine Command."""
    if msg.type == "note_on" and msg.velocity > 0:
        pad = note_to_beatstep_pad(msg.note)
        if pad is None:
            return None
        # Top row (Pads 1..8): structure, instant breaks/fills, new parts, undo, next scene.
        if pad == 1:
            return SetSection("groove")
        if pad == 2:
            return SetSection("peak")
        if pad == 3:
            return SetSection("break")
        if pad == 4:
            return TriggerMacro("break_cut")
        if pad == 5:
            return TriggerFillNow()
        if pad == 6:
            return TogglePartB()
        if pad == 7:
            return Undo()
        if pad == 8 and on_next_track is not None:
            return on_next_track()
        # Bottom row (Pads 9..16): live mutes (9..12) + subtle/radical mutations (13..16).
        if pad == 9:
            return ToggleMute(Instrument.BD)
        if pad == 10:
            return ToggleAcidMute()
        if pad == 11:
            return ToggleSynthMute()
        if pad == 12:
            return TogglePolyMute()
        if pad == 13:
            return MutateDrums(intensity=0.22, regenerate=False)
        if pad == 14:
            return MutateDrums(intensity=0.85, regenerate=True)
        if pad == 15:
            return MutateAcid(intensity=0.22, regenerate=False)
        if pad == 16:
            return MutateAcid(regenerate=True)
        return None

    if msg.type == "control_change":
        cc = msg.control
        val = max(0, min(127, int(msg.value)))
        ratio = val / 127.0
        if cc == 10:  # Knob 1: Musical Intensity / Energy (0%..100%)
            return SetDensity(round(ratio, 2))
        if cc == 74:  # Knob 2: Master BPM (118..140)
            return SetBpm(round(118.0 + ratio * 22.0, 1))
        if cc == 71:  # Knob 3: Swing (0.50..0.64)
            return SetSwing(round(0.50 + ratio * 0.14, 3))
        if cc == 76:  # Knob 4: Velocity headroom (0.50..1.00)
            return SetVelocityScale(round(0.50 + ratio * 0.50, 2))
        if cc == 77:  # Knob 5: TR-8S Reverb Level
            return SetGlobalCC("reverb_level", val)
        if cc == 93:  # Knob 6: TR-8S Delay Level
            return SetGlobalCC("delay_level", val)
        if cc == 73:  # Knob 7: TR-8S Scatter Depth
            return SetGlobalCC("scatter_depth", val)
        if cc == 75:  # Knob 8: TR-8S Master FX Ctrl
            return SetGlobalCC("master_fx_ctrl", val)
    return None


def compute_beatstep_led_states(snap: EngineSnapshot) -> dict[int, int]:
    """Compute minimal, high-contrast dark-club LED colors for Pads 1..16.

    Color language (zero Christmas-tree clutter):
    - OFF  = normal / ready
    - BLUE = active section (only 1 lit at a time)
    - RED  = muted / cut / break active
    - PINK = queued scene waiting for next bar (or momentary flash on action press)
    """
    muted_by_inst = {tr.instrument: tr.muted for tr in snap.tracks}
    break_cut_active = (
        muted_by_inst.get(Instrument.BD, False)
        and muted_by_inst.get(Instrument.SD, False)
        and muted_by_inst.get(Instrument.HC, False)
    )
    return {
        1: LED_BLUE if snap.section == "groove" else LED_OFF,
        2: LED_BLUE if snap.section == "peak" else LED_OFF,
        3: LED_RED if snap.section == "break" else LED_OFF,
        4: LED_RED if break_cut_active else LED_OFF,
        5: LED_OFF,
        6: LED_OFF,
        7: LED_OFF,
        8: LED_PINK if snap.pending_scene is not None else LED_OFF,
        9: LED_RED if muted_by_inst.get(Instrument.BD, False) else LED_OFF,
        10: LED_RED if (snap.acid is not None and snap.acid.muted) else LED_OFF,
        11: LED_RED if (snap.synth is not None and snap.synth.muted) else LED_OFF,
        12: LED_RED if (snap.poly is not None and snap.poly.muted) else LED_OFF,
        13: LED_OFF,
        14: LED_OFF,
        15: LED_OFF,
        16: LED_OFF,
    }


class BeatStepController:
    """Background MIDI-in listener + live SysEx LED driver for Arturia BeatStep."""

    def __init__(
        self,
        *,
        port_hint: str = DEFAULT_MIDI_IN_HINT,
        on_command: Callable[[Command], None],
        on_next_track: Callable[[], Command] | None = None,
    ) -> None:
        self._port_hint = port_hint
        self._on_command = on_command
        self._on_next_track = on_next_track
        self._in_port: Any = None
        self._out_port: Any = None
        self._port_name: str | None = None
        self._led_cache: dict[int, int] = {}
        self._desired_leds: dict[int, int] = {p: LED_OFF for p in range(1, 17)}
        self._lock = threading.Lock()

    @property
    def port_name(self) -> str | None:
        return self._port_name

    def start(self) -> str | None:
        """Open the BeatStep MIDI input & LED output ports if connected."""
        matched_in = resolve_input_port_name(self._port_hint)
        if matched_in is None:
            return None
        try:
            self._in_port = mido.open_input(matched_in, callback=self._handle_message)
            self._port_name = matched_in
        except (OSError, RuntimeError):
            self._in_port = None
            self._port_name = None
            return None

        matched_out = resolve_output_port_name(self._port_hint)
        if matched_out is not None:
            try:
                self._out_port = mido.open_output(matched_out)
                self._clear_all_leds()
            except (OSError, RuntimeError):
                self._out_port = None
        return matched_in

    def sync_leds(self, snap: EngineSnapshot) -> None:
        """Push changed pad LED states to the BeatStep hardware."""
        if self._out_port is None:
            return
        desired = compute_beatstep_led_states(snap)
        with self._lock:
            self._desired_leds = desired
            for pad, color in desired.items():
                if self._led_cache.get(pad) != color:
                    self._send_led_locked(pad, color)

    def _reassert_pad_led(self, pad: int, delay_s: float = 0.025) -> None:
        """Re-send a pad's desired LED color right after BeatStep's internal note_off LED wipe."""
        if self._out_port is None:
            return

        def _apply() -> None:
            with self._lock:
                if self._out_port is None:
                    return
                color = self._desired_leds.get(pad, LED_OFF)
                self._send_led_locked(pad, color)

        timer = threading.Timer(delay_s, _apply)
        timer.daemon = True
        timer.start()

    def _flash_pad(self, pad: int) -> None:
        if self._out_port is None:
            return

        def _on() -> None:
            with self._lock:
                if self._out_port is not None:
                    self._send_led_locked(pad, LED_PINK)

        def _off() -> None:
            with self._lock:
                if self._out_port is not None:
                    color = self._desired_leds.get(pad, LED_OFF)
                    self._send_led_locked(pad, color)

        t_on = threading.Timer(0.02, _on)
        t_on.daemon = True
        t_on.start()
        t_off = threading.Timer(0.20, _off)
        t_off.daemon = True
        t_off.start()

    def _send_led_locked(self, pad: int, color: int) -> None:
        if self._out_port is None:
            return
        try:
            self._out_port.send(mido.Message("sysex", data=build_beatstep_led_sysex(pad, color)))
            self._led_cache[pad] = color
        except (OSError, RuntimeError):
            pass

    def _clear_all_leds(self) -> None:
        with self._lock:
            for pad in range(1, 17):
                self._send_led_locked(pad, LED_OFF)

    def _handle_message(self, msg: mido.Message) -> None:
        if msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            pad = note_to_beatstep_pad(msg.note)
            if pad is not None:
                if pad in _MOMENTARY_FLASH_PADS:
                    self._flash_pad(pad)
                else:
                    self._reassert_pad_led(pad)
            return

        if msg.type == "note_on" and msg.velocity > 0:
            cmd = translate_beatstep_message(msg, on_next_track=self._on_next_track)
            if cmd is not None:
                self._on_command(cmd)
            return

        cmd = translate_beatstep_message(msg, on_next_track=self._on_next_track)
        if cmd is not None:
            self._on_command(cmd)

    def close(self) -> None:
        """Turn off all BeatStep LEDs and close MIDI ports cleanly."""
        self._clear_all_leds()
        with self._lock:
            if self._in_port is not None:
                try:
                    self._in_port.close()
                finally:
                    self._in_port = None
                    self._port_name = None
            if self._out_port is not None:
                try:
                    self._out_port.close()
                finally:
                    self._out_port = None
                    self._led_cache.clear()
