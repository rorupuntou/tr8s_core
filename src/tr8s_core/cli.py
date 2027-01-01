"""CLI entrypoints and event-driven raw terminal dashboard for tr8s_core."""

from __future__ import annotations

import argparse
import os
import select
import signal
import sys
import termios
import threading
import time
import tty
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from tr8s_core.clock import TICKS_PER_STEP, ClockEngine, EventPriority
from tr8s_core.commands import (
    AdjustBpm,
    AdjustDensity,
    Command,
    GenerateAcidScene,
    LoadArchetype,
    Mutate,
    MutateAcid,
    MutateDrums,
    MutatePoly,
    MutateSynth,
    QueueScene,
    ResetArchetype,
    SaveScene,
    SetAcidLength,
    SetAcidTranspose,
    SetAutoFill,
    SetBpm,
    SetDensity,
    SetGlobalCC,
    SetInstrumentCC,
    SetPolyLength,
    SetPolyTranspose,
    SetSection,
    SetSwing,
    SetSynthLength,
    SetSynthScale,
    SetSynthTranspose,
    SetTrackLength,
    SetVelocityScale,
    ToggleAcidLock,
    ToggleAcidMute,
    ToggleBpmLock,
    ToggleCCAutomation,
    ToggleLock,
    ToggleMute,
    TogglePartB,
    TogglePlay,
    TogglePolyLock,
    TogglePolyMute,
    ToggleSynthLock,
    ToggleSynthMute,
    TriggerFillNow,
    TriggerMacro,
    Undo,
)
from tr8s_core.engine import EngineSnapshot, SequencerEngine
from tr8s_core.midi_in import (
    DEFAULT_MIDI_IN_HINT,
    BeatStepController,
    list_input_ports,
    resolve_input_port_name,
)
from tr8s_core.midi_out import MidiOut, list_output_ports
from tr8s_core.patterns import (
    ACID_GEN_STYLES,
    ARCHETYPE_NAMES,
    INSTRUMENT_ORDER,
    SECTION_NAMES,
    build_archetype,
    generate_acid_track,
)
from tr8s_core.recorder import DEFAULT_RECORDINGS_DIR, AudioRecorder
from tr8s_core.scenes import (
    DEFAULT_SCENES_DIR,
    create_group,
    delete_scene,
    list_groups,
    list_scenes,
    prune_generated_scenes,
    rename_scene,
    save_scene,
)
from tr8s_core.tr8s_map import DEFAULT_PORT_HINT, Instrument, load_tr8s_map

# 16-step broken electro pulse (132 BPM, Client_03 / Drexciya lineage).
PING_PATTERN: dict[int, tuple[tuple[Instrument, int], ...]] = {
    0: ((Instrument.BD, 122), (Instrument.CH, 95)),
    2: ((Instrument.CH, 72),),
    4: ((Instrument.SD, 118), (Instrument.CH, 88)),
    6: ((Instrument.BD, 114), (Instrument.CH, 75)),
    7: ((Instrument.CH, 60),),
    8: ((Instrument.CH, 92),),
    10: ((Instrument.BD, 120), (Instrument.CH, 78)),
    12: ((Instrument.SD, 120), (Instrument.CH, 90)),
    14: ((Instrument.OH, 102),),
    15: ((Instrument.SD, 58),),
}

MUTE_KEYS: tuple[str, ...] = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "'")
KEY_TO_INSTRUMENT: dict[str, Instrument] = dict(zip(MUTE_KEYS, INSTRUMENT_ORDER, strict=True))

# Minimal ANSI escape sequences.
_ANSI_ALT_ON = "\x1b[?1049h\x1b[?25l"
_ANSI_ALT_OFF = "\x1b[?25h\x1b[?1049l"
_ANSI_HOME_CLEAR = "\x1b[H\x1b[2J"
_ANSI_RESET = "\x1b[0m"
_ANSI_BOLD = "\x1b[1m"
_ANSI_DIM = "\x1b[2m"
_ANSI_CYAN = "\x1b[36m"
_ANSI_GREEN = "\x1b[32m"
_ANSI_YELLOW = "\x1b[33m"
_ANSI_RED = "\x1b[31m"


