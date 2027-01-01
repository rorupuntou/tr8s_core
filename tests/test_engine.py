"""Deterministic unit tests for SequencerEngine, commands, and bar-quantized scenes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import mido

from tr8s_core.cli import build_polyd_channel_sysex, parse_colon_command
from tr8s_core.clock import ClockEngine
from tr8s_core.commands import (
    LoadArchetype,
    Mutate,
    MutatePoly,
    MutateSynth,
    QueueScene,
    ResetArchetype,
    SaveScene,
    SetAutoFill,
    SetBpm,
    SetSection,
    SetSynthScale,
    SetSynthTranspose,
    SetTrackLength,
    SetVelocityScale,
    ToggleBpmLock,
    ToggleCCAutomation,
    ToggleLock,
    ToggleMute,
    TogglePolyMute,
    ToggleSynthMute,
    TriggerMacro,
    Undo,
)
from tr8s_core.engine import EngineSnapshot, SequencerEngine
from tr8s_core.midi_out import MidiOut
from tr8s_core.patterns import Pattern, Step, Track, build_archetype
from tr8s_core.tr8s_map import Instrument, load_tr8s_map


class FakePort:
    def __init__(self) -> None:
        self.messages: list[mido.Message] = []

    def send(self, message: mido.Message) -> None:
        self.messages.append(message)

    def close(self) -> None:
        pass


class FakeTimer:
    def __init__(self, start_ns: int = 1_000_000_000) -> None:
        self.now = start_ns

    def now_ns(self) -> int:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(1, round(seconds * 1_000_000_000))


def _make_engine(
    *,
    pattern: Pattern | None = None,
    scenes_dir: Path | None = None,
) -> tuple[SequencerEngine, FakePort, list[EngineSnapshot]]:
    timer = FakeTimer()
    port = FakePort()
    midi_out = MidiOut(port)
    tr8s_map = load_tr8s_map()
    snaps: list[EngineSnapshot] = []

    def clock_factory(out: MidiOut, **kwargs: Any) -> ClockEngine:
        return ClockEngine(
            out,
            spin_window_ns=0,
            now_ns=timer.now_ns,
            sleep_fn=timer.sleep,
            **kwargs,
        )

    engine = SequencerEngine(
        midi_out,
        tr8s_map,
        pattern=pattern,
        send_transport=False,
        scenes_dir=scenes_dir or Path("scenes"),
        on_snapshot=snaps.append,
        clock_factory=clock_factory,
    )
    return engine, port, snaps


def test_engine_dispatches_step_lock_before_note_on_and_ratchets() -> None:
    pat = build_archetype(
        "02_drexciya", seed=1, synth_channel=None, poly_channel=None, acid_channel=None
    )
    for tr in pat.tracks.values():
        tr.muted = True
    pat.lfos.clear()

    pat.tracks[Instrument.HT] = Track(
        instrument=Instrument.HT,
        steps=[
            Step(active=True, velocity=110, ratchet=2, cc_locks={"ctrl": 99}),
            Step(),
        ],
        muted=False,
    )

    engine, port, _ = _make_engine(pattern=pat)
    engine.clock.run_blocking(max_ticks=6)

    non_clock = [m for m in port.messages if m.type != "clock"]
    # First non-clock message must be the CC step-lock, followed by two ratchet note_on/off pairs.
    assert non_clock[0].type == "control_change"
    assert non_clock[0].control == 104  # HT ctrl CC
    assert non_clock[0].value == 99
    note_ons = [m for m in non_clock if m.type == "note_on"]
    note_offs = [m for m in non_clock if m.type == "note_off"]
    assert len(note_ons) == 2
    assert len(note_offs) == 2
    assert note_ons[0].velocity > note_ons[1].velocity


def test_engine_commands_mutate_undo_lock_and_bar_quantized_scene(tmp_path: Path) -> None:
    engine, port, _ = _make_engine(scenes_dir=tmp_path)

    engine.submit(ToggleLock(Instrument.BD))
    engine.submit(SetBpm(136.0))
    engine.submit(SetTrackLength(Instrument.CH, 7))
    engine.submit(Mutate(intensity=0.5, seed=777))
    engine.submit(SaveScene("snap_a"))
    engine.drain_commands()

    assert engine.pattern.bpm == 136.0
    assert engine.pattern.tracks[Instrument.BD].locked is True
    assert engine.pattern.tracks[Instrument.CH].length == 7
    assert engine.pattern.seed == 777

    engine.submit(Undo())
    engine.drain_commands()
    assert engine.pattern.seed == 1312  # restored pre-mutate seed

    # Queue saved scene and run 16 steps (96 ticks): step 0 swaps immediately on bar 1 start.
    engine.submit(QueueScene("snap_a"))
    engine.clock.run_blocking(max_ticks=6)
    assert engine.pattern.name == "snap_a"
    assert engine.pattern.seed == 777

    # Macro sends Scatter CCs.
    port.messages.clear()
    engine.submit(TriggerMacro("scatter_burst"))
    engine.drain_commands()
    ccs = [(m.control, m.value) for m in port.messages if m.type == "control_change"]
    assert (70, 127) in ccs


def test_parse_colon_commands(tmp_path: Path) -> None:
    cmd, info, quit_now = parse_colon_command("bpm 135.5", scenes_dir=tmp_path)
    assert cmd == SetBpm(135.5)
    assert info is None
    assert quit_now is False

    cmd, _, _ = parse_colon_command("len ht 12", scenes_dir=tmp_path)
    assert cmd == SetTrackLength(Instrument.HT, 12)

    cmd, _, _ = parse_colon_command("mute bd", scenes_dir=tmp_path)
    assert cmd == ToggleMute(Instrument.BD)

    cmd, _, _ = parse_colon_command("arch 02_drexciya 42", scenes_dir=tmp_path)
    assert cmd == LoadArchetype("02_drexciya", seed=42)

    cmd, _, _ = parse_colon_command("sec break", scenes_dir=tmp_path)
    assert cmd == SetSection("break")

    cmd, _, _ = parse_colon_command("fill 8", scenes_dir=tmp_path)
    assert cmd == SetAutoFill(8)

    cmd, _, quit_now = parse_colon_command("quit", scenes_dir=tmp_path)
    assert cmd is None
    assert quit_now is True

    cmd, _, _ = parse_colon_command("reset", scenes_dir=tmp_path)
    assert cmd == ResetArchetype()


def test_reset_archetype_restores_clean_pattern_keeping_bpm_and_mutes() -> None:
    engine, _, _ = _make_engine()
    engine.submit(SetBpm(138.0))
    engine.submit(ToggleMute(Instrument.CH))
    engine.submit(Mutate(intensity=0.8, seed=555))
    engine.drain_commands()
    assert engine.pattern.seed == 555

    engine.submit(ResetArchetype())
    engine.drain_commands()
    assert engine.pattern.name == "01_boot"
    assert engine.pattern.seed == 1312
    assert engine.pattern.bpm == 138.0
    assert engine.pattern.tracks[Instrument.CH].muted is True


def test_cc_automation_toggle_and_velocity_headroom() -> None:
    pat = build_archetype(
        "02_drexciya", seed=1, synth_channel=None, poly_channel=None, acid_channel=None
    )
    for tr in pat.tracks.values():
        tr.muted = True
    pat.tracks[Instrument.HT] = Track(
        instrument=Instrument.HT,
        steps=[Step(active=True, velocity=100, cc_locks={"ctrl": 60}), Step()],
        muted=False,
    )
    engine, port, _ = _make_engine(pattern=pat)
    engine.submit(ToggleCCAutomation())
    engine.submit(SetVelocityScale(0.75))
    engine.clock.run_blocking(max_ticks=6)

    ccs = [m for m in port.messages if m.type == "control_change"]
    note_ons = [m for m in port.messages if m.type == "note_on"]
    assert ccs == []
    assert len(note_ons) == 1
    assert note_ons[0].velocity == 75


def test_synth_track_dispatches_on_channel_1_and_supports_transpose_and_mute() -> None:
    pat = build_archetype("02_drexciya", seed=1, synth_channel=0, poly_channel=None)
    for tr in pat.tracks.values():
        tr.muted = True
    pat.lfos.clear()

    engine, port, _ = _make_engine(pattern=pat)
    engine.submit(SetSynthTranspose(2))
    engine.clock.run_blocking(max_ticks=6)

    synth_notes = [m for m in port.messages if m.type == "note_on" and m.channel == 0]
    assert len(synth_notes) == 1
    assert synth_notes[0].note == 39  # C#2 (37) + 2 semitones = Eb2 (39)

    port.messages.clear()
    engine.submit(ToggleSynthMute())
    engine.clock.run_blocking(max_ticks=6)
    assert [m for m in port.messages if m.type == "note_on" and m.channel == 0] == []


def test_mutate_synth_only_leaves_drums_untouched_and_supports_scale() -> None:
    engine, _, _ = _make_engine()
    drums_before = [
        (inst, [(s.active, s.velocity) for s in tr.steps])
        for inst, tr in engine.pattern.tracks.items()
    ]
    engine.submit(MutateSynth(regenerate=True, seed=999))
    engine.submit(SetSynthScale("dorian"))
    engine.drain_commands()

    drums_after = [
        (inst, [(s.active, s.velocity) for s in tr.steps])
        for inst, tr in engine.pattern.tracks.items()
    ]
    assert drums_after == drums_before
    assert engine.pattern.synth is not None
    assert engine.pattern.synth.steps[0].active is True


def test_break_section_drops_kick_while_keeping_synth() -> None:
    engine, port, _ = _make_engine()
    engine.submit(SetSection("break"))
    engine.clock.run_blocking(max_ticks=6)  # bar 1 step 0 applies pending section

    bd_notes = [m for m in port.messages if m.type == "note_on" and m.channel == 9 and m.note == 36]
    synth_notes = [m for m in port.messages if m.type == "note_on" and m.channel == 0]
    acid_notes = [m for m in port.messages if m.type == "note_on" and m.channel == 1]
    poly_notes = [m for m in port.messages if m.type == "note_on" and m.channel == 14]
    assert bd_notes == []
    assert len(synth_notes) == 1
    assert len(acid_notes) == 1
    assert acid_notes[0].velocity >= 100  # TD-3 Accent preserved without headroom attenuation
    assert len(poly_notes) == 3  # 3-voice dissonant voicing on Poly D (CH 15)


def test_progressive_pad_and_bass_sections_and_bpm_lock() -> None:
    engine, port, _ = _make_engine()
    engine.submit(SetSection("pad"))
    engine.clock.run_blocking(max_ticks=6)
    assert [m for m in port.messages if m.type == "note_on" and m.channel == 9] == []
    assert [m for m in port.messages if m.type == "note_on" and m.channel == 0] == []
    assert [m for m in port.messages if m.type == "note_on" and m.channel == 1] == []
    assert len([m for m in port.messages if m.type == "note_on" and m.channel == 14]) == 3

    port.messages.clear()
    engine.submit(SetSection("bass"))
    engine.clock.run_blocking(max_ticks=6)
    assert [m for m in port.messages if m.type == "note_on" and m.channel == 9] == []
    assert len([m for m in port.messages if m.type == "note_on" and m.channel == 0]) == 1
    assert len([m for m in port.messages if m.type == "note_on" and m.channel == 1]) == 1
    assert len([m for m in port.messages if m.type == "note_on" and m.channel == 14]) == 3

    # BPM lock keeps current tempo when switching to another track.
    engine.submit(SetBpm(132.5))
    engine.submit(ToggleBpmLock())
    engine.submit(LoadArchetype("06_drukqs"))
    engine.clock.run_blocking(max_ticks=6)
    assert engine.pattern.name == "06_drukqs"
    assert engine.clock.bpm == 132.5


def test_polyd_sysex_payload_and_mute_mutate() -> None:
    payload = build_polyd_channel_sysex(3)
    assert payload == (0x00, 0x20, 0x32, 0x00, 0x01, 0x0C, 0x00, 0x0E, 0x01, 0x02, 0x02)

    engine, port, _ = _make_engine()
    engine.submit(MutatePoly(regenerate=True, seed=333))
    engine.submit(TogglePolyMute())
    engine.clock.run_blocking(max_ticks=6)
    assert [m for m in port.messages if m.type == "note_on" and m.channel == 14] == []
