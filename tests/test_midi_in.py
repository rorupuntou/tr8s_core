"""Unit tests for Arturia BeatStep MIDI-in translation and SysEx LED state mapping."""

from __future__ import annotations

import mido

from tr8s_core.commands import (
    LoadArchetype,
    MutateAcid,
    MutateDrums,
    SetBpm,
    SetDensity,
    SetGlobalCC,
    SetSection,
    ToggleAcidMute,
    TogglePartB,
    TriggerFillNow,
    TriggerMacro,
    Undo,
)
from tr8s_core.midi_in import (
    LED_BLUE,
    LED_OFF,
    LED_PINK,
    LED_RED,
    build_beatstep_led_sysex,
    note_to_beatstep_pad,
    translate_beatstep_message,
)


def test_beatstep_pad_mapping_supports_mpc_and_chromatic_presets() -> None:
    # MPC layout: top row 44..51 -> Pads 1..8, bottom row 36..43 -> Pads 9..16.
    assert note_to_beatstep_pad(44) == 1
    assert note_to_beatstep_pad(51) == 8
    assert note_to_beatstep_pad(36) == 9
    assert note_to_beatstep_pad(43) == 16
    # Chromatic layout: 60..75 -> Pads 1..16.
    assert note_to_beatstep_pad(60) == 1
    assert note_to_beatstep_pad(75) == 16
    assert note_to_beatstep_pad(12) is None


def test_beatstep_led_sysex_payload() -> None:
    assert build_beatstep_led_sysex(1, LED_RED) == (
        0x00,
        0x20,
        0x6B,
        0x7F,
        0x42,
        0x02,
        0x00,
        0x10,
        0x70,
        0x01,
    )
    assert build_beatstep_led_sysex(2, LED_BLUE)[-2:] == (0x71, 0x10)
    assert build_beatstep_led_sysex(16, LED_PINK)[-2:] == (0x7F, 0x11)
    assert build_beatstep_led_sysex(8, LED_OFF)[-2:] == (0x77, 0x00)


def test_translate_beatstep_pads_and_encoders() -> None:
    # Top row (Pads 1..8 = notes 44..51).
    assert translate_beatstep_message(mido.Message("note_on", note=44, velocity=100)) == SetSection(
        "groove"
    )
    assert translate_beatstep_message(mido.Message("note_on", note=45, velocity=100)) == SetSection(
        "peak"
    )
    assert translate_beatstep_message(mido.Message("note_on", note=46, velocity=100)) == SetSection(
        "break"
    )
    assert translate_beatstep_message(
        mido.Message("note_on", note=47, velocity=100)
    ) == TriggerMacro("break_cut")
    assert (
        translate_beatstep_message(mido.Message("note_on", note=48, velocity=100))
        == TriggerFillNow()
    )
    assert (
        translate_beatstep_message(mido.Message("note_on", note=49, velocity=100)) == TogglePartB()
    )
    assert translate_beatstep_message(mido.Message("note_on", note=50, velocity=100)) == Undo()
    assert translate_beatstep_message(
        mido.Message("note_on", note=51, velocity=100),
        on_next_track=lambda: LoadArchetype("02_acid_jack"),
    ) == LoadArchetype("02_acid_jack")

    # Bottom row (Pads 9..16 = notes 36..43).
    assert (
        translate_beatstep_message(mido.Message("note_on", note=37, velocity=100))
        == ToggleAcidMute()
    )
    assert translate_beatstep_message(
        mido.Message("note_on", note=40, velocity=100)
    ) == MutateDrums(intensity=0.22, regenerate=False)
    assert translate_beatstep_message(
        mido.Message("note_on", note=41, velocity=100)
    ) == MutateDrums(intensity=0.85, regenerate=True)
    assert translate_beatstep_message(mido.Message("note_on", note=42, velocity=100)) == MutateAcid(
        intensity=0.22, regenerate=False
    )
    assert translate_beatstep_message(mido.Message("note_on", note=43, velocity=100)) == MutateAcid(
        regenerate=True
    )

    # Velocity 0 note_on (pad release) is ignored.
    assert translate_beatstep_message(mido.Message("note_on", note=44, velocity=0)) is None

    # Encoders: Knob 1 (CC 10) = Intensity/Density, Knob 2 (CC 74) = BPM, Knob 5 (CC 77) = Reverb.
    assert translate_beatstep_message(
        mido.Message("control_change", control=10, value=0)
    ) == SetDensity(0.0)
    assert translate_beatstep_message(
        mido.Message("control_change", control=10, value=127)
    ) == SetDensity(1.0)
    assert translate_beatstep_message(
        mido.Message("control_change", control=74, value=0)
    ) == SetBpm(118.0)
    assert translate_beatstep_message(
        mido.Message("control_change", control=74, value=127)
    ) == SetBpm(140.0)
    assert translate_beatstep_message(
        mido.Message("control_change", control=77, value=64)
    ) == SetGlobalCC("reverb_level", 64)
