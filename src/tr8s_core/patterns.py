"""Polymetric pattern model, contrasting electro archetypes, Euclidean generator, and mutations."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Literal

from tr8s_core.tr8s_map import Instrument

Waveform = Literal["sine", "tri", "saw", "sh"]

INSTRUMENT_ORDER: tuple[Instrument, ...] = (
    Instrument.BD,
    Instrument.SD,
    Instrument.LT,
    Instrument.MT,
    Instrument.HT,
    Instrument.RS,
    Instrument.HC,
    Instrument.CH,
    Instrument.OH,
    Instrument.CC,
    Instrument.RC,
)

FM_PERC_INSTRUMENTS: tuple[Instrument, ...] = (
    Instrument.LT,
    Instrument.MT,
    Instrument.HT,
    Instrument.RS,
)

ARCHETYPE_NAMES: tuple[str, ...] = (
    "drexciya",
    "broken",
    "halftime",
    "acidrive",
    "cirkel",
    "client",
    "interceptor",
    "abyss",
)

# Groove-safe electro step positions (modulo 16) for subtle kick and snare ghost mutations.
_ELECTRO_KICK_SLOTS: tuple[int, ...] = (2, 3, 6, 8, 10, 11, 14)
_ELECTRO_SNARE_GHOST_SLOTS: tuple[int, ...] = (7, 9, 11, 14, 15)
_PHRASE_END_SLOTS: tuple[int, ...] = (7, 14, 15, 23, 30, 31)


@dataclass(slots=True)
class Step:
    """Single step within a track, supporting probability, ratchets, flams, and CC locks."""

    active: bool = False
    velocity: int = 100
    probability: float = 1.0
    ratchet: int = 1
    flam: bool = False
    cc_locks: dict[str, int] = field(default_factory=dict)

    def clone(self) -> Step:
        return Step(
            active=self.active,
            velocity=self.velocity,
            probability=self.probability,
            ratchet=self.ratchet,
            flam=self.flam,
            cc_locks=dict(self.cc_locks),
        )


@dataclass(slots=True)
class LfoSpec:
    """Step-evaluated LFO modulating a TR-8S instrument CC parameter."""

    instrument: Instrument
    param: str
    waveform: Waveform = "sine"
    period_steps: int = 16
    center: int = 64
    depth: int = 28
    enabled: bool = True

    def value_at(self, step_index: int) -> int:
        """Compute the 7-bit CC value at a given global step index."""
        period = max(1, self.period_steps)
        phase = (step_index % period) / period
        if self.waveform == "sine":
            raw = math.sin(2.0 * math.pi * phase)
        elif self.waveform == "tri":
            raw = 4.0 * abs(phase - 0.5) - 1.0
        elif self.waveform == "saw":
            raw = 2.0 * phase - 1.0
        else:
            rng = random.Random((step_index * 2654435761) ^ hash((self.instrument, self.param)))
            raw = rng.uniform(-1.0, 1.0)
        return max(0, min(127, round(self.center + raw * self.depth)))

    def clone(self) -> LfoSpec:
        return LfoSpec(
            instrument=self.instrument,
            param=self.param,
            waveform=self.waveform,
            period_steps=self.period_steps,
            center=self.center,
            depth=self.depth,
            enabled=self.enabled,
        )


@dataclass(slots=True)
class Track:
    """Polymetric track for a single TR-8S instrument."""

    instrument: Instrument
    steps: list[Step]
    muted: bool = False
    locked: bool = False
    gate_ms: int = 25
    resync_bars: int | None = None

    @property
    def length(self) -> int:
        return len(self.steps)

    def step_index_at(self, global_step: int) -> int:
        """Resolve the polymetric step index for `global_step`."""
        if not self.steps:
            return 0
        if self.resync_bars is not None and self.resync_bars > 0:
            cycle = self.resync_bars * 16
            return (global_step % cycle) % len(self.steps)
        return global_step % len(self.steps)

    def resize(self, new_length: int) -> None:
        """Resize the track to `new_length` (1..64), preserving existing steps."""
        clamped = max(1, min(64, new_length))
        current = len(self.steps)
        if clamped < current:
            self.steps = self.steps[:clamped]
        elif clamped > current:
            self.steps.extend(Step() for _ in range(clamped - current))

    def clone(self) -> Track:
        return Track(
            instrument=self.instrument,
            steps=[s.clone() for s in self.steps],
            muted=self.muted,
            locked=self.locked,
            gate_ms=self.gate_ms,
            resync_bars=self.resync_bars,
        )


@dataclass(slots=True)
class Pattern:
    """Complete musical state of an 11-track TR-8S pattern."""

    name: str
    seed: int
    bpm: float = 134.0
    swing: float = 0.52
    density: float = 1.0
    tracks: dict[Instrument, Track] = field(default_factory=dict)
    lfos: list[LfoSpec] = field(default_factory=list)

    def clone(self) -> Pattern:
        return Pattern(
            name=self.name,
            seed=self.seed,
            bpm=self.bpm,
            swing=self.swing,
            density=self.density,
            tracks={inst: tr.clone() for inst, tr in self.tracks.items()},
            lfos=[lfo.clone() for lfo in self.lfos],
        )


def euclidean(pulses: int, steps: int, rotation: int = 0) -> list[bool]:
    """Generate a deterministic Euclidean rhythm of `pulses` distributed across `steps`."""
    if steps <= 0:
        return []
    pulses = max(0, min(pulses, steps))
    if pulses == 0:
        return [False] * steps
    if pulses == steps:
        return [True] * steps

    pattern: list[bool] = []
    bucket = 0
    for _ in range(steps):
        bucket += pulses
        if bucket >= steps:
            bucket -= steps
            pattern.append(True)
        else:
            pattern.append(False)

    first_on = pattern.index(True)
    aligned = pattern[first_on:] + pattern[:first_on]
    rot = rotation % steps
    if rot:
        aligned = aligned[-rot:] + aligned[:-rot]
    return aligned


def _empty_tracks(length: int = 16) -> dict[Instrument, Track]:
    return {
        inst: Track(instrument=inst, steps=[Step() for _ in range(length)])
        for inst in INSTRUMENT_ORDER
    }


def _apply_hits(
    track: Track,
    hits: dict[int, tuple[int, float, int, bool]],
    *,
    cc_locks: dict[int, dict[str, int]] | None = None,
) -> None:
    """Populate `track` steps from `{idx: (velocity, probability, ratchet, flam)}`."""
    for idx, (vel, prob, ratchet, flam) in hits.items():
        if 0 <= idx < len(track.steps):
            locks = dict(cc_locks[idx]) if (cc_locks and idx in cc_locks) else {}
            track.steps[idx] = Step(
                active=True,
                velocity=vel,
                probability=prob,
                ratchet=ratchet,
                flam=flam,
                cc_locks=locks,
            )


def _build_polymetric_perc(
    instrument: Instrument,
    *,
    pulses: int,
    length: int,
    rotation: int,
    rng: random.Random,
    vel_range: tuple[int, int] = (80, 112),
    prob: float = 0.8,
    tune_range: tuple[int, int] | None = None,
    decay_range: tuple[int, int] | None = None,
    ctrl_range: tuple[int, int] | None = None,
    resync_bars: int = 4,
) -> Track:
    mask = euclidean(pulses, length, rotation=rotation)
    steps: list[Step] = []
    for on in mask:
        if not on:
            steps.append(Step())
            continue
        locks: dict[str, int] = {}
        if tune_range is not None:
            locks["tune"] = rng.randint(*tune_range)
        if decay_range is not None:
            locks["decay"] = rng.randint(*decay_range)
        if ctrl_range is not None:
            locks["ctrl"] = rng.randint(*ctrl_range)
        steps.append(
            Step(
                active=True,
                velocity=rng.randint(*vel_range),
                probability=prob,
                cc_locks=locks,
            )
        )
    return Track(instrument=instrument, steps=steps, resync_bars=resync_bars)


def build_archetype(name: str, seed: int = 1312) -> Pattern:
    """Create one of the 8 contrasting electro base scenes."""
    key = name.lower()
    rng = random.Random(seed)

    if key == "drexciya":
        tracks = _empty_tracks(16)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (125, 1.0, 1, False),
                3: (106, 0.85, 1, False),
                10: (122, 1.0, 1, False),
                11: (94, 0.35, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                12: (124, 1.0, 1, False),
                14: (72, 0.45, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    92 if i % 4 == 0 else 72,
                    0.95 if i % 2 == 0 else 0.55,
                    2 if i == 15 else 1,
                    False,
                )
                for i in range(16)
                if i != 14
            },
        )
        _apply_hits(tracks[Instrument.OH], {6: (88, 0.55, 1, False), 14: (108, 0.95, 1, False)})
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=5,
            length=14,
            rotation=3,
            rng=rng,
            vel_range=(85, 114),
            prob=0.8,
            tune_range=(28, 72),
            decay_range=(25, 60),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=11,
            rotation=1,
            rng=rng,
            vel_range=(78, 108),
            prob=0.75,
            ctrl_range=(40, 120),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.LT,
                param="ctrl",
                waveform="saw",
                period_steps=16,
                center=64,
                depth=42,
            ),
            LfoSpec(
                instrument=Instrument.SD,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=48,
                depth=14,
            ),
        ]
        return Pattern(name="drexciya", seed=seed, bpm=134.0, swing=0.53, tracks=tracks, lfos=lfos)

    if key == "halftime":
        # Dystopian half-time (136 BPM, 32 steps): heavy beat-3 snare + dark 16th sub-groove.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (127, 1.0, 1, False),
                3: (112, 0.9, 1, False),
                11: (108, 0.8, 1, False),
                14: (118, 0.95, 1, False),
                16: (127, 1.0, 1, False),
                19: (110, 0.85, 1, False),
                27: (116, 0.9, 1, False),
                29: (104, 0.75, 1, False),
            },
            cc_locks={0: {"decay": 56}, 16: {"decay": 60}},
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                8: (127, 1.0, 1, True),
                14: (58, 0.55, 1, False),
                15: (64, 0.6, 1, False),
                24: (127, 1.0, 1, False),
                30: (68, 0.7, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {8: (114, 1.0, 1, False), 24: (118, 1.0, 1, True)},
        )
        # Continuous dark 16th hi-hats with rolling pressure before beat 3 (6-7, 22-23).
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    86 if i % 4 == 0 else (72 if i % 2 == 0 else 58),
                    0.95 if i % 2 == 0 else 0.7,
                    2 if i in (7, 23, 31) else 1,
                    False,
                )
                for i in range(32)
                if i not in (10, 26)
            },
        )
        _apply_hits(tracks[Instrument.OH], {10: (94, 0.8, 1, False), 26: (100, 0.9, 1, False)})
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=4,
            length=12,
            rotation=2,
            rng=rng,
            vel_range=(90, 114),
            prob=0.8,
            tune_range=(24, 46),
            decay_range=(42, 72),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=3,
            length=9,
            rotation=1,
            rng=rng,
            vel_range=(76, 102),
            prob=0.75,
            ctrl_range=(32, 74),
            decay_range=(22, 44),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="ctrl",
                waveform="sine",
                period_steps=32,
                center=52,
                depth=20,
            ),
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="tri",
                period_steps=16,
                center=32,
                depth=12,
            ),
        ]
        return Pattern(name="halftime", seed=seed, bpm=136.0, swing=0.53, tracks=tracks, lfos=lfos)

    if key == "broken":
        # UK Broken Electro / IDM (133 BPM, 32 steps): displaced snares + 6-step RC.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                5: (114, 0.95, 1, False),
                8: (118, 0.9, 1, False),
                14: (116, 0.95, 1, False),
                16: (126, 1.0, 1, False),
                21: (116, 0.95, 1, False),
                24: (120, 0.9, 1, False),
                29: (112, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                11: (118, 0.95, 1, False),
                20: (122, 1.0, 1, False),
                27: (120, 0.95, 1, True),
                30: (84, 0.8, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (92, 1.0, 1, False),
                2: (78, 0.9, 1, False),
                3: (64, 0.65, 2, False),
                6: (86, 0.9, 1, False),
                9: (76, 0.8, 1, False),
                12: (90, 0.95, 1, False),
                15: (74, 0.75, 2, False),
                16: (92, 1.0, 1, False),
                18: (80, 0.9, 1, False),
                22: (88, 0.9, 1, False),
                25: (72, 0.75, 3, False),
                28: (90, 0.95, 1, False),
                31: (78, 0.8, 2, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {10: (96, 0.8, 1, False), 26: (102, 0.85, 1, False)})
        # 6-step polymetric Ride cymbal floating across the broken beat.
        tracks[Instrument.RC] = Track(
            instrument=Instrument.RC,
            steps=[
                Step(active=True, velocity=86, probability=0.9),
                Step(),
                Step(active=True, velocity=68, probability=0.7),
                Step(),
                Step(active=True, velocity=78, probability=0.8),
                Step(),
            ],
            resync_bars=4,
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=13,
            rotation=2,
            rng=rng,
            vel_range=(82, 110),
            prob=0.8,
            tune_range=(42, 86),
            ctrl_range=(55, 108),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="ctrl",
                waveform="tri",
                period_steps=24,
                center=74,
                depth=30,
            ),
        ]
        return Pattern(name="broken", seed=seed, bpm=133.0, swing=0.53, tracks=tracks, lfos=lfos)

    if key == "acidrive":
        # Polished Electro-Acid Club (138 BPM, 32 steps): steady CH traction + Bar 2 OH lift.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                3: (110, 0.85, 1, False),
                6: (118, 0.95, 1, False),
                10: (124, 1.0, 1, False),
                14: (112, 0.85, 1, False),
                16: (127, 1.0, 1, False),
                19: (112, 0.85, 1, False),
                22: (120, 0.95, 1, False),
                24: (124, 1.0, 1, False),
                26: (122, 1.0, 1, False),
                30: (114, 0.9, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (120, 1.0, 1, False),
                12: (122, 1.0, 1, False),
                20: (120, 1.0, 1, False),
                28: (124, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (96, 0.85, 1, False),
                12: (106, 1.0, 1, False),
                20: (112, 1.0, 1, False),
                28: (116, 1.0, 1, True),
            },
        )
        # Continuous CH keeps club momentum across both bars; Bar 2 layers offbeat OH on top.
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    92 if i % 4 == 0 else 72,
                    0.95 if i % 2 == 0 else 0.75,
                    2 if i == 31 else 1,
                    False,
                )
                for i in range(32)
                if i not in (14, 18, 22, 26, 30)
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {
                14: (96, 0.85, 1, False),
                18: (100, 0.95, 1, False),
                22: (102, 0.95, 1, False),
                26: (104, 1.0, 1, False),
                30: (110, 1.0, 1, False),
            },
        )
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=5,
            length=14,
            rotation=1,
            rng=rng,
            vel_range=(86, 112),
            prob=0.85,
            tune_range=(30, 66),
            decay_range=(22, 46),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=10,
            rotation=2,
            rng=rng,
            vel_range=(84, 110),
            prob=0.8,
            ctrl_range=(34, 76),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="ctrl",
                waveform="saw",
                period_steps=16,
                center=54,
                depth=22,
            ),
            LfoSpec(
                instrument=Instrument.LT,
                param="tune",
                waveform="sine",
                period_steps=32,
                center=52,
                depth=18,
            ),
        ]
        return Pattern(name="acidrive", seed=seed, bpm=138.0, swing=0.51, tracks=tracks, lfos=lfos)

    if key == "cirkel":
        # Gesloten Cirkel / Helena Hauff raw basement electro (134 BPM, 32 steps).
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (127, 1.0, 1, False),
                6: (122, 1.0, 1, False),
                9: (110, 0.85, 1, False),
                14: (118, 0.95, 1, False),
                16: (127, 1.0, 1, False),
                22: (122, 1.0, 1, False),
                25: (112, 0.85, 1, False),
                30: (120, 0.95, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (124, 1.0, 1, False),
                12: (126, 1.0, 1, False),
                20: (124, 1.0, 1, False),
                28: (126, 1.0, 1, False),
                30: (92, 0.8, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (104, 0.9, 1, False),
                12: (110, 1.0, 1, False),
                20: (106, 0.9, 1, False),
                28: (114, 1.0, 1, True),
            },
        )
        # Gritty 16th hats accented on odd steps (1, 5, 9, 13...) for raw off-kilter tension.
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    98 if i % 4 == 1 else 70,
                    0.95 if i % 2 == 1 else 0.75,
                    2 if i in (15, 31) else 1,
                    False,
                )
                for i in range(32)
                if i not in (14, 30)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (102, 0.9, 1, False), 30: (108, 0.95, 1, False)})
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=4,
            length=11,
            rotation=2,
            rng=rng,
            vel_range=(84, 108),
            prob=0.85,
            tune_range=(48, 86),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=5,
            length=13,
            rotation=1,
            rng=rng,
            vel_range=(82, 112),
            prob=0.8,
            tune_range=(36, 78),
            ctrl_range=(34, 76),
            decay_range=(18, 42),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="ctrl",
                waveform="saw",
                period_steps=24,
                center=54,
                depth=22,
            ),
        ]
        return Pattern(name="cirkel", seed=seed, bpm=134.0, swing=0.52, tracks=tracks, lfos=lfos)

    if key == "client":
        # Client_03 surgical electro (132 BPM, 32 steps): nervous kick + displaced bar-2 snare.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                3: (114, 0.9, 1, False),
                10: (124, 1.0, 1, False),
                13: (106, 0.75, 1, False),
                16: (126, 1.0, 1, False),
                19: (114, 0.9, 1, False),
                26: (122, 1.0, 1, False),
                28: (112, 0.8, 1, False),
            },
            cc_locks={0: {"decay": 40}, 16: {"decay": 38}},
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                12: (124, 1.0, 1, False),
                20: (122, 1.0, 1, False),
                27: (118, 0.95, 1, True),
                31: (88, 0.8, 2, False),
            },
        )
        # Precision CH with intentional micro-silences (steps 5, 13, 21, 29) + sharp ratchets.
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    92 if i % 4 == 0 else 72,
                    0.95 if i % 2 == 0 else 0.75,
                    2 if i in (7, 15, 23) else (3 if i == 30 else 1),
                    False,
                )
                for i in range(32)
                if i not in (5, 13, 14, 21, 29)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (100, 0.9, 1, False), 29: (96, 0.8, 1, False)})
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=5,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(84, 114),
            prob=0.85,
            tune_range=(58, 108),
            decay_range=(14, 28),
            ctrl_range=(36, 78),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=3,
            length=7,
            rotation=2,
            rng=rng,
            vel_range=(82, 108),
            prob=0.8,
            tune_range=(40, 82),
            decay_range=(14, 26),
            ctrl_range=(32, 74),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HT,
                param="ctrl",
                waveform="tri",
                period_steps=24,
                center=56,
                depth=22,
            ),
            LfoSpec(
                instrument=Instrument.MT,
                param="tune",
                waveform="sh",
                period_steps=8,
                center=64,
                depth=24,
            ),
        ]
        return Pattern(name="client", seed=seed, bpm=132.0, swing=0.52, tracks=tracks, lfos=lfos)

    if key == "interceptor":
        # Dark Electro-Breaks (137 BPM, 32 steps): double-kick syncopation + ghost rolls + RC.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                2: (108, 0.85, 1, False),
                10: (124, 1.0, 1, False),
                14: (116, 0.9, 1, False),
                16: (126, 1.0, 1, False),
                18: (110, 0.85, 1, False),
                26: (124, 1.0, 1, False),
                29: (114, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                7: (66, 0.65, 1, False),
                12: (124, 1.0, 1, False),
                15: (74, 0.75, 2, False),
                20: (122, 1.0, 1, False),
                23: (68, 0.7, 1, False),
                28: (126, 1.0, 1, False),
                30: (82, 0.8, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (94 if i % 4 == 0 else 74, 0.95 if i % 2 == 0 else 0.75, 1, False)
                for i in range(32)
                if i not in (6, 14, 22, 30)
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {
                6: (92, 0.8, 1, False),
                14: (104, 0.95, 1, False),
                22: (96, 0.85, 1, False),
                30: (108, 0.95, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.RC],
            {
                18: (82, 0.9, 1, False),
                22: (78, 0.85, 1, False),
                26: (86, 0.9, 1, False),
                30: (90, 0.95, 1, False),
            },
        )
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=5,
            length=12,
            rotation=3,
            rng=rng,
            vel_range=(88, 114),
            prob=0.85,
            tune_range=(28, 60),
            decay_range=(24, 48),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.RC,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=48,
                depth=18,
            ),
        ]
        return Pattern(
            name="interceptor", seed=seed, bpm=137.0, swing=0.52, tracks=tracks, lfos=lfos
        )

    if key == "abyss":
        # Deep aquatic Drexciya electro (130 BPM, 32 steps): hypnotic LFO CH + liquid FM.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (125, 1.0, 1, False),
                3: (110, 0.9, 1, False),
                8: (116, 0.85, 1, False),
                11: (118, 0.95, 1, False),
                16: (125, 1.0, 1, False),
                19: (110, 0.9, 1, False),
                24: (118, 0.9, 1, False),
                27: (120, 0.95, 1, False),
                30: (104, 0.7, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (118, 1.0, 1, False),
                12: (120, 1.0, 1, False),
                20: (118, 1.0, 1, False),
                28: (122, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.RS],
            {
                6: (86, 0.85, 1, False),
                14: (90, 0.9, 1, False),
                22: (86, 0.85, 1, False),
                30: (94, 0.9, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (86 if i % 4 == 0 else 68, 0.95 if i % 2 == 0 else 0.7, 1, False)
                for i in range(32)
                if i not in (14, 30)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (96, 0.85, 1, False), 30: (102, 0.9, 1, False)})
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=5,
            length=15,
            rotation=2,
            rng=rng,
            vel_range=(80, 108),
            prob=0.85,
            tune_range=(38, 76),
            decay_range=(28, 58),
            ctrl_range=(32, 74),
        )
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=4,
            length=11,
            rotation=1,
            rng=rng,
            vel_range=(76, 104),
            prob=0.8,
            tune_range=(54, 98),
            decay_range=(22, 46),
            ctrl_range=(34, 76),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=44,
                depth=20,
            ),
            LfoSpec(
                instrument=Instrument.HT,
                param="ctrl",
                waveform="sine",
                period_steps=32,
                center=54,
                depth=20,
            ),
        ]
        return Pattern(name="abyss", seed=seed, bpm=130.0, swing=0.53, tracks=tracks, lfos=lfos)

    available = ", ".join(ARCHETYPE_NAMES)
    raise ValueError(f"Unknown archetype {name!r}. Available: {available}")


def _nudge_cc(value: int, delta: int, lo: int = 16, hi: int = 118) -> int:
    return max(lo, min(hi, value + delta))


def mutate_pattern(
    pattern: Pattern,
    *,
    intensity: float = 0.25,
    seed: int | None = None,
) -> Pattern:
    """Return a groove-safe mutated copy of `pattern`, leaving locked tracks untouched.

    Preserves core anchors (`BD[0]` and high-velocity `SD` anchor beats of any meter,
    including half-time and broken beat) and favors subtle evolutions: ghost hits,
    1-step polymetric rotations, bounded CC drift (±14), and phrase-end ratchets.
    """
    clamped_intensity = max(0.05, min(1.0, intensity))
    new_seed = seed if seed is not None else ((pattern.seed * 1103515245 + 12345) & 0x7FFFFFFF)
    rng = random.Random(new_seed)
    mutated = pattern.clone()
    mutated.seed = new_seed

    sd_track = mutated.tracks.get(Instrument.SD)
    sd_anchors: set[int] = set()
    if sd_track is not None:
        sd_anchors = {idx for idx, s in enumerate(sd_track.steps) if s.active and s.velocity >= 110}

    for inst, track in mutated.tracks.items():
        if track.locked or not track.steps:
            continue

        if inst == Instrument.BD:
            # Never touch BD[0] or any snare anchor step; toggle at most 1 valid electro slot.
            candidates = [
                i
                for i in range(1, len(track.steps))
                if (i % 16) in _ELECTRO_KICK_SLOTS and i not in sd_anchors
            ]
            if candidates and rng.random() < clamped_intensity * 0.85:
                idx = rng.choice(candidates)
                step = track.steps[idx]
                active_count = sum(1 for s in track.steps if s.active)
                min_kicks = 3 if len(track.steps) <= 16 else 5
                max_kicks = 5 if len(track.steps) <= 16 else 10
                if step.active and active_count > min_kicks:
                    step.active = False
                elif not step.active and active_count < max_kicks:
                    step.active = True
                    step.velocity = rng.randint(96, 118)
                    step.probability = round(rng.uniform(0.55, 0.9), 2)

        elif inst == Instrument.SD:
            # Protect all main snare anchors; only add/remove soft ghost snares.
            candidates = [
                i
                for i in range(len(track.steps))
                if (i % 16) in _ELECTRO_SNARE_GHOST_SLOTS and i not in sd_anchors
            ]
            if candidates and rng.random() < clamped_intensity * 0.85:
                idx = rng.choice(candidates)
                step = track.steps[idx]
                if step.active:
                    step.active = False
                else:
                    step.active = True
                    step.velocity = rng.randint(48, 76)
                    step.probability = round(rng.uniform(0.4, 0.75), 2)
                    step.ratchet = 2 if ((idx % 16) in (14, 15) and rng.random() < 0.35) else 1
                    step.flam = False

        elif inst in FM_PERC_INSTRUMENTS:
            if len(track.steps) > 1 and rng.random() < clamped_intensity * 0.75:
                direction = rng.choice((-1, 1))
                track.steps = track.steps[direction:] + track.steps[:direction]
            for step in track.steps:
                if not step.active:
                    continue
                if rng.random() < clamped_intensity * 0.6:
                    step.velocity = max(64, min(118, step.velocity + rng.randint(-10, 10)))
                for cc_key in ("tune", "ctrl", "decay"):
                    if cc_key in step.cc_locks and rng.random() < clamped_intensity * 0.8:
                        hi = 82 if cc_key == "ctrl" else 112
                        step.cc_locks[cc_key] = _nudge_cc(
                            step.cc_locks[cc_key], rng.randint(-14, 14), hi=hi
                        )

        elif inst in (Instrument.CH, Instrument.OH):
            for idx, step in enumerate(track.steps):
                if idx % 4 == 0:
                    continue
                if step.active and rng.random() < clamped_intensity * 0.45:
                    step.velocity = max(56, min(110, step.velocity + rng.randint(-12, 12)))
                    step.probability = round(
                        max(0.45, min(1.0, step.probability + rng.uniform(-0.15, 0.15))),
                        2,
                    )
                if (
                    step.active
                    and idx in _PHRASE_END_SLOTS
                    and rng.random() < clamped_intensity * 0.5
                ):
                    step.ratchet = rng.choice((1, 2))
        else:
            for step in track.steps:
                if step.active and rng.random() < clamped_intensity * 0.5:
                    step.velocity = max(58, min(116, step.velocity + rng.randint(-10, 10)))
                    step.probability = round(
                        max(0.35, min(1.0, step.probability + rng.uniform(-0.15, 0.15))),
                        2,
                    )

    return mutated
