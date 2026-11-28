"""CLI entrypoints for tr8s_core."""

from __future__ import annotations

import argparse
import signal
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from tr8s_core.clock import TICKS_PER_STEP, ClockEngine, EventPriority
from tr8s_core.midi_out import MidiOut, list_output_ports
from tr8s_core.tr8s_map import DEFAULT_PORT_HINT, Instrument, load_tr8s_map

# 16-step broken electro pulse (132 BPM, Client_03 / Drexciya lineage).
# Maps step index (0..15) -> tuple of (Instrument, velocity).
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
        "--bpm", type=float, default=132.0, help="Master tempo in BPM (default: 132)."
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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI main entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "ports":
        return _cmd_ports()
    if args.command == "ping":
        return _cmd_ping(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
