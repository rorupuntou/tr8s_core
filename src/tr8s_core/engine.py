"""Core generative electro sequencer engine driven by ClockEngine and Commands."""

from __future__ import annotations

import queue
import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from tr8s_core.clock import ClockEngine, EventPriority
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
from tr8s_core.midi_out import MidiOut
from tr8s_core.patterns import (
    INSTRUMENT_ORDER,
    SCALES_BY_NAME,
    SECTION_NAMES,
    Pattern,
    SectionName,
    SynthTrack,
    build_archetype,
    generate_acid_track,
    mutate_acid_track,
    mutate_pattern,
    mutate_poly_track,
    mutate_synth_track,
)
from tr8s_core.scenes import DEFAULT_SCENES_DIR, load_scene, save_scene
from tr8s_core.tr8s_map import Instrument, TR8SMap

MAX_UNDO_DEPTH = 32
FLAM_OFFSET_NS = 14_000_000  # 14 ms ghost hit offset


@dataclass(frozen=True, slots=True)
class TrackSummary:
    """Immutable view of a single track for reactive UI rendering."""

    instrument: Instrument
    length: int
    active_steps: int
    muted: bool
    locked: bool
    step_mask: str


@dataclass(frozen=True, slots=True)
class SynthSummary:
    """Immutable view of the external synth track for reactive UI rendering."""

    name: str
    channel_1based: int
    length: int
    active_steps: int
    root: int
    muted: bool
    locked: bool
    step_mask: str


@dataclass(frozen=True, slots=True)
class EngineSnapshot:
    """Immutable state snapshot emitted to the UI only on state or bar changes."""

    pattern_name: str
    pending_scene: str | None
    seed: int
    bpm: float
    swing: float
    density: float
    velocity_scale: float
    cc_automation: bool
    playing: bool
    bar: int
    step_in_bar: int
    section: SectionName
    pending_section: SectionName | None
    bpm_locked: bool
    auto_fill_bars: int
    undo_depth: int
    max_jitter_ms: float
    status: str
    tracks: tuple[TrackSummary, ...]
    synth: SynthSummary | None = None
    poly: SynthSummary | None = None
    acid: SynthSummary | None = None
    part: str = "P1"


SnapshotCallback = Callable[[EngineSnapshot], None]


