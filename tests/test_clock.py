"""Deterministic unit tests for ClockEngine sub-tick scheduling and tempo changes."""

from __future__ import annotations

import mido

from tr8s_core.clock import ClockEngine, EventPriority, tick_duration_ns
from tr8s_core.midi_out import MidiOut


class FakePort:
    def __init__(self) -> None:
        self.events: list[tuple[int, mido.Message]] = []

    def send(self, message: mido.Message) -> None:
        self.events.append((len(self.events), message))

    def close(self) -> None:
        pass


class FakeTimer:
    """Deterministic virtual clock so tests run instantaneously without OS sleep."""

    def __init__(self, start_ns: int = 1_000_000_000) -> None:
        self.now = start_ns

    def now_ns(self) -> int:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(1, round(seconds * 1_000_000_000))


def test_clock_emits_start_and_24_ppqn_ticks() -> None:
    timer = FakeTimer()
    port = FakePort()
    midi_out = MidiOut(port)
    steps_seen: list[int] = []

    clock = ClockEngine(
        midi_out,
        bpm=120.0,
        send_transport=True,
        on_step=lambda step, _t, _d: steps_seen.append(step),
        spin_window_ns=0,
        now_ns=timer.now_ns,
        sleep_fn=timer.sleep,
    )
    clock.run_blocking(max_ticks=24)

    types = [msg.type for _, msg in port.events]
    assert types[0] == "start"
    assert types.count("clock") == 24
    assert steps_seen == [0, 1, 2, 3]
    assert clock.stats.ticks_sent == 24
    assert clock.stats.steps_dispatched == 4


def test_subtick_priority_orders_cc_before_note_on_and_handles_deferred_note_off() -> None:
    timer = FakeTimer()
    port = FakePort()
    midi_out = MidiOut(port)
    dispatch_log: list[str] = []

    clock: ClockEngine

    def on_step(step: int, step_ns: int, step_dur_ns: int) -> None:
        if step != 0:
            return
        # Intentionally schedule NOTE_ON before CC at the exact same timestamp;
        # priority ordering must still dispatch CC before NOTE_ON.
        clock.schedule(step_ns, EventPriority.NOTE_ON, lambda: dispatch_log.append("note_on"))
        clock.schedule(step_ns, EventPriority.CC, lambda: dispatch_log.append("cc"))
        clock.schedule(
            step_ns + (step_dur_ns // 3),
            EventPriority.NOTE_OFF,
            lambda: dispatch_log.append("note_off"),
        )

    clock = ClockEngine(
        midi_out,
        bpm=132.0,
        send_transport=False,
        on_step=on_step,
        spin_window_ns=0,
        now_ns=timer.now_ns,
        sleep_fn=timer.sleep,
    )
    clock.run_blocking(max_ticks=6)

    assert dispatch_log == ["cc", "note_on", "note_off"]


def test_live_bpm_change_updates_tick_interval() -> None:
    timer = FakeTimer()
    port = FakePort()
    midi_out = MidiOut(port)
    tick_timestamps: list[int] = []

    clock: ClockEngine

    def on_step(step: int, step_ns: int, _dur: int) -> None:
        tick_timestamps.append(step_ns)
        if step == 1:
            clock.set_bpm(150.0)

    clock = ClockEngine(
        midi_out,
        bpm=120.0,
        send_transport=False,
        on_step=on_step,
        spin_window_ns=0,
        now_ns=timer.now_ns,
        sleep_fn=timer.sleep,
    )
    clock.run_blocking(max_ticks=18)

    assert len(tick_timestamps) == 3
    first_step_dur = tick_timestamps[1] - tick_timestamps[0]
    second_step_dur = tick_timestamps[2] - tick_timestamps[1]
    assert first_step_dur == tick_duration_ns(120.0) * 6
    # Step 1 triggers set_bpm(150.0) on tick 6 (whose tick_dur was already computed at 120),
    # so ticks 7..11 run at 150 BPM -> 1 tick at 120 + 5 ticks at 150.
    expected_second = tick_duration_ns(120.0) + 5 * tick_duration_ns(150.0)
    assert second_step_dur == expected_second
