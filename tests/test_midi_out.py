"""Unit tests for MidiOut CC deduplication, note tracking, and panic cleanup."""

from __future__ import annotations

import mido
import pytest

from tr8s_core.midi_out import ALL_NOTES_OFF_CC, MidiOut, resolve_port_name


class FakePort:
    def __init__(self) -> None:
        self.messages: list[mido.Message] = []
        self.closed = False

    def send(self, message: mido.Message) -> None:
        self.messages.append(message)

    def close(self) -> None:
        self.closed = True


def test_resolve_port_name_matches_substring() -> None:
    ports = [
        "Midi Through:Midi Through Port-0 14:0",
        "TR-8S:TR-8S MIDI 1 24:0",
        "TR-8S:TR-8S MIDI 2 24:1",
    ]
    assert resolve_port_name("tr-8s midi 1", ports=ports) == "TR-8S:TR-8S MIDI 1 24:0"


def test_resolve_port_name_errors_when_missing() -> None:
    with pytest.raises(LookupError):
        resolve_port_name("TR-8S MIDI 1", ports=["Midi Through:0"])


def test_cc_deduplication_and_force() -> None:
    port = FakePort()
    out = MidiOut(port)

    assert out.send_cc(9, 20, 64) is True
    assert out.send_cc(9, 20, 64) is False
    assert out.send_cc(9, 20, 65) is True
    assert out.send_cc(9, 20, 65, force=True) is True

    assert len(port.messages) == 3
    assert [m.value for m in port.messages] == [64, 65, 65]


def test_panic_flushes_active_notes_and_sends_stop() -> None:
    port = FakePort()
    out = MidiOut(port)

    out.send_note_on(9, 36, 120)
    out.send_note_on(9, 42, 90)
    out.send_note_off(9, 42)  # already released

    port.messages.clear()
    out.panic(send_stop=True)

    types = [m.type for m in port.messages]
    assert types == ["note_off", "control_change", "stop"]
    assert port.messages[0].note == 36
    assert port.messages[1].control == ALL_NOTES_OFF_CC
    assert port.messages[1].channel == 9
