"""Low-jitter master MIDI clock with sub-tick event scheduling."""

from __future__ import annotations

import heapq
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum

from tr8s_core.midi_out import MidiOut

PPQN = 24
STEPS_PER_BEAT = 4
TICKS_PER_STEP = PPQN // STEPS_PER_BEAT  # 6 ticks per 16th note
NS_PER_SECOND = 1_000_000_000
DEFAULT_SPIN_WINDOW_NS = 1_500_000  # 1.5 ms final busy-wait window
MIN_BPM = 40.0
MAX_BPM = 240.0


class EventPriority(IntEnum):
    """Dispatch priority for events scheduled at the same nanosecond timestamp."""

    CLOCK = 0
    NOTE_OFF = 1
    CC = 2
    NOTE_ON = 3


@dataclass(order=True, slots=True)
class ScheduledEvent:
    """An event queued on the sub-tick scheduler min-heap."""

    timestamp_ns: int
    priority: int
    seq: int
    callback: Callable[[], None] = field(compare=False)


@dataclass(slots=True)
class ClockStats:
    """Runtime timing diagnostics collected by the clock thread."""

    ticks_sent: int = 0
    steps_dispatched: int = 0
    max_jitter_ns: int = 0
    total_abs_jitter_ns: int = 0

    @property
    def max_jitter_ms(self) -> float:
        return self.max_jitter_ns / 1_000_000.0

    @property
    def mean_jitter_ms(self) -> float:
        if self.ticks_sent == 0:
            return 0.0
        return (self.total_abs_jitter_ns / self.ticks_sent) / 1_000_000.0


StepCallback = Callable[[int, int, int], None]


def tick_duration_ns(bpm: float) -> int:
    """Return the duration of a single 24-PPQN MIDI clock tick in nanoseconds."""
    return round((60.0 / (bpm * PPQN)) * NS_PER_SECOND)


