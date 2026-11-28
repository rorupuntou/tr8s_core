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
    "fifteen",
    "bogner",
    "drukqs",
    "autechre",
    "client03",
    "bogdan",
    "idioteque",
    "morphology",
    "grips",
    "syro",
    "amber",
    "confield",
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
class SynthStep:
    """Single step for an external mono/paraphonic hardware synth (MS-5 / Poly D)."""

    notes: tuple[int, ...] = ()
    velocity: int = 100
    probability: float = 1.0
    gate_steps: float = 0.45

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
    channel: int = 0  # MIDI Channel 1 (0-indexed)
    steps: list[SynthStep] = field(default_factory=list)
    root: int = 36  # C2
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
        """Transpose all active notes and root within safe MIDI range (24..84)."""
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
    """Complete musical state of an 11-track TR-8S pattern + optional external synth."""

    name: str
    seed: int
    bpm: float = 134.0
    swing: float = 0.52
    density: float = 1.0
    tracks: dict[Instrument, Track] = field(default_factory=dict)
    lfos: list[LfoSpec] = field(default_factory=list)
    synth: SynthTrack | None = None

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
    """Create a punchy, distinguishable mono bass/lead riff tailored to `name`."""
    key = name.lower()

    if key == "drexciya":
        # 32-step C Phrygian electro bassline (A/B call-and-response, solid 1.0 anchors).
        return _synth_from_map(
            32,
            root=36,  # C2
            scale=SCALE_PHRYGIAN,
            hits={
                # Bar 1: root -> minor 2nd slide -> minor 3rd -> 5th
                0: (0, 114, 1.0, 0.75),
                3: (0, 104, 1.0, 0.60),
                6: (1, 110, 1.0, 1.15),
                8: (3, 112, 1.0, 0.65),
                10: (0, 108, 1.0, 0.60),
                14: (7, 110, 1.0, 0.70),
                # Bar 2: octave jump + descending turnaround
                16: (0, 116, 1.0, 0.75),
                19: (12, 104, 1.0, 0.55),
                22: (10, 108, 1.0, 0.65),
                24: (8, 112, 1.0, 1.15),
                26: (7, 110, 1.0, 0.65),
                30: (1, 112, 1.0, 0.80),
            },
            channel=channel,
        )

    if key == "broken":
        # 32-step F Phrygian syncopated sub/bass riff locking with displaced snares.
        return _synth_from_map(
            32,
            root=41,  # F2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 116, 1.0, 0.80),
                5: (1, 108, 1.0, 1.15),
                8: (3, 112, 1.0, 0.70),
                14: (7, 110, 1.0, 0.75),
                16: (0, 116, 1.0, 0.80),
                21: (8, 108, 1.0, 0.65),
                24: (7, 112, 1.0, 1.15),
                27: (3, 106, 1.0, 0.65),
                29: (1, 110, 1.0, 0.80),
            },
            channel=channel,
        )

    if key == "fifteen":
        # 20-step (5/4) D Minor hypnotic Radiohead bassline.
        return _synth_from_map(
            20,
            root=38,  # D2
            scale=SCALE_MINOR,
            hits={
                0: (0, 114, 1.0, 0.75),
                3: (3, 106, 1.0, 0.65),
                5: (5, 108, 1.0, 0.65),
                8: (0, 114, 1.0, 0.75),
                10: (7, 110, 1.0, 1.15),
                12: (5, 108, 1.0, 0.65),
                15: (10, 112, 1.0, 0.75),
                18: (3, 104, 1.0, 0.65),
            },
            channel=channel,
        )

    if key == "bogner":
        # 18-step A Dorian analog-lab bass motif with clear octave leaps.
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

    if key == "drukqs":
        # 32-step E Phrygian punchy Aphex/braindance bass with crisp octave jumps.
        return _synth_from_map(
            32,
            root=40,  # E2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 116, 1.0, 0.65),
                2: (12, 106, 1.0, 0.55),
                5: (1, 112, 1.0, 1.15),
                10: (0, 114, 1.0, 0.65),
                13: (7, 108, 1.0, 0.60),
                16: (0, 116, 1.0, 0.65),
                19: (3, 110, 1.0, 0.65),
                21: (12, 106, 1.0, 0.55),
                26: (8, 112, 1.0, 1.15),
                29: (7, 110, 1.0, 0.70),
            },
            channel=channel,
        )

    if key == "autechre":
        # 16-step G Locrian solid bass anchor beneath the 16/14/11/9/7 polymetric drums.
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

    if key == "client03":
        # 32-step C# Phrygian cold surgical electro bassline.
        return _synth_from_map(
            32,
            root=37,  # C#2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 116, 1.0, 0.70),
                3: (0, 106, 1.0, 0.55),
                6: (7, 112, 1.0, 0.65),
                10: (1, 114, 1.0, 1.15),
                14: (3, 108, 1.0, 0.65),
                16: (0, 116, 1.0, 0.70),
                19: (12, 108, 1.0, 0.55),
                22: (8, 112, 1.0, 0.70),
                26: (7, 114, 1.0, 1.15),
                30: (1, 110, 1.0, 0.75),
            },
            channel=channel,
        )

    if key == "bogdan":
        # 32-step A Minor rapid acid/drill bassline with clear melodic contour.
        return _synth_from_map(
            32,
            root=45,  # A2
            scale=SCALE_MINOR,
            hits={
                0: (0, 116, 1.0, 0.60),
                3: (3, 108, 1.0, 0.55),
                6: (7, 112, 1.0, 0.60),
                8: (10, 110, 1.0, 1.15),
                10: (7, 108, 1.0, 0.55),
                14: (5, 112, 1.0, 0.65),
                16: (0, 116, 1.0, 0.60),
                18: (12, 108, 1.0, 0.55),
                22: (10, 110, 1.0, 0.60),
                24: (7, 112, 1.0, 0.65),
                27: (3, 108, 1.0, 1.15),
                30: (2, 110, 1.0, 0.70),
            },
            channel=channel,
        )

    if key == "idioteque":
        # 32-step Eb Minor hypnotic 4-bar chord-root bass ostinato (Radiohead Idioteque vibe).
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

    if key == "morphology":
        # 32-step F Minor deep sci-fi arpeggiated electro bass.
        return _synth_from_map(
            32,
            root=41,  # F2
            scale=SCALE_MINOR,
            hits={
                0: (0, 114, 1.0, 0.70),
                2: (7, 104, 1.0, 0.55),
                6: (3, 110, 1.0, 0.70),
                10: (10, 112, 1.0, 1.15),
                12: (7, 106, 1.0, 0.65),
                16: (0, 114, 1.0, 0.70),
                18: (12, 106, 1.0, 0.55),
                22: (8, 112, 1.0, 0.75),
                26: (7, 110, 1.0, 0.70),
                30: (3, 108, 1.0, 0.80),
            },
            channel=channel,
        )

    if key == "grips":
        # 32-step E Phrygian heavy chromatic industrial stomp riff.
        return _synth_from_map(
            32,
            root=40,  # E2
            scale=SCALE_PHRYGIAN,
            hits={
                0: (0, 118, 1.0, 0.80),
                1: (0, 108, 1.0, 0.55),
                6: (1, 116, 1.0, 0.75),
                10: (0, 118, 1.0, 0.75),
                14: (6, 114, 1.0, 0.80),
                16: (0, 118, 1.0, 0.80),
                20: (1, 114, 1.0, 1.15),
                24: (0, 118, 1.0, 0.75),
                26: (10, 112, 1.0, 0.65),
                29: (1, 116, 1.0, 0.85),
            },
            channel=channel,
        )

    if key == "syro":
        # 32-step G Dorian elastic funk-IDM bassline with glides (Aphex Syro).
        return _synth_from_map(
            32,
            root=43,  # G2
            scale=SCALE_DORIAN,
            hits={
                0: (0, 114, 1.0, 0.65),
                3: (3, 108, 1.0, 1.15),
                5: (5, 110, 1.0, 0.60),
                8: (7, 112, 1.0, 0.70),
                11: (9, 106, 1.0, 0.55),
                14: (10, 112, 1.0, 1.15),
                16: (0, 114, 1.0, 0.65),
                19: (12, 108, 1.0, 0.60),
                22: (10, 110, 1.0, 0.65),
                24: (7, 112, 1.0, 0.70),
                27: (5, 106, 1.0, 1.15),
                30: (3, 110, 1.0, 0.75),
            },
            channel=channel,
        )

    if key == "amber":
        # 32-step B Minor slow cinematic electro bass (Autechre Amber).
        return _synth_from_map(
            32,
            root=35,  # B1
            scale=SCALE_MINOR,
            hits={
                0: (0, 114, 1.0, 1.40),
                6: (7, 108, 1.0, 0.90),
                10: (3, 110, 1.0, 1.20),
                16: (0, 114, 1.0, 1.40),
                22: (10, 108, 1.0, 0.90),
                26: (7, 112, 1.0, 1.20),
                30: (5, 106, 1.0, 0.85),
            },
            channel=channel,
        )

    # confield: 12-step D Phrygian bassline cycling cleanly across the 24-step (6/4) drum bar.
    return _synth_from_map(
        12,
        root=38,  # D2
        scale=SCALE_PHRYGIAN,
        hits={
            0: (0, 114, 1.0, 0.75),
            3: (1, 108, 1.0, 1.15),
            6: (5, 112, 1.0, 0.70),
            8: (7, 110, 1.0, 0.65),
            10: (3, 108, 1.0, 0.75),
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
    """Mutate or regenerate ONLY the external synth track while keeping a clear, punchy riff."""
    rng = random.Random(seed)
    out = synth.clone()
    length = len(out.steps)
    if length == 0:
        return out

    if regenerate:
        # Build a brand-new, musical 1-bar or 2-bar riff anchored on step 0 (and 16).
        out.steps = [SynthStep() for _ in range(length)]
        out.steps[0] = SynthStep(notes=(out.root,), velocity=116, probability=1.0, gate_steps=0.75)
        if length >= 24:
            out.steps[16] = SynthStep(
                notes=(out.root,), velocity=116, probability=1.0, gate_steps=0.75
            )
        # Musical electro/IDM rhythmic slots.
        riff_slots = [i for i in range(1, length) if (i % 16) in (2, 3, 5, 6, 8, 10, 11, 14)]
        target_hits = max(4, min(len(riff_slots), round(length * rng.uniform(0.28, 0.40))))
        chosen = sorted(rng.sample(riff_slots, k=target_hits))
        for pos in chosen:
            interval = rng.choice(out.scale)
            octave = rng.choice((0, 0, 0, 12))
            note = max(28, min(72, out.root + interval + octave))
            gate = 1.15 if rng.random() < 0.25 else rng.choice((0.55, 0.65, 0.75))
            out.steps[pos] = SynthStep(
                notes=(note,),
                velocity=rng.randint(102, 116),
                probability=1.0,
                gate_steps=gate,
            )
        return out

    # Controlled in-scale mutation: keep step 0 (and 16) anchored, evolve 1-3 other notes.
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
            s_step.velocity = rng.randint(102, 114)
            s_step.probability = 1.0
            s_step.gate_steps = rng.choice((0.55, 0.65, 0.75, 1.15))

    return out


def build_archetype(
    name: str,
    seed: int = 1312,
    *,
    synth_channel: int | None = 0,
) -> Pattern:
    """Create one of the 8 electro base scenes with an optional mono/paraphonic synth line."""
    pat = _build_drum_archetype(name, seed=seed)
    if synth_channel is not None:
        pat.synth = build_synth_for_archetype(pat.name, channel=synth_channel)
    return pat


def _build_drum_archetype(name: str, seed: int = 1312) -> Pattern:
    """Internal builder for the 11-track TR-8S drum patterns."""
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

    if key == "morphology":
        # Morphology / Client_03 deep sci-fi electro (131 BPM, 32 steps): spacious & surgical.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (122, 1.0, 1, False),
                6: (114, 0.95, 1, False),
                10: (120, 1.0, 1, False),
                16: (122, 1.0, 1, False),
                22: (114, 0.95, 1, False),
                26: (120, 1.0, 1, False),
                29: (102, 0.75, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (116, 1.0, 1, False),
                12: (118, 1.0, 1, False),
                20: (116, 1.0, 1, False),
                28: (120, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.RS],
            {
                3: (84, 0.8, 1, False),
                9: (88, 0.85, 1, False),
                14: (82, 0.75, 1, False),
                23: (90, 0.85, 1, False),
                30: (92, 0.9, 1, False),
            },
        )
        # Deliberate negative space in CH (no flat 16/16 wall).
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (88, 1.0, 1, False),
                2: (72, 0.9, 1, False),
                6: (80, 0.9, 1, False),
                8: (90, 1.0, 1, False),
                10: (74, 0.85, 1, False),
                15: (70, 0.75, 2, False),
                16: (88, 1.0, 1, False),
                18: (74, 0.9, 1, False),
                22: (82, 0.9, 1, False),
                24: (90, 1.0, 1, False),
                26: (76, 0.85, 1, False),
                31: (78, 0.8, 2, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (96, 0.85, 1, False), 30: (100, 0.9, 1, False)})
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
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=5,
            length=15,
            rotation=3,
            rng=rng,
            vel_range=(76, 102),
            prob=0.8,
            tune_range=(36, 70),
            decay_range=(22, 46),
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
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="tri",
                period_steps=32,
                center=38,
                depth=14,
            ),
        ]
        return Pattern(
            name="morphology", seed=seed, bpm=131.0, swing=0.52, tracks=tracks, lfos=lfos
        )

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

    if key == "drukqs":
        # Aphex Twin / Bogdan Raczynski braindance (138 BPM, 32 steps): intricate 3x/4x ratchets.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                2: (94, 0.8, 1, False),
                5: (112, 0.9, 1, False),
                10: (120, 1.0, 1, False),
                13: (98, 0.75, 1, False),
                16: (124, 1.0, 1, False),
                19: (108, 0.9, 1, False),
                21: (92, 0.75, 1, False),
                26: (120, 1.0, 1, False),
                29: (104, 0.85, 2, False),
            },
        )
        # Extreme snare dynamics: sharp hits mixed with rapid drill'n'bass 3x/4x ghost rolls.
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (118, 1.0, 1, False),
                7: (60, 0.85, 3, False),
                12: (120, 1.0, 1, False),
                14: (54, 0.8, 2, False),
                15: (76, 0.9, 4, False),
                20: (118, 1.0, 1, False),
                23: (62, 0.85, 3, False),
                27: (112, 0.95, 1, False),
                30: (68, 0.85, 3, False),
                31: (88, 0.9, 4, False),
            },
        )
        # Stuttered CH bursts with abrupt silences.
        _apply_hits(
            tracks[Instrument.CH],
            {
                0: (90, 1.0, 1, False),
                1: (62, 0.8, 2, False),
                3: (76, 0.85, 1, False),
                6: (86, 0.95, 2, False),
                9: (68, 0.8, 3, False),
                11: (84, 0.9, 1, False),
                16: (92, 1.0, 1, False),
                18: (70, 0.85, 2, False),
                22: (88, 0.9, 3, False),
                25: (66, 0.8, 1, False),
                28: (90, 0.95, 2, False),
            },
        )
        _apply_hits(tracks[Instrument.OH], {10: (92, 0.8, 1, False), 26: (96, 0.85, 1, False)})
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=5,
            length=13,
            rotation=1,
            rng=rng,
            vel_range=(68, 102),
            prob=0.8,
            tune_range=(62, 114),
            decay_range=(10, 22),
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=11,
            rotation=2,
            rng=rng,
            vel_range=(70, 104),
            prob=0.75,
            tune_range=(40, 88),
            decay_range=(12, 26),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.HT,
                param="tune",
                waveform="sh",
                period_steps=4,
                center=78,
                depth=28,
            ),
        ]
        return Pattern(name="drukqs", seed=seed, bpm=138.0, swing=0.51, tracks=tracks, lfos=lfos)

    if key == "autechre":
        # Autechre Tri Repetae / LP5 (128 BPM): true prime/odd polymetry (15/13/11/9/7/5).
        tracks = _empty_tracks(16)
        bd_mask = euclidean(5, 15, rotation=0)
        tracks[Instrument.BD] = Track(
            instrument=Instrument.BD,
            steps=[
                Step(active=True, velocity=122 if i == 0 else 108, probability=0.95)
                if on
                else Step()
                for i, on in enumerate(bd_mask)
            ],
            resync_bars=8,
        )
        sd_mask = euclidean(3, 13, rotation=4)
        tracks[Instrument.SD] = Track(
            instrument=Instrument.SD,
            steps=[
                Step(
                    active=True,
                    velocity=116 if i == 4 else 88,
                    probability=0.9,
                    ratchet=2 if i == 12 else 1,
                )
                if on
                else Step()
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
                    velocity=88 if i % 2 == 0 else 64,
                    probability=0.88,
                    ratchet=2 if i in (5, 10) else 1,
                )
                if on
                else Step()
                for i, on in enumerate(ch_mask)
            ],
            resync_bars=8,
        )
        tracks[Instrument.OH] = Track(
            instrument=Instrument.OH,
            steps=[
                Step(active=True, velocity=92, probability=0.8) if i in (6, 12) else Step()
                for i in range(13)
            ],
            resync_bars=8,
        )
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=9,
            rotation=1,
            rng=rng,
            vel_range=(78, 106),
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
            vel_range=(72, 100),
            prob=0.85,
            tune_range=(64, 110),
            decay_range=(10, 24),
            resync_bars=8,
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=2,
            length=5,
            rotation=1,
            rng=rng,
            vel_range=(76, 98),
            prob=0.8,
            tune_range=(50, 90),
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
            LfoSpec(
                instrument=Instrument.HT,
                param="tune",
                waveform="saw",
                period_steps=14,
                center=74,
                depth=24,
            ),
        ]
        return Pattern(name="autechre", seed=seed, bpm=128.0, swing=0.50, tracks=tracks, lfos=lfos)

    if key == "fifteen":
        # Radiohead (15 Step / Idioteque) true 5/4 meter (20 steps = 5 quarter notes).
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
            {4: (104, 0.95, 1, False), 14: (108, 1.0, 1, False), 18: (90, 0.8, 1, False)},
        )
        # Asymmetric 5/4 hi-hat phrasing (groups of 5).
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    94 if i % 5 == 0 else (76 if i % 2 == 0 else 62),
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
            vel_range=(82, 108),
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
            vel_range=(78, 102),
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
        return Pattern(name="fifteen", seed=seed, bpm=132.0, swing=0.52, tracks=tracks, lfos=lfos)

    if key == "grips":
        # Death Grips industrial noise-hop / brutalist electro (135 BPM, 32 steps).
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (126, 1.0, 1, False),
                1: (114, 0.9, 1, False),
                6: (122, 1.0, 1, False),
                10: (126, 1.0, 1, False),
                11: (112, 0.85, 1, False),
                16: (126, 1.0, 1, False),
                20: (120, 0.95, 1, False),
                24: (126, 1.0, 1, False),
                26: (122, 0.95, 1, False),
                29: (124, 1.0, 1, False),
                31: (116, 0.9, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (124, 1.0, 1, False),
                12: (126, 1.0, 1, False),
                14: (106, 0.85, 1, False),
                20: (124, 1.0, 1, False),
                25: (102, 0.8, 1, False),
                28: (126, 1.0, 1, False),
                30: (118, 0.95, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.HC],
            {4: (116, 1.0, 1, False), 12: (120, 1.0, 1, False), 28: (122, 1.0, 1, False)},
        )
        # Stark silence in hats on steps 0..7, then aggressive burst in 8..15 and bar 2.
        _apply_hits(
            tracks[Instrument.CH],
            {
                8: (96, 1.0, 1, False),
                9: (86, 0.9, 1, False),
                10: (94, 1.0, 1, False),
                12: (98, 1.0, 2, False),
                14: (92, 0.95, 1, False),
                15: (100, 1.0, 3, False),
                16: (94, 1.0, 1, False),
                19: (88, 0.9, 1, False),
                21: (92, 0.9, 2, False),
                24: (96, 1.0, 1, False),
                27: (94, 0.95, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {18: (106, 0.95, 1, False), 22: (108, 0.95, 1, False), 26: (110, 1.0, 1, False)},
        )
        # Heavy tom stomp fill closing bar 2.
        _apply_hits(
            tracks[Instrument.LT],
            {
                24: (112, 0.9, 1, False),
                27: (116, 0.95, 1, False),
                29: (118, 0.95, 1, False),
                31: (120, 1.0, 1, False),
            },
            cc_locks={24: {"tune": 34}, 27: {"tune": 28}, 29: {"tune": 24}, 31: {"tune": 20}},
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.OH,
                param="decay",
                waveform="saw",
                period_steps=16,
                center=44,
                depth=18,
            ),
        ]
        return Pattern(name="grips", seed=seed, bpm=135.0, swing=0.50, tracks=tracks, lfos=lfos)

    if key == "bogner":
        # Ursula Bogner analog-lab experimental electro (124 BPM, 18-step cycle + lab tones).
        tracks = _empty_tracks(18)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (118, 1.0, 1, False),
                6: (110, 0.95, 1, False),
                12: (116, 1.0, 1, False),
                15: (102, 0.85, 1, False),
            },
        )
        # Very sparse, dry snare on odd lab-grid positions.
        _apply_hits(tracks[Instrument.SD], {9: (110, 1.0, 1, False), 17: (96, 0.85, 1, False)})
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
        # Short pitched laboratory-oscillator percussion in 12 / 9 / 7 steps.
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=5,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(78, 102),
            prob=0.9,
            tune_range=(42, 92),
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
            tune_range=(68, 114),
            decay_range=(10, 22),
            resync_bars=6,
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=3,
            length=7,
            rotation=0,
            rng=rng,
            vel_range=(76, 98),
            prob=0.85,
            tune_range=(50, 96),
            resync_bars=6,
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="tune",
                waveform="sine",
                period_steps=18,
                center=64,
                depth=24,
            ),
            LfoSpec(
                instrument=Instrument.HT,
                param="decay",
                waveform="tri",
                period_steps=12,
                center=22,
                depth=10,
            ),
        ]
        return Pattern(name="bogner", seed=seed, bpm=124.0, swing=0.50, tracks=tracks, lfos=lfos)

    if key == "client03":
        # Client_03 surgical electro (132 BPM, 32 steps): tight kicks + bar-2 turnaround.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (122, 1.0, 1, False),
                3: (108, 0.9, 1, False),
                10: (120, 1.0, 1, False),
                14: (104, 0.8, 1, False),
                16: (122, 1.0, 1, False),
                19: (108, 0.9, 1, False),
                26: (120, 1.0, 1, False),
                29: (106, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (116, 1.0, 1, False),
                12: (118, 1.0, 1, False),
                20: (116, 1.0, 1, False),
                27: (114, 0.95, 1, False),
                31: (84, 0.85, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    90 if i % 4 == 0 else 70,
                    0.95 if i % 2 == 0 else 0.75,
                    2 if i in (7, 15, 23) else 1,
                    False,
                )
                for i in range(32)
                if i not in (5, 14, 21, 30)
            },
        )
        _apply_hits(tracks[Instrument.OH], {14: (96, 0.9, 1, False), 30: (100, 0.9, 1, False)})
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=5,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(76, 102),
            prob=0.85,
            tune_range=(58, 102),
            decay_range=(14, 28),
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=3,
            length=7,
            rotation=2,
            rng=rng,
            vel_range=(74, 96),
            prob=0.8,
            tune_range=(52, 88),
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
        return Pattern(name="client03", seed=seed, bpm=132.0, swing=0.52, tracks=tracks, lfos=lfos)

    if key == "bogdan":
        # Bogdan Raczynski fast drill/electro (142 BPM, 32 steps): frantic snare/hat cuts.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                3: (110, 0.9, 1, False),
                6: (114, 0.9, 1, False),
                10: (122, 1.0, 1, False),
                16: (124, 1.0, 1, False),
                18: (106, 0.85, 1, False),
                22: (116, 0.95, 1, False),
                27: (118, 0.95, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (118, 1.0, 1, False),
                9: (76, 0.8, 2, False),
                12: (120, 1.0, 1, False),
                15: (82, 0.85, 3, False),
                20: (118, 1.0, 1, False),
                24: (78, 0.8, 2, False),
                28: (122, 1.0, 1, False),
                30: (88, 0.9, 4, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    92 if i % 4 == 0 else 72,
                    0.95 if i % 2 == 0 else 0.8,
                    3 if i in (7, 23) else (2 if i in (14, 31) else 1),
                    False,
                )
                for i in range(32)
                if i not in (5, 11, 21, 29)
            },
        )
        _apply_hits(tracks[Instrument.OH], {11: (94, 0.85, 1, False), 29: (98, 0.9, 1, False)})
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=4,
            length=9,
            rotation=1,
            rng=rng,
            vel_range=(76, 102),
            prob=0.85,
            tune_range=(44, 86),
            decay_range=(14, 28),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.CH,
                param="decay",
                waveform="saw",
                period_steps=16,
                center=30,
                depth=12,
            ),
        ]
        return Pattern(name="bogdan", seed=seed, bpm=142.0, swing=0.51, tracks=tracks, lfos=lfos)

    if key == "idioteque":
        # Radiohead Idioteque (136 BPM, 32 steps): raw modular-techno pulse + stark clap/snare.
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
        return Pattern(name="idioteque", seed=seed, bpm=136.0, swing=0.50, tracks=tracks, lfos=lfos)

    if key == "syro":
        # Aphex Twin Syro (129 BPM, 32 steps): elastic funk-IDM groove with swung ghost hits.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (122, 1.0, 1, False),
                3: (108, 0.9, 1, False),
                7: (102, 0.8, 1, False),
                10: (118, 1.0, 1, False),
                16: (122, 1.0, 1, False),
                19: (110, 0.9, 1, False),
                22: (106, 0.85, 1, False),
                26: (120, 1.0, 1, False),
                29: (104, 0.8, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (116, 1.0, 1, False),
                12: (118, 1.0, 1, False),
                15: (68, 0.75, 2, False),
                20: (116, 1.0, 1, False),
                27: (72, 0.8, 1, False),
                28: (118, 1.0, 1, False),
                31: (76, 0.8, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (90 if i % 4 == 0 else 72, 0.95 if i % 2 == 0 else 0.8, 1, False)
                for i in range(32)
                if i not in (6, 14, 22, 30)
            },
        )
        _apply_hits(
            tracks[Instrument.OH],
            {
                6: (90, 0.85, 1, False),
                14: (98, 0.9, 1, False),
                22: (92, 0.85, 1, False),
                30: (102, 0.95, 1, False),
            },
        )
        tracks[Instrument.RS] = _build_polymetric_perc(
            Instrument.RS,
            pulses=5,
            length=14,
            rotation=1,
            rng=rng,
            vel_range=(74, 98),
            prob=0.85,
            tune_range=(48, 86),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.OH,
                param="decay",
                waveform="tri",
                period_steps=24,
                center=40,
                depth=14,
            ),
        ]
        return Pattern(name="syro", seed=seed, bpm=129.0, swing=0.55, tracks=tracks, lfos=lfos)

    if key == "amber":
        # Autechre Amber (122 BPM, 32 steps): slow, dark, cinematic wide-open electro.
        tracks = _empty_tracks(32)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (122, 1.0, 1, False),
                6: (112, 0.95, 1, False),
                10: (116, 0.95, 1, False),
                16: (122, 1.0, 1, False),
                22: (112, 0.95, 1, False),
                26: (118, 1.0, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {8: (116, 1.0, 1, False), 24: (118, 1.0, 1, False), 30: (72, 0.75, 1, False)},
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (82 if i % 4 == 0 else 64, 0.9 if i % 2 == 0 else 0.65, 1, False)
                for i in range(32)
                if i not in (12, 28)
            },
        )
        _apply_hits(tracks[Instrument.OH], {12: (90, 0.85, 1, False), 28: (94, 0.9, 1, False)})
        tracks[Instrument.RC] = Track(
            instrument=Instrument.RC,
            steps=[
                Step(active=(i in (0, 6, 10)), velocity=74, probability=0.85) for i in range(12)
            ],
            resync_bars=4,
        )
        tracks[Instrument.LT] = _build_polymetric_perc(
            Instrument.LT,
            pulses=3,
            length=12,
            rotation=2,
            rng=rng,
            vel_range=(84, 108),
            prob=0.85,
            tune_range=(28, 54),
            decay_range=(36, 62),
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.RC,
                param="decay",
                waveform="sine",
                period_steps=32,
                center=54,
                depth=18,
            ),
        ]
        return Pattern(name="amber", seed=seed, bpm=122.0, swing=0.52, tracks=tracks, lfos=lfos)

    if key == "confield":
        # 6/4 hypnotic IDM meter (135 BPM, 24 steps = 6 quarter notes) + rolling polymetry.
        tracks = _empty_tracks(24)
        _apply_hits(
            tracks[Instrument.BD],
            {
                0: (124, 1.0, 1, False),
                3: (110, 0.9, 1, False),
                8: (118, 0.95, 1, False),
                12: (122, 1.0, 1, False),
                18: (116, 0.95, 1, False),
                21: (106, 0.85, 1, False),
            },
        )
        _apply_hits(
            tracks[Instrument.SD],
            {
                4: (116, 1.0, 1, False),
                10: (110, 0.9, 1, False),
                16: (118, 1.0, 1, False),
                22: (82, 0.8, 2, False),
            },
        )
        _apply_hits(
            tracks[Instrument.CH],
            {
                i: (
                    90 if i % 6 == 0 else (74 if i % 2 == 0 else 60),
                    0.95 if i % 2 == 0 else 0.75,
                    2 if i == 23 else 1,
                    False,
                )
                for i in range(24)
                if i not in (11, 23)
            },
        )
        _apply_hits(tracks[Instrument.OH], {11: (94, 0.85, 1, False), 23: (98, 0.9, 1, False)})
        tracks[Instrument.MT] = _build_polymetric_perc(
            Instrument.MT,
            pulses=5,
            length=12,
            rotation=1,
            rng=rng,
            vel_range=(78, 104),
            prob=0.85,
            tune_range=(40, 82),
            decay_range=(16, 36),
            resync_bars=6,
        )
        tracks[Instrument.HT] = _build_polymetric_perc(
            Instrument.HT,
            pulses=4,
            length=9,
            rotation=2,
            rng=rng,
            vel_range=(74, 98),
            prob=0.8,
            tune_range=(60, 104),
            decay_range=(14, 28),
            resync_bars=6,
        )
        lfos = [
            LfoSpec(
                instrument=Instrument.MT,
                param="tune",
                waveform="tri",
                period_steps=24,
                center=62,
                depth=18,
            ),
        ]
        return Pattern(name="confield", seed=seed, bpm=135.0, swing=0.51, tracks=tracks, lfos=lfos)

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

    # In-scale groove-safe synth mutation (keeps root anchor on step 0).
    if mutated.synth is not None and not mutated.synth.locked:
        mutated.synth = mutate_synth_track(
            mutated.synth,
            intensity=clamped_intensity,
            regenerate=False,
            seed=new_seed,
        )

    return mutated
