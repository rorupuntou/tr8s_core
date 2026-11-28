"""Live-set pattern model, 8 cohesive club tracks, hypnotic synth riffs, and mutations."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Literal

from tr8s_core.tr8s_map import Instrument

Waveform = Literal["sine", "tri", "saw", "sh"]
SectionName = Literal["intro", "groove", "peak", "break"]

SECTION_NAMES: tuple[SectionName, ...] = ("intro", "groove", "peak", "break")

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

# 12-track continuous club live set (harmonic Camelot-compatible arc, 124 -> 136 BPM).
ARCHETYPE_NAMES: tuple[str, ...] = (
    "01_boot",
    "02_drexciya",
    "03_broken",
    "04_fifteen",
    "05_testbed",
    "06_drukqs",
    "07_rupture",
    "08_dissolve",
    "09_morphology",
    "10_autechre",
    "11_idioteque",
    "12_bogner",
)

# Groove-safe electro step positions (modulo 16) for subtle kick and snare ghost mutations.
_ELECTRO_KICK_SLOTS: tuple[int, ...] = (2, 3, 6, 8, 10, 11, 14)
_ELECTRO_SNARE_GHOST_SLOTS: tuple[int, ...] = (7, 9, 11, 14, 15)
_PHRASE_END_SLOTS: tuple[int, ...] = (7, 14, 15, 23, 30, 31)

# Dark scales (semitone intervals from root) for electro / IDM synth lines.
SCALE_MINOR: tuple[int, ...] = (0, 2, 3, 5, 7, 8, 10)
SCALE_PHRYGIAN: tuple[int, ...] = (0, 1, 3, 5, 7, 8, 10)
SCALE_DORIAN: tuple[int, ...] = (0, 2, 3, 5, 7, 9, 10)
SCALE_LOCRIAN: tuple[int, ...] = (0, 1, 3, 5, 6, 8, 10)

SCALES_BY_NAME: dict[str, tuple[int, ...]] = {
    "minor": SCALE_MINOR,
    "phrygian": SCALE_PHRYGIAN,
    "dorian": SCALE_DORIAN,
    "locrian": SCALE_LOCRIAN,
}


@dataclass(slots=True)
class Step:
    """Single step within a drum track, supporting probability, ratchets, flams, and CC locks."""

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
        if not self.steps:
            return 0
        if self.resync_bars is not None and self.resync_bars > 0:
            cycle = self.resync_bars * 16
            return (global_step % cycle) % len(self.steps)
        return global_step % len(self.steps)

    def resize(self, new_length: int) -> None:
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
class SynthStep:
    """Single step for an external mono/paraphonic hardware synth (MS-5 / Poly D)."""

    notes: tuple[int, ...] = ()
    velocity: int = 100
    probability: float = 1.0
    gate_steps: float = 0.65

    @property
    def active(self) -> bool:
        return len(self.notes) > 0

    def clone(self) -> SynthStep:
        return SynthStep(
            notes=tuple(self.notes),
            velocity=self.velocity,
            probability=self.probability,
            gate_steps=self.gate_steps,
        )


@dataclass(slots=True)
class SynthTrack:
    """Polymetric melodic/bass track targeting an external MIDI synth channel."""

    name: str = "MS-5"
    channel: int = 0
    steps: list[SynthStep] = field(default_factory=list)
    root: int = 36
    scale: tuple[int, ...] = SCALE_PHRYGIAN
    muted: bool = False
    locked: bool = False
    resync_bars: int | None = None

    @property
    def length(self) -> int:
        return len(self.steps)

    def step_index_at(self, global_step: int) -> int:
        if not self.steps:
            return 0
        if self.resync_bars is not None and self.resync_bars > 0:
            cycle = self.resync_bars * 16
            return (global_step % cycle) % len(self.steps)
        return global_step % len(self.steps)

    def resize(self, new_length: int) -> None:
        clamped = max(1, min(64, new_length))
        current = len(self.steps)
        if clamped < current:
            self.steps = self.steps[:clamped]
        elif clamped > current:
            self.steps.extend(SynthStep() for _ in range(clamped - current))

    def transpose(self, semitones: int) -> None:
        self.root = max(24, min(72, self.root + semitones))
        for step in self.steps:
            if step.notes:
                step.notes = tuple(max(24, min(84, n + semitones)) for n in step.notes)

    def clone(self) -> SynthTrack:
        return SynthTrack(
            name=self.name,
            channel=self.channel,
            steps=[s.clone() for s in self.steps],
            root=self.root,
            scale=tuple(self.scale),
            muted=self.muted,
            locked=self.locked,
            resync_bars=self.resync_bars,
        )


@dataclass(slots=True)
class Pattern:
    """Complete musical state of a TR-8S pattern + mono (MS-5) + paraphonic (Poly D) tracks."""

    name: str
    seed: int
    bpm: float = 131.0
    swing: float = 0.52
    density: float = 1.0
    tracks: dict[Instrument, Track] = field(default_factory=dict)
    lfos: list[LfoSpec] = field(default_factory=list)
    synth: SynthTrack | None = None
    poly: SynthTrack | None = None

    def clone(self) -> Pattern:
        return Pattern(
            name=self.name,
            seed=self.seed,
            bpm=self.bpm,
            swing=self.swing,
            density=self.density,
            tracks={inst: tr.clone() for inst, tr in self.tracks.items()},
            lfos=[lfo.clone() for lfo in self.lfos],
            synth=self.synth.clone() if self.synth is not None else None,
            poly=self.poly.clone() if self.poly is not None else None,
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
    vel_range: tuple[int, int] = (76, 104),
    prob: float = 0.85,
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


def _synth_from_map(
    length: int,
    root: int,
    scale: tuple[int, ...],
    hits: dict[int, tuple[int, int, float, float]],
    *,
    channel: int = 0,
    resync_bars: int | None = None,
) -> SynthTrack:
    """Build a mono SynthTrack from `{idx: (offset, velocity, probability, gate_steps)}`."""
    steps = [SynthStep() for _ in range(length)]
    for idx, (offset, vel, prob, gate) in hits.items():
        if 0 <= idx < length:
            note = max(24, min(84, root + offset))
            steps[idx] = SynthStep(
                notes=(note,),
                velocity=vel,
                probability=prob,
                gate_steps=gate,
            )
    return SynthTrack(
        name="MS-5",
        channel=channel,
        steps=steps,
        root=root,
        scale=scale,
        resync_bars=resync_bars,
    )


def build_synth_for_archetype(name: str, *, channel: int = 0) -> SynthTrack:
    """Create a hypnotic, club-ready mono bass/lead riff for each of the 8 live-set tracks."""
    key = name.lower()

    if key == "01_boot":
        # C Phrygian (128 BPM): hypnotic pedal C2 + dark b2 (Db2) tension + C3 octave pop.
        return _synth_from_map(
            32,
            root=36,  # C2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 114, 1.0, 0.70),
                2: (0, 96, 1.0, 0.55),
                3: (12, 108, 1.0, 0.50),
                6: (0, 110, 1.0, 0.65),
                8: (1, 114, 1.0, 1.15),  # slide Db2 -> C2
                10: (0, 108, 1.0, 0.65),
                14: (7, 106, 1.0, 0.75),
                16: (0, 114, 1.0, 0.70),
                18: (0, 96, 1.0, 0.55),
                19: (12, 108, 1.0, 0.50),
                22: (3, 112, 1.0, 0.65),
                24: (1, 114, 1.0, 1.15),
                26: (0, 108, 1.0, 0.60),
                28: (-2, 104, 1.0, 0.60),  # Bb1 pickup
                30: (1, 112, 1.0, 0.85),
            },
            channel=channel,
        )

    if key == "02_drexciya":
        # C Phrygian (131 BPM): classic rolling 16th electro bassline with octave hooks & slides.
        return _synth_from_map(
            32,
            root=36,  # C2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 116, 1.0, 0.65),
                2: (0, 100, 1.0, 0.50),
                3: (12, 112, 1.0, 0.50),
                5: (0, 98, 1.0, 0.50),
                6: (3, 112, 1.0, 0.65),
                8: (0, 106, 1.0, 0.55),
                10: (7, 114, 1.0, 0.65),
                11: (8, 106, 1.0, 1.15),  # slide Ab2 -> G2
                12: (7, 108, 1.0, 0.55),
                14: (3, 110, 1.0, 0.70),
                16: (0, 116, 1.0, 0.65),
                18: (0, 100, 1.0, 0.50),
                19: (12, 112, 1.0, 0.50),
                22: (10, 110, 1.0, 0.65),
                24: (8, 112, 1.0, 1.15),
                26: (7, 114, 1.0, 0.65),
                28: (3, 106, 1.0, 0.55),
                30: (1, 114, 1.0, 0.85),  # dark Phrygian turnaround
            },
            channel=channel,
        )

    if key == "03_broken":
        # G Minor (133 BPM): syncopated UK broken-electro bass locking with displaced snares.
        return _synth_from_map(
            32,
            root=43,  # G2
            scale=SCALE_MINOR,
            hits={
                0: (0, 116, 1.0, 0.80),
                3: (-12, 106, 1.0, 0.60),
                5: (3, 112, 1.0, 0.65),
                8: (5, 114, 1.0, 1.15),  # slide C3 -> Bb2
                10: (3, 108, 1.0, 0.60),
                14: (-2, 112, 1.0, 0.80),  # F2
                16: (0, 116, 1.0, 0.80),
                19: (-12, 106, 1.0, 0.60),
                21: (7, 114, 1.0, 0.65),
                24: (5, 112, 1.0, 0.65),
                26: (3, 110, 1.0, 1.15),
                29: (-5, 112, 1.0, 0.75),  # D2 -> G2
            },
            channel=channel,
        )

    if key == "04_fifteen":
        # D Minor (133 BPM, 20 steps = 5/4): motorik hypnotic 5/4 bassline (Radiohead 15 Step).
        return _synth_from_map(
            20,
            root=38,  # D2
            scale=SCALE_MINOR,
            hits={
                0: (0, 116, 1.0, 0.70),
                2: (0, 98, 1.0, 0.50),
                3: (3, 110, 1.0, 0.65),
                5: (5, 112, 1.0, 0.65),
                8: (0, 114, 1.0, 0.70),
                10: (7, 114, 1.0, 1.15),  # slide A2 -> G2
                12: (5, 108, 1.0, 0.65),
                14: (3, 106, 1.0, 0.55),
                15: (10, 114, 1.0, 0.70),  # C3 hook
                18: (7, 108, 1.0, 0.70),
            },
            channel=channel,
        )

    if key == "05_testbed":
        # A Phrygian (135 BPM): relentless rolling acid-electro club riff (Client_03 peak).
        return _synth_from_map(
            32,
            root=33,  # A1
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 118, 1.0, 0.60),
                2: (12, 108, 1.0, 0.50),
                3: (0, 104, 1.0, 0.50),
                6: (1, 114, 1.0, 1.15),  # Bb1 slide
                8: (0, 112, 1.0, 0.55),
                10: (12, 112, 1.0, 0.50),
                12: (7, 114, 1.0, 0.65),
                14: (3, 110, 1.0, 0.65),
                16: (0, 118, 1.0, 0.60),
                18: (12, 108, 1.0, 0.50),
                19: (13, 114, 1.0, 1.15),  # Bb2 high acid accent
                22: (12, 110, 1.0, 0.55),
                24: (7, 114, 1.0, 0.65),
                26: (8, 112, 1.0, 1.15),  # F2 -> E2
                28: (7, 110, 1.0, 0.55),
                30: (1, 114, 1.0, 0.80),
            },
            channel=channel,
        )

    if key == "06_drukqs":
        # E Phrygian (136 BPM): high-energy braindance/electro hook with crisp octave leaps.
        return _synth_from_map(
            32,
            root=40,  # E2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 118, 1.0, 0.60),
                2: (12, 110, 1.0, 0.45),
                3: (0, 104, 1.0, 0.45),
                5: (1, 114, 1.0, 1.15),  # F2 slide
                7: (3, 108, 1.0, 0.50),
                10: (0, 116, 1.0, 0.60),
                11: (7, 112, 1.0, 0.50),
                14: (10, 114, 1.0, 0.65),
                16: (0, 118, 1.0, 0.60),
                18: (12, 110, 1.0, 0.45),
                21: (13, 112, 1.0, 0.50),
                22: (12, 108, 1.0, 0.50),
                24: (8, 114, 1.0, 1.15),
                26: (7, 114, 1.0, 0.60),
                29: (3, 110, 1.0, 0.55),
                30: (1, 114, 1.0, 0.75),
            },
            channel=channel,
        )

    if key == "07_rupture":
        # E Minor / Phrygian (134 BPM): heavy industrial Death Grips / Autechre low-end stomp.
        return _synth_from_map(
            32,
            root=40,  # E2
            scale=SCALE_LOCRIAN,
            hits={
                0: (-12, 120, 1.0, 0.85),  # E1 massive
                2: (0, 108, 1.0, 0.55),
                6: (-11, 116, 1.0, 1.15),  # F1 -> E1
                10: (-12, 118, 1.0, 0.75),
                12: (-6, 114, 1.0, 0.70),  # Bb1 tritone tension
                14: (-9, 112, 1.0, 0.75),  # G1
                16: (-12, 120, 1.0, 0.85),
                18: (0, 110, 1.0, 0.55),
                20: (1, 114, 1.0, 1.15),  # F2
                24: (-12, 118, 1.0, 0.75),
                26: (-2, 114, 1.0, 0.65),  # D2
                29: (-11, 118, 1.0, 0.85),  # F1 heavy resolve
            },
            channel=channel,
        )

    if key == "08_dissolve":
        # 08_dissolve: C Minor (130 BPM) — deep cinematic closing bassline returning home to C.
        return _synth_from_map(
            32,
            root=36,  # C2
            scale=SCALE_MINOR,
            hits={
                0: (0, 114, 1.0, 1.35),
                6: (7, 108, 1.0, 0.85),
                10: (3, 112, 1.0, 1.15),
                14: (10, 108, 1.0, 0.85),
                16: (0, 114, 1.0, 1.35),
                22: (8, 110, 1.0, 0.90),
                26: (7, 112, 1.0, 1.15),
                30: (3, 108, 1.0, 0.90),
            },
            channel=channel,
        )

    if key == "09_morphology":
        # F Minor (131 BPM): deep sci-fi electro arpeggiated bass.
        return _synth_from_map(
            32,
            root=41,  # F2
            scale=SCALE_MINOR,
            hits={
                0: (0, 114, 1.0, 0.70),
                2: (7, 104, 1.0, 0.55),
                3: (0, 102, 1.0, 0.50),
                6: (3, 110, 1.0, 0.70),
                10: (10, 112, 1.0, 1.15),
                12: (7, 106, 1.0, 0.65),
                16: (0, 114, 1.0, 0.70),
                18: (12, 108, 1.0, 0.50),
                22: (8, 112, 1.0, 0.75),
                26: (7, 110, 1.0, 0.70),
                30: (3, 108, 1.0, 0.80),
            },
            channel=channel,
        )

    if key == "10_autechre":
        # G Locrian (128 BPM): 16-step dark bass anchor under polymetric drums.
        return _synth_from_map(
            16,
            root=43,  # G2
            scale=SCALE_LOCRIAN,
            hits={
                0: (0, 116, 1.0, 0.80),
                3: (1, 108, 1.0, 1.15),
                6: (6, 112, 1.0, 0.70),
                10: (3, 110, 1.0, 0.70),
                12: (-12, 116, 1.0, 0.80),
                14: (8, 108, 1.0, 0.65),
            },
            channel=channel,
        )

    if key == "11_idioteque":
        # Eb Minor (136 BPM): hypnotic 4-chord-root bass pulse (Radiohead Idioteque).
        return _synth_from_map(
            32,
            root=39,  # Eb2
            scale=SCALE_MINOR,
            hits={
                0: (0, 114, 1.0, 0.85),
                4: (0, 104, 1.0, 0.75),
                8: (7, 112, 1.0, 0.85),
                12: (5, 108, 1.0, 0.75),
                16: (3, 114, 1.0, 0.85),
                20: (3, 104, 1.0, 0.75),
                24: (10, 112, 1.0, 0.85),
                28: (7, 110, 1.0, 0.85),
            },
            channel=channel,
        )

    # 12_bogner: A Dorian (124 BPM, 18 steps) — analog-lab minimal bass motif.
    return _synth_from_map(
        18,
        root=45,  # A2
        scale=SCALE_DORIAN,
        hits={
            0: (0, 112, 1.0, 0.65),
            3: (7, 104, 1.0, 0.60),
            6: (-12, 116, 1.0, 0.85),
            9: (2, 106, 1.0, 0.65),
            12: (9, 108, 1.0, 0.70),
            15: (3, 104, 1.0, 0.65),
        },
        channel=channel,
    )


def _poly_from_map(
    length: int,
    root: int,
    scale: tuple[int, ...],
    chords: dict[int, tuple[tuple[int, ...], int, float]],
    *,
    channel: int = 1,
    resync_bars: int | None = None,
) -> SynthTrack:
    """Build a 2-4 voice paraphonic SynthTrack (Poly D) from `{idx: (offsets, vel, gate)}`."""
    steps = [SynthStep() for _ in range(length)]
    for idx, (offsets, vel, gate) in chords.items():
        if 0 <= idx < length:
            notes = tuple(max(36, min(84, root + off)) for off in offsets)
            steps[idx] = SynthStep(notes=notes, velocity=vel, probability=1.0, gate_steps=gate)
    return SynthTrack(
        name="Poly",
        channel=channel,
        steps=steps,
        root=root,
        scale=scale,
        resync_bars=resync_bars,
    )


def build_poly_for_archetype(name: str, *, channel: int = 1) -> SynthTrack:
    """Create mid/high-register paraphonic chord stabs & pads for the Behringer Poly D."""
    key = name.lower()

    if key == "01_boot":
        # C Phrygian (root C4=60): spacious cold pads & Cm/Db stabs above the MS-5 bass.
        return _poly_from_map(
            32,
            root=60,
            scale=SCALE_PHRYGIAN,
            chords={
                0: ((0, 3, 7), 92, 3.5),  # Cm pad
                14: ((1, 5, 8), 88, 1.5),  # Db major dark lift
                16: ((0, 3, 10), 92, 3.5),  # Cm7
                26: ((0, 1, 7), 90, 2.0),  # Phrygian tension cluster
            },
            channel=channel,
        )

    if key == "02_drexciya":
        # C Phrygian: crisp electro chord stabs on syncopated offbeats.
        return _poly_from_map(
            32,
            root=60,
            scale=SCALE_PHRYGIAN,
            chords={
                0: ((0, 3, 7), 96, 1.2),
                6: ((0, 3, 10), 90, 0.75),
                11: ((1, 5, 8), 94, 1.5),
                16: ((0, 3, 7), 96, 1.2),
                22: ((3, 7, 10), 92, 0.75),
                28: ((1, 5, 10), 94, 1.8),
            },
            channel=channel,
        )

    if key == "03_broken":
        # G Minor (root G3=55): syncopated Gm9 / F / Eb stabs locking with broken snare.
        return _poly_from_map(
            32,
            root=55,
            scale=SCALE_MINOR,
            chords={
                0: ((0, 3, 10, 14), 94, 2.0),  # Gm9
                10: ((3, 7, 10), 88, 0.8),
                14: ((-2, 2, 5), 92, 1.5),  # F major
                16: ((0, 3, 7), 94, 2.0),
                24: ((5, 8, 12), 90, 1.2),  # Cm
                29: ((3, 7, 10), 92, 1.5),
            },
            channel=channel,
        )

    if key == "04_fifteen":
        # D Minor (root D4=62, 20 steps = 5/4): hypnotic Radiohead 5/4 chord stabs.
        return _poly_from_map(
            20,
            root=62,
            scale=SCALE_MINOR,
            chords={
                0: ((0, 3, 7), 94, 2.5),  # Dm
                6: ((3, 7, 10), 88, 1.5),  # F
                10: ((5, 9, 12), 92, 2.5),  # G/Am color
                15: ((0, 5, 10), 90, 2.0),  # Dm7sus4
            },
            channel=channel,
        )

    if key == "05_testbed":
        # A Phrygian (root A3=57): cold Client_03 metallic 3-note stabs.
        return _poly_from_map(
            32,
            root=57,
            scale=SCALE_PHRYGIAN,
            chords={
                0: ((0, 7, 12), 96, 1.0),
                6: ((1, 7, 13), 92, 0.75),  # Bb/A tension
                12: ((3, 7, 10), 94, 1.2),
                16: ((0, 3, 7), 96, 1.0),
                22: ((1, 5, 8), 94, 1.2),
                28: ((0, 1, 7), 96, 1.5),
            },
            channel=channel,
        )

    if key == "06_drukqs":
        # E Phrygian (root E4=64): sharp Aphex/braindance stabs with open 4ths/5ths.
        return _poly_from_map(
            32,
            root=64,
            scale=SCALE_PHRYGIAN,
            chords={
                0: ((0, 3, 7), 96, 0.9),
                5: ((1, 5, 8), 92, 0.7),
                10: ((0, 7, 10), 94, 1.2),
                16: ((0, 3, 7), 96, 0.9),
                21: ((3, 7, 12), 92, 0.7),
                26: ((1, 7, 10), 94, 1.4),
            },
            channel=channel,
        )

    if key == "07_rupture":
        # E Locrian (root E3=52): heavy industrial dissonant tritone/b2 stabs.
        return _poly_from_map(
            32,
            root=52,
            scale=SCALE_LOCRIAN,
            chords={
                0: ((0, 6, 12), 100, 2.0),  # tritone power
                10: ((0, 1, 6), 96, 1.5),
                16: ((0, 6, 12), 100, 2.0),
                24: ((1, 6, 10), 98, 2.5),
            },
            channel=channel,
        )

    if key == "08_dissolve":
        # C Minor (root C4=60): wide cinematic closing pads (Cm9 -> Abmaj7 -> Fm9 -> Gm7).
        return _poly_from_map(
            32,
            root=60,
            scale=SCALE_MINOR,
            chords={
                0: ((0, 3, 10, 14), 90, 6.0),  # Cm9
                8: ((-4, 0, 3, 7), 88, 6.0),  # Abmaj7
                16: ((0, 5, 8, 12), 90, 6.0),  # Fm
                24: ((-5, 2, 5, 10), 88, 6.0),  # Gm7
            },
            channel=channel,
        )

    if key == "09_morphology":
        # F Minor (root F3=53): floating sci-fi electro chords.
        return _poly_from_map(
            32,
            root=53,
            scale=SCALE_MINOR,
            chords={
                0: ((0, 3, 7, 10), 92, 3.0),
                10: ((3, 7, 12), 88, 1.5),
                16: ((0, 5, 10), 92, 3.0),
                24: ((8, 12, 15), 90, 2.5),
            },
            channel=channel,
        )

    if key == "10_autechre":
        # G Locrian (root G3=55, 12-step polymetric chords).
        return _poly_from_map(
            12,
            root=55,
            scale=SCALE_LOCRIAN,
            chords={
                0: ((0, 3, 6), 92, 2.0),
                5: ((1, 6, 10), 88, 1.5),
                9: ((0, 5, 8), 90, 1.5),
            },
            channel=channel,
            resync_bars=8,
        )

    if key == "11_idioteque":
        # Eb Minor (root Eb4=63): the iconic 4-chord cold modular progression.
        return _poly_from_map(
            32,
            root=63,
            scale=SCALE_MINOR,
            chords={
                0: ((0, 3, 7), 94, 5.5),
                8: ((0, 5, 7), 92, 5.5),
                16: ((3, 7, 10), 94, 5.5),
                24: ((-2, 3, 7), 92, 5.5),
            },
            channel=channel,
        )

    # 12_bogner: A Dorian (root A3=57, 18 steps) — minimal laboratory dyads/triads.
    return _poly_from_map(
        18,
        root=57,
        scale=SCALE_DORIAN,
        chords={
            0: ((0, 7, 14), 88, 2.5),
            6: ((2, 9, 12), 86, 2.0),
            12: ((3, 7, 10), 88, 2.5),
        },
        channel=channel,
    )


def mutate_synth_track(
    synth: SynthTrack,
    *,
    intensity: float = 0.30,
    regenerate: bool = False,
    seed: int = 1312,
) -> SynthTrack:
    """Mutate or regenerate ONLY the external mono synth track with club-ready motifs."""
    rng = random.Random(seed)
    out = synth.clone()
    length = len(out.steps)
    if length == 0:
        return out

    if regenerate:
        out.steps = [SynthStep() for _ in range(length)]
        out.steps[0] = SynthStep(notes=(out.root,), velocity=116, probability=1.0, gate_steps=0.70)
        if length >= 24:
            out.steps[16] = SynthStep(
                notes=(out.root,), velocity=116, probability=1.0, gate_steps=0.70
            )
        motif = [0, rng.choice(out.scale[1:4]), rng.choice(out.scale[3:])]
        riff_slots = [i for i in range(1, length) if (i % 16) in (2, 3, 6, 8, 10, 11, 14)]
        target_hits = max(6, min(len(riff_slots), round(length * rng.uniform(0.32, 0.44))))
        chosen = sorted(rng.sample(riff_slots, k=target_hits))
        for k, pos in enumerate(chosen):
            if pos % 16 == 3 and rng.random() < 0.6:
                interval = 12
            else:
                interval = motif[k % len(motif)]
                if pos >= 24 and rng.random() < 0.5:
                    interval = rng.choice(out.scale)
            note = max(28, min(72, out.root + interval))
            gate = 1.15 if (pos % 16 in (6, 8, 11, 24) and rng.random() < 0.45) else 0.65
            out.steps[pos] = SynthStep(
                notes=(note,),
                velocity=rng.randint(104, 116),
                probability=1.0,
                gate_steps=gate,
            )
        return out

    anchors = {0} | ({16} if length >= 24 else set())
    edits = max(1, round(intensity * 4))
    for _ in range(edits):
        idx = rng.randint(1, length - 1)
        if idx in anchors:
            continue
        s_step = out.steps[idx]
        if s_step.active:
            action = rng.choice(("pitch", "pitch", "slide", "octave"))
            if action == "slide":
                s_step.gate_steps = 1.15 if s_step.gate_steps < 1.0 else 0.65
            elif action == "octave":
                cur_note = s_step.notes[0]
                shifted = cur_note + 12 if cur_note < out.root + 10 else cur_note - 12
                s_step.notes = (max(28, min(72, shifted)),)
            else:
                interval = rng.choice(out.scale)
                s_step.notes = (max(28, min(72, out.root + interval)),)
            s_step.probability = 1.0
        elif rng.random() < 0.55:
            interval = rng.choice(out.scale)
            s_step.notes = (max(28, min(72, out.root + interval)),)
            s_step.velocity = rng.randint(104, 114)
            s_step.probability = 1.0
            s_step.gate_steps = rng.choice((0.55, 0.65, 0.75, 1.15))

    return out


def mutate_poly_track(
    poly: SynthTrack,
    *,
    intensity: float = 0.30,
    regenerate: bool = False,
    seed: int = 1312,
) -> SynthTrack:
    """Mutate or regenerate ONLY the paraphonic Poly D track within its scale."""
    rng = random.Random(seed)
    out = poly.clone()
    length = len(out.steps)
    if length == 0:
        return out

    def _make_voicing() -> tuple[int, ...]:
        deg = rng.choice(out.scale[:5])
        third = out.scale[(out.scale.index(deg) + 2) % len(out.scale)]
        fifth = out.scale[(out.scale.index(deg) + 4) % len(out.scale)]
        n1 = max(44, min(74, out.root + deg))
        n2 = max(44, min(78, out.root + third + (12 if third < deg else 0)))
        n3 = max(48, min(82, out.root + fifth + (12 if fifth < third else 0)))
        return (n1, n2, n3)

    if regenerate:
        out.steps = [SynthStep() for _ in range(length)]
        out.steps[0] = SynthStep(
            notes=_make_voicing(), velocity=94, probability=1.0, gate_steps=2.5
        )
        slots = [i for i in range(4, length) if (i % 16) in (6, 8, 10, 12, 14, 0)]
        count = max(2, min(len(slots), round(length / 7)))
        for pos in sorted(rng.sample(slots, k=count)):
            out.steps[pos] = SynthStep(
                notes=_make_voicing(),
                velocity=rng.randint(86, 98),
                probability=1.0,
                gate_steps=rng.choice((0.9, 1.5, 2.5, 3.5)),
            )
        return out

    active_indices = [i for i, s in enumerate(out.steps) if s.active]
    if active_indices:
        idx = rng.choice(active_indices)
        out.steps[idx].notes = _make_voicing()
        out.steps[idx].gate_steps = rng.choice((0.8, 1.4, 2.2, 3.0))
    return out


def build_archetype(
    name: str,
    seed: int = 1312,
    *,
    synth_channel: int | None = 0,
    poly_channel: int | None = 1,
) -> Pattern:
    """Create one of the 12 live-set club tracks with MS-5 (mono) and Poly D (paraphonic)."""
    pat = _build_drum_archetype(name, seed=seed)
    if synth_channel is not None:
        pat.synth = build_synth_for_archetype(pat.name, channel=synth_channel)
    if poly_channel is not None:
        pat.poly = build_poly_for_archetype(pat.name, channel=poly_channel)
    return pat


def _build_drum_archetype(name: str, seed: int = 1312) -> Pattern:
    key = name.lower()
    rng = random.Random(seed)

    if key == "01_boot":
        # Opening track (128 BPM, C Phrygian): Ursula Bogner / Morphology hypnotic minimal electro.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (122, 1.0, 1, False),
                6: (112, 0.95, 1, False),
                10: (118, 1.0, 1, False),
                16: (122, 1.0, 1, False),
                22: (112, 0.95, 1, False),
                26: (118, 1.0, 1, False),
                29: (102, 0.8, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (114, 1.0, 1, False),
                12: (116, 1.0, 1, False),
                20: (114, 1.0, 1, False),
                28: (118, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (86 if i % 4 == 0 else 68, 0.95 if i % 2 == 0 else 0.75, 1, False)
                for i in range(32)
                if i not in (14, 30)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (94, 0.9, 1, False), 30: (98, 0.95, 1, False)})
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=3,
            length=7,
            rotation=1,
            rng=rng,
            vel_range=(76, 98),
            prob=0.85,
            tune_range=(50, 88),
        )
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=4,
            length=12,
            rotation=2,
            rng=rng,
            vel_range=(74, 96),
            prob=0.85,
            tune_range=(60, 102),
            decay_range=(12, 26),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=36,
                depth=14,
            ),
            LfoSpec(
                instrument=Instrument.HT,
                param="tune",
                waveform="tri",
                period_steps=24,
                center=72,
                depth=18,
            ),
        ]
        return Pattern(name="01_boot", seed=seed, bpm=128.0, swing=0.51, tracks=tracks, lfos=lfos)

    if key == "02_drexciya":
        # Track 2 (131 BPM, C Phrygian): driving Drexciya electro traction.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                3: (108, 0.9, 1, False),
                10: (122, 1.0, 1, False),
                11: (94, 0.45, 1, False),
                16: (124, 1.0, 1, False),
                19: (108, 0.9, 1, False),
                26: (122, 1.0, 1, False),
                30: (104, 0.75, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (118, 1.0, 1, False),
                12: (120, 1.0, 1, False),
                14: (70, 0.55, 2, False),
                20: (118, 1.0, 1, False),
                28: (122, 1.0, 1, False),
                31: (76, 0.7, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {12: (98, 0.85, 1, False), 28: (104, 0.95, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    92 if i % 4 == 0 else 72,
                    0.95 if i % 2 == 0 else 0.7,
                    2 if i in (15, 31) else 1,
                    False,
                )
                for i in range(32)
                if i not in (6, 14, 22, 30)
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {
                6: (88, 0.65, 1, False),
                14: (102, 0.95, 1, False),
                22: (90, 0.75, 1, False),
                30: (106, 0.95, 1, False),
            },
        )
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=5,
            length=14,
            rotation=3,
            rng=rng,
            vel_range=(82, 108),
            prob=0.85,
            tune_range=(28, 66),
            decay_range=(24, 52),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=11,
            rotation=1,
            rng=rng,
            vel_range=(76, 102),
            prob=0.8,
            ctrl_range=(34, 72),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.LT,
                param="ctrl",
                waveform="saw",
                period_steps=16,
                center=52,
                depth=20,
            ),
            LfoSpec(
                instrument=Instrument.SD,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=46,
                depth=12,
            ),
        ]
        return Pattern(
            name="02_drexciya", seed=seed, bpm=131.0, swing=0.53, tracks=tracks, lfos=lfos
        )

    if key == "03_broken":
        # Track 3 (133 BPM, G Minor): UK broken electro with displaced snares & 6-step ride.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                5: (112, 0.95, 1, False),
                8: (116, 0.9, 1, False),
                14: (114, 0.95, 1, False),
                16: (124, 1.0, 1, False),
                21: (114, 0.95, 1, False),
                24: (118, 0.9, 1, False),
                29: (110, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (118, 1.0, 1, False),
                11: (114, 0.95, 1, False),
                20: (118, 1.0, 1, False),
                27: (116, 0.95, 1, False),
                30: (82, 0.8, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (90, 1.0, 1, False),
                2: (76, 0.9, 1, False),
                3: (64, 0.7, 2, False),
                6: (84, 0.9, 1, False),
                9: (76, 0.8, 1, False),
                12: (88, 0.95, 1, False),
                15: (74, 0.8, 2, False),
                16: (90, 1.0, 1, False),
                18: (78, 0.9, 1, False),
                22: (86, 0.9, 1, False),
                25: (72, 0.75, 3, False),
                28: (88, 0.95, 1, False),
                31: (78, 0.85, 2, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {10: (94, 0.85, 1, False), 26: (98, 0.9, 1, False)})
        tracks[Instrument.RC] = Track(
            instrument=Instrument.RC,
            steps=[
                Step(active=True, velocity=84, probability=0.9),
                Step(),
                Step(active=True, velocity=68, probability=0.75),
                Step(),
                Step(active=True, velocity=78, probability=0.85),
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
            vel_range=(78, 104),
            prob=0.8,
            tune_range=(42, 82),
            ctrl_range=(34, 72),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="ctrl",
                waveform="tri",
                period_steps=24,
                center=54,
                depth=20,
            ),
        ]
        return Pattern(name="03_broken", seed=seed, bpm=133.0, swing=0.53, tracks=tracks, lfos=lfos)

    if key == "04_fifteen":
        # Track 4 (133 BPM, D Minor, 20 steps = 5/4): hypnotic Radiohead 15 Step meter shift.
        tracks = _empty_tracks(20)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                3: (108, 0.9, 1, False),
                8: (120, 1.0, 1, False),
                12: (116, 0.95, 1, False),
                16: (114, 0.9, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (118, 1.0, 1, False),
                10: (112, 0.95, 1, False),
                15: (120, 1.0, 1, False),
                19: (78, 0.75, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {4: (102, 0.95, 1, False), 14: (106, 1.0, 1, False), 18: (88, 0.8, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    92 if i % 5 == 0 else (74 if i % 2 == 0 else 62),
                    0.95 if i % 5 == 0 else 0.8,
                    2 if i == 19 else 1,
                    False,
                )
                for i in range(20)
                if i not in (7, 17)
            },
        )
        _apply_hits(tracks[Instrument.OH], {7: (94, 0.85, 1, False), 17: (98, 0.9, 1, False)})
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=3,
            length=10,
            rotation=2,
            rng=rng,
            vel_range=(82, 106),
            prob=0.85,
            tune_range=(32, 62),
            decay_range=(22, 46),
            resync_bars=5,
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=4,
            length=15,
            rotation=1,
            rng=rng,
            vel_range=(76, 100),
            prob=0.8,
            tune_range=(54, 88),
            resync_bars=5,
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="sine",
                period_steps=20,
                center=34,
                depth=14,
            ),
        ]
        return Pattern(
            name="04_fifteen", seed=seed, bpm=133.0, swing=0.52, tracks=tracks, lfos=lfos
        )

    if key == "05_testbed":
        # Track 5 (135 BPM, A Phrygian): Client_03 surgical industrial peak-time electro.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (125, 1.0, 1, False),
                3: (110, 0.9, 1, False),
                6: (118, 0.95, 1, False),
                10: (124, 1.0, 1, False),
                14: (108, 0.85, 1, False),
                16: (125, 1.0, 1, False),
                19: (112, 0.9, 1, False),
                22: (118, 0.95, 1, False),
                26: (124, 1.0, 1, False),
                29: (110, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (120, 1.0, 1, False),
                12: (122, 1.0, 1, False),
                20: (120, 1.0, 1, False),
                27: (114, 0.9, 1, False),
                28: (122, 1.0, 1, False),
                31: (84, 0.85, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {4: (96, 0.85, 1, False), 12: (106, 1.0, 1, False), 28: (110, 1.0, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    92 if i % 4 == 0 else 72,
                    0.95 if i % 2 == 0 else 0.8,
                    2 if i in (7, 15, 23, 31) else 1,
                    False,
                )
                for i in range(32)
                if i not in (14, 30)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (100, 0.95, 1, False), 30: (104, 0.95, 1, False)})
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=5,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(78, 104),
            prob=0.85,
            tune_range=(58, 100),
            decay_range=(14, 28),
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=4,
            length=9,
            rotation=2,
            rng=rng,
            vel_range=(76, 98),
            prob=0.8,
            tune_range=(52, 86),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HT,
                param="tune",
                waveform="tri",
                period_steps=24,
                center=74,
                depth=20,
            ),
        ]
        return Pattern(
            name="05_testbed", seed=seed, bpm=135.0, swing=0.52, tracks=tracks, lfos=lfos
        )

    if key == "06_drukqs":
        # Track 6 (136 BPM, E Phrygian): peak braindance / Aphex + Bogdan controlled drill-electro.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (125, 1.0, 1, False),
                2: (102, 0.85, 1, False),
                6: (116, 0.95, 1, False),
                10: (122, 1.0, 1, False),
                14: (106, 0.8, 1, False),
                16: (125, 1.0, 1, False),
                19: (112, 0.9, 1, False),
                22: (116, 0.95, 1, False),
                26: (122, 1.0, 1, False),
                29: (108, 0.85, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (118, 1.0, 1, False),
                7: (64, 0.8, 2, False),
                12: (120, 1.0, 1, False),
                15: (76, 0.85, 3, False),
                20: (118, 1.0, 1, False),
                23: (68, 0.8, 3, False),
                28: (122, 1.0, 1, False),
                30: (82, 0.85, 4, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    92 if i % 4 == 0 else 72,
                    0.95 if i % 2 == 0 else 0.8,
                    3 if i in (15, 31) else (2 if i in (7, 23) else 1),
                    False,
                )
                for i in range(32)
                if i not in (10, 26)
            },
        )
        _apply_hits(tracks[Instrument.OH], {10: (96, 0.85, 1, False), 26: (100, 0.9, 1, False)})
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=11,
            rotation=1,
            rng=rng,
            vel_range=(76, 102),
            prob=0.85,
            tune_range=(42, 86),
            decay_range=(12, 26),
        )
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=5,
            length=13,
            rotation=2,
            rng=rng,
            vel_range=(74, 100),
            prob=0.8,
            tune_range=(64, 108),
            decay_range=(10, 22),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HT,
                param="tune",
                waveform="sh",
                period_steps=8,
                center=78,
                depth=22,
            ),
        ]
        return Pattern(name="06_drukqs", seed=seed, bpm=136.0, swing=0.51, tracks=tracks, lfos=lfos)

    if key == "07_rupture":
        # Track 7 (134 BPM, E Minor): Death Grips / Autechre stark industrial tension + polymetry.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                1: (110, 0.85, 1, False),
                6: (120, 1.0, 1, False),
                10: (124, 1.0, 1, False),
                16: (126, 1.0, 1, False),
                20: (118, 0.95, 1, False),
                24: (124, 1.0, 1, False),
                26: (118, 0.95, 1, False),
                29: (120, 0.95, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                12: (124, 1.0, 1, False),
                20: (122, 1.0, 1, False),
                28: (124, 1.0, 1, False),
                30: (96, 0.9, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {4: (110, 1.0, 1, False), 12: (114, 1.0, 1, False), 28: (116, 1.0, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    92 if i % 4 == 0 else 74,
                    0.95 if i % 2 == 0 else 0.8,
                    2 if i in (15, 27) else 1,
                    False,
                )
                for i in range(8, 32)
                if i not in (18, 26)
            },
        )
        _apply_hits(tracks[Instrument.OH], {18: (102, 0.95, 1, False), 26: (104, 0.95, 1, False)})
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=5,
            length=14,
            rotation=2,
            rng=rng,
            vel_range=(88, 112),
            prob=0.85,
            tune_range=(24, 48),
            decay_range=(24, 48),
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=3,
            length=7,
            rotation=1,
            rng=rng,
            vel_range=(82, 104),
            prob=0.85,
            tune_range=(50, 88),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.OH,
                param="decay",
                waveform="saw",
                period_steps=16,
                center=42,
                depth=16,
            ),
        ]
        return Pattern(
            name="07_rupture", seed=seed, bpm=134.0, swing=0.50, tracks=tracks, lfos=lfos
        )

    if key == "08_dissolve":
        # Track 8 (130 BPM, C Minor): Autechre Amber / Morphology deep cinematic closing track.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (122, 1.0, 1, False),
                6: (114, 0.95, 1, False),
                10: (118, 1.0, 1, False),
                16: (122, 1.0, 1, False),
                22: (114, 0.95, 1, False),
                26: (118, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (114, 1.0, 1, False),
                12: (116, 1.0, 1, False),
                20: (114, 1.0, 1, False),
                28: (118, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (84 if i % 4 == 0 else 66, 0.95 if i % 2 == 0 else 0.7, 1, False)
                for i in range(32)
                if i not in (14, 30)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (94, 0.9, 1, False), 30: (98, 0.9, 1, False)})
        tracks[Instrument.RC] = Track(
            instrument=Instrument.RC,
            steps=[
                Step(active=(i in (0, 6, 10)), velocity=76, probability=0.85) for i in range(12)
            ],
            resync_bars=4,
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=5,
            length=15,
            rotation=2,
            rng=rng,
            vel_range=(76, 100),
            prob=0.85,
            tune_range=(40, 78),
            decay_range=(26, 52),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=40,
                depth=18,
            ),
            LfoSpec(
                instrument=Instrument.RC,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=52,
                depth=16,
            ),
        ]
        return Pattern(
            name="08_dissolve", seed=seed, bpm=130.0, swing=0.52, tracks=tracks, lfos=lfos
        )

    if key == "09_morphology":
        # Track 9 (131 BPM, F Minor): Morphology deep sci-fi electro with spacious hats.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (122, 1.0, 1, False),
                6: (114, 0.95, 1, False),
                10: (120, 1.0, 1, False),
                14: (106, 0.8, 1, False),
                16: (122, 1.0, 1, False),
                22: (114, 0.95, 1, False),
                25: (112, 0.9, 1, False),
                29: (104, 0.8, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (116, 1.0, 1, False),
                12: (118, 1.0, 1, False),
                20: (116, 1.0, 1, False),
                28: (120, 1.0, 1, False),
                30: (72, 0.7, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.RS],
            {
                3: (84, 0.85, 1, False),
                9: (88, 0.85, 1, False),
                14: (82, 0.8, 1, False),
                23: (90, 0.85, 1, False),
                30: (92, 0.9, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    88 if i % 4 == 0 else 70,
                    0.95 if i % 2 == 0 else 0.7,
                    2 if i in (15, 31) else 1,
                    False,
                )
                for i in range(32)
                if i not in (4, 14, 20, 30)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (96, 0.9, 1, False), 30: (100, 0.9, 1, False)})
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=4,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(74, 98),
            prob=0.85,
            tune_range=(52, 92),
            decay_range=(18, 38),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HT,
                param="tune",
                waveform="sine",
                period_steps=32,
                center=68,
                depth=18,
            ),
        ]
        return Pattern(
            name="09_morphology", seed=seed, bpm=131.0, swing=0.52, tracks=tracks, lfos=lfos
        )

    if key == "10_autechre":
        # Track 10 (128 BPM, G Locrian): Tri Repetae polymetry (16/14/11/9/7/5) anchored by BD.
        tracks = _empty_tracks(16)
        _apply_hits(
            tracks[Instrument.BD],
            {0: (124, 1.0, 1, False), 6: (114, 0.95, 1, False), 10: (118, 0.95, 1, False)},
        )
        sd_mask = euclidean(3, 14, rotation=4)
        tracks[Instrument.SD] = Track(
            instrument=Instrument.SD,
            steps=[
                Step(active=True, velocity=116 if i == 4 else 90, probability=0.9) if on else Step()
                for i, on in enumerate(sd_mask)
            ],
            resync_bars=8,
        )
        ch_mask = euclidean(7, 11, rotation=0)
        tracks[Instrument.CH] = Track(
            instrument=Instrument.CH,
            steps=[
                Step(
                    active=True,
                    velocity=88 if i % 2 == 0 else 66,
                    probability=0.9,
                    ratchet=2 if i == 10 else 1,
                )
                if on
                else Step()
                for i, on in enumerate(ch_mask)
            ],
            resync_bars=8,
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=9,
            rotation=1,
            rng=rng,
            vel_range=(78, 104),
            prob=0.85,
            tune_range=(40, 82),
            decay_range=(12, 28),
            resync_bars=8,
        )
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=3,
            length=7,
            rotation=2,
            rng=rng,
            vel_range=(72, 98),
            prob=0.85,
            tune_range=(64, 108),
            decay_range=(10, 24),
            resync_bars=8,
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="decay",
                waveform="tri",
                period_steps=20,
                center=26,
                depth=12,
            ),
        ]
        return Pattern(
            name="10_autechre", seed=seed, bpm=128.0, swing=0.50, tracks=tracks, lfos=lfos
        )

    if key == "11_idioteque":
        # Track 11 (136 BPM, Eb Minor): Radiohead Idioteque raw modular pulse + stark clap/snare.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                4: (114, 0.9, 1, False),
                8: (122, 1.0, 1, False),
                12: (116, 0.9, 1, False),
                14: (106, 0.8, 1, False),
                16: (124, 1.0, 1, False),
                20: (114, 0.9, 1, False),
                24: (122, 1.0, 1, False),
                28: (118, 0.95, 1, False),
                31: (104, 0.75, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (116, 1.0, 1, False),
                12: (120, 1.0, 1, False),
                20: (116, 1.0, 1, False),
                28: (122, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (108, 1.0, 1, False),
                12: (112, 1.0, 1, False),
                20: (108, 1.0, 1, False),
                26: (92, 0.8, 1, False),
                28: (114, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (86 if i % 4 == 2 else 66, 0.95 if i % 2 == 0 else 0.7, 1, False)
                for i in range(32)
                if i not in (14, 30)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (94, 0.9, 1, False), 30: (98, 0.9, 1, False)})
        _apply_hits(
            tracks[Instrument.RS],
            {
                2: (84, 0.85, 1, False),
                10: (88, 0.85, 1, False),
                18: (84, 0.85, 1, False),
                26: (90, 0.9, 1, False),
            },
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HC,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=42,
                depth=14,
            ),
        ]
        return Pattern(
            name="11_idioteque", seed=seed, bpm=136.0, swing=0.50, tracks=tracks, lfos=lfos
        )

    if key == "12_bogner":
        # Track 12 (124 BPM, A Dorian, 18 steps): Ursula Bogner analog-lab minimal pulse.
        tracks = _empty_tracks(18)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (120, 1.0, 1, False),
                6: (110, 0.95, 1, False),
                12: (116, 1.0, 1, False),
                15: (102, 0.85, 1, False),
            },
        )
        _apply_hits(tracks[Instrument.SD], {9: (112, 1.0, 1, False), 17: (96, 0.85, 1, False)})
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (78, 0.9, 1, False),
                3: (86, 1.0, 1, False),
                9: (88, 1.0, 1, False),
                12: (76, 0.85, 1, False),
                15: (90, 1.0, 1, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {16: (86, 0.8, 1, False)})
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=5,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(78, 102),
            prob=0.9,
            tune_range=(42, 90),
            decay_range=(12, 26),
            resync_bars=6,
        )
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=4,
            length=9,
            rotation=2,
            rng=rng,
            vel_range=(74, 98),
            prob=0.88,
            tune_range=(68, 110),
            decay_range=(10, 22),
            resync_bars=6,
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="tune",
                waveform="sine",
                period_steps=18,
                center=64,
                depth=22,
            ),
        ]
        return Pattern(name="12_bogner", seed=seed, bpm=124.0, swing=0.50, tracks=tracks, lfos=lfos)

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
    """Return a groove-safe mutated copy of `pattern`, leaving locked tracks untouched."""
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
                    step.velocity = max(64, min(114, step.velocity + rng.randint(-10, 10)))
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
                    step.velocity = max(56, min(108, step.velocity + rng.randint(-12, 12)))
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
                    step.velocity = max(58, min(114, step.velocity + rng.randint(-10, 10)))
                    step.probability = round(
                        max(0.35, min(1.0, step.probability + rng.uniform(-0.15, 0.15))),
                        2,
                    )

    if mutated.synth is not None and not mutated.synth.locked:
        mutated.synth = mutate_synth_track(
            mutated.synth,
            intensity=clamped_intensity,
            regenerate=False,
            seed=new_seed,
        )
    if mutated.poly is not None and not mutated.poly.locked:
        mutated.poly = mutate_poly_track(
            mutated.poly,
            intensity=clamped_intensity,
            regenerate=False,
            seed=new_seed ^ 0x5A5A,
        )

    return mutated