def parse_colon_command(
    line: str,
    *,
    scenes_dir: Path = DEFAULT_SCENES_DIR,
) -> tuple[Command | None, str | None, bool]:
    """Parse a Vim-style colon command line.

    Returns `(command, info_message, should_quit)`.
    """
    parts = line.strip().split()
    if not parts:
        return None, None, False

    verb = parts[0].lower()
    args = parts[1:]

    try:
        if verb in ("q", "quit", "exit"):
            return None, "Exiting...", True
        if verb == "bpm" and len(args) == 1:
            return SetBpm(float(args[0])), None, False
        if verb == "swing" and len(args) == 1:
            return SetSwing(float(args[0])), None, False
        if verb == "density" and len(args) == 1:
            val = float(args[0])
            if val > 1.0:
                val = val / 100.0
            return SetDensity(val), None, False
        if verb == "vel" and len(args) == 1:
            val = float(args[0])
            if val > 1.0:
                val = val / 100.0
            return SetVelocityScale(val), None, False
        if verb == "ccauto":
            return ToggleCCAutomation(), None, False
        if verb == "mute" and len(args) == 1:
            if args[0].lower() in ("synth", "ms5", "ms-5", "bass"):
                return ToggleSynthMute(), None, False
            if args[0].lower() in ("poly", "polyd", "poly-d"):
                return TogglePolyMute(), None, False
            if args[0].lower() in ("acid", "td3", "td-3", "303"):
                return ToggleAcidMute(), None, False
            return ToggleMute(Instrument(args[0].upper())), None, False
        if verb == "lock" and len(args) == 1:
            if args[0].lower() in ("synth", "ms5", "ms-5", "bass"):
                return ToggleSynthLock(), None, False
            if args[0].lower() in ("poly", "polyd", "poly-d"):
                return TogglePolyLock(), None, False
            if args[0].lower() in ("acid", "td3", "td-3", "303"):
                return ToggleAcidLock(), None, False
            return ToggleLock(Instrument(args[0].upper())), None, False
        if verb == "len" and len(args) == 2:
            if args[0].lower() in ("synth", "ms5", "ms-5", "bass"):
                return SetSynthLength(int(args[1])), None, False
            if args[0].lower() in ("poly", "polyd", "poly-d"):
                return SetPolyLength(int(args[1])), None, False
            if args[0].lower() in ("acid", "td3", "td-3", "303"):
                return SetAcidLength(int(args[1])), None, False
            return SetTrackLength(Instrument(args[0].upper()), int(args[1])), None, False
        if verb in ("transpose", "tr") and len(args) == 1:
            return SetSynthTranspose(int(args[0])), None, False
        if verb in ("trpoly", "polytr") and len(args) == 1:
            return SetPolyTranspose(int(args[0])), None, False
        if verb in ("tracid", "acidtr") and len(args) == 1:
            return SetAcidTranspose(int(args[0])), None, False
        if verb == "scale" and len(args) == 1:
            return SetSynthScale(args[0].lower()), None, False
        if verb in ("sec", "section") and len(args) == 1:
            return SetSection(args[0].lower()), None, False
        if verb in ("fill", "autofill") and len(args) == 1:
            bars = 0 if args[0].lower() in ("off", "none", "0") else int(args[0])
            return SetAutoFill(bars), None, False
        if verb == "mutate":
            intensity = float(args[0]) if args else 0.25
            seed = int(args[1]) if len(args) >= 2 else None
            return Mutate(intensity=intensity, seed=seed), None, False
        if verb in ("drums", "tr8s"):
            intensity = float(args[0]) if args else 0.35
            return MutateDrums(intensity=intensity), None, False
        if verb == "partb":
            regen = len(args) >= 1 and args[0].lower() in ("new", "regen")
            return TogglePartB(regenerate=regen), None, False
        if verb == "fillnow":
            return TriggerFillNow(), None, False
        if verb == "gen":
            style = args[0].lower() if args else None
            return GenerateAcidScene(style=style), None, False
        if verb == "undo":
            return Undo(), None, False
        if verb == "reset":
            return ResetArchetype(), None, False
        if verb == "arch" and len(args) >= 1:
            seed = int(args[1]) if len(args) >= 2 else None
            return LoadArchetype(args[0].lower(), seed=seed), None, False
        if verb == "go" and len(args) == 1:
            idx = int(args[0]) - 1
            if not (0 <= idx < len(ARCHETYPE_NAMES)):
                raise ValueError(f"Track number must be 1..{len(ARCHETYPE_NAMES)}")
            return LoadArchetype(ARCHETYPE_NAMES[idx]), None, False
        if verb == "bpmlock":
            return ToggleBpmLock(), None, False
        if verb == "cc" and len(args) == 3:
            return (
                SetInstrumentCC(Instrument(args[0].upper()), args[1].lower(), int(args[2])),
                None,
                False,
            )
        if verb == "gcc" and len(args) == 2:
            return SetGlobalCC(args[0].lower(), int(args[1])), None, False
        if verb == "macro" and len(args) == 1:
            return TriggerMacro(args[0].lower()), None, False
        if verb == "save" and len(args) == 1:
            return SaveScene(args[0]), None, False
        if verb == "save" and len(args) == 2:
            return SaveScene(f"{args[0]}/{args[1]}"), None, False
        if verb in ("fav", "keep") and len(args) == 1:
            return SaveScene(f"favoritos/{args[0]}"), None, False
        if verb in ("fav", "keep") and len(args) == 2:
            return SaveScene(f"{args[0]}/{args[1]}"), None, False
        if verb == "load" and len(args) == 1:
            return QueueScene(args[0]), None, False
        if verb == "scenes":
            grp = args[0] if args else None
            names = list_scenes(scenes_dir, group=grp)
            label = f"Scenes [{grp}]" if grp else "Scenes"
            msg = f"{label}: " + (", ".join(names) if names else "(none)")
            return None, msg, False
        if verb == "groups":
            grps = list_groups(scenes_dir)
            if not grps:
                return None, "Groups: (none) — create one with :group new <name>", False
            summary = ", ".join(f"{g}({len(list_scenes(scenes_dir, group=g))})" for g in grps)
            return None, f"Groups: {summary}", False
    except (ValueError, KeyError) as exc:
        return None, f"Invalid command: {exc}", False

    return None, f"Unknown or malformed command: :{line}", False


def render_dashboard(
    snap: EngineSnapshot,
    *,
    port_name: str,
    channel_1based: int,
    command_mode: bool,
    command_buf: str,
    local_notice: str | None,
    is_recording: bool = False,
    elapsed_s: float = 0.0,
    midi_in_name: str | None = None,
) -> str:
    """Render the event-driven ANSI terminal dashboard."""
    state_tag = (
        f"{_ANSI_GREEN}PLAY{_ANSI_RESET}" if snap.playing else f"{_ANSI_YELLOW}PAUSE{_ANSI_RESET}"
    )
    cc_tag = (
        f"{_ANSI_GREEN}CC:ON{_ANSI_RESET}"
        if snap.cc_automation
        else f"{_ANSI_YELLOW}CC:OFF{_ANSI_RESET}"
    )
    rec_tag = f" | {_ANSI_BOLD}{_ANSI_RED}● REC{_ANSI_RESET}" if is_recording else ""
    part_tag = (
        f"{_ANSI_BOLD}{_ANSI_RED}[{snap.part}]{_ANSI_RESET}"
        if snap.part != "P1"
        else f"{_ANSI_DIM}[{snap.part}]{_ANSI_RESET}"
    )
    sec_pending = f"->{snap.pending_section.upper()}" if snap.pending_section else ""
    sec_tag = f"{_ANSI_BOLD}{_ANSI_YELLOW}SEC:{snap.section.upper()}{sec_pending}{_ANSI_RESET}"
    bpm_lock_tag = f"{_ANSI_YELLOW}[L]{_ANSI_RESET}" if snap.bpm_locked else ""
    fill_tag = f"FILL:{snap.auto_fill_bars}B" if snap.auto_fill_bars > 0 else "FILL:OFF"
    pending_str = f" -> {snap.pending_scene} (next bar)" if snap.pending_scene else ""
    ctrl_tag = f" | {_ANSI_GREEN}CTRL:ON{_ANSI_RESET}" if midi_in_name else ""

    mins, secs = divmod(int(max(0.0, elapsed_s)), 60)
    next_track = ""
    if snap.pattern_name in ARCHETYPE_NAMES:
        cur_idx = ARCHETYPE_NAMES.index(snap.pattern_name)
        nxt = ARCHETYPE_NAMES[(cur_idx + 1) % len(ARCHETYPE_NAMES)]
        next_track = f" | NEXT: {nxt}"

    lines: list[str] = [
        f"{_ANSI_BOLD}{_ANSI_CYAN}tr8s_core{_ANSI_RESET} | {state_tag}{rec_tag} | "
        f"{sec_tag} {part_tag} | BPM {_ANSI_BOLD}{snap.bpm:5.1f}{_ANSI_RESET}{bpm_lock_tag} | "
        f"SET {mins:02d}:{secs:02d} | BAR {snap.bar:03d} | {fill_tag}{ctrl_tag}",
        f"{_ANSI_DIM}Track: {snap.pattern_name}{pending_str}{next_track} | "
        f"{cc_tag} | ENG {round(snap.density * 100)}% | "
        f"JIT {snap.max_jitter_ms:.2f}ms{_ANSI_RESET}",
        "-" * 78,
        f"{'KEY':<3} {'TRK':<4} {'LEN':>3}  {'STATE':<10}  {'STEPS (1..16)':<18} {'HITS':>4}",
    ]

    for key, tr in zip(MUTE_KEYS, snap.tracks, strict=True):
        if tr.muted:
            state = f"{_ANSI_RED}MUTE{_ANSI_RESET}"
            pad = " " * 6
        else:
            state = f"{_ANSI_GREEN}ON  {_ANSI_RESET}"
            pad = " " * 6
        lock_tag = (
            f"{_ANSI_YELLOW}LOCK{_ANSI_RESET}" if tr.locked else f"{_ANSI_DIM}    {_ANSI_RESET}"
        )
        mask_fmt = (
            f"{_ANSI_DIM}{tr.step_mask:<16}{_ANSI_RESET}" if tr.muted else f"{tr.step_mask:<16}"
        )
        lines.append(
            f" {key:<2} {tr.instrument.value:<4} {tr.length:>3}  {state}{lock_tag}{pad[:2]}  "
            f"{mask_fmt}   {tr.active_steps:>2}"
        )

    for key_label, s in (("d", snap.acid), ("b", snap.synth), ("v", snap.poly)):
        if s is None:
            continue
        s_state = f"{_ANSI_RED}MUTE{_ANSI_RESET}" if s.muted else f"{_ANSI_CYAN}ON  {_ANSI_RESET}"
        s_lock = f"{_ANSI_YELLOW}LOCK{_ANSI_RESET}" if s.locked else f"{_ANSI_DIM}    {_ANSI_RESET}"
        s_mask = f"{_ANSI_DIM}{s.step_mask:<16}{_ANSI_RESET}" if s.muted else f"{s.step_mask:<16}"
        lines.append(
            f" {key_label}  {s.name:<4} {s.length:>3}  {s_state}{s_lock}    "
            f"{s_mask}   {s.active_steps:>2}  "
            f"{_ANSI_DIM}(CH {s.channel_1based}, root={s.root}){_ANSI_RESET}"
        )

    lines.extend(
        [
            "-" * 78,
            f"{_ANSI_DIM}[1-9,0,'] TR  [d] TD-3  [b] MS-5  [v] Poly  [Space] Play  "
            f"[-/+] BPM  [,/.] Den  [c] CC{_ANSI_RESET}",
            f"{_ANSI_DIM}[w] Pad  [e] Bass  [r] Pulse  [t] Groove  [y] Peak  [u] Break  "
            f"[B] New Part  [K] Cut  [F] Fill  [L] BPM Lock{_ANSI_RESET}",
            f"{_ANSI_DIM}[a/A] Track  [G] Gen Acid  [D] Del Scene  [i/I] TR-8S  [j/J] TD-3  "
            f"[p/P] Poly  [z] Undo  [s] Save  [R] Rec  [:] Cmd{_ANSI_RESET}",
        ]
    )

    footer = local_notice if local_notice else snap.status
    if command_mode:
        lines.append(f"{_ANSI_BOLD}:{command_buf}{_ANSI_RESET}_")
    else:
        lines.append(f"{_ANSI_CYAN}> {footer}{_ANSI_RESET}")

    return _ANSI_HOME_CLEAR + "\r\n".join(lines) + "\r\n"


