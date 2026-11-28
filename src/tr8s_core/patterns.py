"""Polymetric pattern model, curated electro archetypes, Euclidean generator, and mutations."""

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
    "doppler",
    "assembly",
    "shinra",
    "lorn",
    "detroit",
    "breaker",
    "subzero",
)

# Groove-safe electro step positions for subtle kick and snare ghost mutations.
_ELECTRO_KICK_SLOTS: tuple[int, ...] = (2, 3, 6, 8, 10, 11, 14)
_ELECTRO_SNARE_GHOST_SLOTS: tuple[int, ...] = (7, 9, 11, 14, 15)
_PHRASE_END_SLOTS: tuple[int, ...] = (7, 14, 15)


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
) -> None:
    """Populate `track` steps from `{idx: (velocity, probability, ratchet, flam)}`."""
    for idx, (vel, prob, ratchet, flam) in hits.items():
        if 0 <= idx < len(track.steps):
            track.steps[idx] = Step(
                active=True,
                velocity=vel,
                probability=prob,
                ratchet=ratchet,
                flam=flam,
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
    """Create one of the 8 curated electro base scenes."""
    key = name.lower()
    rng = random.Random(seed)
    tracks = _empty_tracks(16)

    if key == "drexciya":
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

    if key == "doppler":
        # Cold mechanical Dopplereffekt electro: classic 0/6/10 kick + dry snare/clap + rimshot.
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (125, 1.0, 1, False),
                6: (118, 1.0, 1, False),
                10: (122, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {4: (120, 1.0, 1, False), 12: (122, 1.0, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.HC],
            {4: (96, 0.9, 1, False), 12: (102, 1.0, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.RS],
            {2: (88, 0.85, 1, False), 9: (82, 0.75, 1, False), 15: (90, 0.8, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (98 if i % 4 == 2 else 74, 0.95 if i % 2 == 0 else 0.65, 1, False)
                for i in range(16)
                if i != 14
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (100, 0.9, 1, False)})
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=4,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(78, 102),
            prob=0.8,
            tune_range=(50, 82),
            decay_range=(20, 42),
            ctrl_range=(52, 92),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HT,
                param="ctrl",
                waveform="sine",
                period_steps=32,
                center=68,
                depth=26,
            ),
        ]
        return Pattern(name="doppler", seed=seed, bpm=130.0, swing=0.51, tracks=tracks, lfos=lfos)

    if key == "assembly":
        # Client_03 industrial electro: heavy broken kick, driving 16th hats + controlled FM zaps.
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                6: (120, 1.0, 1, False),
                10: (124, 1.0, 1, False),
                14: (98, 0.45, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                12: (124, 1.0, 1, False),
                15: (64, 0.55, 1, False),
            },
        )
        _apply_hits(tracks[Instrument.HC], {12: (104, 0.85, 1, True)})
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    94 if i % 4 == 0 else 70,
                    0.95 if i % 2 == 0 else 0.7,
                    2 if i in (7, 15) else 1,
                    False,
                )
                for i in range(16)
                if i != 14
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (104, 0.9, 1, False)})
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=3,
            length=8,
            rotation=2,
            rng=rng,
            vel_range=(84, 108),
            prob=0.85,
            tune_range=(42, 76),
            decay_range=(18, 38),
            ctrl_range=(58, 102),
        )
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=5,
            length=12,
            rotation=0,
            rng=rng,
            vel_range=(82, 106),
            prob=0.75,
            tune_range=(56, 94),
            decay_range=(16, 34),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="ctrl",
                waveform="tri",
                period_steps=24,
                center=72,
                depth=28,
            ),
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=36,
                depth=14,
            ),
        ]
        return Pattern(name="assembly", seed=seed, bpm=132.0, swing=0.52, tracks=tracks, lfos=lfos)

    if key == "shinra":
        # Fast James Shinra acid-electro momentum: energetic kick, ride + hats drive, rolling LT.
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                3: (112, 0.9, 1, False),
                6: (118, 0.95, 1, False),
                10: (124, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                7: (62, 0.55, 1, False),
                9: (68, 0.5, 1, False),
                12: (124, 1.0, 1, False),
                15: (74, 0.65, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (94 if i % 2 == 0 else 74, 0.95 if i % 2 == 0 else 0.75, 1, False)
                for i in range(16)
                if i not in (6, 14)
            },
        )
        _apply_hits(tracks[Instrument.OH], {6: (92, 0.75, 1, False), 14: (106, 0.95, 1, False)})
        _apply_hits(
            tracks[Instrument.RC],
            {
                2: (78, 0.85, 1, False),
                6: (72, 0.65, 1, False),
                10: (82, 0.85, 1, False),
                14: (76, 0.75, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.LT],
            {
                2: (94, 0.85, 1, False),
                8: (100, 0.9, 1, False),
                13: (92, 0.75, 1, False),
                15: (86, 0.65, 1, False),
            },
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.RC,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=52,
                depth=18,
            ),
        ]
        return Pattern(name="shinra", seed=seed, bpm=136.0, swing=0.52, tracks=tracks, lfos=lfos)

    if key == "lorn":
        # Heavy dystopian electro: deep subby kick, huge snare+clap, darker swung hats.
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (127, 1.0, 1, False),
                3: (116, 0.85, 1, False),
                8: (120, 0.9, 1, False),
                10: (124, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {4: (126, 1.0, 1, True), 12: (127, 1.0, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.HC],
            {4: (108, 0.95, 1, False), 12: (114, 1.0, 1, True)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (88, 1.0, 1, False),
                2: (74, 0.9, 1, False),
                4: (86, 1.0, 1, False),
                6: (76, 0.9, 1, False),
                7: (64, 0.55, 2, False),
                8: (90, 1.0, 1, False),
                10: (76, 0.9, 1, False),
                12: (88, 1.0, 1, False),
                15: (68, 0.65, 2, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (104, 0.9, 1, False)})
        _apply_hits(
            tracks[Instrument.RS],
            {5: (84, 0.7, 1, False), 11: (90, 0.8, 1, False)},
        )
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=3,
            length=12,
            rotation=2,
            rng=rng,
            vel_range=(92, 118),
            prob=0.85,
            tune_range=(22, 46),
            decay_range=(45, 78),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.BD,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=68,
                depth=14,
            ),
            LfoSpec(
                instrument=Instrument.LT,
                param="ctrl",
                waveform="tri",
                period_steps=24,
                center=56,
                depth=24,
            ),
        ]
        return Pattern(name="lorn", seed=seed, bpm=128.0, swing=0.55, tracks=tracks, lfos=lfos)

    if key == "detroit":
        # Classic Aux 88 / Cybotron electro-funk groove: clave HC+RS, bouncy OH on 2/10/14.
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (125, 1.0, 1, False),
                6: (120, 1.0, 1, False),
                10: (124, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {4: (122, 1.0, 1, False), 12: (122, 1.0, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.HC],
            {4: (102, 0.95, 1, False), 11: (88, 0.75, 1, False), 12: (106, 1.0, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.RS],
            {2: (94, 0.9, 1, False), 5: (84, 0.75, 1, False), 14: (92, 0.85, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (94 if i % 4 == 0 else 74, 0.95 if i % 2 == 0 else 0.7, 1, False)
                for i in range(16)
                if i not in (2, 10, 14)
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {2: (94, 0.85, 1, False), 10: (96, 0.85, 1, False), 14: (108, 0.95, 1, False)},
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=5,
            length=16,
            rotation=1,
            rng=rng,
            vel_range=(82, 108),
            prob=0.8,
            tune_range=(44, 78),
            decay_range=(24, 48),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="tune",
                waveform="sine",
                period_steps=16,
                center=62,
                depth=16,
            ),
        ]
        return Pattern(name="detroit", seed=seed, bpm=133.0, swing=0.54, tracks=tracks, lfos=lfos)

    if key == "breaker":
        # High-energy broken electro breakbeat: syncopated kick (0,2,6,11) + snare (4,9,12,15).
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                2: (104, 0.8, 1, False),
                6: (120, 1.0, 1, False),
                11: (118, 0.95, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                9: (96, 0.8, 1, False),
                12: (124, 1.0, 1, False),
                15: (82, 0.75, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    96 if i % 4 == 0 else 76,
                    0.95 if i % 2 == 0 else 0.75,
                    2 if i == 7 else 1,
                    False,
                )
                for i in range(16)
                if i != 14
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (104, 0.9, 1, False)})
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=10,
            rotation=2,
            rng=rng,
            vel_range=(82, 110),
            prob=0.8,
            tune_range=(38, 72),
            ctrl_range=(48, 96),
        )
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=3,
            length=10,
            rotation=5,
            rng=rng,
            vel_range=(78, 104),
            prob=0.75,
            decay_range=(18, 38),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HT,
                param="ctrl",
                waveform="saw",
                period_steps=16,
                center=68,
                depth=28,
            ),
        ]
        return Pattern(name="breaker", seed=seed, bpm=135.0, swing=0.52, tracks=tracks, lfos=lfos)

    if key == "subzero":
        # Hypnotic minimal electro: locked 0/6/10 pulse, crisp RS accents, breathing LFOs.
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                6: (116, 1.0, 1, False),
                10: (122, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {4: (118, 1.0, 1, False), 12: (120, 1.0, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.RS],
            {7: (88, 0.85, 1, False), 14: (84, 0.8, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (90 if i % 4 == 0 else 70, 0.95 if i % 2 == 0 else 0.65, 1, False)
                for i in range(16)
                if i != 14
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (100, 0.9, 1, False)})
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=3,
            length=14,
            rotation=1,
            rng=rng,
            vel_range=(76, 100),
            prob=0.8,
            tune_range=(52, 84),
            decay_range=(16, 36),
            ctrl_range=(50, 90),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=38,
                depth=18,
            ),
            LfoSpec(
                instrument=Instrument.HT,
                param="ctrl",
                waveform="tri",
                period_steps=24,
                center=66,
                depth=24,
            ),
        ]
        return Pattern(name="subzero", seed=seed, bpm=131.0, swing=0.52, tracks=tracks, lfos=lfos)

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

    Preserves core electro anchors (`BD[0]`, `SD[4, 12]`, never places BD on snare
    backbeats 4/12) and favors subtle evolutions: ghost hits, 1-step polymetric
    rotations, bounded CC drift (±14), and phrase-end ratchets.
    """
    clamped_intensity = max(0.05, min(1.0, intensity))
    new_seed = seed if seed is not None else ((pattern.seed * 1103515245 + 12345) & 0x7FFFFFFF)
    rng = random.Random(new_seed)
    mutated = pattern.clone()
    mutated.seed = new_seed

    for inst, track in mutated.tracks.items():
        if track.locked or not track.steps:
            continue

        if inst == Instrument.BD:
            # Never touch BD[0] or snare beats (4, 12); only toggle 1 valid electro slot.
            candidates = [i for i in _ELECTRO_KICK_SLOTS if i < len(track.steps)]
            if candidates and rng.random() < clamped_intensity * 0.85:
                idx = rng.choice(candidates)
                step = track.steps[idx]
                active_count = sum(1 for s in track.steps if s.active)
                if step.active and active_count > 3:
                    step.active = False
                elif not step.active and active_count < 5:
                    step.active = True
                    step.velocity = rng.randint(96, 118)
                    step.probability = round(rng.uniform(0.55, 0.9), 2)

        elif inst == Instrument.SD:
            # Protect backbeats 4 & 12; only add/remove soft ghost snares.
            candidates = [i for i in _ELECTRO_SNARE_GHOST_SLOTS if i < len(track.steps)]
            if candidates and rng.random() < clamped_intensity * 0.85:
                idx = rng.choice(candidates)
                step = track.steps[idx]
                if step.active:
                    step.active = False
                else:
                    step.active = True
                    step.velocity = rng.randint(48, 76)
                    step.probability = round(rng.uniform(0.4, 0.75), 2)
                    step.ratchet = 2 if (idx in (14, 15) and rng.random() < 0.35) else 1
                    step.flam = False

        elif inst in FM_PERC_INSTRUMENTS:
            # Rotate polymetric track by 1 step and gently drift CC locks (±14).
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
            # Keep quarter-note pulse intact; vary accents, probabilities, and phrase-end ratchets.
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
            # HC, CC, RC: light velocity/probability drift without cluttering the mix.
            for step in track.steps:
                if step.active and rng.random() < clamped_intensity * 0.5:
                    step.velocity = max(58, min(116, step.velocity + rng.randint(-10, 10)))
                    step.probability = round(
                        max(0.35, min(1.0, step.probability + rng.uniform(-0.15, 0.15))),
                        2,
                    )

    return mutated