class SequencerEngine:
    """Connects polymetric Pattern state, Commands, ClockEngine, and MidiOut."""

    def __init__(
        self,
        midi_out: MidiOut,
        tr8s_map: TR8SMap,
        *,
        pattern: Pattern | None = None,
        initial_section: SectionName = "groove",
        send_transport: bool = True,
        scenes_dir: Path = DEFAULT_SCENES_DIR,
        on_snapshot: SnapshotCallback | None = None,
        clock_factory: Callable[..., ClockEngine] | None = None,
    ) -> None:
        self._midi_out = midi_out
        self._map = tr8s_map
        self._pattern = pattern.clone() if pattern is not None else build_archetype("01_boot")
        self._base_archetype = self._pattern.name
        self._base_seed = self._pattern.seed
        self._scenes_dir = scenes_dir
        self._on_snapshot = on_snapshot

        self._cmd_queue: queue.SimpleQueue[Command] = queue.SimpleQueue()
        self._undo_stack: list[Pattern] = []
        self._pending_scene: Pattern | None = None
        self._section: SectionName = initial_section
        self._pending_section: SectionName | None = None
        self._bpm_locked: bool = False
        self._auto_fill_bars: int = 4
        self._fill_steps_remaining: int = 0
        self._part_base: Pattern | None = None
        self._part_index: int = 1
        self._playing = True
        self._velocity_scale = 0.82
        self._cc_automation = True
        self._current_bar = 1
        self._step_in_bar = 0
        self._status = f"Ready ({self._pattern.name})"
        self._rng = random.Random(self._pattern.seed)

        factory = clock_factory if clock_factory is not None else ClockEngine
        self.clock = factory(
            midi_out,
            bpm=self._pattern.bpm,
            send_transport=send_transport,
            on_step=self._on_step,
        )

    @property
    def pattern(self) -> Pattern:
        return self._pattern

    def submit(self, command: Command) -> None:
        """Enqueue a control command from any thread (CLI or future MIDI-in)."""
        self._cmd_queue.put(command)

    def start(self, *, max_ticks: int | None = None) -> None:
        """Start the underlying real-time clock thread and emit initial snapshot."""
        if self._pattern.poly is not None:
            # Ensure max MIDI channel volume (CC 7) & expression (CC 11) on the Poly D channel.
            self._midi_out.send_cc(self._pattern.poly.channel, 7, 127, force=True)
            self._midi_out.send_cc(self._pattern.poly.channel, 11, 127, force=True)
        self._emit_snapshot()
        self.clock.start(max_ticks=max_ticks)

    def stop(self) -> None:
        """Stop the clock cleanly and silence all active notes."""
        self.clock.stop(panic=True)

    def snapshot(self) -> EngineSnapshot:
        """Build an immutable UI snapshot of the current engine state."""
        summaries: list[TrackSummary] = []
        for inst in INSTRUMENT_ORDER:
            tr = self._pattern.tracks[inst]
            mask = "".join(
                "R" if (s.active and s.ratchet > 1) else ("#" if s.active else ".")
                for s in tr.steps[:16]
            )
            summaries.append(
                TrackSummary(
                    instrument=inst,
                    length=tr.length,
                    active_steps=sum(1 for s in tr.steps if s.active),
                    muted=tr.muted,
                    locked=tr.locked,
                    step_mask=mask,
                )
            )

        def _summarize_synth(s_tr: SynthTrack | None) -> SynthSummary | None:
            if s_tr is None:
                return None
            s_mask = "".join(
                "~" if (st.active and st.gate_steps > 1.0) else ("#" if st.active else ".")
                for st in s_tr.steps[:16]
            )
            return SynthSummary(
                name=s_tr.name,
                channel_1based=s_tr.channel + 1,
                length=s_tr.length,
                active_steps=sum(1 for st in s_tr.steps if st.active),
                root=s_tr.root,
                muted=s_tr.muted,
                locked=s_tr.locked,
                step_mask=s_mask,
            )

        return EngineSnapshot(
            pattern_name=self._pattern.name,
            pending_scene=self._pending_scene.name if self._pending_scene is not None else None,
            seed=self._pattern.seed,
            bpm=self.clock.bpm,
            swing=self._pattern.swing,
            density=self._pattern.density,
            velocity_scale=self._velocity_scale,
            cc_automation=self._cc_automation,
            playing=self._playing,
            bar=self._current_bar,
            step_in_bar=self._step_in_bar,
            section=self._section,
            pending_section=self._pending_section,
            bpm_locked=self._bpm_locked,
            auto_fill_bars=self._auto_fill_bars,
            undo_depth=len(self._undo_stack),
            max_jitter_ms=self.clock.stats.max_jitter_ms,
            status=self._status,
            tracks=tuple(summaries),
            synth=_summarize_synth(self._pattern.synth),
            poly=_summarize_synth(self._pattern.poly),
            acid=_summarize_synth(self._pattern.acid),
            part=f"P{self._part_index}",
        )

    def _emit_snapshot(self) -> None:
        if self._on_snapshot is not None:
            self._on_snapshot(self.snapshot())

    def drain_commands(self) -> bool:
        """Process all queued commands; returns True if any command was handled."""
        changed = False
        while True:
            try:
                cmd = self._cmd_queue.get_nowait()
            except queue.Empty:
                break
            self._apply_command(cmd)
            changed = True
        return changed

    def _push_undo(self) -> None:
        self._undo_stack.append(self._pattern.clone())
        if len(self._undo_stack) > MAX_UNDO_DEPTH:
            self._undo_stack.pop(0)

    def _apply_command(self, cmd: Command) -> None:
        if isinstance(cmd, TogglePlay):
            self._playing = not self._playing
            if not self._playing:
                self._midi_out.panic(send_stop=False)
            self._status = "Playing" if self._playing else "Paused (clock running)"

        elif isinstance(cmd, ToggleCCAutomation):
            self._cc_automation = not self._cc_automation
            state = "ON" if self._cc_automation else "OFF (hands-on TR-8S)"
            self._status = f"CC Automation -> {state}"

        elif isinstance(cmd, SetVelocityScale):
            self._velocity_scale = max(0.40, min(1.00, float(cmd.scale)))
            self._status = f"Velocity headroom -> {round(self._velocity_scale * 100)}%"

        elif isinstance(cmd, SetBpm):
            new_bpm = self.clock.set_bpm(cmd.bpm)
            self._pattern.bpm = new_bpm
            self._status = f"BPM -> {new_bpm:.1f}"

        elif isinstance(cmd, AdjustBpm):
            new_bpm = self.clock.set_bpm(self.clock.bpm + cmd.delta)
            self._pattern.bpm = new_bpm
            self._status = f"BPM -> {new_bpm:.1f}"

        elif isinstance(cmd, SetSwing):
            self._pattern.swing = max(0.50, min(0.66, float(cmd.swing)))
            self._status = f"Swing -> {self._pattern.swing:.2f}"

        elif isinstance(cmd, SetDensity):
            self._pattern.density = max(0.0, min(1.0, float(cmd.density)))
            self._status = f"Density -> {round(self._pattern.density * 100)}%"

        elif isinstance(cmd, AdjustDensity):
            self._pattern.density = max(0.0, min(1.0, self._pattern.density + cmd.delta))
            self._status = f"Density -> {round(self._pattern.density * 100)}%"

        elif isinstance(cmd, ToggleMute):
            tr = self._pattern.tracks[cmd.instrument]
            tr.muted = not tr.muted
            state = "MUTED" if tr.muted else "ON"
            self._status = f"{cmd.instrument.value} -> {state}"

        elif isinstance(cmd, ToggleLock):
            tr = self._pattern.tracks[cmd.instrument]
            tr.locked = not tr.locked
            state = "LOCKED" if tr.locked else "UNLOCKED"
            self._status = f"{cmd.instrument.value} -> {state}"

        elif isinstance(cmd, SetTrackLength):
            tr = self._pattern.tracks[cmd.instrument]
            self._push_undo()
            tr.resize(cmd.length)
            self._status = f"{cmd.instrument.value} length -> {tr.length}"

        elif isinstance(cmd, Mutate):
            self._push_undo()
            self._pattern = mutate_pattern(
                self._pattern,
                intensity=cmd.intensity,
                seed=cmd.seed,
                regenerate=cmd.regenerate,
            )
            mode = "RADICAL new groove" if cmd.regenerate else "Subtle mutation"
            self._status = f"{mode} (seed={self._pattern.seed})"

        elif isinstance(cmd, MutateDrums):
            self._push_undo()
            self._pattern = mutate_pattern(
                self._pattern,
                intensity=cmd.intensity,
                seed=cmd.seed,
                drums_only=True,
                regenerate=cmd.regenerate,
            )
            mode = "TR-8S RADICAL new beat" if cmd.regenerate else "TR-8S subtle groove tweak"
            self._status = f"{mode} (seed={self._pattern.seed})"

        elif isinstance(cmd, TogglePartB):
            self._toggle_part_b(regenerate=cmd.regenerate, seed=cmd.seed)

        elif isinstance(cmd, TriggerFillNow):
            self._fill_steps_remaining = 4
            self._status = "FILL NOW (instant 4-step roll!)"

        elif isinstance(cmd, GenerateAcidScene):
            synth_ch = self._pattern.synth.channel if self._pattern.synth is not None else None
            poly_ch = self._pattern.poly.channel if self._pattern.poly is not None else None
            acid_ch = self._pattern.acid.channel if self._pattern.acid is not None else None
            next_pat = generate_acid_track(
                seed=cmd.seed,
                style=cmd.style,
                synth_channel=synth_ch,
                poly_channel=poly_ch,
                acid_channel=acid_ch,
            )
            if next_pat.synth is not None and self._pattern.synth is not None:
                next_pat.synth.muted = self._pattern.synth.muted
            if next_pat.poly is not None and self._pattern.poly is not None:
                next_pat.poly.muted = self._pattern.poly.muted
            if next_pat.acid is not None and self._pattern.acid is not None:
                next_pat.acid.muted = self._pattern.acid.muted
            self._pending_scene = next_pat
            self._status = f"Generated '{next_pat.name}' ({next_pat.bpm:.1f} BPM) -> next bar"

        elif isinstance(cmd, Undo):
            if not self._undo_stack:
                self._status = "Nothing to undo"
                return
            self._pattern = self._undo_stack.pop()
            self.clock.set_bpm(self._pattern.bpm)
            self._status = f"Undo -> {self._pattern.name} (seed={self._pattern.seed})"

        elif isinstance(cmd, ResetArchetype):
            synth_ch = self._pattern.synth.channel if self._pattern.synth is not None else None
            poly_ch = self._pattern.poly.channel if self._pattern.poly is not None else None
            acid_ch = self._pattern.acid.channel if self._pattern.acid is not None else None
            try:
                clean = build_archetype(
                    self._base_archetype,
                    seed=self._base_seed,
                    synth_channel=synth_ch,
                    poly_channel=poly_ch,
                    acid_channel=acid_ch,
                )
            except ValueError:
                self._status = f"Cannot reset custom scene '{self._pattern.name}'"
                return
            self._push_undo()
            clean.bpm = self.clock.bpm
            clean.density = self._pattern.density
            for inst, tr in clean.tracks.items():
                prev = self._pattern.tracks[inst]
                tr.muted = prev.muted
                tr.locked = prev.locked
            if clean.synth is not None and self._pattern.synth is not None:
                clean.synth.muted = self._pattern.synth.muted
                clean.synth.locked = self._pattern.synth.locked
            if clean.poly is not None and self._pattern.poly is not None:
                clean.poly.muted = self._pattern.poly.muted
                clean.poly.locked = self._pattern.poly.locked
            if clean.acid is not None and self._pattern.acid is not None:
                clean.acid.muted = self._pattern.acid.muted
                clean.acid.locked = self._pattern.acid.locked
            self._pattern = clean
            self._part_base = None
            self._part_index = 1
            self._midi_out.clear_cc_cache()
            self._status = f"Reset -> {clean.name} (clean base)"

        elif isinstance(cmd, LoadArchetype):
            synth_ch = self._pattern.synth.channel if self._pattern.synth is not None else None
            poly_ch = self._pattern.poly.channel if self._pattern.poly is not None else None
            acid_ch = self._pattern.acid.channel if self._pattern.acid is not None else None
            try:
                next_pat = build_archetype(
                    cmd.name,
                    seed=cmd.seed if cmd.seed is not None else self._base_seed,
                    synth_channel=synth_ch,
                    poly_channel=poly_ch,
                    acid_channel=acid_ch,
                )
            except ValueError as exc:
                self._status = f"Error: {exc}"
                return
            if next_pat.synth is not None and self._pattern.synth is not None:
                next_pat.synth.muted = self._pattern.synth.muted
            if next_pat.poly is not None and self._pattern.poly is not None:
                next_pat.poly.muted = self._pattern.poly.muted
            if next_pat.acid is not None and self._pattern.acid is not None:
                next_pat.acid.muted = self._pattern.acid.muted
            self._pending_scene = next_pat
            self._status = f"Queued track '{next_pat.name}' for next bar"

        elif isinstance(cmd, SetGlobalCC):
            try:
                cc_num = self._map.global_cc(cmd.name)
            except KeyError as exc:
                self._status = f"Error: {exc}"
                return
            self._midi_out.send_cc(self._map.channel, cc_num, cmd.value, force=True)
            self._status = f"Global CC {cmd.name} ({cc_num}) = {cmd.value}"

        elif isinstance(cmd, SetInstrumentCC):
            try:
                cc_num = self._map.cc_for(cmd.instrument, cmd.param)
            except KeyError as exc:
                self._status = f"Error: {exc}"
                return
            self._midi_out.send_cc(self._map.channel, cc_num, cmd.value, force=True)
            self._status = f"{cmd.instrument.value}.{cmd.param} (CC {cc_num}) = {cmd.value}"

        elif isinstance(cmd, TriggerMacro):
            self._run_macro(cmd.name)

        elif isinstance(cmd, SaveScene):
            try:
                path = save_scene(self._pattern, cmd.name, scenes_dir=self._scenes_dir)
                rel_name = path.relative_to(self._scenes_dir).with_suffix("").as_posix()
                self._pattern.name = rel_name
                self._status = f"Saved scene '{rel_name}'"
            except ValueError as exc:
                self._status = f"Error: {exc}"

        elif isinstance(cmd, QueueScene):
            try:
                loaded = load_scene(cmd.name, scenes_dir=self._scenes_dir)
            except (FileNotFoundError, ValueError) as exc:
                self._status = f"Error: {exc}"
                return
            # Align loaded scene's synth channels & enabled/mute states to the active rig.
            if self._pattern.synth is None:
                loaded.synth = None
            elif loaded.synth is not None:
                loaded.synth.channel = self._pattern.synth.channel
                loaded.synth.muted = self._pattern.synth.muted
            if self._pattern.poly is None:
                loaded.poly = None
            elif loaded.poly is not None:
                loaded.poly.channel = self._pattern.poly.channel
                loaded.poly.muted = self._pattern.poly.muted
            if self._pattern.acid is None:
                loaded.acid = None
            elif loaded.acid is not None:
                loaded.acid.channel = self._pattern.acid.channel
                loaded.acid.muted = self._pattern.acid.muted
            self._pending_scene = loaded
            self._status = f"Queued scene '{loaded.name}' for next bar"

        elif isinstance(cmd, ToggleSynthMute):
            if self._pattern.synth is None:
                self._status = "Synth track disabled"
                return
            self._pattern.synth.muted = not self._pattern.synth.muted
            state = "MUTED" if self._pattern.synth.muted else "ON"
            self._status = (
                f"{self._pattern.synth.name} (CH {self._pattern.synth.channel + 1}) -> {state}"
            )

        elif isinstance(cmd, ToggleSynthLock):
            if self._pattern.synth is None:
                self._status = "Synth track disabled"
                return
            self._pattern.synth.locked = not self._pattern.synth.locked
            state = "LOCKED" if self._pattern.synth.locked else "UNLOCKED"
            self._status = f"{self._pattern.synth.name} -> {state}"

        elif isinstance(cmd, SetSynthTranspose):
            if self._pattern.synth is None:
                self._status = "Synth track disabled"
                return
            self._push_undo()
            self._pattern.synth.transpose(cmd.semitones)
            self._status = (
                f"{self._pattern.synth.name} transposed {cmd.semitones:+d} st "
                f"(root={self._pattern.synth.root})"
            )

        elif isinstance(cmd, SetSynthLength):
            if self._pattern.synth is None:
                self._status = "Synth track disabled"
                return
            self._push_undo()
            self._pattern.synth.resize(cmd.length)
            self._status = f"{self._pattern.synth.name} length -> {self._pattern.synth.length}"

        elif isinstance(cmd, MutateSynth):
            if self._pattern.synth is None:
                self._status = "Synth track disabled"
                return
            if self._pattern.synth.locked:
                self._status = f"{self._pattern.synth.name} is LOCKED"
                return
            self._push_undo()
            next_seed = (
                cmd.seed
                if cmd.seed is not None
                else ((self._pattern.seed * 1103515245 + 12345) & 0x7FFFFFFF)
            )
            self._pattern.seed = next_seed
            self._pattern.synth = mutate_synth_track(
                self._pattern.synth,
                intensity=cmd.intensity,
                regenerate=cmd.regenerate,
                seed=next_seed,
            )
            mode = "New riff" if cmd.regenerate else "Mutated"
            self._status = f"{self._pattern.synth.name}: {mode} (seed={next_seed})"

        elif isinstance(cmd, SetSynthScale):
            if self._pattern.synth is None:
                self._status = "Synth track disabled"
                return
            key = cmd.scale_name.lower()
            if key not in SCALES_BY_NAME:
                avail = ", ".join(SCALES_BY_NAME)
                self._status = f"Unknown scale {cmd.scale_name!r}. Use: {avail}"
                return
            self._push_undo()
            self._pattern.synth.scale = SCALES_BY_NAME[key]
            next_seed = (self._pattern.seed * 1103515245 + 12345) & 0x7FFFFFFF
            self._pattern.seed = next_seed
            self._pattern.synth = mutate_synth_track(
                self._pattern.synth,
                regenerate=True,
                seed=next_seed,
            )
            self._status = f"{self._pattern.synth.name} scale -> {key}"

        elif isinstance(cmd, SetSection):
            key = cmd.section.lower()
            if key not in SECTION_NAMES:
                avail = ", ".join(SECTION_NAMES)
                self._status = f"Unknown section {cmd.section!r}. Use: {avail}"
                return
            sec: SectionName = key
            if sec == "break":
                # Instant club break: drop kick immediately on the current beat.
                self._section = "break"
                self._pending_section = None
                self._status = "Section -> BREAK (instant!)"
            else:
                self._pending_section = sec
                self._status = f"Queued section -> {sec.upper()} (next bar)"

        elif isinstance(cmd, ToggleBpmLock):
            self._bpm_locked = not self._bpm_locked
            state = f"LOCKED ({self.clock.bpm:.1f})" if self._bpm_locked else "UNLOCKED"
            self._status = f"BPM Lock -> {state}"

        elif isinstance(cmd, SetAutoFill):
            bars = max(0, min(16, int(cmd.bars)))
            self._auto_fill_bars = bars
            label = f"every {bars} bars" if bars > 0 else "OFF"
            self._status = f"Auto-fill -> {label}"

        elif isinstance(cmd, TogglePolyMute):
            if self._pattern.poly is None:
                self._status = "Poly D track disabled"
                return
            self._pattern.poly.muted = not self._pattern.poly.muted
            state = "MUTED" if self._pattern.poly.muted else "ON"
            self._status = (
                f"{self._pattern.poly.name} (CH {self._pattern.poly.channel + 1}) -> {state}"
            )

        elif isinstance(cmd, TogglePolyLock):
            if self._pattern.poly is None:
                self._status = "Poly D track disabled"
                return
            self._pattern.poly.locked = not self._pattern.poly.locked
            state = "LOCKED" if self._pattern.poly.locked else "UNLOCKED"
            self._status = f"{self._pattern.poly.name} -> {state}"

        elif isinstance(cmd, SetPolyTranspose):
            if self._pattern.poly is None:
                self._status = "Poly D track disabled"
                return
            self._push_undo()
            self._pattern.poly.transpose(cmd.semitones)
            self._status = (
                f"{self._pattern.poly.name} transposed {cmd.semitones:+d} st "
                f"(root={self._pattern.poly.root})"
            )

        elif isinstance(cmd, SetPolyLength):
            if self._pattern.poly is None:
                self._status = "Poly D track disabled"
                return
            self._push_undo()
            self._pattern.poly.resize(cmd.length)
            self._status = f"{self._pattern.poly.name} length -> {self._pattern.poly.length}"

        elif isinstance(cmd, MutatePoly):
            if self._pattern.poly is None:
                self._status = "Poly D track disabled"
                return
            if self._pattern.poly.locked:
                self._status = f"{self._pattern.poly.name} is LOCKED"
                return
            self._push_undo()
            next_seed = (
                cmd.seed
                if cmd.seed is not None
                else ((self._pattern.seed * 1103515245 + 12345) & 0x7FFFFFFF)
            )
            self._pattern.seed = next_seed
            self._pattern.poly = mutate_poly_track(
                self._pattern.poly,
                intensity=cmd.intensity,
                regenerate=cmd.regenerate,
                seed=next_seed,
            )
            mode = "New chords" if cmd.regenerate else "Mutated"
            self._status = f"{self._pattern.poly.name}: {mode} (seed={next_seed})"

        elif isinstance(cmd, ToggleAcidMute):
            if self._pattern.acid is None:
                self._status = "TD-3 acid track disabled"
                return
            self._pattern.acid.muted = not self._pattern.acid.muted
            state = "MUTED" if self._pattern.acid.muted else "ON"
            self._status = (
                f"{self._pattern.acid.name} (CH {self._pattern.acid.channel + 1}) -> {state}"
            )

        elif isinstance(cmd, ToggleAcidLock):
            if self._pattern.acid is None:
                self._status = "TD-3 acid track disabled"
                return
            self._pattern.acid.locked = not self._pattern.acid.locked
            state = "LOCKED" if self._pattern.acid.locked else "UNLOCKED"
            self._status = f"{self._pattern.acid.name} -> {state}"

        elif isinstance(cmd, SetAcidTranspose):
            if self._pattern.acid is None:
                self._status = "TD-3 acid track disabled"
                return
            self._push_undo()
            self._pattern.acid.transpose(cmd.semitones)
            self._status = (
                f"{self._pattern.acid.name} transposed {cmd.semitones:+d} st "
                f"(root={self._pattern.acid.root})"
            )

        elif isinstance(cmd, SetAcidLength):
            if self._pattern.acid is None:
                self._status = "TD-3 acid track disabled"
                return
            self._push_undo()
            self._pattern.acid.resize(cmd.length)
            self._status = f"{self._pattern.acid.name} length -> {self._pattern.acid.length}"

        elif isinstance(cmd, MutateAcid):
            if self._pattern.acid is None:
                self._status = "TD-3 acid track disabled"
                return
            if self._pattern.acid.locked:
                self._status = f"{self._pattern.acid.name} is LOCKED"
                return
            self._push_undo()
            next_seed = (
                cmd.seed
                if cmd.seed is not None
                else ((self._pattern.seed * 1103515245 + 12345) & 0x7FFFFFFF)
            )
            self._pattern.seed = next_seed
            self._pattern.acid = mutate_acid_track(
                self._pattern.acid,
                intensity=cmd.intensity,
                regenerate=cmd.regenerate,
                seed=next_seed,
            )
            mode = "New 303 line" if cmd.regenerate else "Mutated"
            self._status = f"{self._pattern.acid.name}: {mode} (seed={next_seed})"

    def _run_macro(self, name: str) -> None:
        key = name.lower()
        ch = self._map.channel
        if key == "scatter_burst":
            self._midi_out.send_cc(ch, self._map.global_cc("scatter_type"), 48, force=True)
            self._midi_out.send_cc(ch, self._map.global_cc("scatter_depth"), 78, force=True)
            self._midi_out.send_cc(ch, self._map.global_cc("scatter_sw"), 127, force=True)
            self._status = "Macro: SCATTER BURST ON"
        elif key == "scatter_off":
            self._midi_out.send_cc(ch, self._map.global_cc("scatter_sw"), 0, force=True)
            self._midi_out.send_cc(ch, self._map.global_cc("scatter_depth"), 0, force=True)
            self._status = "Macro: SCATTER OFF"
        elif key == "fm_zap":
            self._midi_out.send_cc(ch, self._map.cc_for(Instrument.HT, "ctrl"), 116, force=True)
            self._midi_out.send_cc(ch, self._map.cc_for(Instrument.MT, "ctrl"), 108, force=True)
            self._midi_out.send_cc(ch, self._map.cc_for(Instrument.HT, "decay"), 20, force=True)
            self._status = "Macro: FM ZAP"
        elif key == "drop_kick":
            bd = self._pattern.tracks[Instrument.BD]
            bd.muted = not bd.muted
            self._status = "Macro: KICK DROPPED" if bd.muted else "Macro: KICK BACK"
        elif key == "break_cut":
            core = (Instrument.BD, Instrument.SD, Instrument.HC)
            cutting = not all(self._pattern.tracks[i].muted for i in core)
            for inst in core:
                self._pattern.tracks[inst].muted = cutting
            self._status = "Macro: BREAK CUT (BD+SD+HC OFF)" if cutting else "Macro: DROP BACK IN!"
        elif key == "fill_now":
            self._fill_steps_remaining = 4
            self._status = "Macro: FILL NOW (instant 4-step roll!)"
        elif key == "reset_fx":
            self._midi_out.clear_cc_cache()
            self._midi_out.send_cc(ch, self._map.global_cc("scatter_sw"), 0, force=True)
            self._midi_out.send_cc(ch, self._map.global_cc("reverb_level"), 28, force=True)
            self._midi_out.send_cc(ch, self._map.global_cc("delay_level"), 20, force=True)
            self._midi_out.send_cc(ch, self._map.global_cc("master_fx_ctrl"), 64, force=True)
            self._status = "Macro: FX RESET"
        else:
            self._status = f"Unknown macro: {name!r}"

    def _toggle_part_b(self, *, regenerate: bool = False, seed: int | None = None) -> None:
        """Generate a fresh, cohesive progressive variation (P2 -> P3 -> P4...) every press."""
        _ = regenerate
        self._push_undo()
        if self._part_base is None:
            self._part_base = self._pattern.clone()
        self._part_index += 1
        next_seed = (
            seed
            if seed is not None
            else ((self._pattern.seed * 1103515245 + 12345 + self._part_index * 7919) & 0x7FFFFFFF)
        )
        base = self._part_base.clone()
        # Preserve current mutes, locks, BPM, and density while rolling a fresh groove.
        base.bpm = self.clock.bpm
        base.density = self._pattern.density
        for inst, tr in base.tracks.items():
            cur_tr = self._pattern.tracks[inst]
            tr.muted = cur_tr.muted
            tr.locked = cur_tr.locked
        if base.acid is not None and self._pattern.acid is not None:
            base.acid.muted = self._pattern.acid.muted
            base.acid.locked = self._pattern.acid.locked
        if base.synth is not None and self._pattern.synth is not None:
            base.synth.muted = self._pattern.synth.muted
            base.synth.locked = self._pattern.synth.locked
        if base.poly is not None and self._pattern.poly is not None:
            base.poly.muted = self._pattern.poly.muted
            base.poly.locked = self._pattern.poly.locked

        varied = mutate_pattern(base, intensity=0.48, seed=next_seed, drums_only=True)
        if varied.acid is not None and not varied.acid.locked:
            varied.acid = mutate_acid_track(
                varied.acid,
                intensity=0.50,
                regenerate=(self._part_index % 2 == 1),
                seed=next_seed ^ 0x3030,
            )
        if varied.poly is not None and not varied.poly.locked:
            varied.poly = mutate_poly_track(
                varied.poly,
                intensity=0.50,
                regenerate=True,
                seed=next_seed ^ 0x5A5A,
            )
        if varied.synth is not None and not varied.synth.locked:
            varied.synth = mutate_synth_track(
                varied.synth,
                intensity=0.35,
                regenerate=False,
                seed=next_seed ^ 0x1111,
            )
        self._pattern = varied
        self._status = f"Generated PART {self._part_index} (z=Undo, x=Reset P1)"

    def _on_step(self, step_index: int, step_time_ns: int, step_duration_ns: int) -> None:
        cmds_handled = self.drain_commands()

        is_bar_start = step_index % 16 == 0
        self._current_bar = (step_index // 16) + 1
        self._step_in_bar = step_index % 16

        scene_swapped = False
        if is_bar_start and self._pending_scene is not None:
            self._push_undo()
            self._pattern = self._pending_scene.clone()
            self._base_archetype = self._pattern.name
            self._base_seed = self._pattern.seed
            self._pending_scene = None
            self._part_base = None
            self._part_index = 1
            if self._bpm_locked:
                self._pattern.bpm = self.clock.bpm
            else:
                self.clock.set_bpm(self._pattern.bpm)
            self._midi_out.clear_cc_cache()
            self._status = f"Active track: {self._pattern.name}"
            scene_swapped = True

        if is_bar_start and self._pending_section is not None:
            self._section = self._pending_section
            self._pending_section = None
            self._status = f"Section -> {self._section.upper()}"
            scene_swapped = True

        if self._playing:
            if self._cc_automation:
                self._dispatch_lfos(step_index, step_time_ns)
            self._dispatch_tracks(step_index, step_time_ns, step_duration_ns)

        if cmds_handled or is_bar_start or scene_swapped:
            self._emit_snapshot()

    def _dispatch_lfos(self, step_index: int, step_time_ns: int) -> None:
        ch = self._map.channel
        for lfo in self._pattern.lfos:
            if not lfo.enabled:
                continue
            cc_num = self._map.cc_for(lfo.instrument, lfo.param)
            val = lfo.value_at(step_index)

            def _send_lfo(c: int = ch, cc: int = cc_num, v: int = val) -> None:
                self._midi_out.send_cc(c, cc, v)

            self.clock.schedule(step_time_ns, EventPriority.CC, _send_lfo)

    def _dispatch_tracks(
        self,
        step_index: int,
        step_time_ns: int,
        step_duration_ns: int,
    ) -> None:
        ch = self._map.channel
        # Micro-swing offset on odd 16th-note steps (0.50 = straight, 0.66 = heavy shuffle).
        swing_offset_ns = 0
        if step_index % 2 == 1 and self._pattern.swing > 0.50:
            swing_ratio = (self._pattern.swing - 0.50) * 2.0
            swing_offset_ns = round(swing_ratio * step_duration_ns)
            swing_offset_ns = min(swing_offset_ns, step_duration_ns // 2)

        hit_base_ns = step_time_ns + swing_offset_ns
        step_in_bar = step_index % 16
        transition_pending = self._pending_scene is not None or self._pending_section in (
            "pulse",
            "groove",
            "peak",
        )
        instant_fill_active = self._fill_steps_remaining > 0
        in_auto_fill = instant_fill_active or (
            step_in_bar >= 12
            and (
                (
                    self._auto_fill_bars > 0
                    and self._section in ("groove", "peak")
                    and (self._current_bar % self._auto_fill_bars == 0)
                )
                or (transition_pending and self._section not in ("pad", "bass"))
            )
        )
        vel_scale = (
            min(0.94, self._velocity_scale * 1.08)
            if self._section == "peak"
            else self._velocity_scale
        )

        energy = self._pattern.density
        if energy <= 0.01:
            return

        for inst in INSTRUMENT_ORDER:
            track = self._pattern.tracks[inst]
            if track.muted or not track.steps:
                continue

            # Progressive 6-stage live arrangement filtering.
            if self._section in ("pad", "bass"):
                continue
            if self._section == "pulse" and inst in (
                Instrument.SD,
                Instrument.HC,
                Instrument.OH,
                Instrument.RC,
                Instrument.CC,
            ):
                continue
            if self._section == "break" and inst == Instrument.BD:
                continue
            if (
                in_auto_fill
                and inst == Instrument.BD
                and (instant_fill_active or step_in_bar >= 13)
            ):
                continue

            # Musical intensity / phrasing stripping controlled by `,` / `.` (and BeatStep Knob 2).
            if energy < 0.80 and inst in (Instrument.HT, Instrument.RC, Instrument.CC):
                continue
            if energy < 0.60 and inst in (Instrument.MT, Instrument.LT, Instrument.RS):
                continue
            if energy < 0.40 and inst in (Instrument.CH, Instrument.SD):
                continue
            if energy < 0.25 and inst in (Instrument.HC, Instrument.OH):
                continue

            local_idx = track.step_index_at(step_index)
            step = track.steps[local_idx]
            if not step.active:
                continue

            # Strip weak ghost hits & chatter at lower intensity while keeping strong anchors.
            is_anchor = (step_in_bar % 4 == 0) or (inst == Instrument.OH and step_in_bar % 4 == 2)
            if energy < 0.75 and not is_anchor and step.velocity < 82:
                continue
            if energy < 0.50 and not is_anchor and (step_in_bar % 2 == 1):
                continue
            if energy < 0.20 and inst == Instrument.BD and step_in_bar != 0:
                continue

            section_prob_mult = (
                0.55 if (self._section == "break" and inst == Instrument.CH) else 1.0
            )
            effective_prob = step.probability * section_prob_mult
            if effective_prob < 1.0 and self._rng.random() > effective_prob:
                continue

            note = self._map.note_for(inst)
            step_hit_ns = max(
                step_time_ns, hit_base_ns + round(step.micro_offset * step_duration_ns)
            )

            # Dispatch step-locks with EventPriority.CC right before NOTE_ON.
            if self._cc_automation:
                for param_name, cc_val in step.cc_locks.items():
                    try:
                        cc_num = self._map.cc_for(inst, param_name)
                    except KeyError:
                        continue

                    def _send_lock(c: int = ch, cc: int = cc_num, v: int = cc_val) -> None:
                        self._midi_out.send_cc(c, cc, v)

                    self.clock.schedule(step_hit_ns, EventPriority.CC, _send_lock)

            ratchet = 1 if energy < 0.80 else max(1, min(4, step.ratchet))
            sub_dur_ns = max(4_000_000, step_duration_ns // ratchet)
            gate_ns = min(track.gate_ms * 1_000_000, max(2_000_000, sub_dur_ns - 2_000_000))
            base_vel = max(16, min(127, round(step.velocity * vel_scale)))

            for r in range(ratchet):
                on_ns = step_hit_ns + (r * sub_dur_ns)
                off_ns = on_ns + gate_ns
                # Subtle velocity decay on rapid ratchet repeats for electro groove.
                vel = max(16, round(base_vel * (1.0 - 0.14 * r)))
                self._schedule_note(ch, note, vel, on_ns, off_ns)

            if step.flam and ratchet == 1 and energy >= 0.75:
                flam_on = step_hit_ns + min(FLAM_OFFSET_NS, step_duration_ns // 3)
                flam_off = flam_on + max(2_000_000, gate_ns // 2)
                flam_vel = max(16, round(base_vel * 0.58))
                self._schedule_note(ch, note, flam_vel, flam_on, flam_off)

        if instant_fill_active:
            fill_slot = 16 - self._fill_steps_remaining  # maps 4,3,2,1 -> 12,13,14,15
            self._dispatch_auto_fill(fill_slot, hit_base_ns, step_duration_ns, vel_scale)
            self._fill_steps_remaining -= 1
        elif in_auto_fill and energy >= 0.65:
            self._dispatch_auto_fill(step_in_bar, hit_base_ns, step_duration_ns, vel_scale)
        elif self._section in ("groove", "peak") and energy >= 0.80:
            self._dispatch_bar_evolution(step_in_bar, hit_base_ns, step_duration_ns, vel_scale)

        if self._section != "pad":
            # TD-3 runs at 1.0 velocity scale so MIDI vel >= 100 reliably triggers 303 Accent.
            self._dispatch_synth_track(
                self._pattern.acid,
                step_index,
                hit_base_ns,
                step_duration_ns,
                1.0,
                is_acid=True,
            )
            self._dispatch_synth_track(
                self._pattern.synth,
                step_index,
                hit_base_ns,
                step_duration_ns,
                vel_scale,
            )
        # Poly D runs at full MIDI velocity headroom (paraphonic voices divide oscillator gain).
        self._dispatch_synth_track(
            self._pattern.poly,
            step_index,
            hit_base_ns,
            step_duration_ns,
            1.32,
        )

    def _dispatch_bar_evolution(
        self,
        step_in_bar: int,
        hit_base_ns: int,
        step_duration_ns: int,
        vel_scale: float,
    ) -> None:
        """Add organic bar-by-bar micro-variations to the TR-8S so repeated loops stay alive."""
        bar_in_phrase = (self._current_bar - 1) % 4  # 0=bar1, 1=bar2, 2=bar3, 3=bar4
        if bar_in_phrase == 0:
            return
        ch = self._map.channel
        gate_ns = min(22_000_000, max(4_000_000, step_duration_ns // 3))

        # Bar 2 & 3: subtle syncopated rim/ghost-snare/hat-ratchet accents that breathe.
        if bar_in_phrase == 1 and step_in_bar == 15:
            if not self._pattern.tracks[Instrument.RS].muted:
                vel = max(16, min(127, round(86 * vel_scale)))
                self._schedule_note(
                    ch, self._map.note_for(Instrument.RS), vel, hit_base_ns, hit_base_ns + gate_ns
                )
        elif bar_in_phrase == 2 and step_in_bar == 14:
            if not self._pattern.tracks[Instrument.CH].muted:
                ch_note = self._map.note_for(Instrument.CH)
                sub_dur = max(4_000_000, step_duration_ns // 2)
                for r in range(2):
                    on_ns = hit_base_ns + (r * sub_dur)
                    vel = max(16, min(127, round((88 - r * 14) * vel_scale)))
                    self._schedule_note(ch, ch_note, vel, on_ns, on_ns + gate_ns)
        elif bar_in_phrase == 2 and step_in_bar == 15:
            if not self._pattern.tracks[Instrument.SD].muted:
                vel = max(16, min(127, round(72 * vel_scale)))
                self._schedule_note(
                    ch, self._map.note_for(Instrument.SD), vel, hit_base_ns, hit_base_ns + gate_ns
                )
        # Bar 4 (even when auto-fill is off): syncopated tom + clap pickup into bar 1.
        elif (
            bar_in_phrase == 3
            and step_in_bar == 11
            and not self._pattern.tracks[Instrument.MT].muted
        ):
            vel = max(16, min(127, round(92 * vel_scale)))
            self._schedule_note(
                ch, self._map.note_for(Instrument.MT), vel, hit_base_ns, hit_base_ns + gate_ns
            )

    def _dispatch_auto_fill(
        self,
        step_in_bar: int,
        hit_base_ns: int,
        step_duration_ns: int,
        vel_scale: float,
    ) -> None:
        """Inject a punchy 4-step turnaround (MT -> LT -> SD -> SD/HC 2x ratchet)."""
        ch = self._map.channel
        gate_ns = min(22_000_000, max(4_000_000, step_duration_ns // 3))
        if step_in_bar == 12 and not self._pattern.tracks[Instrument.MT].muted:
            vel = max(16, min(127, round(94 * vel_scale)))
            self._schedule_note(
                ch, self._map.note_for(Instrument.MT), vel, hit_base_ns, hit_base_ns + gate_ns
            )
        elif step_in_bar == 13 and not self._pattern.tracks[Instrument.LT].muted:
            vel = max(16, min(127, round(102 * vel_scale)))
            self._schedule_note(
                ch, self._map.note_for(Instrument.LT), vel, hit_base_ns, hit_base_ns + gate_ns
            )
        elif step_in_bar == 14 and not self._pattern.tracks[Instrument.SD].muted:
            vel = max(16, min(127, round(106 * vel_scale)))
            self._schedule_note(
                ch, self._map.note_for(Instrument.SD), vel, hit_base_ns, hit_base_ns + gate_ns
            )
        elif step_in_bar == 15 and not self._pattern.tracks[Instrument.SD].muted:
            sd_note = self._map.note_for(Instrument.SD)
            sub_dur = max(4_000_000, step_duration_ns // 2)
            for r in range(2):
                on_ns = hit_base_ns + (r * sub_dur)
                vel = max(16, min(127, round((114 - r * 12) * vel_scale)))
                self._schedule_note(ch, sd_note, vel, on_ns, on_ns + gate_ns)
            if not self._pattern.tracks[Instrument.HC].muted:
                vel = max(16, min(127, round(108 * vel_scale)))
                self._schedule_note(
                    ch, self._map.note_for(Instrument.HC), vel, hit_base_ns, hit_base_ns + gate_ns
                )

    def _dispatch_synth_track(
        self,
        synth: SynthTrack | None,
        step_index: int,
        hit_base_ns: int,
        step_duration_ns: int,
        vel_scale: float,
        *,
        is_acid: bool = False,
    ) -> None:
        if synth is None or synth.muted or not synth.steps:
            return
        local_idx = synth.step_index_at(step_index)
        s_step = synth.steps[local_idx]
        if not s_step.active:
            return

        energy = self._pattern.density
        if is_acid:
            # Progressively thin 303 phrasing as intensity drops, keeping beat 1 & accents intact.
            if energy < 0.75 and local_idx % 2 == 1 and s_step.velocity < 100:
                return
            if energy < 0.50 and local_idx != 0 and s_step.velocity < 100:
                return
            if energy < 0.30 and local_idx % 4 != 0:
                return
        elif energy < 0.35 and local_idx != 0:
            return

        if s_step.probability < 1.0 and self._rng.random() > s_step.probability:
            return

        on_ns = max(0, hit_base_ns + round(s_step.micro_offset * step_duration_ns))
        gate_ns = max(12_000_000, round(s_step.gate_steps * step_duration_ns))
        vel = max(16, min(127, round(s_step.velocity * vel_scale)))
        for note in s_step.notes:
            self._schedule_note(synth.channel, note, vel, on_ns, on_ns + gate_ns)

    def _schedule_note(
        self,
        channel: int,
        note: int,
        velocity: int,
        on_ns: int,
        off_ns: int,
    ) -> None:
        def _note_on(c: int = channel, n: int = note, v: int = velocity) -> None:
            self._midi_out.send_note_on(c, n, v)

        def _note_off(c: int = channel, n: int = note) -> None:
            self._midi_out.send_note_off(c, n)

        self.clock.schedule(on_ns, EventPriority.NOTE_ON, _note_on)
        self.clock.schedule(off_ns, EventPriority.NOTE_OFF, _note_off)