def _cmd_ports() -> int:
    ports = list_output_ports()
    if not ports:
        print("No MIDI output ports found.")
        return 1
    for idx, name in enumerate(ports):
        print(f"[{idx}] {name}")
    return 0


def _cmd_ping(args: argparse.Namespace) -> int:
    config_path = Path(args.config) if args.config else None
    tr8s_map = load_tr8s_map(config_path)

    channel = tr8s_map.channel
    if args.channel is not None:
        if not (1 <= args.channel <= 16):
            print(f"error: --channel must be in range 1..16, got {args.channel}", file=sys.stderr)
            return 2
        channel = args.channel - 1

    port_hint = args.port if args.port is not None else tr8s_map.port_hint
    gate_ns = max(1, int(args.gate_ms)) * 1_000_000
    send_transport = not args.no_transport
    max_ticks = args.bars * 16 * TICKS_PER_STEP if args.bars is not None else None

    try:
        midi_out = MidiOut.open(port_hint)
    except (RuntimeError, LookupError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    with midi_out:
        clock: ClockEngine | None = None

        def on_step(step_index: int, step_time_ns: int, step_duration_ns: int) -> None:
            assert clock is not None
            hits = PING_PATTERN.get(step_index % 16)
            if not hits:
                return
            note_off_ns = step_time_ns + min(gate_ns, max(1_000_000, step_duration_ns - 2_000_000))
            for inst, velocity in hits:
                note = tr8s_map.note_for(inst)

                def _note_on(ch: int = channel, n: int = note, v: int = velocity) -> None:
                    midi_out.send_note_on(ch, n, v)

                def _note_off(ch: int = channel, n: int = note) -> None:
                    midi_out.send_note_off(ch, n)

                clock.schedule(step_time_ns, EventPriority.NOTE_ON, _note_on)
                clock.schedule(note_off_ns, EventPriority.NOTE_OFF, _note_off)

        clock = ClockEngine(
            midi_out,
            bpm=args.bpm,
            send_transport=send_transport,
            on_step=on_step,
        )

        stop_requested = False

        def _handle_signal(_signum: int, _frame: object) -> None:
            nonlocal stop_requested
            stop_requested = True

        prev_sigint = signal.signal(signal.SIGINT, _handle_signal)
        prev_sigterm = signal.signal(signal.SIGTERM, _handle_signal)

        print(
            f"tr8s-core ping | port={midi_out.port_name!r} | ch={channel + 1} "
            f"| bpm={clock.bpm:.1f} | transport={'on' if send_transport else 'off'}"
        )
        print("Press Ctrl+C to stop cleanly.")

        try:
            clock.start(max_ticks=max_ticks)
            while clock.is_running and not stop_requested:
                time.sleep(0.05)
        finally:
            clock.stop(panic=True)
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)

        stats = clock.stats
        print(
            f"Stopped cleanly | ticks={stats.ticks_sent} | steps={stats.steps_dispatched} "
            f"| mean_jitter={stats.mean_jitter_ms:.3f}ms | max_jitter={stats.max_jitter_ms:.3f}ms"
        )
    return 0


