# tr8s_core

Bare-metal Python MIDI sequencer and live performance engine for hardware drum machines and analog synthesizers on Linux / NixOS.

Designed for continuous club live sets with **zero audio processing in Python** (100% MIDI scheduling, sub-millisecond timing jitter, zero-GIL external PipeWire WAV recording, and real-time Arturia BeatStep hardware control with SysEx LED feedback).

---

## Architecture & Design Principles

| Layer | Module | Responsibility |
| :--- | :--- | :--- |
| **Real-Time Clock** | `src/tr8s_core/clock.py` | Dedicated thread emitting 24 PPQN MIDI Clock (`0xF8`) using `time.perf_counter_ns()` with a 1.5 ms hybrid sleep/spin-wait loop. Measured hardware jitter: `~0.02 ms` mean, `< 0.15 ms` max. |
| **Sub-Tick Scheduler** | `src/tr8s_core/clock.py` | Min-heap event queue with deterministic priority ordering (`CLOCK < NOTE_OFF < CC < NOTE_ON`) so CC parameter step-locks always land strictly before `NOTE_ON`, and deferred `NOTE_OFF` events never collide with re-triggers. |
| **MIDI Output** | `src/tr8s_core/midi_out.py` | Port substring resolver, CC anti-duplication cache, active-note tracker, SysEx sender, and safe `panic()` (flushes all active notes + CC 123). |
| **Hardware Controller** | `src/tr8s_core/midi_in.py` | Non-blocking background listener for **Arturia BeatStep** (CNTRL mode) translating pad Note-On and rotary encoder CCs into `Command` objects, plus live SysEx LED driver (`OFF / RED / BLUE / PINK`). |
| **Command Bus** | `src/tr8s_core/commands.py` | Immutable `Command` dataclasses consumed via `queue.SimpleQueue`, decoupling the real-time clock thread from both the terminal UI and external MIDI controllers. |
| **Pattern & Procedural Engine** | `src/tr8s_core/patterns.py` | Polymetric drum tracks (1–64 steps, Euclidean generator, flams, ratchets, CC step-locks, LFOs), mono/paraphonic/303 synth tracks, 16 built-in Acid scenes, 12 legacy electro/IDM scenes, and an infinite procedural Acid track generator. |
| **Sequencer Core** | `src/tr8s_core/engine.py` | Bar-quantized scene & section transitions, instant breaks & 4-step fills, progressive `Part` generator, 4-bar organic TR-8S evolution, musical Energy/Intensity layer stripping, and 32-level Undo stack. |
| **Scene Persistence** | `src/tr8s_core/scenes.py` | Human-readable JSON snapshot serialization (`scenes/*.json`) preserving drum tracks, LFOs, synth tracks, micro-offsets, and polymetric lengths. |
| **Zero-GIL Audio Recorder** | `src/tr8s_core/recorder.py` | Delegates 24-bit/48 kHz WAV recording to an external `pw-record` subprocess via PipeWire (`wpctl` auto-discovery: prefers `Volt 276`, falls back to `TR-8S`). |
| **Event-Driven TUI** | `src/tr8s_core/cli.py` | Raw `termios` + minimal ANSI dashboard redrawn strictly on bar/state changes (no polling redraw loops). |

### Why MIDI Start/Stop (`0xFA`/`0xFC`) is Disabled by Default

When chaining external hardware synthesizers downstream of a drum machine (`TR-8S → MS-5 → Poly D → TD-3`), sending `MIDI START (0xFA)` causes downstream synths with internal sequencers (such as the Behringer TD-3 or Poly D) to auto-start their own stored sequences and ignore incoming MIDI notes.

`tr8s_core` therefore defaults to **clock-only transport** (sending 24 PPQN `0xF8` for synced delays/LFOs/arpeggiators plus all Note/CC events, without `0xFA`/`0xFC`). Pass `--send-transport` if you explicitly need hardware transport Start/Stop.

---

## Reference Hardware Rig & Signal Routing

### MIDI Routing (USB + 5-Pin DIN Daisy Chain)

```text
[Linux / NixOS Laptop running tr8s_core]
   ├── USB MIDI IN/OUT ──► Arturia BeatStep (CNTRL mode: Pads + Encoders + SysEx LEDs)
   └── USB MIDI OUT ─────► Roland TR-8S (MIDI CH 10 | Soft Thru: ON | Omni Mode: OFF)
                              └── MIDI OUT (DIN)
                                    └──► Behringer MS-5 (MIDI IN, CH 1)
                                           └── MIDI THRU (DIN)
                                                 └──► Behringer Poly D (MIDI IN, CH 15 via SysEx)
                                                        └── MIDI THRU (DIN)
                                                              └──► Behringer TD-3 (MIDI IN, CH 2)
```

