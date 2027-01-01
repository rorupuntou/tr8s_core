"""Live-set pattern model, 8 cohesive club tracks, hypnotic synth riffs, and mutations."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Literal

from tr8s_core.tr8s_map import Instrument

Waveform = Literal["sine", "tri", "saw", "sh"]
SectionName = Literal["pad", "bass", "pulse", "groove", "peak", "break"]

SECTION_NAMES: tuple[SectionName, ...] = ("pad", "bass", "pulse", "groove", "peak", "break")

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

# Active 16-track Acid live set (cycled by a/A and BeatStep Pad 8, 125 -> 135 BPM).
ARCHETYPE_NAMES: tuple[str, ...] = (
    "01_acid_house",
    "02_acid_jack",
    "03_acid_dark",
    "04_acid_hypno",
    "05_acid_break",
    "06_acid_rave",
    "07_acid_electro",
    "08_acid_sub",
    "09_acid_midnight",
    "10_acid_warehouse",
    "11_acid_tribal",
    "12_acid_303_poly",
    "13_acid_detroit",
    "14_acid_scream",
    "15_acid_broken",
    "16_acid_2027",
)

# Legacy 12-track electro/IDM set (hidden from main cycle, still loadable via `:arch <name>`).
LEGACY_ARCHETYPE_NAMES: tuple[str, ...] = (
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

_ARCHETYPE_ALIASES: dict[str, str] = {
    "00_acid_house": "01_acid_house",
    "00b_acid_jack": "02_acid_jack",
    "00c_acid_dark": "03_acid_dark",
    "00d_acid_electro": "07_acid_electro",
}

# Groove-safe electro step positions (modulo 16) for subtle kick and snare ghost mutations.
_ELECTRO_KICK_SLOTS: tuple[int, ...] = (2, 3, 6, 8, 10, 11, 14)
_ELECTRO_SNARE_GHOST_SLOTS: tuple[int, ...] = (7, 9, 11, 14, 15)
_PHRASE_END_SLOTS: tuple[int, ...] = (7, 14, 15, 23, 30, 31)

# Dissonant / intervallic scales built on minor 2nds (1) and tritones / aug 4ths (6).
SCALE_TRITONE_CELL: tuple[int, ...] = (0, 1, 6, 7, 11)
SCALE_OCTATONIC: tuple[int, ...] = (0, 1, 3, 4, 6, 7, 9, 10)
SCALE_LOCRIAN: tuple[int, ...] = (0, 1, 3, 5, 6, 8, 10)
SCALE_HUNGARIAN: tuple[int, ...] = (0, 2, 3, 6, 7, 8, 11)
SCALE_PHRYGIAN: tuple[int, ...] = (0, 1, 3, 5, 7, 8, 10)
SCALE_MINOR: tuple[int, ...] = (0, 2, 3, 5, 7, 8, 10)
SCALE_DORIAN: tuple[int, ...] = (0, 2, 3, 5, 7, 9, 10)

SCALES_BY_NAME: dict[str, tuple[int, ...]] = {
    "tritone": SCALE_TRITONE_CELL,
    "octatonic": SCALE_OCTATONIC,
    "locrian": SCALE_LOCRIAN,
    "hungarian": SCALE_HUNGARIAN,
    "phrygian": SCALE_PHRYGIAN,
    "minor": SCALE_MINOR,
    "dorian": SCALE_DORIAN,
}

# Signature dissonant 3-voice interval voicings for Poly D (minor 2nds, tritones, open clusters).
_DISSONANT_VOICINGS: tuple[tuple[int, int, int], ...] = (
    (0, 6, 7),  # root + tritone + 5th (semitone rub at top)
    (0, 1, 7),  # root + minor 2nd + 5th
    (0, 6, 13),  # root + tritone + minor 9th (wide dark pad)
    (0, 5, 6),  # root + 4th + aug 4th (tight upper rub)
    (0, 6, 11),  # root + tritone + maj 7th
    (0, 1, 6),  # root + b2 + tritone (pure dread)
    (1, 6, 12),  # b2 + tritone + octave
    (0, 7, 13),  # root + 5th + minor 9th
)


@dataclass(slots=True)
class Step:
    """Single step within a drum track, supporting probability, ratchets, flams, and CC locks."""

    active: bool = False
    velocity: int = 100
    probability: float = 1.0
    ratchet: int = 1
    flam: bool = False
    micro_offset: float = 0.0  # fraction of a 16th-note step (e.g. +0.33, +0.67 for triplets)
    cc_locks: dict[str, int] = field(default_factory=dict)

    def clone(self) -> Step:
        return Step(
            active=self.active,
            velocity=self.velocity,
            probability=self.probability,
            ratchet=self.ratchet,
            flam=self.flam,
            micro_offset=self.micro_offset,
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
    micro_offset: float = 0.0  # fraction of a 16th-note step (+0.33/+0.67 = true triplets/off-grid)

    @property
    def active(self) -> bool:
        return len(self.notes) > 0

    def clone(self) -> SynthStep:
        return SynthStep(
            notes=tuple(self.notes),
            velocity=self.velocity,
            probability=self.probability,
            gate_steps=self.gate_steps,
            micro_offset=self.micro_offset,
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
    """Complete musical state of TR-8S drums + MS-5 (mono) + Poly D (paraphonic) + TD-3 (acid)."""

    name: str
    seed: int
    bpm: float = 131.0
    swing: float = 0.52
    density: float = 1.0
    tracks: dict[Instrument, Track] = field(default_factory=dict)
    lfos: list[LfoSpec] = field(default_factory=list)
    synth: SynthTrack | None = None
    poly: SynthTrack | None = None
    acid: SynthTrack | None = None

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
            acid=self.acid.clone() if self.acid is not None else None,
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
    """Create a dark, intervallic mono MS-5 riff built on minor 2nds (1) and tritones (6)."""
    key = _ARCHETYPE_ALIASES.get(name.lower(), name.lower())

    if key == "01_acid_house":
        # Acid House (126 BPM, C Phrygian): sparse MS-5 sub-anchors leaving space for TD-3 acid.
        return _synth_from_map(
            32,
            root=36,  # C2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 110, 1.0, 1.50),
                10: (1, 102, 1.0, 0.90),
                16: (0, 110, 1.0, 1.50),
                26: (6, 104, 1.0, 1.15),
                30: (-2, 102, 1.0, 0.90),
            },
            channel=channel,
        )

    if key == "02_acid_jack":
        # Acid Jack (127 BPM, C# Phrygian): punchy sub pedal locking with jacking kick.
        return _synth_from_map(
            32,
            root=37,  # C#2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 112, 1.0, 1.15),
                6: (0, 104, 1.0, 0.75),
                14: (1, 106, 1.0, 0.85),
                16: (0, 112, 1.0, 1.15),
                22: (6, 106, 1.0, 0.85),
                28: (7, 104, 1.0, 1.00),
            },
            channel=channel,
        )

    if key == "03_acid_dark":
        # Acid Dark (128 BPM, D Locrian): deep warehouse sub drone + tritone drop.
        return _synth_from_map(
            32,
            root=38,  # D2
            scale=SCALE_LOCRIAN,
            hits={
                0: (0, 114, 1.0, 2.20),
                12: (1, 106, 1.0, 1.40),
                16: (0, 114, 1.0, 2.20),
                26: (6, 110, 1.0, 1.60),
            },
            channel=channel,
        )

    if key in (
        "04_acid_hypno",
        "05_acid_break",
        "06_acid_rave",
        "08_acid_sub",
        "09_acid_midnight",
        "10_acid_warehouse",
        "11_acid_tribal",
        "12_acid_303_poly",
        "13_acid_detroit",
        "14_acid_scream",
        "15_acid_broken",
        "16_acid_2027",
    ):
        spec_map: dict[str, tuple[int, tuple[int, ...]]] = {
            "04_acid_hypno": (41, SCALE_TRITONE_CELL),
            "05_acid_break": (40, SCALE_OCTATONIC),
            "06_acid_rave": (43, SCALE_PHRYGIAN),
            "08_acid_sub": (38, SCALE_HUNGARIAN),
            "09_acid_midnight": (42, SCALE_PHRYGIAN),
            "10_acid_warehouse": (43, SCALE_LOCRIAN),
            "11_acid_tribal": (45, SCALE_TRITONE_CELL),
            "12_acid_303_poly": (37, SCALE_OCTATONIC),
            "13_acid_detroit": (38, SCALE_PHRYGIAN),
            "14_acid_scream": (40, SCALE_LOCRIAN),
            "15_acid_broken": (34, SCALE_OCTATONIC),
            "16_acid_2027": (36, SCALE_TRITONE_CELL),
        }
        r, sc = spec_map[key]
        return _synth_from_map(
            32,
            root=r,
            scale=sc,
            hits={
                0: (0, 112, 1.0, 1.50),
                8: (6, 104, 1.0, 1.00),
                16: (0, 112, 1.0, 1.50),
                24: (1, 106, 1.0, 1.15),
                30: (6, 104, 1.0, 0.90),
            },
            channel=channel,
        )

    if key == "07_acid_electro":
        # Acid Electro (130 BPM, C Octatonic): syncopated electro bass bridging to Drexciya.
        return _synth_from_map(
            32,
            root=36,  # C2
            scale=SCALE_OCTATONIC,
            hits={
                0: (0, 114, 1.0, 1.25),
                6: (6, 108, 1.0, 0.85),
                10: (1, 110, 1.0, 1.15),
                16: (0, 114, 1.0, 1.25),
                22: (7, 106, 1.0, 0.85),
                26: (6, 110, 1.0, 1.15),
                30: (-1, 108, 1.0, 0.90),
            },
            channel=channel,
        )

    if key == "01_boot":
        # Opening track (128 BPM, C tritone cell): slow, deliberate pedal C2 -> Db2 -> F#2.
        return _synth_from_map(
            32,
            root=36,  # C2
            scale=SCALE_TRITONE_CELL,
            hits={
                0: (0, 114, 1.0, 1.40),
                6: (1, 108, 1.0, 1.15),
                8: (0, 110, 1.0, 0.90),
                14: (6, 112, 1.0, 1.25),
                16: (0, 114, 1.0, 1.40),
                22: (6, 110, 1.0, 0.85),
                24: (7, 108, 1.0, 1.15),
                26: (6, 112, 1.0, 0.90),
                30: (-1, 112, 1.0, 1.15),
            },
            channel=channel,
        )

    if key == "02_drexciya":
        # C# Octatonic (131 BPM — +1 semitone shift from 01_boot): rolling electro bass + b2/#4.
        return _synth_from_map(
            32,
            root=37,  # C#2
            scale=SCALE_OCTATONIC,
            hits={
                0: (0, 116, 1.0, 0.65),
                2: (0, 100, 1.0, 0.50),
                3: (1, 112, 1.0, 1.15),
                6: (6, 114, 1.0, 0.70),
                8: (0, 108, 1.0, 0.55),
                10: (7, 112, 1.0, 0.60),
                11: (6, 108, 1.0, 1.15),
                14: (1, 112, 1.0, 0.75),
                16: (0, 116, 1.0, 0.65),
                18: (12, 108, 1.0, 0.50),
                19: (13, 114, 1.0, 1.15),
                22: (6, 112, 1.0, 0.65),
                24: (7, 110, 1.0, 0.60),
                26: (6, 114, 1.0, 1.15),
                30: (-1, 114, 1.0, 0.85),
            },
            channel=channel,
        )

    if key == "03_broken":
        # G Locrian (133 BPM — tritone from C#): syncopated broken bass leaning on b2 & b5.
        return _synth_from_map(
            32,
            root=43,  # G2
            scale=SCALE_LOCRIAN,
            hits={
                0: (0, 116, 1.0, 0.80),
                3: (-12, 106, 1.0, 0.60),
                5: (1, 112, 1.0, 1.15),
                8: (6, 116, 1.0, 0.85),
                11: (5, 108, 1.0, 0.60),
                14: (1, 112, 1.0, 0.80),
                16: (0, 116, 1.0, 0.80),
                19: (-6, 112, 1.0, 0.75),
                21: (1, 112, 1.0, 0.65),
                24: (6, 116, 1.0, 1.15),
                27: (7, 108, 1.0, 0.60),
                29: (-1, 114, 1.0, 0.85),
            },
            channel=channel,
        )

    if key == "04_fifteen":
        # F# Hungarian (133 BPM, 20 steps = 5/4 — -1 semitone from G): #4 + maj7 5/4 tension.
        return _synth_from_map(
            20,
            root=42,  # F#2
            scale=SCALE_HUNGARIAN,
            hits={
                0: (0, 116, 1.0, 0.75),
                3: (6, 112, 1.0, 0.70),
                5: (7, 110, 1.0, 1.15),
                8: (0, 114, 1.0, 0.70),
                10: (11, 114, 1.0, 0.75),
                12: (6, 112, 1.0, 0.70),
                15: (1, 114, 1.0, 1.15),
                18: (-1, 110, 1.0, 0.75),
            },
            channel=channel,
        )

    if key == "05_testbed":
        # F Tritone Cell (135 BPM — -1 semitone from F#): relentless Client_03 acid-dissonance.
        return _synth_from_map(
            32,
            root=41,  # F2
            scale=SCALE_TRITONE_CELL,
            hits={
                0: (0, 118, 1.0, 0.60),
                2: (1, 112, 1.0, 0.50),
                3: (0, 106, 1.0, 0.50),
                6: (6, 116, 1.0, 1.15),
                8: (7, 112, 1.0, 0.55),
                10: (6, 114, 1.0, 0.60),
                12: (1, 112, 1.0, 0.60),
                14: (-1, 114, 1.0, 0.75),
                16: (0, 118, 1.0, 0.60),
                18: (12, 110, 1.0, 0.50),
                19: (13, 116, 1.0, 1.15),
                22: (6, 114, 1.0, 0.65),
                24: (11, 114, 1.0, 0.60),
                26: (6, 114, 1.0, 1.15),
                28: (1, 112, 1.0, 0.55),
                30: (-6, 116, 1.0, 0.85),
            },
            channel=channel,
        )

    if key == "06_drukqs":
        # E Octatonic (136 BPM — -1 semitone from F): erratic Aphex/Bogdan b2 + tritone leaps.
        return _synth_from_map(
            32,
            root=40,  # E2
            scale=SCALE_OCTATONIC,
            hits={
                0: (0, 118, 1.0, 0.60),
                2: (13, 112, 1.0, 0.45),
                3: (0, 104, 1.0, 0.45),
                5: (6, 116, 1.0, 1.15),
                7: (7, 110, 1.0, 0.50),
                10: (1, 116, 1.0, 0.60),
                11: (0, 110, 1.0, 0.50),
                14: (6, 114, 1.0, 0.65),
                16: (0, 118, 1.0, 0.60),
                18: (12, 110, 1.0, 0.45),
                21: (18, 114, 1.0, 0.50),
                22: (12, 108, 1.0, 0.50),
                24: (6, 116, 1.0, 1.15),
                26: (1, 114, 1.0, 0.60),
                29: (-1, 112, 1.0, 0.55),
                30: (6, 116, 1.0, 0.75),
            },
            channel=channel,
        )

    if key == "07_rupture":
        # Bb Locrian (134 BPM — tritone jump from E): brutal Death Grips chromatic stomp.
        return _synth_from_map(
            32,
            root=34,  # Bb1
            scale=SCALE_LOCRIAN,
            hits={
                0: (0, 120, 1.0, 0.85),
                2: (1, 114, 1.0, 0.55),
                6: (6, 118, 1.0, 1.15),
                10: (0, 118, 1.0, 0.75),
                12: (6, 116, 1.0, 0.70),
                14: (1, 116, 1.0, 0.80),
                16: (0, 120, 1.0, 0.85),
                18: (12, 112, 1.0, 0.55),
                20: (13, 116, 1.0, 1.15),
                24: (6, 118, 1.0, 0.75),
                26: (7, 114, 1.0, 0.65),
                29: (1, 118, 1.0, 0.85),
            },
            channel=channel,
        )

    if key == "08_dissolve":
        # C Tritone Cell (130 BPM): haunting closing track suspended on C2, F#2, and B1.
        return _synth_from_map(
            32,
            root=36,  # C2
            scale=SCALE_TRITONE_CELL,
            hits={
                0: (0, 114, 1.0, 1.50),
                6: (6, 112, 1.0, 1.15),
                10: (1, 110, 1.0, 1.15),
                14: (0, 110, 1.0, 0.90),
                16: (0, 114, 1.0, 1.50),
                22: (11, 110, 1.0, 1.15),
                26: (6, 114, 1.0, 1.25),
                30: (-1, 110, 1.0, 1.00),
            },
            channel=channel,
        )

    if key == "09_morphology":
        # F# Locrian (131 BPM — tritone from C): cold sci-fi bass with #4/b2 highlights.
        return _synth_from_map(
            32,
            root=42,  # F#2
            scale=SCALE_LOCRIAN,
            hits={
                0: (0, 114, 1.0, 0.75),
                2: (6, 108, 1.0, 0.55),
                3: (0, 104, 1.0, 0.50),
                6: (1, 112, 1.0, 1.15),
                10: (6, 114, 1.0, 0.75),
                12: (5, 108, 1.0, 0.65),
                16: (0, 114, 1.0, 0.75),
                18: (13, 110, 1.0, 0.55),
                22: (6, 114, 1.0, 0.75),
                26: (1, 112, 1.0, 1.15),
                30: (-1, 110, 1.0, 0.80),
            },
            channel=channel,
        )

    if key == "10_autechre":
        # G Octatonic (128 BPM — +1 semitone): 16-step cold angular bass under polymetry.
        return _synth_from_map(
            16,
            root=43,  # G2
            scale=SCALE_OCTATONIC,
            hits={
                0: (0, 116, 1.0, 0.80),
                3: (1, 110, 1.0, 1.15),
                6: (6, 114, 1.0, 0.75),
                10: (7, 110, 1.0, 0.70),
                12: (-6, 116, 1.0, 0.80),
                14: (1, 110, 1.0, 0.70),
            },
            channel=channel,
        )

    if key == "11_idioteque":
        # C# Tritone Cell (136 BPM — tritone from G): hypnotic 4-point dissonant ostinato.
        return _synth_from_map(
            32,
            root=37,  # C#2
            scale=SCALE_TRITONE_CELL,
            hits={
                0: (0, 114, 1.0, 0.90),
                4: (1, 110, 1.0, 0.80),
                8: (6, 114, 1.0, 0.90),
                12: (7, 110, 1.0, 0.80),
                16: (0, 114, 1.0, 0.90),
                20: (6, 112, 1.0, 0.85),
                24: (11, 114, 1.0, 0.90),
                28: (1, 112, 1.0, 0.90),
            },
            channel=channel,
        )

    # 12_bogner: D Hungarian (124 BPM, 18 steps — +1 semitone): lab tritone/semitone motif.
    return _synth_from_map(
        18,
        root=38,  # D2
        scale=SCALE_HUNGARIAN,
        hits={
            0: (0, 112, 1.0, 0.75),
            3: (6, 108, 1.0, 0.65),
            6: (7, 114, 1.0, 0.85),
            9: (1, 108, 1.0, 0.70),
            12: (11, 110, 1.0, 0.75),
            15: (6, 108, 1.0, 0.70),
        },
        channel=channel,
    )


def _poly_from_map(
    length: int,
    root: int,
    scale: tuple[int, ...],
    chords: dict[int, tuple[tuple[int, ...], int, float, float]],
    *,
    channel: int = 2,
    resync_bars: int | None = None,
) -> SynthTrack:
    """Build a 2-4 voice paraphonic SynthTrack from `{idx: (offsets, vel, gate, micro_offset)}`."""
    steps = [SynthStep() for _ in range(length)]
    for idx, (offsets, vel, gate, offset_frac) in chords.items():
        if 0 <= idx < length:
            notes = tuple(max(36, min(84, root + off)) for off in offsets)
            steps[idx] = SynthStep(
                notes=notes,
                velocity=vel,
                probability=1.0,
                gate_steps=gate,
                micro_offset=offset_frac,
            )
    return SynthTrack(
        name="Poly",
        channel=channel,
        steps=steps,
        root=root,
        scale=scale,
        resync_bars=resync_bars,
    )


def build_poly_for_archetype(name: str, *, channel: int = 14) -> SynthTrack:
    """Create dark dissonant voicings & rhythmic house/acid stabs for Poly D."""
    key = _ARCHETYPE_ALIASES.get(name.lower(), name.lower())

    if key == "01_acid_house":
        # Acid House (C3=48, 32 steps): crisp sparse off-beat dark house stabs.
        return _poly_from_map(
            32,
            root=48,
            scale=SCALE_PHRYGIAN,
            chords={
                0: ((0, 6, 13), 90, 2.2, 0.00),
                10: ((0, 1, 7), 86, 1.6, 0.00),
                16: ((0, 7, 13), 90, 2.2, 0.00),
                26: ((0, 5, 6), 88, 1.8, 0.00),
            },
            channel=channel,
        )

    if key == "02_acid_jack":
        # Acid Jack (C#3=49, 32 steps): punchy syncopated Chicago house stabs.
        return _poly_from_map(
            32,
            root=49,
            scale=SCALE_PHRYGIAN,
            chords={
                0: ((0, 6, 11), 94, 1.5, 0.00),
                3: ((0, 1, 7), 90, 1.0, 0.00),
                10: ((0, 6, 13), 92, 1.8, 0.00),
                14: ((0, 5, 6), 88, 1.2, 0.00),
                16: ((0, 6, 11), 94, 1.5, 0.00),
                22: ((1, 6, 12), 92, 1.6, 0.00),
                27: ((0, 7, 13), 90, 1.4, 0.00),
            },
            channel=channel,
        )

    if key == "03_acid_dark":
        # Acid Dark (D3=50, 32 steps): cavernous warehouse tritone slabs.
        return _poly_from_map(
            32,
            root=50,
            scale=SCALE_LOCRIAN,
            chords={
                0: ((0, 6, 12), 94, 5.0, 0.00),
                12: ((0, 1, 6), 90, 3.5, 0.00),
                16: ((0, 5, 6), 94, 5.0, 0.00),
                26: ((1, 6, 11), 90, 3.5, 0.00),
            },
            channel=channel,
        )

    if key == "04_acid_hypno":
        # Acid Hypno (F3=53, 32 steps): hypnotic minimal dub-techno chord pulses.
        return _poly_from_map(
            32,
            root=53,
            scale=SCALE_TRITONE_CELL,
            chords={
                0: ((0, 6, 7), 90, 1.2, 0.00),
                6: ((0, 1, 6), 88, 1.2, 0.00),
                14: ((0, 6, 13), 92, 1.8, 0.00),
                22: ((1, 6, 12), 88, 1.2, 0.00),
                28: ((0, 5, 6), 90, 1.6, 0.00),
            },
            channel=channel,
        )

    if key == "05_acid_break":
        # Acid Break (E3=52, 32 steps): broken-beat rave stab chords.
        return _poly_from_map(
            32,
            root=52,
            scale=SCALE_OCTATONIC,
            chords={
                0: ((0, 6, 11), 94, 1.8, 0.00),
                7: ((0, 1, 7), 90, 1.2, 0.00),
                11: ((0, 6, 13), 92, 2.0, 0.00),
                18: ((1, 6, 12), 92, 1.6, 0.00),
                26: ((0, 5, 6), 94, 2.2, 0.00),
            },
            channel=channel,
        )

    if key == "06_acid_rave":
        # Acid Rave (G2=43 -> root=55 with lower -12 voicings, 32 steps): raw rave stabs.
        return _poly_from_map(
            32,
            root=55,
            scale=SCALE_PHRYGIAN,
            chords={
                0: ((-12, -6, 1), 96, 1.4, 0.00),
                4: ((-12, -11, -5), 92, 1.2, 0.00),
                10: ((-12, -6, -1), 94, 1.6, 0.00),
                16: ((-12, -6, 1), 96, 1.4, 0.00),
                22: ((-11, -6, 0), 94, 1.6, 0.00),
                28: ((-12, -7, -6), 92, 1.8, 0.00),
            },
            channel=channel,
        )

    if key == "07_acid_electro":
        # Acid Electro (C3=48, 32 steps): sharp offbeat electro chord bursts.
        return _poly_from_map(
            32,
            root=48,
            scale=SCALE_OCTATONIC,
            chords={
                0: ((0, 6, 7), 94, 2.0, 0.00),
                6: ((0, 1, 6), 90, 1.4, 0.00),
                11: ((0, 6, 13), 92, 2.2, 0.00),
                16: ((1, 6, 12), 94, 2.0, 0.00),
                22: ((0, 5, 6), 90, 1.6, 0.00),
                26: ((0, 6, 11), 92, 2.4, 0.00),
            },
            channel=channel,
        )

    if key == "08_acid_sub":
        # Acid Sub (D3=50, 32 steps): deep moody afterhours pads.
        return _poly_from_map(
            32,
            root=50,
            scale=SCALE_HUNGARIAN,
            chords={
                0: ((0, 6, 13), 90, 5.5, 0.00),
                14: ((0, 5, 6), 88, 4.5, 0.00),
                24: ((0, 6, 11), 90, 5.5, 0.00),
            },
            channel=channel,
        )

    if key in (
        "09_acid_midnight",
        "10_acid_warehouse",
        "11_acid_tribal",
        "12_acid_303_poly",
        "13_acid_detroit",
        "14_acid_scream",
        "15_acid_broken",
        "16_acid_2027",
    ):
        poly_specs: dict[
            str,
            tuple[int, tuple[int, ...], dict[int, tuple[tuple[int, ...], int, float, float]]],
        ] = {
            "09_acid_midnight": (
                54,
                SCALE_PHRYGIAN,
                {
                    0: ((0, 6, 13), 92, 3.2, 0.00),
                    10: ((0, 1, 7), 88, 2.0, 0.00),
                    16: ((0, 6, 11), 92, 3.2, 0.00),
                    26: ((1, 6, 12), 90, 2.4, 0.00),
                },
            ),
            "10_acid_warehouse": (
                55,
                SCALE_LOCRIAN,
                {
                    0: ((-12, -6, 1), 94, 4.2, 0.00),
                    12: ((-12, -11, -5), 90, 2.5, 0.00),
                    16: ((-12, -6, -1), 94, 4.2, 0.00),
                    28: ((-11, -6, 0), 92, 2.5, 0.00),
                },
            ),
            "11_acid_tribal": (
                57,
                SCALE_TRITONE_CELL,
                {
                    0: ((-12, -6, -5), 92, 1.4, 0.00),
                    6: ((-12, -11, -6), 90, 1.2, 0.00),
                    14: ((-12, -6, 1), 92, 1.8, 0.00),
                    22: ((-12, -5, 1), 90, 1.4, 0.00),
                    27: ((-11, -6, -1), 92, 1.6, 0.00),
                },
            ),
            "12_acid_303_poly": (
                49,
                SCALE_OCTATONIC,
                {
                    0: ((0, 6, 7), 92, 2.0, 0.00),
                    9: ((0, 1, 6), 88, 1.8, 0.00),
                    18: ((0, 6, 13), 92, 2.4, 0.00),
                    27: ((0, 5, 6), 90, 2.0, 0.00),
                },
            ),
            "13_acid_detroit": (
                50,
                SCALE_PHRYGIAN,
                {
                    0: ((0, 6, 11), 94, 1.8, 0.00),
                    6: ((0, 1, 7), 90, 1.4, 0.00),
                    12: ((0, 6, 13), 92, 2.2, 0.00),
                    18: ((1, 6, 12), 92, 1.8, 0.00),
                    26: ((0, 7, 13), 94, 2.4, 0.00),
                },
            ),
            "14_acid_scream": (
                52,
                SCALE_LOCRIAN,
                {
                    0: ((0, 6, 12), 96, 1.5, 0.00),
                    4: ((0, 1, 6), 92, 1.2, 0.00),
                    10: ((0, 6, 13), 96, 1.6, 0.00),
                    16: ((0, 6, 12), 96, 1.5, 0.00),
                    22: ((1, 6, 11), 94, 1.6, 0.00),
                    28: ((0, 5, 6), 94, 1.8, 0.00),
                },
            ),
            "15_acid_broken": (
                46,
                SCALE_OCTATONIC,
                {
                    0: ((0, 6, 13), 94, 2.4, 0.00),
                    7: ((0, 1, 7), 90, 1.6, 0.00),
                    16: ((0, 6, 11), 94, 2.4, 0.00),
                    23: ((1, 6, 12), 92, 2.0, 0.00),
                },
            ),
            "16_acid_2027": (
                48,
                SCALE_TRITONE_CELL,
                {
                    0: ((0, 6, 13), 96, 2.2, 0.00),
                    6: ((0, 1, 7), 92, 1.4, 0.00),
                    10: ((0, 6, 11), 94, 2.2, 0.00),
                    16: ((0, 7, 13), 96, 2.2, 0.00),
                    22: ((1, 6, 12), 94, 1.6, 0.00),
                    26: ((0, 6, 13), 96, 2.8, 0.00),
                },
            ),
        }
        p_root, p_scale, p_chords = poly_specs[key]
        return _poly_from_map(32, root=p_root, scale=p_scale, chords=p_chords, channel=channel)

    if key == "01_boot":
        # C Tritone Cell (C3=48), 64 steps (4 bars): half-note triplets (0 -> 5.33 -> 10.67).
        return _poly_from_map(
            64,
            root=48,  # C3 (1 octave lower, warm dark register)
            scale=SCALE_TRITONE_CELL,
            chords={
                # Bar 1: true half-note triplet (3 chords across full 16-step bar)
                0: ((0, 6, 13), 94, 4.8, 0.00),
                5: ((0, 1, 7), 90, 4.8, 0.33),  # 16/3 = 5.33
                10: ((0, 6, 11), 92, 5.2, 0.67),  # 32/3 = 10.67
                # Bar 2: breath + two dragged off-grid suspensions
                18: ((1, 6, 12), 90, 6.2, 0.33),
                26: ((0, 5, 6), 92, 5.6, 0.25),
                # Bar 3: second half-note triplet with higher inversion
                32: ((0, 7, 13), 94, 4.8, 0.00),
                37: ((0, 6, 7), 90, 4.8, 0.33),
                42: ((1, 6, 11), 92, 5.4, 0.67),
                # Bar 4: wide cinematic hold + late pickup into bar 1
                50: ((0, 6, 13), 92, 7.5, 0.25),
                59: ((0, 1, 6), 90, 4.2, 0.33),
            },
            channel=channel,
        )

    if key == "02_drexciya":
        # C# Octatonic (C#3=49), 64 steps: half-note-triplet electro stabs & evolving bars 1-4.
        return _poly_from_map(
            64,
            root=49,
            scale=SCALE_OCTATONIC,
            chords={
                0: ((0, 6, 7), 94, 3.6, 0.00),
                5: ((0, 1, 6), 90, 3.6, 0.33),
                10: ((1, 6, 12), 92, 4.2, 0.67),
                19: ((0, 6, 13), 94, 4.8, 0.25),
                26: ((0, 5, 6), 92, 4.5, 0.33),
                32: ((0, 6, 11), 94, 3.6, 0.00),
                37: ((0, 1, 7), 92, 3.6, 0.33),
                42: ((0, 6, 7), 94, 4.4, 0.67),
                51: ((1, 6, 12), 92, 5.5, 0.25),
                58: ((0, 6, 13), 94, 4.8, 0.67),
            },
            channel=channel,
        )

    if key == "03_broken":
        # G Locrian (G2=43 -> G3=55? Keep warm mid-low D#3/G3=50..55 -> use G2+7 or G3=50):
        # G2+12 = 55 can get bright on +13, so root=43+7? Better root=50 (D3) or 47 (B2)?
        # Keep true G root at G3=55 with tighter/lower voicings (negative offsets -> G2..D4).
        return _poly_from_map(
            64,
            root=55,
            scale=SCALE_LOCRIAN,
            chords={
                0: ((-12, -6, 1), 94, 4.6, 0.20),  # G2 + Db3 + Ab3
                5: ((-12, -11, -5), 90, 4.6, 0.33),
                11: ((-12, -6, -1), 92, 4.8, 0.25),
                18: ((-11, -6, 0), 92, 5.8, 0.67),
                26: ((-12, -7, -6), 92, 5.0, 0.33),
                32: ((-12, -6, 1), 94, 4.8, 0.00),
                37: ((-12, -5, 1), 90, 4.8, 0.33),
                42: ((-11, -6, -1), 92, 5.2, 0.67),
                51: ((-12, -6, 0), 94, 6.4, 0.25),
            },
            channel=channel,
        )

    if key == "04_fifteen":
        # F# Hungarian (F#3=54, 40 steps = two 5/4 bars): slow evolving 5/4 dissonant pads.
        return _poly_from_map(
            40,
            root=54,
            scale=SCALE_HUNGARIAN,
            chords={
                0: ((0, 6, 7), 94, 5.5, 0.15),
                7: ((0, 6, 11), 90, 5.0, 0.33),
                13: ((0, 1, 6), 92, 5.5, 0.67),
                20: ((0, 6, 13), 94, 6.0, 0.15),
                27: ((0, 5, 6), 90, 5.0, 0.33),
                34: ((1, 6, 12), 92, 5.2, 0.25),
            },
            channel=channel,
        )

    if key == "05_testbed":
        # F Tritone Cell (F3=53), 64 steps: slow industrial half-note-triplet swells.
        return _poly_from_map(
            64,
            root=53,
            scale=SCALE_TRITONE_CELL,
            chords={
                0: ((0, 6, 7), 96, 4.2, 0.00),
                5: ((0, 1, 6), 92, 4.2, 0.33),
                10: ((0, 6, 11), 94, 4.6, 0.67),
                19: ((1, 6, 12), 94, 5.4, 0.25),
                27: ((0, 5, 6), 92, 4.4, 0.33),
                32: ((0, 6, 13), 96, 4.2, 0.00),
                37: ((0, 1, 7), 92, 4.2, 0.33),
                42: ((0, 6, 7), 94, 4.8, 0.67),
                50: ((0, 6, 11), 96, 6.8, 0.25),
            },
            channel=channel,
        )

    if key == "06_drukqs":
        # E Octatonic (E3=52), 64 steps: dark half-note-triplet counterpoint under fast drums.
        return _poly_from_map(
            64,
            root=52,
            scale=SCALE_OCTATONIC,
            chords={
                0: ((0, 1, 7), 94, 4.0, 0.00),
                5: ((0, 6, 7), 92, 4.0, 0.33),
                10: ((0, 6, 13), 94, 4.6, 0.67),
                18: ((0, 5, 6), 92, 5.0, 0.25),
                26: ((1, 6, 12), 94, 4.6, 0.33),
                32: ((0, 6, 11), 94, 4.0, 0.00),
                37: ((0, 1, 6), 92, 4.0, 0.33),
                42: ((0, 7, 13), 94, 4.8, 0.67),
                52: ((0, 6, 7), 94, 6.2, 0.25),
            },
            channel=channel,
        )

    if key == "07_rupture":
        # Bb Locrian (Bb2=46), 64 steps: heavy low-mid industrial tritone slabs.
        return _poly_from_map(
            64,
            root=46,
            scale=SCALE_LOCRIAN,
            chords={
                0: ((0, 6, 12), 98, 5.2, 0.15),
                6: ((0, 1, 6), 94, 4.8, 0.33),
                16: ((0, 6, 7), 98, 5.2, 0.00),
                21: ((1, 6, 13), 94, 4.8, 0.33),
                26: ((0, 5, 6), 96, 5.2, 0.67),
                36: ((0, 6, 12), 98, 6.4, 0.25),
                48: ((0, 1, 6), 96, 6.0, 0.15),
                56: ((0, 6, 11), 98, 6.5, 0.33),
            },
            channel=channel,
        )

    if key == "08_dissolve":
        # C Tritone Cell (C3=48), 64 steps: ultra-slow cinematic closing pads.
        return _poly_from_map(
            64,
            root=48,
            scale=SCALE_TRITONE_CELL,
            chords={
                0: ((0, 6, 13), 92, 7.5, 0.15),
                10: ((0, 6, 11), 90, 7.5, 0.67),
                21: ((0, 1, 7), 92, 7.5, 0.33),
                32: ((1, 6, 12), 90, 7.5, 0.15),
                42: ((0, 5, 6), 92, 7.5, 0.67),
                53: ((0, 6, 13), 92, 8.0, 0.33),
            },
            channel=channel,
        )

    if key == "09_morphology":
        # F# Locrian (F#3=54), 64 steps: slow sci-fi half-note-triplet pads.
        return _poly_from_map(
            64,
            root=54,
            scale=SCALE_LOCRIAN,
            chords={
                0: ((0, 6, 13), 92, 4.8, 0.00),
                5: ((0, 1, 6), 90, 4.8, 0.33),
                10: ((0, 6, 7), 92, 5.4, 0.67),
                20: ((0, 6, 11), 90, 6.2, 0.25),
                32: ((0, 5, 6), 92, 4.8, 0.00),
                37: ((1, 6, 12), 90, 4.8, 0.33),
                42: ((0, 7, 13), 92, 5.6, 0.67),
                52: ((0, 6, 13), 92, 7.0, 0.25),
            },
            channel=channel,
        )

    if key == "10_autechre":
        # G Octatonic (G2=43 -> root=55 with -12..+1 warm voicings), 24-step polymetric clusters.
        return _poly_from_map(
            24,
            root=55,
            scale=SCALE_OCTATONIC,
            chords={
                0: ((-12, -11, -6), 92, 4.6, 0.15),
                7: ((-12, -6, -5), 90, 4.4, 0.33),
                14: ((-12, -7, -6), 92, 5.0, 0.67),
            },
            channel=channel,
            resync_bars=8,
        )

    if key == "11_idioteque":
        # C# Tritone Cell (C#3=49), 64 steps: slow dragged 4-bar dissonant slabs.
        return _poly_from_map(
            64,
            root=49,
            scale=SCALE_TRITONE_CELL,
            chords={
                0: ((0, 6, 7), 94, 7.0, 0.20),
                10: ((0, 1, 7), 92, 6.5, 0.67),
                21: ((0, 6, 13), 94, 7.0, 0.33),
                32: ((0, 6, 11), 92, 7.0, 0.20),
                42: ((1, 6, 12), 94, 6.5, 0.67),
                53: ((0, 5, 6), 92, 7.0, 0.33),
            },
            channel=channel,
        )

    # 12_bogner: D Hungarian (D3=50), 36 steps (two 18-step cycles) — slow lab clusters.
    return _poly_from_map(
        36,
        root=50,
        scale=SCALE_HUNGARIAN,
        chords={
            0: ((0, 6, 13), 90, 5.0, 0.15),
            6: ((0, 5, 6), 88, 5.0, 0.33),
            12: ((0, 6, 11), 90, 5.5, 0.67),
            18: ((0, 1, 7), 90, 5.0, 0.15),
            24: ((1, 6, 12), 88, 5.0, 0.33),
            30: ((0, 6, 7), 90, 5.5, 0.67),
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
    """Mutate or regenerate ONLY the mono MS-5 track with syncopation, triplets & b2/#4."""
    rng = random.Random(seed)
    out = synth.clone()
    length = len(out.steps)
    if length == 0:
        return out

    dissonant_pool = tuple(sorted(set(out.scale) | {0, 1, 6, -1}))
    triplet_offsets = (0.0, 0.0, 0.25, 0.33, 0.67)

    if regenerate:
        out.steps = [SynthStep() for _ in range(length)]
        out.steps[0] = SynthStep(notes=(out.root,), velocity=116, probability=1.0, gate_steps=0.75)
        if length >= 24:
            out.steps[16] = SynthStep(
                notes=(out.root,), velocity=116, probability=1.0, gate_steps=0.75
            )
        motif = [0, 1, 6, rng.choice(dissonant_pool)]
        riff_slots = [i for i in range(1, length) if (i % 16) in (2, 3, 5, 6, 8, 10, 11, 13, 14)]
        target_hits = max(6, min(len(riff_slots), round(length * rng.uniform(0.32, 0.44))))
        chosen = sorted(rng.sample(riff_slots, k=target_hits))
        for k, pos in enumerate(chosen):
            if pos % 16 == 3 and rng.random() < 0.5:
                interval = 13
            else:
                interval = motif[k % len(motif)]
                if pos >= 24 and rng.random() < 0.5:
                    interval = rng.choice((-1, 1, 6, 7))
            note = max(28, min(72, out.root + interval))
            gate = 1.15 if (pos % 16 in (6, 8, 11, 24) and rng.random() < 0.45) else 0.70
            micro = rng.choice(triplet_offsets)
            out.steps[pos] = SynthStep(
                notes=(note,),
                velocity=rng.randint(104, 116),
                probability=1.0,
                gate_steps=gate,
                micro_offset=micro,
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
            action = rng.choice(("pitch", "slide", "tritone", "triplet"))
            if action == "slide":
                s_step.gate_steps = 1.15 if s_step.gate_steps < 1.0 else 0.70
            elif action == "triplet":
                s_step.micro_offset = rng.choice((0.0, 0.25, 0.33, 0.67))
            elif action == "tritone":
                s_step.notes = (max(28, min(72, out.root + rng.choice((1, 6, 13, -1)))),)
            else:
                interval = rng.choice(dissonant_pool)
                s_step.notes = (max(28, min(72, out.root + interval)),)
            s_step.probability = 1.0
        elif rng.random() < 0.55:
            interval = rng.choice(dissonant_pool)
            s_step.notes = (max(28, min(72, out.root + interval)),)
            s_step.velocity = rng.randint(104, 114)
            s_step.probability = 1.0
            s_step.gate_steps = rng.choice((0.60, 0.75, 1.15))
            s_step.micro_offset = rng.choice(triplet_offsets)

    return out


def mutate_poly_track(
    poly: SynthTrack,
    *,
    intensity: float = 0.30,
    regenerate: bool = False,
    seed: int = 1312,
) -> SynthTrack:
    """Mutate or regenerate ONLY the Poly D track with distinct rhythmic & harmonic styles."""
    rng = random.Random(seed)
    out = poly.clone()
    length = len(out.steps)
    if length == 0:
        return out

    def _make_dissonant_voicing(octave_shift: int = 0) -> tuple[int, ...]:
        shape = rng.choice(_DISSONANT_VOICINGS)
        shift = rng.choice((0, 0, 1, 6, -1, 7))
        base_root = min(54, out.root) + octave_shift
        return tuple(max(36, min(72, base_root + shift + off)) for off in shape)

    if regenerate:
        out.steps = [SynthStep() for _ in range(length)]
        style = rng.choice(("house_stabs", "offbeat_pulse", "triplet_swell", "dark_pad"))
        if style == "house_stabs":
            # Punchy syncopated house/electro chord stabs (short gates, high rhythmic motion).
            bar_slots = (0, 3, 6, 10, 14)
            for bar_start in range(0, length, 16):
                picked = rng.sample(bar_slots, k=rng.randint(3, 4))
                for rel in sorted(picked):
                    pos = bar_start + rel
                    if pos < length:
                        out.steps[pos] = SynthStep(
                            notes=_make_dissonant_voicing(),
                            velocity=rng.randint(90, 98),
                            probability=1.0,
                            gate_steps=rng.choice((1.0, 1.5, 2.2)),
                            micro_offset=rng.choice((0.0, 0.0, 0.25)),
                        )
        elif style == "offbeat_pulse":
            # Driving offbeat stabs with occasional octave lift.
            for pos in range(2, length, 4):
                if rng.random() < 0.72:
                    oct_lift = 12 if rng.random() < 0.22 else 0
                    out.steps[pos] = SynthStep(
                        notes=_make_dissonant_voicing(oct_lift),
                        velocity=rng.randint(88, 96),
                        probability=1.0,
                        gate_steps=rng.choice((1.2, 1.8, 2.5)),
                        micro_offset=0.0,
                    )
        elif style == "triplet_swell":
            # Half-note-triplet dissonant swells across bars.
            for bar_start in range(0, length, 16):
                for rel, micro in ((0, 0.0), (5, 0.33), (10, 0.67)):
                    pos = bar_start + rel
                    if pos < length and rng.random() < 0.8:
                        out.steps[pos] = SynthStep(
                            notes=_make_dissonant_voicing(),
                            velocity=rng.randint(88, 95),
                            probability=1.0,
                            gate_steps=rng.choice((3.8, 4.6, 5.2)),
                            micro_offset=micro,
                        )
        else:
            # Dark cavernous long pads (2 hits per bar max).
            for bar_start in range(0, length, 16):
                pos = bar_start + rng.choice((0, 2, 4))
                if pos < length:
                    out.steps[pos] = SynthStep(
                        notes=_make_dissonant_voicing(),
                        velocity=92,
                        probability=1.0,
                        gate_steps=rng.choice((6.5, 7.5)),
                        micro_offset=rng.choice((0.0, 0.25)),
                    )
        if not any(s.active for s in out.steps):
            out.steps[0] = SynthStep(
                notes=_make_dissonant_voicing(),
                velocity=94,
                probability=1.0,
                gate_steps=3.5,
            )
        return out

    # Noticeable live mutation: rewrite 3..5 steps (re-voice, shift rhythm, toggle stabs).
    active_indices = [i for i, s in enumerate(out.steps) if s.active]
    edits = max(3, round(intensity * 10))
    for _ in range(edits):
        if active_indices and rng.random() < 0.65:
            idx = rng.choice(active_indices)
            action = rng.choice(("revoice", "gate", "move"))
            if action == "revoice":
                out.steps[idx].notes = _make_dissonant_voicing()
            elif action == "gate":
                out.steps[idx].gate_steps = rng.choice((1.2, 2.0, 3.6, 5.2, 6.8))
            elif len(active_indices) > 2:
                dst = rng.randint(0, length - 1)
                if not out.steps[dst].active:
                    out.steps[dst] = out.steps[idx].clone()
                    out.steps[dst].micro_offset = rng.choice((0.0, 0.25, 0.33))
                    out.steps[idx] = SynthStep()
                    active_indices.remove(idx)
                    active_indices.append(dst)
        else:
            dst = rng.randint(0, length - 1)
            if not out.steps[dst].active:
                out.steps[dst] = SynthStep(
                    notes=_make_dissonant_voicing(),
                    velocity=rng.randint(88, 96),
                    probability=1.0,
                    gate_steps=rng.choice((1.4, 2.4, 4.2)),
                    micro_offset=rng.choice((0.0, 0.25, 0.33)),
                )
                active_indices.append(dst)
    return out


def _acid_from_map(
    length: int,
    root: int,
    scale: tuple[int, ...],
    hits: dict[int, tuple[int, int, float, float]],
    *,
    channel: int = 1,
    resync_bars: int | None = None,
) -> SynthTrack:
    """Build a Behringer TD-3 303 acid track (`vel >= 100` = Accent, `gate > 1.0` = Slide)."""
    steps = [SynthStep() for _ in range(length)]
    for idx, (offset, vel, prob, gate) in hits.items():
        if 0 <= idx < length:
            note = max(24, min(72, root + offset))
            steps[idx] = SynthStep(
                notes=(note,),
                velocity=vel,
                probability=prob,
                gate_steps=gate,
            )
    return SynthTrack(
        name="TD-3",
        channel=channel,
        steps=steps,
        root=root,
        scale=scale,
        resync_bars=resync_bars,
    )


def build_acid_for_archetype(name: str, *, channel: int = 1) -> SynthTrack:
    """Create a 303 acid line for the Behringer TD-3 (Accent >= 100, Slide gate > 1.0)."""
    key = _ARCHETYPE_ALIASES.get(name.lower(), name.lower())

    if key == "01_acid_house":
        # Classic Acid House (C2=36, 32 steps): iconic octave jumps, slides, accents.
        return _acid_from_map(
            32,
            root=36,  # C2
            scale=SCALE_PHRYGIAN,
            hits={
                # Bar 1: hypnotic walking 303 hook with accented octave jump & tritone slide
                0: (0, 122, 1.0, 0.50),  # C2 ACCENT
                2: (0, 82, 1.0, 0.45),  # C2
                3: (12, 120, 1.0, 1.18),  # C3 ACCENT + SLIDE -> Db3
                4: (13, 84, 1.0, 0.50),  # Db3 (b2 acid bite)
                6: (0, 82, 1.0, 0.50),  # C2
                7: (6, 118, 1.0, 1.18),  # F#2 ACCENT + SLIDE -> G2
                8: (7, 84, 1.0, 0.50),  # G2
                10: (0, 82, 1.0, 0.50),  # C2
                11: (12, 122, 1.0, 0.55),  # C3 ACCENT
                13: (1, 84, 1.0, 1.18),  # Db2 SLIDE -> C2
                14: (0, 82, 1.0, 0.50),  # C2
                15: (10, 116, 1.0, 0.50),  # Bb2 ACCENT pickup
                # Bar 2: variation climbing into tritone/b2 climax
                16: (0, 122, 1.0, 0.50),  # C2 ACCENT
                18: (12, 84, 1.0, 1.18),  # C3 SLIDE -> G2
                19: (7, 82, 1.0, 0.50),  # G2
                20: (0, 84, 1.0, 0.50),  # C2
                22: (1, 120, 1.0, 1.18),  # Db2 ACCENT + SLIDE -> F#2
                23: (6, 84, 1.0, 0.50),  # F#2
                24: (0, 82, 1.0, 0.50),  # C2
                26: (12, 122, 1.0, 1.18),  # C3 ACCENT + SLIDE -> F#3
                27: (18, 124, 1.0, 0.55),  # F#3 HIGH ACCENT (acid scream)
                29: (13, 84, 1.0, 1.18),  # Db3 SLIDE -> C3
                30: (12, 82, 1.0, 0.50),  # C3
                31: (6, 118, 1.0, 0.50),  # F#2 ACCENT turnaround
            },
            channel=channel,
        )

    if key == "02_acid_jack":
        # Acid Jack (C#2=37, 32 steps): relentless 16th-note Chicago jacking 303 bassline.
        return _acid_from_map(
            32,
            root=37,  # C#2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 122, 1.0, 0.50),
                1: (0, 82, 1.0, 0.45),
                2: (12, 120, 1.0, 1.18),
                3: (10, 84, 1.0, 0.50),
                4: (0, 82, 1.0, 0.50),
                6: (1, 118, 1.0, 1.18),
                7: (0, 82, 1.0, 0.50),
                8: (7, 120, 1.0, 0.50),
                9: (6, 84, 1.0, 1.18),
                10: (0, 82, 1.0, 0.50),
                12: (12, 122, 1.0, 0.50),
                14: (13, 120, 1.0, 1.18),
                15: (12, 84, 1.0, 0.50),
                16: (0, 122, 1.0, 0.50),
                18: (0, 82, 1.0, 0.45),
                19: (6, 120, 1.0, 1.18),
                20: (7, 84, 1.0, 0.50),
                22: (12, 122, 1.0, 1.18),
                23: (18, 124, 1.0, 0.50),
                24: (12, 82, 1.0, 0.50),
                26: (1, 118, 1.0, 1.18),
                27: (0, 82, 1.0, 0.50),
                28: (10, 84, 1.0, 0.50),
                30: (13, 122, 1.0, 1.18),
                31: (12, 84, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "03_acid_dark":
        # Acid Dark (D2=38, 32 steps): hypnotic warehouse 303 with nasty b2/#4 slides.
        return _acid_from_map(
            32,
            root=38,  # D2
            scale=SCALE_LOCRIAN,
            hits={
                0: (0, 124, 1.0, 0.55),
                2: (1, 84, 1.0, 1.18),
                3: (0, 82, 1.0, 0.50),
                5: (6, 120, 1.0, 1.18),
                6: (7, 84, 1.0, 0.50),
                8: (0, 82, 1.0, 0.50),
                10: (12, 122, 1.0, 1.18),
                11: (13, 124, 1.0, 0.55),
                13: (6, 84, 1.0, 1.18),
                14: (1, 82, 1.0, 0.50),
                16: (0, 124, 1.0, 0.55),
                18: (6, 120, 1.0, 0.50),
                19: (12, 84, 1.0, 1.18),
                20: (18, 124, 1.0, 0.55),
                22: (13, 84, 1.0, 1.18),
                23: (12, 82, 1.0, 0.50),
                25: (6, 120, 1.0, 1.18),
                26: (1, 84, 1.0, 0.50),
                28: (0, 82, 1.0, 0.50),
                30: (12, 122, 1.0, 1.18),
                31: (6, 120, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "04_acid_hypno":
        # Acid Hypno (F2=41, 16-step rolling hypnotic loop with polymetric slide accents).
        return _acid_from_map(
            16,
            root=41,  # F2
            scale=SCALE_TRITONE_CELL,
            hits={
                0: (0, 122, 1.0, 0.50),
                1: (0, 82, 1.0, 0.45),
                2: (6, 120, 1.0, 1.18),
                3: (7, 84, 1.0, 0.50),
                4: (0, 82, 1.0, 0.45),
                6: (12, 122, 1.0, 1.18),
                7: (13, 120, 1.0, 0.50),
                8: (0, 82, 1.0, 0.50),
                10: (1, 118, 1.0, 1.18),
                11: (0, 82, 1.0, 0.50),
                12: (6, 84, 1.0, 0.50),
                14: (12, 124, 1.0, 1.18),
                15: (6, 84, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "05_acid_break":
        # Acid Break (E2=40, 32 steps): syncopated breakbeat acid with wild 2-octave slides.
        return _acid_from_map(
            32,
            root=40,  # E2
            scale=SCALE_OCTATONIC,
            hits={
                0: (0, 124, 1.0, 0.50),
                3: (12, 120, 1.0, 1.18),
                4: (15, 84, 1.0, 0.50),
                6: (0, 82, 1.0, 0.50),
                7: (6, 122, 1.0, 1.18),
                8: (7, 84, 1.0, 0.50),
                10: (0, 82, 1.0, 0.50),
                12: (18, 124, 1.0, 1.18),
                13: (12, 84, 1.0, 0.50),
                15: (1, 118, 1.0, 0.50),
                16: (0, 124, 1.0, 0.50),
                18: (12, 84, 1.0, 1.18),
                19: (13, 122, 1.0, 0.50),
                21: (6, 84, 1.0, 1.18),
                22: (0, 82, 1.0, 0.50),
                24: (10, 120, 1.0, 1.18),
                25: (12, 84, 1.0, 0.50),
                27: (18, 124, 1.0, 0.55),
                29: (13, 84, 1.0, 1.18),
                30: (12, 82, 1.0, 0.50),
                31: (6, 120, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "06_acid_rave":
        # Acid Rave (G2=43, 32 steps): peak-time screaming 303 with relentless accented climbs.
        return _acid_from_map(
            32,
            root=43,  # G2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 124, 1.0, 0.50),
                1: (12, 84, 1.0, 0.45),
                2: (0, 82, 1.0, 0.45),
                3: (12, 122, 1.0, 1.18),
                4: (13, 124, 1.0, 0.50),
                6: (12, 84, 1.0, 0.50),
                7: (18, 124, 1.0, 1.18),
                8: (12, 84, 1.0, 0.50),
                10: (0, 82, 1.0, 0.50),
                11: (6, 120, 1.0, 1.18),
                12: (7, 84, 1.0, 0.50),
                14: (12, 122, 1.0, 1.18),
                15: (13, 124, 1.0, 0.50),
                16: (0, 124, 1.0, 0.50),
                18: (12, 120, 1.0, 1.18),
                19: (15, 84, 1.0, 0.50),
                20: (12, 82, 1.0, 0.50),
                22: (18, 124, 1.0, 1.18),
                23: (19, 124, 1.0, 0.55),
                24: (12, 84, 1.0, 0.50),
                26: (6, 120, 1.0, 1.18),
                27: (7, 84, 1.0, 0.50),
                28: (0, 82, 1.0, 0.50),
                30: (12, 122, 1.0, 1.18),
                31: (13, 124, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "07_acid_electro":
        # Acid Electro (C2=36, 32 steps): broken electro 303 lead bridging into Drexciya.
        return _acid_from_map(
            32,
            root=36,  # C2
            scale=SCALE_OCTATONIC,
            hits={
                0: (0, 122, 1.0, 0.50),
                3: (12, 120, 1.0, 1.18),
                4: (15, 84, 1.0, 0.50),
                6: (6, 118, 1.0, 0.50),
                8: (0, 82, 1.0, 0.50),
                10: (13, 122, 1.0, 1.18),
                11: (12, 84, 1.0, 0.50),
                14: (7, 120, 1.0, 1.18),
                15: (6, 82, 1.0, 0.50),
                16: (0, 122, 1.0, 0.50),
                19: (1, 84, 1.0, 1.18),
                20: (6, 120, 1.0, 0.50),
                22: (12, 122, 1.0, 1.18),
                23: (18, 124, 1.0, 0.55),
                26: (13, 84, 1.0, 1.18),
                27: (12, 82, 1.0, 0.50),
                29: (6, 118, 1.0, 1.18),
                30: (1, 84, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "08_acid_sub":
        # Acid Sub (D2=38, 32 steps): deep afterhours sliding 303 bassline with space to breathe.
        return _acid_from_map(
            32,
            root=38,  # D2
            scale=SCALE_HUNGARIAN,
            hits={
                0: (0, 120, 1.0, 0.65),
                3: (0, 82, 1.0, 1.18),
                4: (6, 118, 1.0, 0.60),
                8: (0, 82, 1.0, 0.55),
                10: (12, 120, 1.0, 1.18),
                11: (11, 84, 1.0, 0.60),
                14: (6, 84, 1.0, 1.18),
                15: (0, 82, 1.0, 0.55),
                16: (0, 120, 1.0, 0.65),
                20: (1, 118, 1.0, 1.18),
                21: (0, 82, 1.0, 0.55),
                24: (6, 120, 1.0, 1.18),
                25: (7, 84, 1.0, 0.60),
                28: (12, 122, 1.0, 1.18),
                29: (6, 84, 1.0, 0.55),
            },
            channel=channel,
        )

    if key == "09_acid_midnight":
        # Acid Midnight (F#2=42, 32 steps): dark midnight tension with sweeping octave slides.
        return _acid_from_map(
            32,
            root=42,
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 124, 1.0, 0.50),
                2: (1, 84, 1.0, 1.18),
                3: (0, 82, 1.0, 0.48),
                4: (12, 122, 1.0, 1.18),
                5: (13, 84, 1.0, 0.50),
                7: (6, 120, 1.0, 0.50),
                8: (0, 82, 1.0, 0.50),
                10: (12, 122, 1.0, 1.18),
                11: (18, 124, 1.0, 0.55),
                13: (13, 84, 1.0, 1.18),
                14: (12, 82, 1.0, 0.50),
                15: (6, 118, 1.0, 0.50),
                16: (0, 124, 1.0, 0.50),
                18: (6, 84, 1.0, 1.18),
                19: (7, 82, 1.0, 0.50),
                21: (12, 122, 1.0, 1.18),
                22: (13, 120, 1.0, 0.50),
                24: (0, 82, 1.0, 0.50),
                26: (12, 122, 1.0, 1.18),
                27: (18, 124, 1.0, 1.18),
                28: (19, 124, 1.0, 0.55),
                30: (12, 84, 1.0, 1.18),
                31: (1, 118, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "10_acid_warehouse":
        # Acid Warehouse (G2=43, 16 steps): relentless Berlin/Detroit warehouse 16-step burner.
        return _acid_from_map(
            16,
            root=43,
            scale=SCALE_LOCRIAN,
            hits={
                0: (0, 124, 1.0, 0.50),
                1: (0, 82, 1.0, 0.45),
                2: (1, 120, 1.0, 1.18),
                3: (6, 84, 1.0, 0.50),
                4: (0, 82, 1.0, 0.45),
                5: (12, 122, 1.0, 0.50),
                6: (13, 124, 1.0, 1.18),
                7: (12, 84, 1.0, 0.50),
                8: (0, 82, 1.0, 0.45),
                10: (6, 120, 1.0, 1.18),
                11: (18, 124, 1.0, 0.55),
                13: (12, 84, 1.0, 1.18),
                14: (6, 82, 1.0, 0.50),
                15: (1, 120, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "11_acid_tribal":
        # Acid Tribal (A2=45, 32 steps): funky syncopated 303 locking with polyrhythmic toms.
        return _acid_from_map(
            32,
            root=45,
            scale=SCALE_TRITONE_CELL,
            hits={
                0: (0, 122, 1.0, 0.50),
                3: (6, 120, 1.0, 1.18),
                4: (7, 84, 1.0, 0.50),
                6: (0, 82, 1.0, 0.48),
                9: (12, 124, 1.0, 1.18),
                10: (13, 84, 1.0, 0.50),
                12: (0, 82, 1.0, 0.48),
                14: (1, 118, 1.0, 1.18),
                15: (0, 82, 1.0, 0.48),
                16: (0, 122, 1.0, 0.50),
                19: (12, 122, 1.0, 0.50),
                21: (6, 84, 1.0, 1.18),
                22: (7, 82, 1.0, 0.50),
                24: (0, 82, 1.0, 0.50),
                26: (18, 124, 1.0, 1.18),
                27: (12, 84, 1.0, 0.50),
                29: (6, 120, 1.0, 1.18),
                30: (1, 84, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "12_acid_303_poly":
        # Acid 303 Poly (C#2=37, 12-step polymetric 303 spinning over 4/4 drums!).
        return _acid_from_map(
            12,
            root=37,
            scale=SCALE_OCTATONIC,
            hits={
                0: (0, 124, 1.0, 0.50),
                1: (0, 82, 1.0, 0.45),
                2: (12, 122, 1.0, 1.18),
                3: (13, 84, 1.0, 0.50),
                4: (6, 120, 1.0, 1.18),
                5: (7, 84, 1.0, 0.50),
                6: (0, 82, 1.0, 0.48),
                8: (12, 124, 1.0, 1.18),
                9: (18, 124, 1.0, 0.55),
                10: (13, 84, 1.0, 1.18),
                11: (6, 118, 1.0, 0.50),
            },
            channel=channel,
            resync_bars=4,
        )

    if key == "13_acid_detroit":
        # Acid Detroit (D2=38, 32 steps): fast electro-acid lead with punchy octave pops.
        return _acid_from_map(
            32,
            root=38,
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 124, 1.0, 0.50),
                2: (12, 84, 1.0, 0.45),
                3: (13, 122, 1.0, 1.18),
                4: (12, 84, 1.0, 0.48),
                6: (6, 120, 1.0, 0.50),
                8: (0, 82, 1.0, 0.48),
                10: (1, 118, 1.0, 1.18),
                11: (0, 82, 1.0, 0.48),
                12: (12, 124, 1.0, 1.18),
                14: (18, 124, 1.0, 0.50),
                15: (12, 84, 1.0, 0.48),
                16: (0, 124, 1.0, 0.50),
                18: (0, 82, 1.0, 0.45),
                19: (6, 120, 1.0, 1.18),
                20: (7, 84, 1.0, 0.48),
                22: (12, 122, 1.0, 1.18),
                23: (13, 124, 1.0, 0.50),
                25: (6, 84, 1.0, 1.18),
                26: (1, 82, 1.0, 0.50),
                28: (12, 122, 1.0, 0.50),
                30: (18, 124, 1.0, 1.18),
                31: (13, 120, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "14_acid_scream":
        # Acid Scream (E2=40, 32 steps): peak-time high-octave screaming 303 madness.
        return _acid_from_map(
            32,
            root=40,
            scale=SCALE_LOCRIAN,
            hits={
                0: (0, 124, 1.0, 0.48),
                1: (12, 120, 1.0, 0.45),
                2: (13, 124, 1.0, 1.18),
                3: (18, 124, 1.0, 0.50),
                4: (12, 84, 1.0, 0.48),
                6: (18, 124, 1.0, 1.18),
                7: (19, 124, 1.0, 0.50),
                8: (12, 84, 1.0, 0.48),
                9: (6, 120, 1.0, 1.18),
                10: (12, 84, 1.0, 0.48),
                12: (13, 124, 1.0, 1.18),
                13: (18, 124, 1.0, 0.50),
                15: (12, 84, 1.0, 0.48),
                16: (0, 124, 1.0, 0.48),
                18: (12, 122, 1.0, 1.18),
                19: (18, 124, 1.0, 1.18),
                20: (24, 124, 1.0, 0.52),
                22: (18, 84, 1.0, 1.18),
                23: (13, 122, 1.0, 0.50),
                24: (12, 84, 1.0, 0.48),
                26: (6, 120, 1.0, 1.18),
                27: (12, 84, 1.0, 0.48),
                28: (18, 124, 1.0, 1.18),
                29: (19, 124, 1.0, 0.50),
                31: (13, 122, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "15_acid_broken":
        # Acid Broken (Bb1=34, 32 steps): gritty sub-to-scream broken-beat acid.
        return _acid_from_map(
            32,
            root=34,
            scale=SCALE_OCTATONIC,
            hits={
                0: (0, 124, 1.0, 0.55),
                3: (12, 122, 1.0, 1.18),
                4: (15, 84, 1.0, 0.50),
                6: (6, 120, 1.0, 1.18),
                7: (7, 84, 1.0, 0.50),
                10: (18, 124, 1.0, 1.18),
                11: (12, 84, 1.0, 0.50),
                13: (1, 120, 1.0, 1.18),
                14: (0, 82, 1.0, 0.50),
                16: (0, 124, 1.0, 0.55),
                19: (12, 84, 1.0, 1.18),
                20: (13, 122, 1.0, 0.50),
                22: (6, 84, 1.0, 1.18),
                24: (0, 82, 1.0, 0.50),
                26: (12, 124, 1.0, 1.18),
                27: (18, 124, 1.0, 1.18),
                28: (15, 84, 1.0, 0.50),
                30: (6, 120, 1.0, 1.18),
                31: (1, 118, 1.0, 0.50),
            },
            channel=channel,
        )

    if key == "16_acid_2027":
        # Acid 2027 (C2=36, 32 steps): New Year 2027 anthem climbing through b2/#4 to +24 peak!
        return _acid_from_map(
            32,
            root=36,
            scale=SCALE_TRITONE_CELL,
            hits={
                0: (0, 124, 1.0, 0.50),
                1: (0, 82, 1.0, 0.45),
                2: (12, 122, 1.0, 1.18),
                3: (13, 124, 1.0, 0.50),
                4: (0, 82, 1.0, 0.48),
                6: (6, 120, 1.0, 1.18),
                7: (7, 84, 1.0, 0.50),
                8: (12, 122, 1.0, 0.50),
                10: (13, 124, 1.0, 1.18),
                11: (18, 124, 1.0, 0.55),
                13: (12, 84, 1.0, 1.18),
                14: (6, 82, 1.0, 0.50),
                15: (1, 120, 1.0, 0.50),
                16: (0, 124, 1.0, 0.50),
                18: (12, 122, 1.0, 1.18),
                19: (13, 84, 1.0, 0.50),
                20: (18, 124, 1.0, 1.18),
                21: (19, 124, 1.0, 0.50),
                23: (12, 84, 1.0, 0.50),
                24: (18, 124, 1.0, 1.18),
                25: (19, 84, 1.0, 0.50),
                26: (24, 124, 1.0, 1.18),
                27: (25, 124, 1.0, 0.55),
                29: (18, 122, 1.0, 1.18),
                30: (13, 84, 1.0, 1.18),
                31: (12, 122, 1.0, 0.50),
            },
            channel=channel,
        )

    # Cohesive key-matched 303 lines for all 12 electro/IDM live-set tracks.
    acid_specs: dict[str, tuple[int, tuple[int, ...], int]] = {
        "01_boot": (36, SCALE_TRITONE_CELL, 32),
        "02_drexciya": (37, SCALE_OCTATONIC, 32),
        "03_broken": (43, SCALE_LOCRIAN, 32),
        "04_fifteen": (42, SCALE_HUNGARIAN, 20),
        "05_testbed": (41, SCALE_TRITONE_CELL, 32),
        "06_drukqs": (40, SCALE_OCTATONIC, 32),
        "07_rupture": (34, SCALE_LOCRIAN, 32),
        "08_dissolve": (36, SCALE_TRITONE_CELL, 32),
        "09_morphology": (42, SCALE_LOCRIAN, 32),
        "10_autechre": (43, SCALE_OCTATONIC, 16),
        "11_idioteque": (37, SCALE_TRITONE_CELL, 32),
        "12_bogner": (38, SCALE_HUNGARIAN, 18),
    }
    root, scale, length = acid_specs.get(key, (36, SCALE_PHRYGIAN, 32))
    hits: dict[int, tuple[int, int, float, float]] = {
        0: (0, 120, 1.0, 0.55),
        3: (12, 118, 1.0, 1.18),
        4: (1, 82, 1.0, 0.50),
        6: (0, 82, 1.0, 0.50),
        8: (6, 120, 1.0, 1.18),
        9: (7, 84, 1.0, 0.50),
        11: (0, 82, 1.0, 0.50),
        14: (13, 120, 1.0, 1.18),
        15: (12, 84, 1.0, 0.50),
    }
    if length >= 24:
        hits.update(
            {
                16: (0, 122, 1.0, 0.55),
                19: (6, 84, 1.0, 1.18),
                20: (7, 82, 1.0, 0.50),
                22: (12, 120, 1.0, 0.55),
                24: (1, 84, 1.0, 1.18),
                25: (0, 82, 1.0, 0.50),
                27: (18, 122, 1.0, 0.55),
                29: (13, 84, 1.0, 1.18),
                30: (12, 82, 1.0, 0.50),
                31: (6, 118, 1.0, 0.50),
            }
        )
    return _acid_from_map(length, root=root, scale=scale, hits=hits, channel=channel)


def mutate_acid_track(
    acid: SynthTrack,
    *,
    intensity: float = 0.30,
    regenerate: bool = False,
    seed: int = 1312,
) -> SynthTrack:
    """Mutate or radically regenerate the TD-3 303 acid line with authentic acid archetypes."""
    rng = random.Random(seed)
    out = acid.clone()
    length = len(out.steps)
    if length == 0:
        return out

    acid_intervals = tuple(sorted(set(out.scale) | {0, 1, 6, 7, 10, 12, 13, 18}))

    if regenerate:
        # 6 distinct 303 styles including polymetric 12-step hypnotic acid loops!
        style = rng.choice(
            (
                "phuture_squelch",
                "hardfloor_octave",
                "tritone_drexciya",
                "polymetric_12",
                "broken_syncopated",
                "sub_slide_hypno",
            )
        )
        new_len = 12 if style == "polymetric_12" else (16 if style == "sub_slide_hypno" else 32)
        out.steps = [SynthStep() for _ in range(new_len)]
        out.resync_bars = 4 if new_len == 12 else None

        out.steps[0] = SynthStep(notes=(out.root,), velocity=124, probability=1.0, gate_steps=0.50)
        if new_len >= 24:
            out.steps[16] = SynthStep(
                notes=(out.root,), velocity=122, probability=1.0, gate_steps=0.50
            )

        if style == "phuture_squelch":
            cell = [0, 0, 12, 13, 0, 6, 7, 0]
            for i in range(1, new_len):
                if i == 16 or rng.random() > 0.78:
                    continue
                iv = cell[i % len(cell)] if rng.random() < 0.65 else rng.choice(acid_intervals)
                is_sync = (i % 16) in (3, 6, 7, 11, 14, 15)
                out.steps[i] = SynthStep(
                    notes=(max(24, min(72, out.root + iv)),),
                    velocity=124 if (is_sync and rng.random() < 0.65) else 82,
                    probability=1.0,
                    gate_steps=1.18 if (is_sync and rng.random() < 0.55) else 0.48,
                )
        elif style == "hardfloor_octave":
            for i in range(1, new_len):
                if i == 16 or rng.random() > 0.72:
                    continue
                high = (i % 4 in (2, 3)) and rng.random() < 0.70
                iv = rng.choice((12, 13, 18, 19)) if high else rng.choice((0, 0, 1, 6, 7))
                out.steps[i] = SynthStep(
                    notes=(max(24, min(72, out.root + iv)),),
                    velocity=124 if (high and rng.random() < 0.72) else 82,
                    probability=1.0,
                    gate_steps=1.18 if rng.random() < 0.35 else 0.45,
                )
        elif style == "tritone_drexciya":
            dark_pool = (0, 1, 6, 6, 12, 13, 18)
            for i in range(1, new_len):
                if i == 16 or rng.random() > 0.66:
                    continue
                iv = rng.choice(dark_pool)
                out.steps[i] = SynthStep(
                    notes=(max(24, min(72, out.root + iv)),),
                    velocity=122 if (iv in (1, 6, 13, 18) and rng.random() < 0.6) else 82,
                    probability=1.0,
                    gate_steps=1.20 if rng.random() < 0.48 else 0.50,
                )
        elif style == "polymetric_12":
            pattern_12 = (0, 0, 12, 1, 6, 0, 13, 12, 0, 6, 18, 7)
            for i in range(1, 12):
                if rng.random() > 0.80:
                    continue
                iv = pattern_12[i] if rng.random() < 0.7 else rng.choice(acid_intervals)
                out.steps[i] = SynthStep(
                    notes=(max(24, min(72, out.root + iv)),),
                    velocity=124 if i in (2, 4, 6, 10) else 82,
                    probability=1.0,
                    gate_steps=1.18 if i in (2, 6, 9) else 0.50,
                )
        elif style == "broken_syncopated":
            slots = [i for i in range(1, new_len) if (i % 16) in (2, 3, 6, 7, 10, 11, 14, 15)]
            for pos in sorted(rng.sample(slots, k=max(6, round(len(slots) * 0.7)))):
                iv = rng.choice((0, 1, 6, 12, 13, 18))
                out.steps[pos] = SynthStep(
                    notes=(max(24, min(72, out.root + iv)),),
                    velocity=124 if rng.random() < 0.55 else 82,
                    probability=1.0,
                    gate_steps=1.18 if rng.random() < 0.45 else 0.52,
                )
        else:
            for i in range(1, new_len):
                if rng.random() > 0.62:
                    continue
                iv = rng.choice((0, 0, 1, 6, 7, 12, 13))
                out.steps[i] = SynthStep(
                    notes=(max(24, min(72, out.root + iv)),),
                    velocity=120 if (i % 4 == 3 or rng.random() < 0.30) else 82,
                    probability=1.0,
                    gate_steps=1.22 if rng.random() < 0.60 else 0.55,
                )
        return out

    # Subtle live mutation (`j`): spice up the existing riff (slide chains, octave pops, accents).
    edits = max(2, round(intensity * 8))
    for _ in range(edits):
        idx = rng.randint(1, length - 1)
        if idx == 16:
            continue
        s_step = out.steps[idx]
        if s_step.active:
            action = rng.choice(("accent", "slide_chain", "octave", "tritone_bite", "rest"))
            if action == "accent":
                s_step.velocity = 124 if s_step.velocity < 100 else 82
            elif action == "slide_chain":
                s_step.gate_steps = 1.20 if s_step.gate_steps < 1.0 else 0.48
                nxt_idx = (idx + 1) % length
                if s_step.gate_steps > 1.0 and not out.steps[nxt_idx].active:
                    target_note = max(24, min(72, out.root + rng.choice((0, 1, 6, 12, 13))))
                    out.steps[nxt_idx] = SynthStep(
                        notes=(target_note,), velocity=84, probability=1.0, gate_steps=0.50
                    )
            elif action == "octave":
                cur = s_step.notes[0]
                nxt = cur + 12 if cur < out.root + 12 else cur - 12
                s_step.notes = (max(24, min(72, nxt)),)
                s_step.velocity = 122
            elif action == "tritone_bite":
                s_step.notes = (max(24, min(72, out.root + rng.choice((1, 6, 13, 18)))),)
            else:
                s_step.notes = ()
        elif rng.random() < 0.72:
            interval = rng.choice(acid_intervals)
            s_step.notes = (max(24, min(72, out.root + interval)),)
            s_step.velocity = 122 if rng.random() < 0.45 else 82
            s_step.probability = 1.0
            s_step.gate_steps = 1.18 if rng.random() < 0.40 else 0.48

    return out


def build_archetype(
    name: str,
    seed: int = 1312,
    *,
    synth_channel: int | None = 0,
    poly_channel: int | None = 14,
    acid_channel: int | None = 1,
) -> Pattern:
    """Create a live-set club track with TR-8S drums, MS-5, Poly D, and TD-3 acid."""
    pat = _build_drum_archetype(name, seed=seed)
    if synth_channel is not None:
        pat.synth = build_synth_for_archetype(pat.name, channel=synth_channel)
    if poly_channel is not None:
        pat.poly = build_poly_for_archetype(pat.name, channel=poly_channel)
    if acid_channel is not None:
        pat.acid = build_acid_for_archetype(pat.name, channel=acid_channel)
    return pat


def _build_drum_archetype(name: str, seed: int = 1312) -> Pattern:
    key = _ARCHETYPE_ALIASES.get(name.lower(), name.lower())
    rng = random.Random(seed)

    if key == "01_acid_house":
        # Classic Acid House (126 BPM, C Phrygian): 4-on-the-floor kick, 2&4 clap/snare, offbeat OH.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                4: (120, 1.0, 1, False),
                8: (124, 1.0, 1, False),
                12: (120, 1.0, 1, False),
                16: (124, 1.0, 1, False),
                20: (120, 1.0, 1, False),
                24: (124, 1.0, 1, False),
                28: (122, 1.0, 1, False),
                30: (102, 0.70, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (114, 1.0, 1, False),
                12: (118, 1.0, 1, False),
                20: (114, 1.0, 1, False),
                28: (118, 1.0, 1, False),
                31: (88, 0.65, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (102, 1.0, 1, False),
                12: (108, 1.0, 1, False),
                20: (102, 1.0, 1, False),
                28: (110, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {
                2: (102, 1.0, 1, False),
                6: (98, 1.0, 1, False),
                10: (102, 1.0, 1, False),
                14: (106, 1.0, 1, False),
                18: (102, 1.0, 1, False),
                22: (98, 1.0, 1, False),
                26: (102, 1.0, 1, False),
                30: (108, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (82 if i % 4 == 0 else 64, 0.95 if i % 2 == 0 else 0.75, 1, False)
                for i in range(32)
                if i % 4 != 2
            },
        )
        _apply_hits(
            tracks[Instrument.RS],
            {
                3: (86, 0.90, 1, False),
                11: (90, 0.90, 1, False),
                19: (86, 0.90, 1, False),
                27: (94, 0.95, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.LT],
            {
                14: (96, 0.85, 1, False),
                29: (92, 0.80, 1, False),
                31: (100, 0.90, 1, False),
            },
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.OH,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=54,
                depth=16,
            ),
        ]
        return Pattern(
            name="01_acid_house", seed=seed, bpm=126.0, swing=0.55, tracks=tracks, lfos=lfos
        )

    if key == "02_acid_jack":
        # Acid Jack (127 BPM, C# Phrygian): jacking 4/4 kick with syncopated pickups + crisp rims.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                4: (120, 1.0, 1, False),
                8: (124, 1.0, 1, False),
                11: (98, 0.75, 1, False),
                12: (122, 1.0, 1, False),
                16: (124, 1.0, 1, False),
                20: (120, 1.0, 1, False),
                24: (124, 1.0, 1, False),
                27: (102, 0.80, 1, False),
                28: (122, 1.0, 1, False),
                31: (96, 0.65, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (116, 1.0, 1, False),
                12: (120, 1.0, 1, False),
                15: (84, 0.65, 1, False),
                20: (116, 1.0, 1, False),
                28: (120, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (104, 1.0, 1, False),
                12: (108, 1.0, 1, False),
                20: (104, 1.0, 1, False),
                28: (112, 1.0, 1, False),
                30: (82, 0.70, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {
                2: (104, 1.0, 1, False),
                6: (98, 1.0, 1, False),
                10: (104, 1.0, 1, False),
                14: (108, 1.0, 1, False),
                18: (104, 1.0, 1, False),
                22: (98, 1.0, 1, False),
                26: (106, 1.0, 1, False),
                30: (110, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (86 if i % 4 == 0 else 66, 0.95 if i % 2 == 0 else 0.80, 1, False)
                for i in range(32)
                if i % 4 != 2
            },
        )
        _apply_hits(
            tracks[Instrument.RS],
            {
                1: (82, 0.85, 1, False),
                7: (92, 0.95, 1, False),
                13: (86, 0.85, 1, False),
                17: (82, 0.85, 1, False),
                23: (94, 0.95, 1, False),
                29: (88, 0.90, 1, False),
            },
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=5,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(78, 102),
            prob=0.85,
            tune_range=(46, 86),
            decay_range=(14, 28),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="tri",
                period_steps=16,
                center=36,
                depth=12,
            ),
        ]
        return Pattern(
            name="02_acid_jack", seed=seed, bpm=127.0, swing=0.56, tracks=tracks, lfos=lfos
        )

    if key == "03_acid_dark":
        # Acid Dark (128 BPM, D Locrian): pounding warehouse 4/4 + driving rides + dark toms.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {i: (125 if i % 8 == 0 else 122, 1.0, 1, False) for i in range(0, 32, 4)},
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (112, 1.0, 1, False),
                12: (118, 1.0, 1, False),
                20: (112, 1.0, 1, False),
                28: (118, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {i: (106, 1.0, 1, False) for i in range(2, 32, 4)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (80 if i % 4 == 0 else 62, 0.90 if i % 2 == 0 else 0.70, 1, False)
                for i in range(32)
                if i % 4 != 2
            },
        )
        _apply_hits(
            tracks[Instrument.RC],
            {i: (82 if i % 4 == 2 else 68, 0.85, 1, False) for i in range(0, 32, 2)},
        )
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=5,
            length=14,
            rotation=2,
            rng=rng,
            vel_range=(84, 108),
            prob=0.88,
            tune_range=(36, 68),
            decay_range=(18, 36),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.OH,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=60,
                depth=18,
            ),
        ]
        return Pattern(
            name="03_acid_dark", seed=seed, bpm=128.0, swing=0.52, tracks=tracks, lfos=lfos
        )

    if key == "04_acid_hypno":
        # Acid Hypno (128 BPM, F Tritone): hypnotic rolling minimal 909 + polymetric rims/toms.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {i: (122, 1.0, 1, False) for i in range(0, 32, 4)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {i: (88 if i % 4 == 2 else 66, 0.95, 1, False) for i in range(32)},
        )
        _apply_hits(
            tracks[Instrument.OH],
            {
                6: (98, 1.0, 1, False),
                14: (104, 1.0, 1, False),
                22: (98, 1.0, 1, False),
                30: (106, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (106, 1.0, 1, False),
                12: (112, 1.0, 1, False),
                20: (106, 1.0, 1, False),
                28: (114, 1.0, 1, False),
            },
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=5,
            length=12,
            rotation=2,
            rng=rng,
            vel_range=(78, 102),
            prob=0.90,
            tune_range=(50, 92),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=3,
            length=10,
            rotation=1,
            rng=rng,
            vel_range=(78, 100),
            prob=0.85,
            tune_range=(42, 78),
            decay_range=(16, 30),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="sine",
                period_steps=24,
                center=38,
                depth=14,
            ),
        ]
        return Pattern(
            name="04_acid_hypno", seed=seed, bpm=128.0, swing=0.54, tracks=tracks, lfos=lfos
        )

    if key == "05_acid_break":
        # Acid Break (129 BPM, E Octatonic): syncopated UK/Detroit acid breakbeat.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (125, 1.0, 1, False),
                6: (114, 1.0, 1, False),
                10: (122, 1.0, 1, False),
                16: (125, 1.0, 1, False),
                22: (114, 1.0, 1, False),
                26: (122, 1.0, 1, False),
                28: (106, 0.75, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (120, 1.0, 1, False),
                9: (68, 0.80, 1, False),
                12: (122, 1.0, 1, False),
                15: (74, 0.85, 1, False),
                20: (120, 1.0, 1, False),
                25: (70, 0.80, 1, False),
                28: (124, 1.0, 1, False),
                31: (84, 0.85, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {i: (86 if i % 4 == 0 else 66, 0.95, 1, False) for i in range(32) if i not in (14, 30)},
        )
        _apply_hits(tracks[Instrument.OH], {14: (102, 1.0, 1, False), 30: (106, 1.0, 1, False)})
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (104, 1.0, 1, False),
                12: (110, 1.0, 1, False),
                20: (104, 1.0, 1, False),
                28: (112, 1.0, 1, False),
            },
        )
        return Pattern(
            name="05_acid_break", seed=seed, bpm=129.0, swing=0.53, tracks=tracks, lfos=[]
        )

    if key == "06_acid_rave":
        # Acid Rave (131 BPM, G Phrygian): peak-time pounding 909 rave acid.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                4: (124, 1.0, 1, False),
                8: (126, 1.0, 1, False),
                12: (124, 1.0, 1, False),
                16: (126, 1.0, 1, False),
                20: (124, 1.0, 1, False),
                24: (126, 1.0, 1, False),
                28: (126, 1.0, 1, False),
                30: (110, 0.85, 1, False),
                31: (104, 0.75, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (120, 1.0, 1, False),
                12: (124, 1.0, 1, False),
                20: (120, 1.0, 1, False),
                28: (124, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (112, 1.0, 1, False),
                12: (116, 1.0, 1, False),
                20: (112, 1.0, 1, False),
                28: (118, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {i: (110, 1.0, 1, False) for i in range(2, 32, 4)},
        )
        _apply_hits(
            tracks[Instrument.RC],
            {i: (90 if i % 4 == 2 else 74, 0.90, 1, False) for i in range(0, 32, 2)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {i: (84, 0.90, 1, False) for i in range(32) if i % 4 != 2},
        )
        return Pattern(
            name="06_acid_rave", seed=seed, bpm=131.0, swing=0.52, tracks=tracks, lfos=[]
        )

    if key == "07_acid_electro":
        # Acid Electro (130 BPM, C Octatonic): broken electro kick + crisp snare bridging to set.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                6: (116, 1.0, 1, False),
                10: (120, 1.0, 1, False),
                16: (124, 1.0, 1, False),
                22: (116, 1.0, 1, False),
                26: (120, 1.0, 1, False),
                29: (106, 0.80, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (118, 1.0, 1, False),
                12: (122, 1.0, 1, False),
                20: (118, 1.0, 1, False),
                28: (122, 1.0, 1, False),
                31: (84, 0.70, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (104, 1.0, 1, False),
                12: (110, 1.0, 1, False),
                20: (104, 1.0, 1, False),
                28: (112, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (88 if i % 4 == 0 else 68, 0.95 if i % 2 == 0 else 0.75, 1, False)
                for i in range(32)
                if i not in (14, 30)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (100, 0.95, 1, False), 30: (104, 1.0, 1, False)})
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=4,
            length=10,
            rotation=1,
            rng=rng,
            vel_range=(78, 102),
            prob=0.85,
            tune_range=(52, 92),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.RS,
                param="tune",
                waveform="sine",
                period_steps=24,
                center=68,
                depth=18,
            ),
        ]
        return Pattern(
            name="07_acid_electro", seed=seed, bpm=130.0, swing=0.53, tracks=tracks, lfos=lfos
        )

    if key == "08_acid_sub":
        # Acid Sub (125 BPM, D Hungarian): deep afterhours swung acid groove.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (122, 1.0, 1, False),
                4: (118, 1.0, 1, False),
                8: (122, 1.0, 1, False),
                12: (118, 1.0, 1, False),
                16: (122, 1.0, 1, False),
                20: (118, 1.0, 1, False),
                24: (122, 1.0, 1, False),
                28: (118, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.RS],
            {
                4: (96, 1.0, 1, False),
                12: (100, 1.0, 1, False),
                20: (96, 1.0, 1, False),
                28: (102, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {i: (76 if i % 4 == 2 else 58, 0.85, 1, False) for i in range(0, 32, 2)},
        )
        _apply_hits(
            tracks[Instrument.OH],
            {10: (92, 0.90, 1, False), 26: (96, 0.95, 1, False)},
        )
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=3,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(80, 102),
            prob=0.85,
            tune_range=(34, 62),
            decay_range=(22, 40),
        )
        return Pattern(name="08_acid_sub", seed=seed, bpm=125.0, swing=0.58, tracks=tracks, lfos=[])

    if key == "09_acid_midnight":
        # Acid Midnight (129 BPM, F# Phrygian): driving midnight 4/4 + offbeat rides + open hats.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {i: (125, 1.0, 1, False) for i in range(0, 32, 4)} | {30: (106, 0.85, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (116, 1.0, 1, False),
                12: (122, 1.0, 1, True),
                20: (116, 1.0, 1, False),
                28: (122, 1.0, 1, True),
            },
        )
        _apply_hits(tracks[Instrument.OH], {i: (106, 1.0, 1, False) for i in range(2, 32, 4)})
        _apply_hits(
            tracks[Instrument.RC],
            {i: (86 if i % 4 == 2 else 68, 0.9, 1, False) for i in range(0, 32, 2)},
        )
        _apply_hits(
            tracks[Instrument.CH], {i: (76, 0.85, 1, False) for i in range(32) if i % 4 != 2}
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=4,
            length=12,
            rotation=2,
            rng=rng,
            vel_range=(80, 104),
            prob=0.9,
            tune_range=(48, 88),
        )
        return Pattern(
            name="09_acid_midnight", seed=seed, bpm=129.0, swing=0.53, tracks=tracks, lfos=[]
        )

    if key == "10_acid_warehouse":
        # Acid Warehouse (131 BPM, G Locrian): pounding warehouse 4/4 + double-kick turnaround.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {i: (126, 1.0, 1, False) for i in range(0, 32, 4)}
            | {14: (104, 0.8, 1, False), 30: (110, 0.9, 1, False), 31: (102, 0.75, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (114, 1.0, 1, False),
                12: (120, 1.0, 1, True),
                20: (114, 1.0, 1, False),
                28: (122, 1.0, 1, True),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (112, 1.0, 1, False),
                12: (118, 1.0, 1, False),
                20: (112, 1.0, 1, False),
                28: (118, 1.0, 1, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {i: (108, 1.0, 1, False) for i in range(2, 32, 4)})
        _apply_hits(
            tracks[Instrument.CH], {i: (82, 0.9, 1, False) for i in range(32) if i % 4 != 2}
        )
        return Pattern(
            name="10_acid_warehouse", seed=seed, bpm=131.0, swing=0.52, tracks=tracks, lfos=[]
        )

    if key == "11_acid_tribal":
        # Acid Tribal (128 BPM, A Tritone): polyrhythmic toms + rims driving over 4/4 kick.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {i: (124, 1.0, 1, False) for i in range(0, 32, 4)}
            | {11: (100, 0.8, 1, False), 27: (102, 0.8, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (110, 1.0, 1, False),
                12: (116, 1.0, 1, False),
                20: (110, 1.0, 1, False),
                28: (116, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {i: (86 if i % 4 == 2 else 66, 0.92, 1, False) for i in range(32)},
        )
        _apply_hits(tracks[Instrument.OH], {14: (102, 0.95, 1, False), 30: (106, 1.0, 1, False)})
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=5,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(84, 110),
            prob=0.92,
            tune_range=(36, 68),
            decay_range=(18, 36),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=10,
            rotation=2,
            rng=rng,
            vel_range=(82, 106),
            prob=0.9,
            tune_range=(48, 86),
            decay_range=(14, 30),
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=5,
            length=14,
            rotation=0,
            rng=rng,
            vel_range=(80, 104),
            prob=0.9,
            tune_range=(52, 96),
        )
        return Pattern(
            name="11_acid_tribal", seed=seed, bpm=128.0, swing=0.55, tracks=tracks, lfos=[]
        )

    if key == "12_acid_303_poly":
        # Acid 303 Poly (130 BPM, C# Octatonic): crisp jacking 4/4 backing the 12-step 303 loop.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {i: (125, 1.0, 1, False) for i in range(0, 32, 4)}
            | {14: (100, 0.75, 1, False), 30: (104, 0.85, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (108, 1.0, 1, False),
                12: (114, 1.0, 1, False),
                20: (108, 1.0, 1, False),
                28: (116, 1.0, 1, False),
                31: (82, 0.8, 2, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {i: (104, 1.0, 1, False) for i in range(2, 32, 4)})
        _apply_hits(
            tracks[Instrument.CH], {i: (80, 0.9, 1, False) for i in range(32) if i % 4 != 2}
        )
        return Pattern(
            name="12_acid_303_poly", seed=seed, bpm=130.0, swing=0.54, tracks=tracks, lfos=[]
        )

    if key == "13_acid_detroit":
        # Acid Detroit (132 BPM, D Phrygian): fast electro-acid groove with snappy snare ratchets.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                6: (118, 1.0, 1, False),
                10: (122, 1.0, 1, False),
                16: (126, 1.0, 1, False),
                22: (118, 1.0, 1, False),
                26: (122, 1.0, 1, False),
                29: (108, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (120, 1.0, 1, False),
                12: (124, 1.0, 1, False),
                15: (84, 0.8, 2, False),
                20: (120, 1.0, 1, False),
                28: (124, 1.0, 1, False),
                31: (90, 0.9, 3, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {i: (88 if i % 4 == 0 else 68, 0.95, 1, False) for i in range(32) if i not in (14, 30)},
        )
        _apply_hits(tracks[Instrument.OH], {14: (104, 1.0, 1, False), 30: (108, 1.0, 1, False)})
        return Pattern(
            name="13_acid_detroit", seed=seed, bpm=132.0, swing=0.52, tracks=tracks, lfos=[]
        )

    if key == "14_acid_scream":
        # Acid Scream (134 BPM, E Locrian): peak-time relentless rave 909.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {i: (126, 1.0, 1, False) for i in range(0, 32, 4)}
            | {27: (106, 0.8, 1, False), 30: (112, 0.9, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (122, 1.0, 1, True),
                12: (124, 1.0, 1, True),
                20: (122, 1.0, 1, True),
                28: (124, 1.0, 1, True),
            },
        )
        _apply_hits(tracks[Instrument.OH], {i: (112, 1.0, 1, False) for i in range(2, 32, 4)})
        _apply_hits(
            tracks[Instrument.RC],
            {i: (92 if i % 4 == 2 else 76, 0.95, 1, False) for i in range(0, 32, 2)},
        )
        _apply_hits(
            tracks[Instrument.CH], {i: (86, 0.92, 1, False) for i in range(32) if i % 4 != 2}
        )
        return Pattern(
            name="14_acid_scream", seed=seed, bpm=134.0, swing=0.51, tracks=tracks, lfos=[]
        )

    if key == "15_acid_broken":
        # Acid Broken (133 BPM, Bb Octatonic): gritty acid breakbeat with ghost snares.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                3: (110, 0.9, 1, False),
                10: (122, 1.0, 1, False),
                14: (112, 0.85, 1, False),
                16: (126, 1.0, 1, False),
                19: (110, 0.9, 1, False),
                26: (122, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (122, 1.0, 1, False),
                7: (72, 0.85, 1, False),
                9: (76, 0.85, 1, False),
                12: (124, 1.0, 1, False),
                15: (82, 0.85, 2, False),
                20: (122, 1.0, 1, False),
                23: (72, 0.85, 1, False),
                28: (124, 1.0, 1, True),
                31: (88, 0.9, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {i: (86 if i % 4 == 0 else 66, 0.92, 1, False) for i in range(32) if i not in (14, 30)},
        )
        _apply_hits(tracks[Instrument.OH], {14: (104, 1.0, 1, False), 30: (108, 1.0, 1, False)})
        return Pattern(
            name="15_acid_broken", seed=seed, bpm=133.0, swing=0.52, tracks=tracks, lfos=[]
        )

    if key == "16_acid_2027":
        # Acid 2027 (135 BPM, C Tritone): New Year 2027 anthem — massive 4/4 + rides + claps!
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {i: (127, 1.0, 1, False) for i in range(0, 32, 4)}
            | {
                11: (108, 0.85, 1, False),
                14: (110, 0.85, 1, False),
                30: (114, 0.95, 1, False),
                31: (108, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {
                4: (122, 1.0, 1, True),
                12: (126, 1.0, 1, True),
                20: (122, 1.0, 1, True),
                28: (126, 1.0, 1, True),
                31: (98, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (114, 1.0, 1, False),
                12: (118, 1.0, 1, False),
                20: (114, 1.0, 1, False),
                28: (120, 1.0, 1, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {i: (112, 1.0, 1, False) for i in range(2, 32, 4)})
        _apply_hits(
            tracks[Instrument.RC],
            {i: (94 if i % 4 == 2 else 78, 0.95, 1, False) for i in range(0, 32, 2)},
        )
        _apply_hits(
            tracks[Instrument.CH], {i: (86, 0.92, 1, False) for i in range(32) if i % 4 != 2}
        )
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=4,
            length=14,
            rotation=1,
            rng=rng,
            vel_range=(88, 112),
            prob=0.9,
            tune_range=(38, 70),
            decay_range=(18, 34),
        )
        return Pattern(
            name="16_acid_2027", seed=seed, bpm=135.0, swing=0.52, tracks=tracks, lfos=[]
        )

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


def _regenerate_drums(mutated: Pattern, rng: random.Random) -> None:
    """Radically rebuild all unlocked TR-8S drum tracks into 6 high-character club styles."""
    style = rng.choice(
        (
            "chicago_jack",
            "warehouse_ride",
            "broken_electro",
            "uk_acid_break",
            "tribal_poly",
            "minimal_glitch",
        )
    )

    def _clear(inst: Instrument) -> Track | None:
        tr = mutated.tracks.get(inst)
        if tr is None or tr.locked or not tr.steps:
            return None
        for idx in range(len(tr.steps)):
            tr.steps[idx] = Step()
        return tr

    bd = _clear(Instrument.BD)
    if bd is not None:
        n = len(bd.steps)
        if style == "chicago_jack":
            slots = [i for i in range(0, n, 4)] + [
                i for i in range(n) if i % 16 in (11, 14) and rng.random() < 0.7
            ]
        elif style == "warehouse_ride":
            slots = [i for i in range(0, n, 4)] + ([30] if n >= 32 else [])
        elif style == "broken_electro":
            slots = [i for i in range(n) if i % 16 in (0, 6, 10)] + ([29] if n >= 32 else [])
        elif style == "uk_acid_break":
            slots = [i for i in range(n) if i % 16 in (0, 3, 10, 14)]
        elif style == "tribal_poly":
            slots = [i for i in range(0, n, 4)] + [i for i in range(n) if i % 16 in (7, 15)]
        else:
            slots = [i for i in range(n) if i % 16 in (0, 4, 10, 12)]
        for i in sorted(set(slots)):
            if i < n:
                bd.steps[i] = Step(
                    active=True,
                    velocity=125 if i % 16 == 0 else rng.randint(102, 122),
                    probability=1.0 if i % 4 == 0 else 0.85,
                )

    sd = _clear(Instrument.SD)
    if sd is not None:
        n = len(sd.steps)
        for i in range(4, n, 8):
            sd.steps[i] = Step(
                active=True,
                velocity=rng.randint(108, 122),
                flam=(style in ("chicago_jack", "uk_acid_break") and i % 16 == 12),
            )
        ghost_slots = (7, 9, 14, 15) if style in ("uk_acid_break", "broken_electro") else (15,)
        for i in range(n):
            if (i % 16) in ghost_slots and rng.random() < 0.72:
                sd.steps[i] = Step(
                    active=True,
                    velocity=rng.randint(56, 84),
                    probability=0.85,
                    ratchet=rng.choice((1, 2, 3)) if (i % 16 == 15) else 1,
                )

    hc = _clear(Instrument.HC)
    if hc is not None:
        n = len(hc.steps)
        for i in range(4, n, 8):
            hc.steps[i] = Step(
                active=True,
                velocity=rng.randint(108, 122),
                flam=(style == "chicago_jack" and i % 16 == 12),
            )
        if style in ("chicago_jack", "tribal_poly", "minimal_glitch"):
            for i in range(n):
                if (i % 16) in (11, 15) and rng.random() < 0.65:
                    hc.steps[i] = Step(
                        active=True,
                        velocity=rng.randint(76, 98),
                        probability=0.8,
                        cc_locks={"decay": rng.randint(24, 58)},
                    )

    ch = _clear(Instrument.CH)
    oh = _clear(Instrument.OH)
    rc = _clear(Instrument.RC)
    if ch is not None and oh is not None:
        n = len(ch.steps)
        for i in range(n):
            if style == "warehouse_ride":
                if i % 4 == 2 and i < len(oh.steps):
                    oh.steps[i] = Step(
                        active=True,
                        velocity=106,
                        cc_locks={"decay": rng.randint(46, 72)},
                    )
                elif i % 2 == 0:
                    ch.steps[i] = Step(active=True, velocity=74, probability=0.9)
                if rc is not None and i % 2 == 0 and i < len(rc.steps):
                    rc.steps[i] = Step(
                        active=True,
                        velocity=88 if i % 4 == 2 else 68,
                        probability=0.9,
                    )
            elif style == "minimal_glitch":
                if i % 2 == 0 or rng.random() < 0.45:
                    ch.steps[i] = Step(
                        active=True,
                        velocity=rng.randint(60, 96),
                        ratchet=2 if (i % 16 in (7, 15) and rng.random() < 0.55) else 1,
                        cc_locks={"decay": rng.randint(18, 52), "tune": rng.randint(48, 86)},
                    )
                if i % 16 in (6, 14) and i < len(oh.steps):
                    oh.steps[i] = Step(active=True, velocity=100, probability=0.85)
            else:
                if i % 4 == 2 and style in ("chicago_jack", "tribal_poly"):
                    if i < len(oh.steps):
                        oh.steps[i] = Step(
                            active=True,
                            velocity=rng.randint(96, 108),
                            cc_locks={"decay": rng.randint(42, 68)},
                        )
                else:
                    ch.steps[i] = Step(
                        active=True,
                        velocity=88 if i % 4 == 0 else rng.randint(58, 78),
                        probability=0.95 if i % 2 == 0 else 0.78,
                        ratchet=2 if (i % 16 == 15 and rng.random() < 0.5) else 1,
                        cc_locks={"decay": rng.randint(22, 46)},
                    )
                if i % 16 in (14, 30) and i < len(oh.steps):
                    oh.steps[i] = Step(active=True, velocity=106)

    for inst, pulses_range, len_choices in (
        (Instrument.RS, (4, 7), (7, 9, 10, 12, 16)),
        (Instrument.LT, (3, 6), (10, 12, 14, 16)),
        (Instrument.MT, (3, 6), (7, 9, 12, 16)),
        (Instrument.HT, (2, 5), (7, 11, 14)),
    ):
        tr = mutated.tracks.get(inst)
        if tr is None or tr.locked:
            continue
        new_len = rng.choice(len_choices)
        mutated.tracks[inst] = _build_polymetric_perc(
            inst,
            pulses=rng.randint(*pulses_range),
            length=new_len,
            rotation=rng.randint(0, new_len - 1),
            rng=rng,
            vel_range=(76, 104),
            prob=0.88,
            tune_range=(40, 92),
            decay_range=(14, 32),
        )


def mutate_pattern(
    pattern: Pattern,
    *,
    intensity: float = 0.25,
    seed: int | None = None,
    drums_only: bool = False,
    regenerate: bool = False,
) -> Pattern:
    """Return a mutated (or radically regenerated) copy of `pattern`, respecting locked tracks."""
    clamped_intensity = max(0.05, min(1.0, intensity))
    new_seed = seed if seed is not None else ((pattern.seed * 1103515245 + 12345) & 0x7FFFFFFF)
    rng = random.Random(new_seed)
    mutated = pattern.clone()
    mutated.seed = new_seed

    if regenerate:
        _regenerate_drums(mutated, rng)
    else:
        sd_track = mutated.tracks.get(Instrument.SD)
        sd_anchors: set[int] = set()
        if sd_track is not None:
            sd_anchors = {
                idx for idx, s in enumerate(sd_track.steps) if s.active and s.velocity >= 110
            }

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

    if not drums_only:
        if mutated.synth is not None and not mutated.synth.locked:
            mutated.synth = mutate_synth_track(
                mutated.synth,
                intensity=clamped_intensity,
                regenerate=regenerate,
                seed=new_seed,
            )
        if mutated.poly is not None and not mutated.poly.locked:
            mutated.poly = mutate_poly_track(
                mutated.poly,
                intensity=clamped_intensity,
                regenerate=regenerate,
                seed=new_seed ^ 0x5A5A,
            )
        if mutated.acid is not None and not mutated.acid.locked:
            mutated.acid = mutate_acid_track(
                mutated.acid,
                intensity=clamped_intensity,
                regenerate=regenerate,
                seed=new_seed ^ 0x3030,
            )

    return mutated


ACID_GEN_STYLES: tuple[str, ...] = (
    "chicago",
    "warehouse",
    "detroit",
    "tribal",
    "breakbeat",
    "poly303",
    "rave",
    "sub",
)


def generate_acid_track(
    seed: int | None = None,
    *,
    style: str | None = None,
    synth_channel: int | None = 0,
    poly_channel: int | None = 14,
    acid_channel: int | None = 1,
) -> Pattern:
    """Procedurally generate a complete, cohesive Acid club track (TR-8S + TD-3 + MS-5 + Poly D).

    Every call with a fresh seed builds a distinct, key-locked, groove-safe Acid track with
    real 303 Accents (`vel >= 100`) and Slides (`gate > 1.0`), ready for instant live queueing.
    """
    actual_seed = seed if seed is not None else random.SystemRandom().randint(1, 999_999)
    rng = random.Random(actual_seed)

    chosen_style = (
        style.lower()
        if (style is not None and style.lower() in ACID_GEN_STYLES)
        else rng.choice(ACID_GEN_STYLES)
    )

    bpm_ranges: dict[str, tuple[float, float]] = {
        "chicago": (125.0, 128.0),
        "warehouse": (129.0, 133.0),
        "detroit": (130.0, 134.0),
        "tribal": (127.0, 130.0),
        "breakbeat": (129.0, 133.0),
        "poly303": (128.0, 132.0),
        "rave": (132.0, 136.0),
        "sub": (124.0, 127.0),
    }
    lo_bpm, hi_bpm = bpm_ranges[chosen_style]
    bpm = round(rng.uniform(lo_bpm, hi_bpm), 1)
    swing = round(rng.uniform(0.51, 0.56), 2)

    root_bass = rng.choice((34, 36, 37, 38, 40, 41, 42, 43, 45))
    scale = rng.choice(
        (SCALE_PHRYGIAN, SCALE_LOCRIAN, SCALE_TRITONE_CELL, SCALE_OCTATONIC, SCALE_HUNGARIAN)
    )

    # Start from a clean 32-step empty drum scaffold and synthesize a rich club rhythm.
    pat = Pattern(
        name=f"gen_{chosen_style}_{actual_seed % 10000:04d}",
        seed=actual_seed,
        bpm=bpm,
        swing=swing,
        tracks=_empty_tracks(32),
        lfos=[
            LfoSpec(
                instrument=rng.choice((Instrument.OH, Instrument.CH, Instrument.RS)),
                param="decay",
                waveform=rng.choice(("sine", "tri")),
                period_steps=rng.choice((16, 24, 32)),
                center=46,
                depth=16,
            )
        ],
    )
    _regenerate_drums(pat, rng)

    if acid_channel is not None:
        base_acid = SynthTrack(
            name="TD-3",
            channel=acid_channel,
            steps=[SynthStep() for _ in range(32)],
            root=root_bass,
            scale=scale,
        )
        pat.acid = mutate_acid_track(base_acid, regenerate=True, seed=actual_seed ^ 0x3030)
        if chosen_style == "poly303" and pat.acid.length != 12:
            pat.acid.resize(12)
            pat.acid.resync_bars = 4

    if synth_channel is not None:
        pat.synth = _synth_from_map(
            32,
            root=root_bass,
            scale=scale,
            hits={
                0: (0, 112, 1.0, 1.45),
                rng.choice((6, 8, 10)): (rng.choice((1, 6, 7)), 104, 1.0, 1.05),
                16: (0, 112, 1.0, 1.45),
                rng.choice((24, 26, 28)): (rng.choice((1, 6, -1)), 106, 1.0, 1.15),
            },
            channel=synth_channel,
        )

    if poly_channel is not None:
        poly_root = min(54, root_bass + 12)
        base_poly = SynthTrack(
            name="Poly",
            channel=poly_channel,
            steps=[SynthStep() for _ in range(32)],
            root=poly_root,
            scale=scale,
        )
        pat.poly = mutate_poly_track(base_poly, regenerate=True, seed=actual_seed ^ 0x5A5A)

    return pat