class ClockEngine:
    """Dedicated-thread MIDI clock (24 PPQN) with sub-tick min-heap scheduler.

    Uses `perf_counter_ns` + hybrid sleep (coarse OS sleep followed by a short
    busy-wait window) so MIDI timing stays rock-solid independent of terminal I/O.
    """

    def __init__(
        self,
        midi_out: MidiOut,
        *,
        bpm: float = 132.0,
        send_transport: bool = True,
        on_step: StepCallback | None = None,
        spin_window_ns: int = DEFAULT_SPIN_WINDOW_NS,
        now_ns: Callable[[], int] = time.perf_counter_ns,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._midi_out = midi_out
        self._bpm = self._clamp_bpm(bpm)
        self._send_transport = send_transport
        self._on_step = on_step
        self._spin_window_ns = max(0, spin_window_ns)
        self._now_ns = now_ns
        self._sleep_fn = sleep_fn

        self._heap: list[ScheduledEvent] = []
        self._seq = 0
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.stats = ClockStats()

    @staticmethod
    def _clamp_bpm(bpm: float) -> float:
        return max(MIN_BPM, min(MAX_BPM, float(bpm)))

    @property
    def bpm(self) -> float:
        with self._lock:
            return self._bpm

    def set_bpm(self, bpm: float) -> float:
        """Update BPM smoothly on the fly; takes effect on the next clock tick."""
        clamped = self._clamp_bpm(bpm)
        with self._lock:
            self._bpm = clamped
        return clamped

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def schedule(
        self,
        timestamp_ns: int,
        priority: EventPriority,
        callback: Callable[[], None],
    ) -> None:
        """Enqueue a callback at an exact nanosecond timestamp."""
        with self._lock:
            event = ScheduledEvent(
                timestamp_ns=timestamp_ns,
                priority=int(priority),
                seq=self._seq,
                callback=callback,
            )
            self._seq += 1
            heapq.heappush(self._heap, event)

    def start(self, *, max_ticks: int | None = None) -> None:
        """Start the clock loop on a dedicated background thread."""
        if self.is_running:
            raise RuntimeError("ClockEngine is already running.")
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self.run_blocking,
            kwargs={"max_ticks": max_ticks},
            name="tr8s-clock",
            daemon=True,
        )
        self._thread.start()

    def stop(self, *, panic: bool = True, timeout: float = 2.0) -> None:
        """Signal the clock loop to stop, join the thread, and clean up MIDI state."""
        self._stop_event.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=timeout)
        self._thread = None
        with self._lock:
            self._heap.clear()
        if panic:
            self._midi_out.panic(send_stop=self._send_transport)

    def run_blocking(self, *, max_ticks: int | None = None) -> None:
        """Run the clock + scheduler loop in the current thread until stopped."""
        self._stop_event.clear()
        self.stats = ClockStats()
        with self._lock:
            self._heap.clear()

        start_ns = self._now_ns()
        if self._send_transport:
            self._midi_out.send_start()

        tick_index = 0
        next_tick_ns = start_ns

        try:
            while not self._stop_event.is_set():
                if max_ticks is not None and tick_index >= max_ticks:
                    break

                # Schedule the next clock tick on the heap if it's time to queue it.
                step_callback = self._on_step
                current_tick_ns = next_tick_ns
                current_tick_idx = tick_index
                current_tick_dur = tick_duration_ns(self.bpm)

                self._enqueue_tick(
                    tick_index=current_tick_idx,
                    tick_ns=current_tick_ns,
                    step_dur_ns=current_tick_dur * TICKS_PER_STEP,
                    step_callback=step_callback,
                )

                next_tick_ns = current_tick_ns + current_tick_dur
                tick_index += 1

                # Drain all events up to (just before) the next tick timestamp.
                while not self._stop_event.is_set():
                    next_event = self._peek_next_event()
                    if next_event is None or next_event.timestamp_ns >= next_tick_ns:
                        break
                    self._wait_until(next_event.timestamp_ns)
                    if self._stop_event.is_set():
                        break
                    event = self._pop_next_event()
                    if event is not None:
                        event.callback()
        finally:
            with self._lock:
                self._heap.clear()

    def _enqueue_tick(
        self,
        *,
        tick_index: int,
        tick_ns: int,
        step_dur_ns: int,
        step_callback: StepCallback | None,
    ) -> None:
        def _dispatch_tick() -> None:
            actual_ns = self._now_ns()
            jitter = abs(actual_ns - tick_ns)
            self.stats.ticks_sent += 1
            self.stats.total_abs_jitter_ns += jitter
            if jitter > self.stats.max_jitter_ns:
                self.stats.max_jitter_ns = jitter

            self._midi_out.send_clock()

            if step_callback is not None and (tick_index % TICKS_PER_STEP == 0):
                step_idx = tick_index // TICKS_PER_STEP
                self.stats.steps_dispatched += 1
                step_callback(step_idx, tick_ns, step_dur_ns)

        self.schedule(tick_ns, EventPriority.CLOCK, _dispatch_tick)

    def _peek_next_event(self) -> ScheduledEvent | None:
        with self._lock:
            return self._heap[0] if self._heap else None

    def _pop_next_event(self) -> ScheduledEvent | None:
        with self._lock:
            return heapq.heappop(self._heap) if self._heap else None

    def _wait_until(self, target_ns: int) -> None:
        while not self._stop_event.is_set():
            remaining_ns = target_ns - self._now_ns()
            if remaining_ns <= 0:
                return
            if remaining_ns > self._spin_window_ns:
                coarse_s = (remaining_ns - self._spin_window_ns) / NS_PER_SECOND
                # Cap coarse sleep so stop() remains responsive even at very low BPM.
                self._sleep_fn(min(coarse_s, 0.05))
            else:
                # Final sub-millisecond busy-wait spin.
                while not self._stop_event.is_set() and self._now_ns() < target_ns:
                    pass
                return
