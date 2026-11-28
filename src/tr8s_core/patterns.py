"""Polymetric pattern model, electro archetypes, Euclidean generator, and mutations."""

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

ARCHETYPE_NAMES: tuple[str, ...] = ("testbed", "drexciya", "surgical")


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
        else:  # deterministic sample-and-hold per step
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
    """Complete musical state of a 11-track TR-8S pattern."""

    name: str
    seed: int
    bpm: float = 132.0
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

    # Rotate so the first pulse lands on step 0, then apply user rotation.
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


def build_archetype(name: str, seed: int = 1312) -> Pattern:
    """Create a Client_03 / Drexciya / Dopplereffekt-inspired electro pattern."""
    key = name.lower()
    rng = random.Random(seed)
    tracks = _empty_tracks(16)

    if key == "testbed":
        # Broken electro kick (0, 6, 10) + dry snare (4, 12) + polymetric FM percussion.
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                6: (116, 1.0, 1, False),
                10: (122, 1.0, 1, False),
                14: (96, 0.35, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (120, 1.0, 1, False),
                12: (122, 1.0, 1, False),
                15: (62, 0.55, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {4: (82, 0.4, 1, False), 12: (98, 0.85, 1, True)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (94, 1.0, 1, False),
                2: (76, 0.9, 1, False),
                4: (88, 1.0, 1, False),
                6: (78, 0.9, 1, False),
                7: (58, 0.5, 2, False),
                8: (92, 1.0, 1, False),
                10: (80, 0.9, 1, False),
                12: (88, 1.0, 1, False),
                15: (70, 0.6, 2, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (102, 0.9, 1, False)})

        # Polymetric 12-step Euclidean FM zap on HT with CC step-locks.
        ht_mask = euclidean(5, 12, rotation=1)
        ht_steps = []
        for on in ht_mask:
            if on:
                ht_steps.append(
                    Step(
                        active=True,
                        velocity=rng.randint(82, 112),
                        probability=0.8,
                        cc_locks={
                            "tune": rng.randint(36, 98),
                            "ctrl": rng.randint(45, 115),
                            "decay": rng.randint(18, 52),
                        },
                    )
                )
            else:
                ht_steps.append(Step())
        tracks[Instrument.HT] = Track(instrument=Instrument.HT, steps=ht_steps, resync_bars=4)

        # Polymetric 7-step Euclidean metallic rimshot.
        rs_mask = euclidean(3, 7, rotation=2)
        tracks[Instrument.RS] = Track(
            instrument=Instrument.RS,
            steps=[
                Step(
                    active=on, velocity=86, probability=0.72, cc_locks={"tune": rng.randint(48, 88)}
                )
                if on
                else Step()
                for on in rs_mask
            ],
            resync_bars=4,
        )

        lfos = [
            LfoSpec(
                instrument=Instrument.HT,
                param="ctrl",
                waveform="sine",
                period_steps=32,
                center=68,
                depth=36,
            ),
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="tri",
                period_steps=24,
                center=34,
                depth=16,
            ),
        ]
        return Pattern(name="testbed", seed=seed, bpm=132.0, swing=0.52, tracks=tracks, lfos=lfos)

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

        lt_mask = euclidean(5, 14, rotation=3)
        tracks[Instrument.LT] = Track(
            instrument=Instrument.LT,
            steps=[
                Step(
                    active=on,
                    velocity=rng.randint(85, 114),
                    probability=0.8,
                    cc_locks={"tune": rng.randint(28, 72), "decay": rng.randint(25, 60)},
                )
                if on
                else Step()
                for on in lt_mask
            ],
            resync_bars=4,
        )
        mt_mask = euclidean(4, 11, rotation=1)
        tracks[Instrument.MT] = Track(
            instrument=Instrument.MT,
            steps=[
                Step(
                    active=on,
                    velocity=rng.randint(78, 108),
                    probability=0.75,
                    cc_locks={"ctrl": rng.randint(40, 120)},
                )
                if on
                else Step()
                for on in mt_mask
            ],
            resync_bars=4,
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

    if key == "surgical":
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                6: (118, 0.95, 1, False),
                9: (104, 0.45, 1, False),
                10: (120, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {4: (118, 1.0, 1, False), 12: (122, 1.0, 1, True)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (84, 0.9, 1, False),
                2: (68, 0.75, 1, False),
                5: (64, 0.55, 3, False),
                8: (86, 0.9, 1, False),
                11: (62, 0.5, 2, False),
                13: (68, 0.65, 1, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (94, 0.7, 1, False)})

        # Sparse high-contrast FM zaps on MT & HT.
        for inst, pulses, length in ((Instrument.MT, 3, 13), (Instrument.HT, 4, 15)):
            mask = euclidean(pulses, length, rotation=rng.randint(0, length - 1))
            tracks[inst] = Track(
                instrument=inst,
                steps=[
                    Step(
                        active=on,
                        velocity=rng.randint(90, 118),
                        probability=0.82,
                        ratchet=2 if rng.random() < 0.25 else 1,
                        cc_locks={
                            "tune": rng.randint(40, 118),
                            "ctrl": rng.randint(55, 124),
                            "decay": rng.randint(12, 34),
                        },
                    )
                    if on
                    else Step()
                    for on in mask
                ],
                resync_bars=4,
            )

        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="tune",
                waveform="sh",
                period_steps=8,
                center=72,
                depth=34,
            ),
            LfoSpec(
                instrument=Instrument.HT,
                param="ctrl",
                waveform="tri",
                period_steps=24,
                center=76,
                depth=38,
            ),
        ]
        return Pattern(name="surgical", seed=seed, bpm=136.0, swing=0.51, tracks=tracks, lfos=lfos)

    available = ", ".join(ARCHETYPE_NAMES)
    raise ValueError(f"Unknown archetype {name!r}. Available: {available}")


def mutate_pattern(
    pattern: Pattern,
    *,
    intensity: float = 0.25,
    seed: int | None = None,
) -> Pattern:
    """Return a mutated copy of `pattern`, leaving all locked tracks untouched."""
    clamped_intensity = max(0.05, min(1.0, intensity))
    new_seed = seed if seed is not None else ((pattern.seed * 1103515245 + 12345) & 0x7FFFFFFF)
    rng = random.Random(new_seed)
    mutated = pattern.clone()
    mutated.seed = new_seed

    for inst, track in mutated.tracks.items():
        if track.locked or not track.steps:
            continue

        # Protect the downbeat kick (step 0) and main snare anchors (4, 12) at low intensity.
        if inst == Instrument.BD:
            for idx, step in enumerate(track.steps):
                if idx == 0:
                    continue
                if rng.random() < clamped_intensity * 0.45:
                    step.active = not step.active
                    if step.active:
                        step.velocity = rng.randint(96, 122)
                        step.probability = round(rng.uniform(0.5, 1.0), 2)
        elif inst == Instrument.SD:
            for idx, step in enumerate(track.steps):
                if idx in (4, 12) and clamped_intensity < 0.7:
                    continue
                if rng.random() < clamped_intensity * 0.35:
                    step.active = not step.active
                    if step.active:
                        step.velocity = rng.randint(52, 92)
                        step.probability = round(rng.uniform(0.35, 0.85), 2)
                        step.flam = rng.random() < 0.25
        elif inst in FM_PERC_INSTRUMENTS:
            # Rotate or refresh Euclidean structure + FM CC step-locks.
            if rng.random() < clamped_intensity * 0.7:
                length = len(track.steps)
                pulses = max(2, min(length - 1, round(length * rng.uniform(0.22, 0.48))))
                mask = euclidean(pulses, length, rotation=rng.randint(0, length - 1))
                for idx, on in enumerate(mask):
                    if on:
                        track.steps[idx] = Step(
                            active=True,
                            velocity=rng.randint(76, 118),
                            probability=round(rng.uniform(0.6, 0.95), 2),
                            ratchet=2 if rng.random() < clamped_intensity * 0.35 else 1,
                            cc_locks={
                                "tune": rng.randint(24, 116),
                                "ctrl": rng.randint(32, 124),
                                "decay": rng.randint(14, 58),
                            },
                        )
                    else:
                        track.steps[idx] = Step()
            else:
                for step in track.steps:
                    if step.active and rng.random() < clamped_intensity:
                        step.cc_locks["ctrl"] = rng.randint(24, 124)
                        step.cc_locks["tune"] = rng.randint(24, 116)
        else:
            # Hats, claps, cymbals: density, ghost hits, and controlled micro-ratchets.
            for step in track.steps:
                if rng.random() < clamped_intensity * 0.4:
                    step.active = not step.active
                    if step.active:
                        step.velocity = rng.randint(60, 106)
                        step.probability = round(rng.uniform(0.45, 0.95), 2)
                if step.active and rng.random() < clamped_intensity * 0.35:
                    step.ratchet = rng.choice((1, 1, 2, 3))

    return mutated
