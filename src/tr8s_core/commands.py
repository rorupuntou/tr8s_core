"""Decoupled control commands consumed by SequencerEngine.

Both the terminal UI (`cli.py`) and future external MIDI controllers (`midi_in.py`)
translate user input into these immutable command objects and enqueue them onto the
engine's non-blocking command queue.
"""

from __future__ import annotations

from dataclasses import dataclass

from tr8s_core.tr8s_map import Instrument


@dataclass(frozen=True, slots=True)
class TogglePlay:
    """Pause or resume step triggering while keeping the session alive."""


@dataclass(frozen=True, slots=True)
class ToggleCCAutomation:
    """Enable or disable automatic LFO and step-lock CC transmission."""


@dataclass(frozen=True, slots=True)
class SetVelocityScale:
    """Set global velocity headroom multiplier (0.40..1.00)."""

    scale: float


@dataclass(frozen=True, slots=True)
class SetBpm:
    """Set master tempo in BPM."""

    bpm: float


@dataclass(frozen=True, slots=True)
class AdjustBpm:
    """Adjust master tempo by a relative delta in BPM."""

    delta: float


@dataclass(frozen=True, slots=True)
class SetSwing:
    """Set 16th-note swing ratio (0.50 = straight, up to 0.66)."""

    swing: float


@dataclass(frozen=True, slots=True)
class SetDensity:
    """Set global probability multiplier (0.0..1.0)."""

    density: float


@dataclass(frozen=True, slots=True)
class AdjustDensity:
    """Adjust global density by a relative delta."""

    delta: float


@dataclass(frozen=True, slots=True)
class ToggleMute:
    """Mute or unmute an instrument track."""

    instrument: Instrument


@dataclass(frozen=True, slots=True)
class ToggleLock:
    """Lock or unlock an instrument track so mutations leave it untouched."""

    instrument: Instrument


@dataclass(frozen=True, slots=True)
class SetTrackLength:
    """Change a track's polymetric step length (1..64)."""

    instrument: Instrument
    length: int


@dataclass(frozen=True, slots=True)
class Mutate:
    """Apply a seeded musical mutation (or radical regeneration) to all unlocked tracks."""

    intensity: float = 0.25
    regenerate: bool = False
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class Undo:
    """Restore the previous pattern snapshot from the undo stack."""


@dataclass(frozen=True, slots=True)
class ResetArchetype:
    """Reset the active pattern back to its clean base archetype, keeping BPM and mutes."""


@dataclass(frozen=True, slots=True)
class LoadArchetype:
    """Switch to a built-in electro archetype (quantized to the next bar)."""

    name: str
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class SetGlobalCC:
    """Transmit a global/FX Control Change by symbolic name."""

    name: str
    value: int


@dataclass(frozen=True, slots=True)
class SetInstrumentCC:
    """Transmit an instrument parameter Control Change (tune, decay, level, ctrl)."""

    instrument: Instrument
    param: str
    value: int


@dataclass(frozen=True, slots=True)
class TriggerMacro:
    """Execute a live performance CC/pattern macro."""

    name: str


@dataclass(frozen=True, slots=True)
class SaveScene:
    """Persist the current pattern snapshot to disk."""

    name: str


@dataclass(frozen=True, slots=True)
class QueueScene:
    """Load a scene from disk and queue it for bar-quantized switching."""

    name: str


@dataclass(frozen=True, slots=True)
class ToggleSynthMute:
    """Mute or unmute the external synth track (e.g., MS-5 / Poly D)."""


@dataclass(frozen=True, slots=True)
class ToggleSynthLock:
    """Lock or unlock the external synth track against mutations."""


@dataclass(frozen=True, slots=True)
class SetSynthTranspose:
    """Transpose the external synth track by a relative semitone offset."""

    semitones: int


@dataclass(frozen=True, slots=True)
class SetSynthLength:
    """Change the external synth track's polymetric length (1..64)."""

    length: int