def _cmd_synth_ping(args: argparse.Namespace) -> int:
    """Send a short mono electro bass test to an external synth (default CH 1 via Soft Thru)."""
    if not (1 <= args.channel <= 16):
        print(f"error: --channel must be in range 1..16, got {args.channel}", file=sys.stderr)
        return 2
    channel = args.channel - 1
    port_hint = args.port if args.port is not None else DEFAULT_PORT_HINT
    max_ticks = args.bars * 16 * TICKS_PER_STEP if args.bars is not None else None

    # Simple 16-step C Phrygian bassline for hardware verification.
    bass_notes: dict[int, tuple[int, float]] = {
        0: (36, 0.45),
        2: (36, 0.35),
        3: (37, 1.10),
        6: (39, 0.45),
        8: (36, 0.45),
        10: (43, 0.45),
        12: (41, 0.45),
        14: (46, 0.55),
    }

    try:
        midi_out = MidiOut.open(port_hint)
    except (RuntimeError, LookupError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    with midi_out:
        clock: ClockEngine | None = None

        def on_step(step_index: int, step_time_ns: int, step_duration_ns: int) -> None:
            assert clock is not None
            hit = bass_notes.get(step_index % 16)
            if hit is None:
                return
            note, gate_steps = hit
            gate_ns = max(12_000_000, round(gate_steps * step_duration_ns))

            def _on(ch: int = channel, n: int = note) -> None:
                midi_out.send_note_on(ch, n, 96)

            def _off(ch: int = channel, n: int = note) -> None:
                midi_out.send_note_off(ch, n)

            clock.schedule(step_time_ns, EventPriority.NOTE_ON, _on)
            clock.schedule(step_time_ns + gate_ns, EventPriority.NOTE_OFF, _off)

        clock = ClockEngine(
            midi_out,
            bpm=args.bpm,
            send_transport=False,
            on_step=on_step,
        )

        stop_requested = False

        def _handle_signal(_signum: int, _frame: object) -> None:
            nonlocal stop_requested
            stop_requested = True

        prev_sigint = signal.signal(signal.SIGINT, _handle_signal)
        prev_sigterm = signal.signal(signal.SIGTERM, _handle_signal)

        print(
            f"tr8s-core synth-ping | port={midi_out.port_name!r} | synth_ch={channel + 1} "
            f"| bpm={clock.bpm:.1f}"
        )
        print("Ensure TR-8S Soft Thru is ON. Press Ctrl+C to stop.")

        try:
            clock.start(max_ticks=max_ticks)
            while clock.is_running and not stop_requested:
                time.sleep(0.05)
        finally:
            clock.stop(panic=True)
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)

        print(f"Stopped cleanly | steps={clock.stats.steps_dispatched}")
    return 0


def build_polyd_channel_sysex(channel_1based: int) -> tuple[int, ...]:
    """Build Behringer Poly D SysEx payload (without 0xF0/0xF7) to set TX/RX MIDI channel.

    Poly D encodes channels as 0-indexed bytes (0x00 = CH 1 .. 0x0F = CH 16).
    """
    if not (1 <= channel_1based <= 16):
        raise ValueError(f"channel must be in range 1..16, got {channel_1based}")
    ch_byte = channel_1based - 1
    return (0x00, 0x20, 0x32, 0x00, 0x01, 0x0C, 0x00, 0x0E, 0x01, ch_byte, ch_byte)


