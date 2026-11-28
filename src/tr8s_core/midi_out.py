"""MIDI output port management with CC deduplication and safe panic shutdown."""

from __future__ import annotations

from collections.abc import Sequence
from types import TracebackType
from typing import Protocol

import mido

from tr8s_core.tr8s_map import DEFAULT_PORT_HINT

ALL_NOTES_OFF_CC = 123

# Pre-allocated realtime messages to avoid per-tick object churn.
_MSG_CLOCK = mido.Message("clock")
_MSG_START = mido.Message("start")
_MSG_STOP = mido.Message("stop")


class MidiPort(Protocol):
    """Minimal protocol satisfied by mido output ports and test doubles."""

    def send(self, message: mido.Message) -> None: ...

    def close(self) -> None: ...


def list_output_ports() -> list[str]:
    """Return all available ALSA/rtmidi output port names."""
    return list(mido.get_output_names())


def resolve_port_name(
    hint: str = DEFAULT_PORT_HINT,
    ports: Sequence[str] | None = None,
) -> str:
    """Find the first MIDI output port matching `hint` (case-insensitive substring)."""
    available = list(ports) if ports is not None else list_output_ports()
    if not available:
        raise RuntimeError("No MIDI output ports detected.")

    needle = hint.lower()
    for name in available:
        if needle in name.lower():
            return name

    formatted = ", ".join(repr(p) for p in available)
    raise LookupError(f"No MIDI output port matching {hint!r}. Available ports: {formatted}")


class MidiOut:
    """Thin MIDI output wrapper with CC deduplication and active-note tracking."""

    def __init__(self, port: MidiPort, port_name: str = "<custom>") -> None:
        self._port = port
        self.port_name = port_name
        self._cc_cache: dict[tuple[int, int], int] = {}
        self._active_notes: set[tuple[int, int]] = set()
        self._used_channels: set[int] = set()
        self._closed = False

    @classmethod
    def open(cls, hint: str = DEFAULT_PORT_HINT) -> MidiOut:
        """Open a hardware MIDI output port matching `hint`."""
        port_name = resolve_port_name(hint)
        port = mido.open_output(port_name)
        return cls(port=port, port_name=port_name)

    def send_clock(self) -> None:
        """Emit a MIDI Timing Clock (0xF8) message."""
        self._port.send(_MSG_CLOCK)

    def send_start(self) -> None:
        """Emit a MIDI Start (0xFA) message."""
        self._port.send(_MSG_START)

    def send_stop(self) -> None:
        """Emit a MIDI Stop (0xFC) message."""
        self._port.send(_MSG_STOP)

    def send_sysex(self, data: Sequence[int]) -> None:
        """Emit a MIDI System Exclusive message (`data` excludes leading 0xF0 and trailing 0xF7)."""
        payload = tuple(max(0, min(127, int(b))) for b in data)
        self._port.send(mido.Message("sysex", data=payload))

    def send_note_on(self, channel: int, note: int, velocity: int) -> None:
        """Emit a Note On message and track it for safe panic cleanup."""
        clamped_vel = max(0, min(127, velocity))
        self._port.send(mido.Message("note_on", channel=channel, note=note, velocity=clamped_vel))
        self._used_channels.add(channel)
        if clamped_vel > 0:
            self._active_notes.add((channel, note))
        else:
            self._active_notes.discard((channel, note))

    def send_note_off(self, channel: int, note: int) -> None:
        """Emit a Note Off message and remove it from active tracking."""
        self._port.send(mido.Message("note_off", channel=channel, note=note, velocity=0))
        self._active_notes.discard((channel, note))

    def send_cc(self, channel: int, control: int, value: int, *, force: bool = False) -> bool:
        """Emit a Control Change message if its value changed (or `force=True`).

        Returns True if a message was actually transmitted.
        """
        clamped_val = max(0, min(127, value))
        key = (channel, control)
        if not force and self._cc_cache.get(key) == clamped_val:
            return False
        self._cc_cache[key] = clamped_val
        self._used_channels.add(channel)
        self._port.send(
            mido.Message("control_change", channel=channel, control=control, value=clamped_val)
        )
        return True

    def clear_cc_cache(self) -> None:
        """Clear cached CC values so subsequent sends are forced to the hardware."""
        self._cc_cache.clear()

    def panic(self, *, send_stop: bool = True) -> None:
        """Silence all active notes and optionally transmit MIDI Stop."""
        for channel, note in sorted(self._active_notes):
            self._port.send(mido.Message("note_off", channel=channel, note=note, velocity=0))
        self._active_notes.clear()

        for channel in sorted(self._used_channels):
            self._port.send(
                mido.Message(
                    "control_change",
                    channel=channel,
                    control=ALL_NOTES_OFF_CC,
                    value=0,
                )
            )

        if send_stop:
            self._port.send(_MSG_STOP)

    def close(self) -> None:
        """Close the underlying MIDI port idempotently."""
        if not self._closed:
            self._closed = True
            self._port.close()

    def __enter__(self) -> MidiOut:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()
