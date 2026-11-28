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
    "halftime",
    "stingray",
    "rother",
    "broken",
    "acidrive",
    "polyfm",
    "miami",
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
        # Lorn / Client_03 dystopian half-time (32 steps): massive snare ONLY on beat 3 (8, 24).
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (127, 1.0, 1, False),
                3: (110, 0.85, 1, False),
                14: (116, 0.9, 1, False),
                16: (127, 1.0, 1, False),
                19: (108, 0.8, 1, False),
                27: (114, 0.85, 1, False),
                29: (100, 0.65, 1, False),
            },
            cc_locks={0: {"decay": 86}, 16: {"decay": 92}},
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                8: (127, 1.0, 1, True),
                22: (62, 0.6, 1, False),
                24: (127, 1.0, 1, False),
                30: (68, 0.7, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {8: (116, 1.0, 1, False), 24: (120, 1.0, 1, True)},
        )
        # Sparse, dark, shuttered hi-hat bursts instead of continuous 16ths.
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (88, 1.0, 1, False),
                4: (76, 0.9, 1, False),
                6: (64, 0.7, 2, False),
                12: (84, 0.95, 1, False),
                15: (66, 0.65, 3, False),
                16: (88, 1.0, 1, False),
                20: (78, 0.9, 1, False),
                26: (72, 0.8, 2, False),
                28: (86, 0.95, 1, False),
                31: (70, 0.8, 3, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {10: (96, 0.75, 1, False), 26: (102, 0.85, 1, False)})
        _apply_hits(tracks[Instrument.CC], {0: (96, 1.0, 1, False)})
        _apply_hits(
            tracks[Instrument.LT],
            {11: (104, 0.85, 1, False), 21: (108, 0.9, 1, False), 28: (98, 0.8, 1, False)},
            cc_locks={11: {"tune": 32, "decay": 72}, 21: {"tune": 26, "decay": 78}},
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.SD,
                param="ctrl",
                waveform="sine",
                period_steps=32,
                center=64,
                depth=24,
            ),
        ]
        return Pattern(name="halftime", seed=seed, bpm=136.0, swing=0.54, tracks=tracks, lfos=lfos)

    if key == "stingray":
        # DJ Stingray hyperkinetic Detroit electro (140 BPM, 32 steps): offbeat OH drive, no CH bed.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                6: (120, 1.0, 1, False),
                10: (124, 1.0, 1, False),
                15: (104, 0.7, 1, False),
                16: (126, 1.0, 1, False),
                22: (120, 1.0, 1, False),
                26: (124, 1.0, 1, False),
                29: (110, 0.85, 1, False),
            },
            cc_locks={0: {"decay": 34}, 16: {"decay": 34}},
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                12: (124, 1.0, 1, False),
                20: (122, 1.0, 1, False),
                28: (126, 1.0, 1, False),
            },
        )
        # Sharp offbeat OH carries the whole groove; CH only stabs accents & 3x fill at step 31.
        _apply_hits(
            tracks[Instrument.OH],
            {i: (96 if i % 8 == 6 else 84, 0.95, 1, False) for i in range(2, 32, 4)},
            cc_locks={2: {"decay": 38}},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (92, 0.9, 1, False),
                7: (82, 0.75, 2, False),
                16: (92, 0.9, 1, False),
                23: (86, 0.8, 2, False),
                31: (98, 0.9, 3, False),
            },
        )
        _apply_hits(
            tracks[Instrument.RS],
            {
                1: (88, 0.8, 1, False),
                7: (94, 0.9, 1, False),
                11: (84, 0.75, 1, False),
                14: (92, 0.85, 1, False),
                17: (88, 0.8, 1, False),
                23: (96, 0.9, 1, False),
                27: (86, 0.8, 1, False),
                30: (98, 0.9, 1, False),
            },
        )
        # Tight 5-step polymetric FM stab crossing the 4/4 grid.
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=2,
            length=5,
            rotation=1,
            rng=rng,
            vel_range=(84, 108),
            prob=0.85,
            tune_range=(68, 102),
            decay_range=(14, 28),
            ctrl_range=(64, 112),
            resync_bars=4,
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.OH,
                param="decay",
                waveform="tri",
                period_steps=16,
                center=38,
                depth=16,
            ),
        ]
        return Pattern(name="stingray", seed=seed, bpm=140.0, swing=0.50, tracks=tracks, lfos=lfos)

    if key == "rother":
        # Anthony Rother / Kraftwerk / Dopplereffekt robotic electro (126 BPM, rigid 0.50 swing).
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (125, 1.0, 1, False),
                10: (120, 1.0, 1, False),
                16: (125, 1.0, 1, False),
                22: (116, 0.95, 1, False),
                26: (122, 1.0, 1, False),
            },
        )
        # Clap leads the backbeat; dry SD doubles only beats 4 of each bar.
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (118, 1.0, 1, False),
                12: (122, 1.0, 1, False),
                20: (118, 1.0, 1, False),
                28: (124, 1.0, 1, False),
            },
        )
        _apply_hits(tracks[Instrument.SD], {12: (110, 1.0, 1, False), 28: (116, 1.0, 1, False)})
        # Strict mechanical 8th-note CH; single OH breath once every 2 bars on step 30.
        _apply_hits(
            tracks[Instrument.CH],
            {i: (94 if i % 4 == 2 else 74, 1.0, 1, False) for i in range(0, 32, 2) if i != 30},
        )
        _apply_hits(tracks[Instrument.OH], {30: (106, 1.0, 1, False)})
        # Robotic pitched tom sequence filling the negative space (Kraftwerk / Trans-Europe feel).
        _apply_hits(
            tracks[Instrument.LT],
            {6: (104, 1.0, 1, False), 14: (100, 1.0, 1, False), 24: (106, 1.0, 1, False)},
            cc_locks={6: {"tune": 42}, 14: {"tune": 36}, 24: {"tune": 48}},
        )
        _apply_hits(
            tracks[Instrument.MT],
            {8: (96, 1.0, 1, False), 18: (94, 0.9, 1, False), 29: (102, 1.0, 1, False)},
            cc_locks={8: {"tune": 64}, 18: {"tune": 58}, 29: {"tune": 70}},
        )
        _apply_hits(
            tracks[Instrument.HT],
            {11: (92, 0.95, 1, False), 27: (98, 1.0, 1, False), 31: (90, 0.9, 1, False)},
            cc_locks={11: {"tune": 84}, 27: {"tune": 90}, 31: {"tune": 78}},
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HC,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=50,
                depth=16,
            ),
        ]
        return Pattern(name="rother", seed=seed, bpm=126.0, swing=0.50, tracks=tracks, lfos=lfos)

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
        # Electro-Acid Club (138 BPM, 32 steps): Bar 1 broken electro, Bar 2 4x4 drive.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                # Bar 1: syncopated electro
                0: (126, 1.0, 1, False),
                6: (120, 1.0, 1, False),
                10: (124, 1.0, 1, False),
                14: (110, 0.8, 1, False),
                # Bar 2: relentless techno-electro push
                16: (127, 1.0, 1, False),
                20: (122, 1.0, 1, False),
                24: (126, 1.0, 1, False),
                26: (108, 0.75, 1, False),
                28: (124, 1.0, 1, False),
                30: (112, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (120, 1.0, 1, False),
                12: (122, 1.0, 1, False),
                20: (116, 1.0, 1, False),
                28: (124, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (102, 0.9, 1, False),
                12: (108, 1.0, 1, False),
                20: (114, 1.0, 1, False),
                28: (118, 1.0, 1, True),
            },
        )
        # Bar 1: tight CH + RS; Bar 2: open offbeat OH explosion.
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (88 if i % 2 == 0 else 66, 0.95 if i % 2 == 0 else 0.7, 1, False)
                for i in range(16)
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {
                18: (104, 1.0, 1, False),
                22: (106, 1.0, 1, False),
                26: (108, 1.0, 1, False),
                30: (112, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.RS],
            {3: (92, 0.85, 1, False), 7: (88, 0.8, 1, False), 11: (94, 0.85, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.MT],
            {i: (94, 0.85, 1, False) for i in (2, 8, 14, 18, 24, 30)},
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="ctrl",
                waveform="saw",
                period_steps=16,
                center=70,
                depth=40,
            ),
            LfoSpec(
                instrument=Instrument.MT,
                param="tune",
                waveform="sine",
                period_steps=32,
                center=64,
                depth=22,
            ),
        ]
        return Pattern(name="acidrive", seed=seed, bpm=138.0, swing=0.51, tracks=tracks, lfos=lfos)

    if key == "polyfm":
        # Tribal FM Polyrhythm (132 BPM): no constant hats; LT(16), MT(9), HT(7), RS(5).
        tracks = _empty_tracks(16)
        _apply_hits(
            tracks[Instrument.BD],
            {0: (125, 1.0, 1, False), 3: (112, 0.9, 1, False), 10: (122, 1.0, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.SD],
            {4: (120, 1.0, 1, False), 12: (122, 1.0, 1, False)},
        )
        # Only a single OH breath at step 14; percussion network replaces the hi-hat bed.
        _apply_hits(tracks[Instrument.OH], {14: (92, 0.75, 1, False)})
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=5,
            length=16,
            rotation=2,
            rng=rng,
            vel_range=(92, 118),
            prob=0.9,
            tune_range=(28, 56),
            decay_range=(22, 46),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=9,
            rotation=1,
            rng=rng,
            vel_range=(86, 114),
            prob=0.9,
            tune_range=(48, 84),
            decay_range=(16, 34),
            ctrl_range=(55, 112),
        )
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=3,
            length=7,
            rotation=0,
            rng=rng,
            vel_range=(82, 110),
            prob=0.85,
            tune_range=(70, 112),
            decay_range=(14, 28),
            ctrl_range=(64, 118),
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=2,
            length=5,
            rotation=2,
            rng=rng,
            vel_range=(84, 106),
            prob=0.85,
            tune_range=(58, 92),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HT,
                param="ctrl",
                waveform="sine",
                period_steps=24,
                center=76,
                depth=34,
            ),
            LfoSpec(
                instrument=Instrument.MT,
                param="decay",
                waveform="tri",
                period_steps=16,
                center=30,
                depth=14,
            ),
        ]
        return Pattern(name="polyfm", seed=seed, bpm=132.0, swing=0.52, tracks=tracks, lfos=lfos)

    if key == "miami":
        # Miami Bass / Electro-Funk (129 BPM, 32 steps, 0.56 swing + 808 hat rolls).
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (127, 1.0, 1, False),
                3: (116, 0.95, 1, False),
                6: (120, 1.0, 1, False),
                10: (124, 1.0, 1, False),
                16: (127, 1.0, 1, False),
                19: (116, 0.95, 1, False),
                22: (120, 1.0, 1, False),
                26: (124, 1.0, 1, False),
                29: (114, 0.9, 1, False),
            },
            cc_locks={0: {"decay": 82}, 16: {"decay": 86}},
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                12: (124, 1.0, 1, False),
                20: (122, 1.0, 1, False),
                28: (126, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (112, 1.0, 1, False),
                12: (116, 1.0, 1, False),
                15: (96, 0.85, 1, False),
                20: (112, 1.0, 1, False),
                28: (118, 1.0, 1, True),
                31: (100, 0.9, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.RS],
            {
                2: (94, 0.9, 1, False),
                9: (88, 0.8, 1, False),
                18: (94, 0.9, 1, False),
                25: (90, 0.85, 1, False),
            },
        )
        # Signature 808 electro-funk hi-hat rolls on steps 6-7, 14-15, 22-23, 30-31.
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    96 if i % 4 == 0 else 76,
                    1.0 if i % 2 == 0 else 0.85,
                    2 if i in (7, 15, 23) else (3 if i == 31 else 1),
                    False,
                )
                for i in range(32)
                if i not in (2, 10, 18, 26)
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {
                2: (98, 0.9, 1, False),
                10: (100, 0.9, 1, False),
                18: (98, 0.9, 1, False),
                26: (104, 0.95, 1, False),
            },
        )
        _apply_hits(tracks[Instrument.CC], {0: (92, 1.0, 1, False)})
        lfos = [
            LfoSpec(
                instrument=Instrument.BD,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=78,
                depth=12,
            ),
        ]
        return Pattern(name="miami", seed=seed, bpm=129.0, swing=0.56, tracks=tracks, lfos=lfos)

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
                        step.cc_locks[cc_key] = _nudge_cc(
                            step.cc_locks[cc_key], rng.randint(-14, 14)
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