def _cmd_polyd_set_channel(args: argparse.Namespace) -> int:
    try:
        payload = build_polyd_channel_sysex(args.channel)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    port_hint = args.port if args.port is not None else DEFAULT_PORT_HINT
    try:
        midi_out = MidiOut.open(port_hint)
    except (RuntimeError, LookupError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    with midi_out:
        midi_out.send_sysex(payload)
        time.sleep(0.05)
    hex_str = " ".join(f"{b:02X}" for b in (0xF0, *payload, 0xF7))
    print(f"Sent Poly D MIDI channel SysEx -> CH {args.channel} via {midi_out.port_name!r}")
    print(f"Payload: {hex_str}")
    return 0


def _cmd_poly_ping(args: argparse.Namespace) -> int:
    """Send 3-voice dark paraphonic chords to test the Poly D (default CH 2)."""
    if not (1 <= args.channel <= 16):
        print(f"error: --channel must be in range 1..16, got {args.channel}", file=sys.stderr)
        return 2
    channel = args.channel - 1
    port_hint = args.port if args.port is not None else DEFAULT_PORT_HINT
    max_ticks = args.bars * 16 * TICKS_PER_STEP if args.bars is not None else None

    chords: dict[int, tuple[tuple[int, ...], float]] = {
        0: ((60, 63, 67), 3.0),  # Cm
        6: ((61, 65, 68), 1.5),  # Db
        8: ((60, 63, 70), 3.0),  # Cm7
        14: ((60, 61, 67), 1.8),  # Phrygian cluster
    }

    try:
        midi_out = MidiOut.open(port_hint)
    except (RuntimeError, LookupError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    with midi_out:
        clock: ClockEngine | None = None

        def on_step(step_index: int, step_time_ns: int, step_duration_ns: int) -> None:
            assert clock is not None
            hit = chords.get(step_index % 16)
            if hit is None:
                return
            notes, gate_steps = hit
            gate_ns = max(20_000_000, round(gate_steps * step_duration_ns))
            for note in notes:

                def _on(ch: int = channel, n: int = note) -> None:
                    midi_out.send_note_on(ch, n, 92)

                def _off(ch: int = channel, n: int = note) -> None:
                    midi_out.send_note_off(ch, n)

                clock.schedule(step_time_ns, EventPriority.NOTE_ON, _on)
                clock.schedule(step_time_ns + gate_ns, EventPriority.NOTE_OFF, _off)

        clock = ClockEngine(midi_out, bpm=args.bpm, send_transport=False, on_step=on_step)
        stop_requested = False

        def _handle_signal(_signum: int, _frame: object) -> None:
            nonlocal stop_requested
            stop_requested = True

        prev_sigint = signal.signal(signal.SIGINT, _handle_signal)
        prev_sigterm = signal.signal(signal.SIGTERM, _handle_signal)
        print(
            f"tr8s-core poly-ping | port={midi_out.port_name!r} | poly_ch={channel + 1} "
            f"| bpm={clock.bpm:.1f}"
        )
        try:
            clock.start(max_ticks=max_ticks)
            while clock.is_running and not stop_requested:
                time.sleep(0.05)
        finally:
            clock.stop(panic=True)
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)
        print(f"Stopped cleanly | steps={clock.stats.steps_dispatched}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    config_path = Path(args.config) if args.config else None
    tr8s_map = load_tr8s_map(config_path)

    if args.channel is not None:
        if not (1 <= args.channel <= 16):
            print(f"error: --channel must be in range 1..16, got {args.channel}", file=sys.stderr)
            return 2
        tr8s_map = type(tr8s_map)(
            channel=args.channel - 1,
            port_hint=tr8s_map.port_hint,
            instruments=tr8s_map.instruments,
            global_ccs=tr8s_map.global_ccs,
        )

    port_hint = args.port if args.port is not None else tr8s_map.port_hint
    scenes_dir = Path(args.scenes_dir)
    synth_channel: int | None = None
    if not args.no_synth:
        if not (1 <= args.synth_channel <= 16):
            print(
                f"error: --synth-channel must be in range 1..16, got {args.synth_channel}",
                file=sys.stderr,
            )
            return 2
        synth_channel = args.synth_channel - 1

    poly_channel: int | None = None
    if not args.no_poly:
        if not (1 <= args.poly_channel <= 16):
            print(
                f"error: --poly-channel must be in range 1..16, got {args.poly_channel}",
                file=sys.stderr,
            )
            return 2
        poly_channel = args.poly_channel - 1

    acid_channel: int | None = None
    if not args.no_acid:
        if not (1 <= args.acid_channel <= 16):
            print(
                f"error: --acid-channel must be in range 1..16, got {args.acid_channel}",
                file=sys.stderr,
            )
            return 2
        acid_channel = args.acid_channel - 1

    pattern = build_archetype(
        args.archetype,
        seed=args.seed,
        synth_channel=synth_channel,
        poly_channel=poly_channel,
        acid_channel=acid_channel,
    )
    if args.bpm is not None:
        pattern.bpm = args.bpm

    try:
        midi_out = MidiOut.open(port_hint)
    except (RuntimeError, LookupError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    latest_snap: EngineSnapshot | None = None
    snap_lock = threading.Lock()
    dirty = threading.Event()

    beatstep: BeatStepController | None = None
    midi_in_name: str | None = None

    def on_snapshot(snap: EngineSnapshot) -> None:
        nonlocal latest_snap
        with snap_lock:
            latest_snap = snap
        if beatstep is not None:
            beatstep.sync_leds(snap)
        dirty.set()

    engine = SequencerEngine(
        midi_out,
        tr8s_map,
        pattern=pattern,
        initial_section=args.section,
        send_transport=args.send_transport,
        scenes_dir=scenes_dir,
        on_snapshot=on_snapshot,
    )

    active_group: str | None = args.group

    def _build_playlist(group_name: str | None) -> list[tuple[str, str]]:
        if group_name is not None:
            grp_scenes = list_scenes(scenes_dir, group=group_name)
            return [("scene", s) for s in grp_scenes]
        return [("arch", n) for n in ARCHETYPE_NAMES] + [
            ("scene", s) for s in list_scenes(scenes_dir)
        ]

    playlist: list[tuple[str, str]] = _build_playlist(active_group)
    if active_group is not None and not playlist:
        print(
            f"error: group {active_group!r} has no scenes in {scenes_dir}. "
            f"Available groups: {', '.join(list_groups(scenes_dir)) or '(none)'}",
            file=sys.stderr,
        )
        return 1

    arch_idx = 0
    if active_group is not None:
        first_scene = playlist[0][1]
        engine.submit(QueueScene(first_scene))
    elif pattern.name in ARCHETYPE_NAMES:
        arch_idx = ARCHETYPE_NAMES.index(pattern.name)

    def _playlist_cmd(delta: int) -> Command | None:
        nonlocal arch_idx
        if not playlist:
            return None
        arch_idx = (arch_idx + delta) % len(playlist)
        kind, item_name = playlist[arch_idx]
        return LoadArchetype(item_name) if kind == "arch" else QueueScene(item_name)

    def _next_track_cmd() -> Command:
        cmd = _playlist_cmd(1)
        return cmd if cmd is not None else LoadArchetype(ARCHETYPE_NAMES[0])

    if not args.no_midi_in:
        beatstep = BeatStepController(
            port_hint=args.midi_in,
            on_command=engine.submit,
            on_next_track=_next_track_cmd,
        )
        midi_in_name = beatstep.start()

    set_start_mono = time.monotonic()
    recorder = AudioRecorder(source_hint=args.rec_source)
    recordings_dir = DEFAULT_RECORDINGS_DIR
    command_mode = False
    command_buf = ""
    local_notice: str | None = None
    stop_requested = False

    def _handle_signal(_signum: int, _frame: object) -> None:
        nonlocal stop_requested
        stop_requested = True

    prev_sigint = signal.signal(signal.SIGINT, _handle_signal)
    prev_sigterm = signal.signal(signal.SIGTERM, _handle_signal)

    stdin_fd = sys.stdin.fileno()
    is_tty = sys.stdin.isatty() and sys.stdout.isatty()
    old_termios = termios.tcgetattr(stdin_fd) if is_tty else None

    with midi_out:
        try:
            if is_tty:
                tty.setraw(stdin_fd)
                sys.stdout.write(_ANSI_ALT_ON)
                sys.stdout.flush()

            engine.start()

            while not stop_requested:
                if dirty.is_set() and is_tty:
                    dirty.clear()
                    with snap_lock:
                        snap = latest_snap
                    if snap is not None:
                        frame = render_dashboard(
                            snap,
                            port_name=midi_out.port_name,
                            channel_1based=tr8s_map.channel + 1,
                            command_mode=command_mode,
                            command_buf=command_buf,
                            local_notice=local_notice,
                            is_recording=recorder.is_recording,
                            elapsed_s=time.monotonic() - set_start_mono,
                            midi_in_name=midi_in_name,
                        )
                        sys.stdout.write(frame)
                        sys.stdout.flush()

                if not is_tty:
                    time.sleep(0.05)
                    continue

                ready, _, _ = select.select([stdin_fd], [], [], 0.05)
                if not ready:
                    continue

                ch = os.read(stdin_fd, 1).decode("utf-8", errors="ignore")
                if not ch:
                    continue

                if ch == "\x03":  # Ctrl+C
                    break

                if command_mode:
                    if ch in ("\r", "\n"):
                        raw_cmd = command_buf.strip()
                        parts_cmd = raw_cmd.split()
                        verb_cmd = parts_cmd[0].lower() if parts_cmd else ""
                        args_cmd = parts_cmd[1:]
                        command_mode = False
                        command_buf = ""

                        if verb_cmd in ("rec", "record"):
                            try:
                                local_notice = recorder.toggle(
                                    output_dir=recordings_dir,
                                    prefix=engine.pattern.name.replace("/", "_"),
                                )
                            except (RuntimeError, LookupError, OSError) as exc:
                                local_notice = f"REC error: {exc}"
                            dirty.set()
                            continue

                        if verb_cmd in ("ren", "rename"):
                            try:
                                if len(args_cmd) == 1:
                                    cur_name = engine.pattern.name
                                    new_name = rename_scene(
                                        cur_name, args_cmd[0], scenes_dir=scenes_dir
                                    )
                                    engine.pattern.name = new_name
                                    playlist = _build_playlist(active_group)
                                    local_notice = f"Renamed '{cur_name}' -> '{new_name}'"
                                elif len(args_cmd) == 2:
                                    new_name = rename_scene(
                                        args_cmd[0], args_cmd[1], scenes_dir=scenes_dir
                                    )
                                    if engine.pattern.name == args_cmd[0]:
                                        engine.pattern.name = new_name
                                    playlist = _build_playlist(active_group)
                                    local_notice = f"Renamed '{args_cmd[0]}' -> '{new_name}'"
                                else:
                                    local_notice = "Usage: :ren <new_name> | :ren <old> <new>"
                            except (FileNotFoundError, FileExistsError, ValueError) as exc:
                                local_notice = f"Rename error: {exc}"
                            dirty.set()
                            continue

                        if verb_cmd in ("del", "rm", "delete"):
                            target_name = args_cmd[0] if args_cmd else engine.pattern.name
                            if target_name in ARCHETYPE_NAMES:
                                local_notice = f"Cannot delete built-in scene '{target_name}'"
                            else:
                                try:
                                    delete_scene(target_name, scenes_dir=scenes_dir)
                                    playlist = _build_playlist(active_group)
                                    if target_name == engine.pattern.name:
                                        nxt = _playlist_cmd(0)
                                        if nxt is not None:
                                            engine.submit(nxt)
                                    local_notice = f"Deleted '{target_name}'"
                                except (FileNotFoundError, ValueError) as exc:
                                    local_notice = f"Delete error: {exc}"
                            dirty.set()
                            continue

                        if verb_cmd == "prune":
                            count = prune_generated_scenes(scenes_dir)
                            playlist = _build_playlist(active_group)
                            local_notice = f"Pruned {count} uncurated gen_* scene(s)"
                            dirty.set()
                            continue

                        if verb_cmd == "group":
                            try:
                                if len(args_cmd) == 2 and args_cmd[0].lower() in ("new", "mkdir"):
                                    create_group(args_cmd[1], scenes_dir=scenes_dir)
                                    local_notice = f"Created group '{args_cmd[1]}'"
                                elif len(args_cmd) == 1 and args_cmd[0].lower() in ("all", "none"):
                                    active_group = None
                                    playlist = _build_playlist(None)
                                    arch_idx = 0
                                    local_notice = f"Playlist -> ALL ({len(playlist)} tracks)"
                                elif len(args_cmd) == 1:
                                    grp_list = _build_playlist(args_cmd[0])
                                    if not grp_list:
                                        local_notice = (
                                            f"Group '{args_cmd[0]}' is empty "
                                            f"(save with :save {args_cmd[0]}/<name>)"
                                        )
                                    else:
                                        active_group = args_cmd[0]
                                        playlist = grp_list
                                        arch_idx = 0
                                        engine.submit(QueueScene(playlist[0][1]))
                                        local_notice = (
                                            f"Playlist -> group '{active_group}' "
                                            f"({len(playlist)} scenes)"
                                        )
                                else:
                                    local_notice = (
                                        "Usage: :group <name> | :group all | :group new <name>"
                                    )
                            except ValueError as exc:
                                local_notice = f"Group error: {exc}"
                            dirty.set()
                            continue

                        cmd, info, quit_now = parse_colon_command(raw_cmd, scenes_dir=scenes_dir)
                        local_notice = info
                        if cmd is not None:
                            engine.submit(cmd)
                            if isinstance(cmd, SaveScene):
                                playlist = _build_playlist(active_group)
                        if quit_now:
                            break
                        dirty.set()
                    elif ch == "\x1b":  # Esc
                        command_mode = False
                        command_buf = ""
                        local_notice = None
                        dirty.set()
                    elif ch in ("\x7f", "\x08"):  # Backspace
                        command_buf = command_buf[:-1]
                        dirty.set()
                    elif ch.isprintable():
                        command_buf += ch
                        dirty.set()
                    continue

                # LIVE single-keypress controls (quit only via Ctrl+C or :q).
                local_notice = None
                if ch == ":":
                    command_mode = True
                    command_buf = ""
                    dirty.set()
                elif ch in KEY_TO_INSTRUMENT:
                    engine.submit(ToggleMute(KEY_TO_INSTRUMENT[ch]))
                elif ch == "b":
                    engine.submit(ToggleSynthMute())
                elif ch == "v":
                    engine.submit(TogglePolyMute())
                elif ch == "d":
                    engine.submit(ToggleAcidMute())
                elif ch == " ":
                    engine.submit(TogglePlay())
                elif ch == "c":
                    engine.submit(ToggleCCAutomation())
                elif ch == "-":
                    engine.submit(AdjustBpm(-1.0))
                elif ch == "+":
                    engine.submit(AdjustBpm(1.0))
                elif ch == ",":
                    engine.submit(AdjustDensity(-0.10))
                elif ch == ".":
                    engine.submit(AdjustDensity(0.10))
                elif ch == "m":
                    engine.submit(Mutate(intensity=0.22, regenerate=False))
                elif ch == "M":
                    engine.submit(Mutate(intensity=0.85, regenerate=True))
                elif ch == "i":
                    engine.submit(MutateDrums(intensity=0.22, regenerate=False))
                elif ch == "I":
                    engine.submit(MutateDrums(intensity=0.85, regenerate=True))
                elif ch == "B":
                    engine.submit(TogglePartB())
                elif ch == "F":
                    engine.submit(TriggerFillNow())
                elif ch == "K":
                    engine.submit(TriggerMacro("break_cut"))
                elif ch == "n":
                    engine.submit(MutateSynth(intensity=0.25, regenerate=False))
                elif ch == "N":
                    engine.submit(MutateSynth(regenerate=True))
                elif ch == "p":
                    engine.submit(MutatePoly(intensity=0.22, regenerate=False))
                elif ch == "P":
                    engine.submit(MutatePoly(regenerate=True))
                elif ch == "j":
                    engine.submit(MutateAcid(intensity=0.22, regenerate=False))
                elif ch == "J":
                    engine.submit(MutateAcid(regenerate=True))
                elif ch == "o":
                    engine.submit(SetSynthTranspose(-12))
                elif ch == "O":
                    engine.submit(SetSynthTranspose(12))
                elif ch == "w":
                    engine.submit(SetSection("pad"))
                elif ch == "e":
                    engine.submit(SetSection("bass"))
                elif ch == "r":
                    engine.submit(SetSection("pulse"))
                elif ch == "t":
                    engine.submit(SetSection("groove"))
                elif ch == "y":
                    engine.submit(SetSection("peak"))
                elif ch == "u":
                    engine.submit(SetSection("break"))
                elif ch == "L":
                    engine.submit(ToggleBpmLock())
                elif ch == "z":
                    engine.submit(Undo())
                elif ch == "x":
                    engine.submit(ResetArchetype())
                elif ch == "a":
                    nxt = _playlist_cmd(1)
                    if nxt is not None:
                        engine.submit(nxt)
                elif ch == "A":
                    prv = _playlist_cmd(-1)
                    if prv is not None:
                        engine.submit(prv)
                elif ch == "D":
                    cur_name = engine.pattern.name
                    if cur_name in ARCHETYPE_NAMES:
                        local_notice = f"Built-in '{cur_name}' cannot be deleted (only saved/gen)"
                    else:
                        try:
                            delete_scene(cur_name, scenes_dir=scenes_dir)
                            playlist = _build_playlist(active_group)
                            nxt = _playlist_cmd(0)
                            if nxt is not None:
                                engine.submit(nxt)
                            local_notice = f"Deleted '{cur_name}' -> queued next"
                        except (FileNotFoundError, ValueError) as exc:
                            local_notice = f"Not saved on disk: {exc}"
                    dirty.set()
                elif ch == "g":
                    engine.submit(TriggerMacro("scatter_burst"))
                elif ch == "G":
                    engine.submit(GenerateAcidScene())
                elif ch == "h":
                    engine.submit(TriggerMacro("scatter_off"))
                elif ch == "f":
                    engine.submit(TriggerMacro("fm_zap"))
                elif ch == "k":
                    engine.submit(TriggerMacro("drop_kick"))
                elif ch == "R":
                    try:
                        local_notice = recorder.toggle(
                            output_dir=recordings_dir,
                            prefix=engine.pattern.name,
                        )
                    except (RuntimeError, LookupError, OSError) as exc:
                        local_notice = f"REC error: {exc}"
                    dirty.set()
                elif ch == "s":
                    stamp = datetime.now().strftime("jam_%H%M%S")
                    engine.submit(SaveScene(stamp))
        finally:
            if beatstep is not None:
                beatstep.close()
            rec_summary: str | None = None
            if recorder.is_recording:
                rec_path, rec_size = recorder.stop()
                if rec_path is not None:
                    rec_summary = (
                        f"Saved recording -> {rec_path} ({rec_size / (1024 * 1024):.2f} MB)"
                    )
            engine.stop()
            if old_termios is not None:
                termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_termios)
                sys.stdout.write(_ANSI_ALT_OFF)
                sys.stdout.flush()
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)

    if rec_summary is not None:
        print(rec_summary)
    stats = engine.clock.stats
    print(
        f"tr8s-core stopped | ticks={stats.ticks_sent} | steps={stats.steps_dispatched} "
        f"| mean_jitter={stats.mean_jitter_ms:.3f}ms | max_jitter={stats.max_jitter_ms:.3f}ms"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="tr8s-core",
        description="Bare-metal electro MIDI sequencer for the Roland TR-8S.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("ports", help="List available ALSA/rtmidi MIDI output ports.")

    ping = sub.add_parser("ping", help="Send a 16-step electro pulse to verify TR-8S timing.")
    ping.add_argument(
        "--bpm",
        type=float,
        default=132.0,
        help="Master tempo in BPM (default: 132).",
    )
    ping.add_argument(
        "--port",
        type=str,
        default=None,
        help=f"Substring to match MIDI output port (default: {DEFAULT_PORT_HINT!r}).",
    )
    ping.add_argument(
        "--channel",
        type=int,
        default=None,
        help="1-based MIDI channel override (1..16, default: 10).",
    )
    ping.add_argument(
        "--config",
        type=str,
        default=None,
        help="Optional TOML file with TR-8S MIDI map overrides.",
    )
    ping.add_argument(
        "--no-transport",
        action="store_true",
        help="Send MIDI Clock (0xF8) without MIDI Start/Stop (0xFA/0xFC).",
    )
    ping.add_argument(
        "--gate-ms",
        type=int,
        default=25,
        help="Note gate length in milliseconds (default: 25).",
    )
    ping.add_argument(
        "--bars",
        type=int,
        default=None,
        help="Optional number of 16-step bars to play before exiting automatically.",
    )

    synth_ping = sub.add_parser(
        "synth-ping",
        help="Send a 16-step mono bass test to an external synth (e.g., MS-5 on CH 1).",
    )
    synth_ping.add_argument("--bpm", type=float, default=132.0, help="Tempo in BPM (default: 132).")
    synth_ping.add_argument(
        "--channel",
        type=int,
        default=1,
        help="1-based MIDI channel for the external synth (default: 1).",
    )
    synth_ping.add_argument(
        "--port",
        type=str,
        default=None,
        help=f"Substring to match MIDI output port (default: {DEFAULT_PORT_HINT!r}).",
    )
    synth_ping.add_argument(
        "--bars",
        type=int,
        default=2,
        help="Number of 16-step bars to play (default: 2).",
    )

    polyd_ch = sub.add_parser(
        "polyd-set-channel",
        help="Send Behringer Poly D SysEx to set its MIDI TX/RX channel (default: 2).",
    )
    polyd_ch.add_argument(
        "--channel",
        type=int,
        default=2,
        help="1-based MIDI channel to assign to Poly D (default: 2).",
    )
    polyd_ch.add_argument(
        "--port",
        type=str,
        default=None,
        help=f"Substring to match MIDI output port (default: {DEFAULT_PORT_HINT!r}).",
    )

    poly_ping = sub.add_parser(
        "poly-ping",
        help="Send 3-voice paraphonic chord test to the Poly D (default CH 2).",
    )
    poly_ping.add_argument("--bpm", type=float, default=131.0, help="Tempo in BPM (default: 131).")
    poly_ping.add_argument(
        "--channel",
        type=int,
        default=15,
        help="1-based MIDI channel for Poly D (default: 15).",
    )
    poly_ping.add_argument(
        "--port",
        type=str,
        default=None,
        help=f"Substring to match MIDI output port (default: {DEFAULT_PORT_HINT!r}).",
    )
    poly_ping.add_argument(
        "--bars",
        type=int,
        default=2,
        help="Number of 16-step bars to play (default: 2).",
    )

    run = sub.add_parser("run", help="Launch the interactive live electro sequencer dashboard.")
    run.add_argument(
        "--archetype",
        choices=ARCHETYPE_NAMES,
        default="01_acid_house",
        help="Initial Acid live-set track (default: 01_acid_house).",
    )
    run.add_argument(
        "--section",
        choices=SECTION_NAMES,
        default="groove",
        help="Initial arrangement section (default: groove).",
    )
    run.add_argument("--seed", type=int, default=1312, help="Initial RNG seed (default: 1312).")
    run.add_argument("--bpm", type=float, default=None, help="Override archetype initial BPM.")
    run.add_argument(
        "--port",
        type=str,
        default=None,
        help=f"Substring to match MIDI output port (default: {DEFAULT_PORT_HINT!r}).",
    )
    run.add_argument(
        "--channel",
        type=int,
        default=None,
        help="1-based MIDI channel override (1..16, default: 10).",
    )
    run.add_argument(
        "--config",
        type=str,
        default=None,
        help="Optional TOML file with TR-8S MIDI map overrides.",
    )
    run.add_argument(
        "--scenes-dir",
        type=str,
        default=str(DEFAULT_SCENES_DIR),
        help="Directory for JSON scene snapshots (default: scenes).",
    )
    run.add_argument(
        "--group",
        type=str,
        default=None,
        help="Optional scene group / setlist folder under scenes/ to lock the live playlist to.",
    )
    run.add_argument(
        "--synth-channel",
        type=int,
        default=1,
        help="1-based MIDI channel for external synth track (default: 1).",
    )
    run.add_argument(
        "--no-synth",
        action="store_true",
        help="Disable the mono synth track (MS-5).",
    )
    run.add_argument(
        "--poly-channel",
        type=int,
        default=15,
        help="1-based MIDI channel for paraphonic synth track / Poly D (default: 15).",
    )
    run.add_argument(
        "--no-poly",
        action="store_true",
        help="Disable the paraphonic synth track (Poly D).",
    )
    run.add_argument(
        "--acid-channel",
        type=int,
        default=2,
        help="1-based MIDI channel for 303 acid synth track / TD-3 (default: 2).",
    )
    run.add_argument(
        "--no-acid",
        action="store_true",
        help="Disable the 303 acid synth track (TD-3).",
    )
    run.add_argument(
        "--send-transport",
        action="store_true",
        help="Also send MIDI Start/Stop (0xFA/0xFC). Off by default so synths stay slave-only.",
    )
    run.add_argument(
        "--no-transport",
        action="store_true",
        help="Deprecated no-op (transport Start/Stop is now off by default).",
    )
    run.add_argument(
        "--midi-in",
        type=str,
        default=DEFAULT_MIDI_IN_HINT,
        help=f"Substring for external MIDI controller input (default: {DEFAULT_MIDI_IN_HINT!r}).",
    )
    run.add_argument(
        "--no-midi-in",
        action="store_true",
        help="Disable external MIDI controller input (Arturia BeatStep).",
    )
    run.add_argument(
        "--rec-source",
        type=str,
        default="auto",
        help="PipeWire audio source hint for WAV recording (default: auto -> Volt 276 / TR-8S).",
    )

    bs_test = sub.add_parser(
        "beatstep-test",
        help="Print incoming MIDI notes/CCs from the Arturia BeatStep to verify pad/knob mapping.",
    )
    bs_test.add_argument(
        "--midi-in",
        type=str,
        default=DEFAULT_MIDI_IN_HINT,
        help=f"Substring to match MIDI input port (default: {DEFAULT_MIDI_IN_HINT!r}).",
    )

    gen_pack = sub.add_parser(
        "gen-pack",
        help="Batch-generate a pack of fresh Acid scenes as JSON files into scenes/.",
    )
    gen_pack.add_argument(
        "--count",
        type=int,
        default=16,
        help="Number of Acid scenes to generate (default: 16).",
    )
    gen_pack.add_argument(
        "--style",
        choices=ACID_GEN_STYLES,
        default=None,
        help="Optional specific Acid sub-style (default: random mix).",
    )
    gen_pack.add_argument(
        "--scenes-dir",
        type=str,
        default=str(DEFAULT_SCENES_DIR),
        help="Output directory for generated JSON scenes (default: scenes).",
    )

    scn = sub.add_parser(
        "scenes",
        help="Manage saved scenes and setlist groups (list, groups, mkdir, rename, delete, prune).",
    )
    scn.add_argument(
        "--scenes-dir",
        type=str,
        default=str(DEFAULT_SCENES_DIR),
        help="Directory for JSON scenes (default: scenes).",
    )
    scn_sub = scn.add_subparsers(dest="scenes_cmd", required=True)
    scn_list = scn_sub.add_parser("list", help="List saved scenes (all or inside a group).")
    scn_list.add_argument("--group", type=str, default=None, help="Filter by group name.")
    scn_sub.add_parser("groups", help="List scene groups / setlist folders.")
    scn_mkdir = scn_sub.add_parser("mkdir", help="Create a new scene group folder.")
    scn_mkdir.add_argument("group", type=str, help="Group name (e.g., club_2027).")
    scn_ren = scn_sub.add_parser("rename", help="Rename or move a scene (supports <group>/<name>).")
    scn_ren.add_argument("old_name", type=str, help="Existing scene name (e.g., gen_chicago_0436).")
    scn_ren.add_argument("new_name", type=str, help="New name or <group>/<name>.")
    scn_del = scn_sub.add_parser("delete", help="Delete a saved scene from disk.")
    scn_del.add_argument("name", type=str, help="Scene name (or <group>/<name>).")
    scn_sub.add_parser("prune", help="Delete all uncurated root-level gen_*.json scenes.")
    return parser


def _cmd_scenes(args: argparse.Namespace) -> int:
    sdir = Path(args.scenes_dir)
    action = args.scenes_cmd
    try:
        if action == "list":
            names = list_scenes(sdir, group=args.group)
            if not names:
                print("(no scenes)")
                return 0
            for n in names:
                print(n)
            return 0
        if action == "groups":
            grps = list_groups(sdir)
            if not grps:
                print("(no groups)")
                return 0
            for g in grps:
                cnt = len(list_scenes(sdir, group=g))
                print(f"{g} ({cnt} scenes)")
            return 0
        if action == "mkdir":
            path = create_group(args.group, scenes_dir=sdir)
            print(f"Created group: {path}")
            return 0
        if action == "rename":
            new_n = rename_scene(args.old_name, args.new_name, scenes_dir=sdir)
            print(f"Renamed: {args.old_name} -> {new_n}")
            return 0
        if action == "delete":
            path = delete_scene(args.name, scenes_dir=sdir)
            print(f"Deleted: {path}")
            return 0
        if action == "prune":
            removed = prune_generated_scenes(sdir)
            print(f"Pruned {removed} uncurated gen_*.json scene(s).")
            return 0
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 2


def _cmd_gen_pack(args: argparse.Namespace) -> int:
    out_dir = Path(args.scenes_dir)
    count = max(1, min(64, int(args.count)))
    for i in range(count):
        pat = generate_acid_track(style=args.style)
        saved = save_scene(pat, pat.name, scenes_dir=out_dir)
        print(f"[{i + 1:02d}/{count:02d}] {saved} ({pat.bpm:.1f} BPM)")
    return 0


def _cmd_beatstep_test(args: argparse.Namespace) -> int:
    import mido

    matched = resolve_input_port_name(args.midi_in)
    if matched is None:
        avail = ", ".join(list_input_ports()) or "(none)"
        print(
            f"error: no MIDI input matching {args.midi_in!r}. Available: {avail}", file=sys.stderr
        )
        return 1
    print(f"Listening on {matched!r} — press BeatStep pads/knobs (Ctrl+C to stop)...")
    try:
        with mido.open_input(matched) as port:
            for msg in port:
                if msg.type != "clock":
                    print(msg)
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI main entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "ports":
        return _cmd_ports()
    if args.command == "ping":
        return _cmd_ping(args)
    if args.command == "synth-ping":
        return _cmd_synth_ping(args)
    if args.command == "polyd-set-channel":
        return _cmd_polyd_set_channel(args)
    if args.command == "poly-ping":
        return _cmd_poly_ping(args)
    if args.command == "beatstep-test":
        return _cmd_beatstep_test(args)
    if args.command == "gen-pack":
        return _cmd_gen_pack(args)
    if args.command == "scenes":
        return _cmd_scenes(args)
    if args.command == "run":
        return _cmd_run(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