> **Important:** All devices in a `MIDI THRU` daisy chain must remain powered on so the hardware thru buffer forwards MIDI data downstream.

### Audio Routing (Zero Feedback Recording)

```text
Roland TR-8S (MIX OUT L/R) ───────► Mixer CH 1–2 (Stereo Link, Gain 0 dB)
Behringer TD-3 (OUTPUT Mono) ─────► Mixer CH 3   (Mono Center, Gain 0 dB)
Behringer MS-5 (OUTPUT L Mono) ───► Mixer CH 4   (Mono Center, Gain 0 dB)
Behringer Poly D (OUTPUT L/R) ────► Mixer CH 5–6 (Stereo Link, Gain +12 dB, HPF 120 Hz)
                                        │
                                        ├──► MASTER OUT L/R (XLR) ──► Subwoofer (80 Hz X-over) ──► Monitors
                                        └──► AUX 1/2 (Post-Fader) ──► Audio Interface (Volt 276) ──► PC WAV Rec
```

### Hardware-Specific Notes

* **Roland TR-8S:** Load an empty pattern on the TR-8S so `tr8s_core` owns all drum triggers on CH 10. Set `UTILITY → MIDI → Soft Thru: ON` and **`Omni Mode: OFF`** (otherwise synth notes on other channels trigger TR-8S kit instruments). Custom note/CC maps can be overridden via `--config <file.toml>`.
* **Behringer TD-3 (303 Acid):**
  * **Accent** triggers reliably at MIDI `velocity >= 100` (`engine.py` dispatches the `acid` track at `1.0x` velocity headroom so accents are never attenuated below 100).
  * **Slide (legato glide)** triggers when `gate_steps > 1.0` (overlapping the next step's `NOTE_ON`).
  * Keep the TD-3 stopped in `PATTERN PLAY` with sync set to `INT` (`BACK + WRITE/NEXT` → key `1`).
* **Behringer Poly D:**
  * Assign MIDI channel over the DIN chain using `tr8s-core polyd-set-channel --channel 15`, which transmits the 0-indexed SysEx command `F0 00 20 32 00 01 0C 00 0E 01 <ch-1> <ch-1> F7`.
  * Keep `ARP` and `PLAY` off for pure MIDI slave mode (or mute CH 15 from `tr8s_core` and press `PLAY` on the Poly D to run its internal 32-step sequencer synced to the incoming 24 PPQN clock).
  * Because Poly D outputs `-10 dBV` (quieter than `+4 dBu` gear), give it `+10` to `+15 dB` preamp gain and a `120 Hz` HPF on the mixer so paraphonic chords sit cleanly above the kick and 303 bass.
* **Arturia BeatStep (Original):**
  * Uses a 2-diode hardware LED matrix per pad (`0x00` OFF, `0x01` RED, `0x10` BLUE, `0x11` PINK) controlled via Arturia SysEx `F0 00 20 6B 7F 42 02 00 10 <0x70..0x7F> <color> F7`.
  * Because BeatStep firmware wipes a pad's LED on physical release (`note_off`), `BeatStepController` automatically re-asserts the desired LED color 25 ms after `note_off`.

---

## Installation & Environment (NixOS / Linux)

`python-rtmidi` requires a C++ toolchain and ALSA headers. The repository includes a declarative `shell.nix` exposing `gcc`, `pkg-config`, `alsa-lib`, and `alsa-utils`.

```fish
git clone https://github.com/rorupuntou/tr8s_core.git
cd tr8s_core
nix-shell --run "uv sync"
```

Verify available MIDI ports:

```fish
nix-shell --run "uv run tr8s-core ports"
```

---

## CLI Subcommands

```fish
# List ALSA/rtmidi MIDI output ports
nix-shell --run "uv run tr8s-core ports"

# Hardware timing & connectivity tests
nix-shell --run "uv run tr8s-core ping --bpm 131 --bars 2"
nix-shell --run "uv run tr8s-core synth-ping --channel 1 --bars 2"
nix-shell --run "uv run tr8s-core poly-ping --channel 15 --bars 2"

# Reassign Behringer Poly D MIDI channel via SysEx
nix-shell --run "uv run tr8s-core polyd-set-channel --channel 15"

# Inspect incoming MIDI notes/CCs from Arturia BeatStep
nix-shell --run "uv run tr8s-core beatstep-test"

# Batch-generate 16 fresh procedural Acid scenes into scenes/gen_*.json
nix-shell --run "uv run tr8s-core gen-pack --count 16"

# Manage saved scenes & setlist groups
nix-shell --run "uv run tr8s-core scenes groups"
nix-shell --run "uv run tr8s-core scenes mkdir club_2027"
nix-shell --run "uv run tr8s-core scenes rename gen_chicago_0436 club_2027/opener"
nix-shell --run "uv run tr8s-core scenes delete gen_sub_2909"
nix-shell --run "uv run tr8s-core scenes prune"

# Launch locked to a curated setlist group
nix-shell --run "uv run tr8s-core run --group club_2027"

# Launch the live sequencer dashboard (default: 01_acid_house, groove, CH 10/1/2/15)
nix-shell --run "uv run tr8s-core run"

# Example: running TD-3 on CH 1 with MS-5 disabled
nix-shell --run "uv run tr8s-core run --archetype 01_acid_house --section groove --acid-channel 1 --poly-channel 15 --no-synth"
```

---

## Live Controls

### Arturia BeatStep Mapping (`CNTRL` Mode)

Minimal dark-club LED scheme: **OFF** = ready/playing, **BLUE** = active section, **RED** = muted/cut/break, **PINK** = queued scene or momentary action flash.

| Pad | Action | LED State |
| :---: | :--- | :--- |
| **1** | Section `GROOVE` | `BLUE` when active |
| **2** | Section `PEAK` | `BLUE` when active |
| **3** | Instant `BREAK` (drops kick immediately) | `RED` when active |
| **4** | Instant `BREAK CUT` (cuts BD + SD + HC; press again for drop) | `RED` when cut |
| **5** | Instant 4-step `FILL NOW` | Flash `PINK` |
| **6** | Generate next progressive `Part` (`P2`, `P3`, `P4`...) | Flash `PINK` |
| **7** | `Undo` (32-level stack) | Flash `PINK` |
| **8** | Queue next Acid scene (cycles built-in 16 + `scenes/gen_*.json`) | Solid `PINK` while queued |
| **9** | Mute `BD` (Kick) | `RED` when muted |
| **10** | Mute `TD-3` (Acid) | `RED` when muted |
| **11** | Mute `MS-5` (Mono Synth) | `RED` when muted |
| **12** | Mute `Poly D` (Paraphonic Synth) | `RED` when muted |
| **13** | Subtle TR-8S drum tweak | Flash `PINK` |
| **14** | Radical TR-8S new beat (6 club styles) | Flash `PINK` |
| **15** | Subtle TD-3 acid mutation (accents, slide chains, octave pops) | Flash `PINK` |
| **16** | Radical TD-3 new 303 line (6 archetypes incl. 12-step polymetric) | Flash `PINK` |

**Top Encoders (Knobs 1–8):**
`1 (CC 10)`: Musical Energy/Intensity (`0%..100%`) · `2 (CC 74)`: BPM (`118..140`) · `3 (CC 71)`: Swing · `4 (CC 76)`: Velocity Headroom · `5 (CC 77)`: TR-8S Reverb · `6 (CC 93)`: TR-8S Delay · `7 (CC 73)`: TR-8S Scatter Depth · `8 (CC 75)`: TR-8S Master FX Ctrl.

### Keyboard Controls (TUI)

* **Track Mutes:** `1`–`9`, `0`, `'` (TR-8S BD..RC) · `d` (TD-3) · `b` (MS-5) · `v` (Poly D)
* **Sections & Drops:** `w` Pad · `e` Bass · `r` Pulse · `t` Groove · `y` Peak · `u` Instant Break · `K` Instant Break Cut · `F` Instant 4-step Fill · `B` Generate New Part
* **Live Variations *(lowercase = subtle / UPPERCASE = radical)*:** `i`/`I` TR-8S · `j`/`J` TD-3 · `n`/`N` MS-5 · `p`/`P` Poly D · `m`/`M` All
* **Scenes & Procedural Generator:** `a`/`A` Next/Prev track (16 built-in Acid + `scenes/gen_*.json`) · `G` Generate new procedural Acid track live · `s` Save current jam to `scenes/` · `z` Undo · `x` Reset
* **Global & Recording:** `Space` Pause/Resume · `-`/`+` BPM · `,`/`.` Musical Energy (`0%..100%`) · `L` BPM Lock · `c` Toggle CC Automation · `R` Toggle 24-bit/48 kHz WAV Recording · `:` Colon Command Mode (`:gen <style>`, `:arch <name>`, `:go <1-16>`, `:bpm <val>`, `:len <trk> <n>`, `:save <name>`, `:load <name>`, `:q`)
* **Exit:** `Ctrl+C` or `:q` *(bare `q` is intentionally disabled to prevent accidental exits next to `w`)*

---

## Development & Verification

```fish
nix-shell --run "uv run ruff format src tests; and uv run ruff check src tests; and uv run mypy src tests; and uv run pytest -v"
```
