"""Unit tests for TR-8S MIDI note and CC mapping."""

from pathlib import Path

import pytest

from tr8s_core.tr8s_map import DEFAULT_MIDI_CHANNEL, GlobalCC, Instrument, load_tr8s_map


def test_factory_defaults() -> None:
    tr8s = load_tr8s_map()
    assert tr8s.channel == DEFAULT_MIDI_CHANNEL
    assert tr8s.note_for(Instrument.BD) == 36
    assert tr8s.note_for("sd") == 38
    assert tr8s.note_for(Instrument.CH) == 42
    assert tr8s.note_for(Instrument.OH) == 46
    assert tr8s.cc_for(Instrument.BD, "tune") == 20
    assert tr8s.cc_for(Instrument.BD, "ctrl") == 96
    assert tr8s.cc_for(Instrument.RC, "ctrl") == 110
    assert tr8s.global_cc("scatter_depth") == int(GlobalCC.SCATTER_DEPTH)
    assert tr8s.global_cc("reverb_level") == 91


def test_toml_overrides(tmp_path: Path) -> None:
    cfg = tmp_path / "custom_tr8s.toml"
    cfg.write_text(
        """
[midi]
channel = 11
port_hint = "TR-8S MIDI 2"

[notes]
BD = 40
SD = 41

[instrument_ccs.BD]
ctrl = 115

[global_ccs]
scatter_depth = 75
""",
        encoding="utf-8",
    )

    tr8s = load_tr8s_map(cfg)
    assert tr8s.channel == 10  # 1-based 11 -> 0-based 10
    assert tr8s.port_hint == "TR-8S MIDI 2"
    assert tr8s.note_for(Instrument.BD) == 40
    assert tr8s.note_for(Instrument.SD) == 41
    assert tr8s.note_for(Instrument.CH) == 42  # unchanged default
    assert tr8s.cc_for(Instrument.BD, "ctrl") == 115
    assert tr8s.cc_for(Instrument.BD, "tune") == 20  # unchanged default
    assert tr8s.global_cc("scatter_depth") == 75


def test_invalid_channel_rejected(tmp_path: Path) -> None:
    cfg = tmp_path / "bad.toml"
    cfg.write_text("[midi]\nchannel = 17\n", encoding="utf-8")
    with pytest.raises(ValueError, match="1..16"):
        load_tr8s_map(cfg)


def test_invalid_note_rejected(tmp_path: Path) -> None:
    cfg = tmp_path / "bad_note.toml"
    cfg.write_text("[notes]\nBD = 200\n", encoding="utf-8")
    with pytest.raises(ValueError, match="0..127"):
        load_tr8s_map(cfg)