@dataclass(frozen=True, slots=True)
class MutateSynth:
    """Mutate or regenerate only the external synth track within its scale."""

    intensity: float = 0.30
    regenerate: bool = False
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class SetSynthScale:
    """Switch the external synth track's musical scale (minor, phrygian, dorian, locrian)."""

    scale_name: str


@dataclass(frozen=True, slots=True)
class SetSection:
    """Queue a live arrangement section change (pad, bass, pulse, groove, peak, break)."""

    section: str


@dataclass(frozen=True, slots=True)
class ToggleBpmLock:
    """Lock or unlock master BPM so track switches keep the current club tempo."""


@dataclass(frozen=True, slots=True)
class SetAutoFill:
    """Configure automatic bar-end turnaround fills (0 = off, 4 or 8 bars)."""

    bars: int


@dataclass(frozen=True, slots=True)
class TogglePolyMute:
    """Mute or unmute the paraphonic synth track (Poly D on CH 2)."""


@dataclass(frozen=True, slots=True)
class TogglePolyLock:
    """Lock or unlock the paraphonic synth track against mutations."""


@dataclass(frozen=True, slots=True)
class SetPolyTranspose:
    """Transpose the paraphonic synth track by a relative semitone offset."""

    semitones: int


@dataclass(frozen=True, slots=True)
class SetPolyLength:
    """Change the paraphonic synth track's polymetric length (1..64)."""

    length: int


@dataclass(frozen=True, slots=True)
class MutatePoly:
    """Mutate or regenerate only the paraphonic synth track within its scale."""

    intensity: float = 0.30
    regenerate: bool = False
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class ToggleAcidMute:
    """Mute or unmute the 303 acid synth track (Behringer TD-3 on CH 2)."""


@dataclass(frozen=True, slots=True)
class ToggleAcidLock:
    """Lock or unlock the 303 acid synth track against mutations."""


@dataclass(frozen=True, slots=True)
class SetAcidTranspose:
    """Transpose the 303 acid synth track by a relative semitone offset."""

    semitones: int


@dataclass(frozen=True, slots=True)
class SetAcidLength:
    """Change the 303 acid synth track's polymetric length (1..64)."""

    length: int


@dataclass(frozen=True, slots=True)
class MutateAcid:
    """Mutate or regenerate only the 303 acid synth track (accents, slides, octave jumps)."""

    intensity: float = 0.30
    regenerate: bool = False
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class MutateDrums:
    """Mutate or radically regenerate ONLY unlocked TR-8S drum tracks."""

    intensity: float = 0.25
    regenerate: bool = False
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class TogglePartB:
    """Toggle between Part A and a generated Part B variation of the active track."""

    regenerate: bool = False
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class TriggerFillNow:
    """Trigger an immediate bar-end drum turnaround fill on the current bar."""


@dataclass(frozen=True, slots=True)
class GenerateAcidScene:
    """Procedurally generate a brand-new complete Acid track and queue it for the next bar."""

    style: str | None = None
    seed: int | None = None


type Command = (
    TogglePlay
    | ToggleCCAutomation
    | SetVelocityScale
    | SetBpm
    | AdjustBpm
    | SetSwing
    | SetDensity
    | AdjustDensity
    | ToggleMute
    | ToggleLock
    | SetTrackLength
    | Mutate
    | MutateDrums
    | TogglePartB
    | TriggerFillNow
    | GenerateAcidScene
    | Undo
    | ResetArchetype
    | LoadArchetype
    | SetGlobalCC
    | SetInstrumentCC
    | TriggerMacro
    | SaveScene
    | QueueScene
    | ToggleSynthMute
    | ToggleSynthLock
    | SetSynthTranspose
    | SetSynthLength
    | MutateSynth
    | SetSynthScale
    | SetSection
    | ToggleBpmLock
    | SetAutoFill
    | TogglePolyMute
    | TogglePolyLock
    | SetPolyTranspose
    | SetPolyLength
    | MutatePoly
    | ToggleAcidMute
    | ToggleAcidLock
    | SetAcidTranspose
    | SetAcidLength
    | MutateAcid
)
