"""Roland TR-8S MIDI note and Control Change (CC) mapping."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import Any

DEFAULT_MIDI_CHANNEL = 9  # MIDI Channel 10 (0-indexed)
DEFAULT_PORT_HINT = "TR-8S MIDI 1"


class Instrument(StrEnum):
    """The 11 instrument tracks of the Roland TR-8S."""

    BD = "BD"
    SD = "SD"
    LT = "LT"
    MT = "MT"
    HT = "HT"
    RS = "RS"
    HC = "HC"
    CH = "CH"
    OH = "OH"
    CC = "CC"
    RC = "RC"


class GlobalCC(IntEnum):
    """Factory global and FX Control Change numbers for the Roland TR-8S."""

    EXT_IN_LEVEL = 12
    MASTER_FX_ON = 15
    DELAY_LEVEL = 16
    DELAY_TIME = 17
    DELAY_FEEDBACK = 18
    MASTER_FX_CTRL = 19
    SCATTER_TYPE = 68
    SCATTER_DEPTH = 69
    SCATTER_SW = 70
    ACCENT = 71
    REVERB_LEVEL = 91


@dataclass(frozen=True, slots=True)
class InstrumentSpec:
    """MIDI note and per-instrument CC assignments."""

    instrument: Instrument
    note: int
    tune_cc: int
    decay_cc: int
    level_cc: int
    ctrl_cc: int


FACTORY_INSTRUMENTS: dict[Instrument, InstrumentSpec] = {
    Instrument.BD: InstrumentSpec(
        Instrument.BD, note=36, tune_cc=20, decay_cc=23, level_cc=24, ctrl_cc=96
    ),
    Instrument.SD: InstrumentSpec(
        Instrument.SD, note=38, tune_cc=25, decay_cc=28, level_cc=29, ctrl_cc=97
    ),
    Instrument.LT: InstrumentSpec(
        Instrument.LT, note=43, tune_cc=46, decay_cc=47, level_cc=48, ctrl_cc=102
    ),
    Instrument.MT: InstrumentSpec(
        Instrument.MT, note=47, tune_cc=49, decay_cc=50, level_cc=51, ctrl_cc=103
    ),
    Instrument.HT: InstrumentSpec(
        Instrument.HT, note=50, tune_cc=52, decay_cc=53, level_cc=54, ctrl_cc=104
    ),
    Instrument.RS: InstrumentSpec(
        Instrument.RS, note=37, tune_cc=55, decay_cc=56, level_cc=57, ctrl_cc=105
    ),
    Instrument.HC: InstrumentSpec(
        Instrument.HC, note=39, tune_cc=58, decay_cc=59, level_cc=60, ctrl_cc=106
    ),
    Instrument.CH: InstrumentSpec(
        Instrument.CH, note=42, tune_cc=61, decay_cc=62, level_cc=63, ctrl_cc=107
    ),
    Instrument.OH: InstrumentSpec(
        Instrument.OH, note=46, tune_cc=80, decay_cc=81, level_cc=82, ctrl_cc=108
    ),
    Instrument.CC: InstrumentSpec(
        Instrument.CC, note=49, tune_cc=83, decay_cc=84, level_cc=85, ctrl_cc=109
    ),
    Instrument.RC: InstrumentSpec(
        Instrument.RC, note=51, tune_cc=86, decay_cc=87, level_cc=88, ctrl_cc=110
    ),
}

FACTORY_GLOBAL_CCS: dict[str, int] = {member.name.lower(): int(member) for member in GlobalCC}


def _validate_midi_7bit(value: int, field_name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not (0 <= value <= 127):
        raise ValueError(f"{field_name} must be an integer in range 0..127, got {value!r}")
    return value


@dataclass(frozen=True, slots=True)
class TR8SMap:
    """Complete MIDI mapping for a Roland TR-8S."""

    channel: int = DEFAULT_MIDI_CHANNEL
    port_hint: str = DEFAULT_PORT_HINT
    instruments: dict[Instrument, InstrumentSpec] = None  # type: ignore[assignment]
    global_ccs: dict[str, int] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if not (0 <= self.channel <= 15):
            raise ValueError(f"channel must be in range 0..15, got {self.channel}")
        if self.instruments is None:
            object.__setattr__(self, "instruments", dict(FACTORY_INSTRUMENTS))
        if self.global_ccs is None:
            object.__setattr__(self, "global_ccs", dict(FACTORY_GLOBAL_CCS))

    def note_for(self, instrument: Instrument | str) -> int:
        """Return the MIDI note number for an instrument."""
        key = Instrument(instrument.upper()) if isinstance(instrument, str) else instrument
        return self.instruments[key].note

    def cc_for(self, instrument: Instrument | str, param: str) -> int:
        """Return the CC number for an instrument parameter (tune, decay, level, ctrl)."""
        key = Instrument(instrument.upper()) if isinstance(instrument, str) else instrument
        spec = self.instruments[key]
        attr = f"{param.lower()}_cc"
        if not hasattr(spec, attr):
            raise KeyError(f"Unknown instrument CC parameter: {param!r}")
        return int(getattr(spec, attr))

    def global_cc(self, name: str) -> int:
        """Return a global or FX CC number by name."""
        key = name.lower()
        if key not in self.global_ccs:
            raise KeyError(f"Unknown global CC: {name!r}")
        return self.global_ccs[key]


def load_tr8s_map(config_path: Path | None = None) -> TR8SMap:
    """Load TR-8S MIDI map using factory defaults with optional TOML overrides.

    Supported TOML schema:
        [midi]
        channel = 10          # 1-based MIDI channel (1..16)
        port_hint = "TR-8S MIDI 1"

        [notes]
        BD = 36

        [global_ccs]
        scatter_depth = 69

        [instrument_ccs.BD]
        tune = 20
        decay = 23
        level = 24
        ctrl = 96
    """
    if config_path is None:
        return TR8SMap()

    raw: dict[str, Any] = tomllib.loads(config_path.read_text(encoding="utf-8"))
    midi_cfg = raw.get("midi", {})

    channel = DEFAULT_MIDI_CHANNEL
    if "channel" in midi_cfg:
        ch_1based = midi_cfg["channel"]
        if (
            not isinstance(ch_1based, int)
            or isinstance(ch_1based, bool)
            or not (1 <= ch_1based <= 16)
        ):
            raise ValueError(f"midi.channel must be an integer in range 1..16, got {ch_1based!r}")
        channel = ch_1based - 1

    port_hint = str(midi_cfg.get("port_hint", DEFAULT_PORT_HINT))

    instruments = dict(FACTORY_INSTRUMENTS)
    notes_cfg: dict[str, Any] = raw.get("notes", {})
    for inst_name, note_val in notes_cfg.items():
        inst = Instrument(inst_name.upper())
        spec = instruments[inst]
        instruments[inst] = InstrumentSpec(
            instrument=inst,
            note=_validate_midi_7bit(note_val, f"notes.{inst.value}"),
            tune_cc=spec.tune_cc,
            decay_cc=spec.decay_cc,
            level_cc=spec.level_cc,
            ctrl_cc=spec.ctrl_cc,
        )

    inst_ccs_cfg: dict[str, dict[str, Any]] = raw.get("instrument_ccs", {})
    for inst_name, overrides in inst_ccs_cfg.items():
        inst = Instrument(inst_name.upper())
        spec = instruments[inst]
        instruments[inst] = InstrumentSpec(
            instrument=inst,
            note=spec.note,
            tune_cc=_validate_midi_7bit(overrides.get("tune", spec.tune_cc), f"{inst.value}.tune"),
            decay_cc=_validate_midi_7bit(
                overrides.get("decay", spec.decay_cc), f"{inst.value}.decay"
            ),
            level_cc=_validate_midi_7bit(
                overrides.get("level", spec.level_cc), f"{inst.value}.level"
            ),
            ctrl_cc=_validate_midi_7bit(overrides.get("ctrl", spec.ctrl_cc), f"{inst.value}.ctrl"),
        )

    global_ccs = dict(FACTORY_GLOBAL_CCS)
    for cc_name, cc_val in raw.get("global_ccs", {}).items():
        global_ccs[cc_name.lower()] = _validate_midi_7bit(cc_val, f"global_ccs.{cc_name}")

    return TR8SMap(
        channel=channel,
        port_hint=port_hint,
        instruments=instruments,
        global_ccs=global_ccs,
    )
