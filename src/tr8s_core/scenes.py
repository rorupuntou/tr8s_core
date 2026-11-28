"""Lightweight JSON scene persistence for tr8s_core patterns."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, cast

from tr8s_core.patterns import (
    INSTRUMENT_ORDER,
    SCALE_PHRYGIAN,
    LfoSpec,
    Pattern,
    Step,
    SynthStep,
    SynthTrack,
    Track,
    Waveform,
)
from tr8s_core.tr8s_map import Instrument

DEFAULT_SCENES_DIR = Path("scenes")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_VALID_WAVEFORMS: set[str] = {"sine", "tri", "saw", "sh"}


def _sanitize_scene_name(name: str) -> str:
    cleaned = name.strip()
    if not _SAFE_NAME_RE.match(cleaned):
        raise ValueError(
            f"Invalid scene name {name!r}. Use 1..64 alphanumeric, '-' or '_' characters."
        )
    return cleaned


def pattern_to_dict(pattern: Pattern) -> dict[str, Any]:
    """Serialize a Pattern into a JSON-compatible dictionary."""
    return {
        "schema_version": 1,
        "name": pattern.name,
        "seed": pattern.seed,
        "bpm": pattern.bpm,
        "swing": pattern.swing,
        "density": pattern.density,
        "tracks": {
            inst.value: {
                "muted": tr.muted,
                "locked": tr.locked,
                "gate_ms": tr.gate_ms,
                "resync_bars": tr.resync_bars,
                "steps": [
                    {
                        "active": s.active,
                        "velocity": s.velocity,
                        "probability": s.probability,
                        "ratchet": s.ratchet,
                        "flam": s.flam,
                        "cc_locks": dict(s.cc_locks),
                    }
                    for s in tr.steps
                ],
            }
            for inst, tr in pattern.tracks.items()
        },
        "lfos": [
            {
                "instrument": lfo.instrument.value,
                "param": lfo.param,
                "waveform": lfo.waveform,
                "period_steps": lfo.period_steps,
                "center": lfo.center,
                "depth": lfo.depth,
                "enabled": lfo.enabled,
            }
            for lfo in pattern.lfos
        ],
        "synth": (
            {
                "name": pattern.synth.name,
                "channel": pattern.synth.channel,
                "root": pattern.synth.root,
                "scale": list(pattern.synth.scale),
                "muted": pattern.synth.muted,
                "locked": pattern.synth.locked,
                "resync_bars": pattern.synth.resync_bars,
                "steps": [
                    {
                        "notes": list(s.notes),
                        "velocity": s.velocity,
                        "probability": s.probability,
                        "gate_steps": s.gate_steps,
                    }
                    for s in pattern.synth.steps
                ],
            }
            if pattern.synth is not None
            else None
        ),
    }


def pattern_from_dict(data: dict[str, Any]) -> Pattern:
    """Deserialize a Pattern from a JSON dictionary."""
    tracks: dict[Instrument, Track] = {}
    raw_tracks: dict[str, Any] = data.get("tracks", {})

    for inst in INSTRUMENT_ORDER:
        t_data = raw_tracks.get(inst.value)
        if t_data is None:
            tracks[inst] = Track(instrument=inst, steps=[Step() for _ in range(16)])
            continue
        steps = [
            Step(
                active=bool(s.get("active", False)),
                velocity=max(0, min(127, int(s.get("velocity", 100)))),
                probability=max(0.0, min(1.0, float(s.get("probability", 1.0)))),
                ratchet=max(1, min(4, int(s.get("ratchet", 1)))),
                flam=bool(s.get("flam", False)),
                cc_locks={
                    str(k): max(0, min(127, int(v))) for k, v in s.get("cc_locks", {}).items()
                },
            )
            for s in t_data.get("steps", [])
        ]
        if not steps:
            steps = [Step() for _ in range(16)]
        resync = t_data.get("resync_bars")
        tracks[inst] = Track(
            instrument=inst,
            steps=steps,
            muted=bool(t_data.get("muted", False)),
            locked=bool(t_data.get("locked", False)),
            gate_ms=max(1, int(t_data.get("gate_ms", 25))),
            resync_bars=int(resync) if resync is not None else None,
        )

    lfos: list[LfoSpec] = []
    for raw_lfo in data.get("lfos", []):
        wf = str(raw_lfo.get("waveform", "sine"))
        if wf not in _VALID_WAVEFORMS:
            wf = "sine"
        lfos.append(
            LfoSpec(
                instrument=Instrument(str(raw_lfo["instrument"]).upper()),
                param=str(raw_lfo["param"]),
                waveform=cast(Waveform, wf),
                period_steps=max(1, int(raw_lfo.get("period_steps", 16))),
                center=max(0, min(127, int(raw_lfo.get("center", 64)))),
                depth=max(0, min(64, int(raw_lfo.get("depth", 24)))),
                enabled=bool(raw_lfo.get("enabled", True)),
            )
        )

    synth: SynthTrack | None = None
    raw_synth = data.get("synth")
    if isinstance(raw_synth, dict):
        s_steps = [
            SynthStep(
                notes=tuple(max(0, min(127, int(n))) for n in s.get("notes", [])),
                velocity=max(0, min(127, int(s.get("velocity", 100)))),
                probability=max(0.0, min(1.0, float(s.get("probability", 1.0)))),
                gate_steps=max(0.1, min(4.0, float(s.get("gate_steps", 0.45)))),
            )
            for s in raw_synth.get("steps", [])
        ]
        s_resync = raw_synth.get("resync_bars")
        raw_scale = raw_synth.get("scale", list(SCALE_PHRYGIAN))
        synth = SynthTrack(
            name=str(raw_synth.get("name", "MS-5")),
            channel=max(0, min(15, int(raw_synth.get("channel", 0)))),
            steps=s_steps or [SynthStep() for _ in range(16)],
            root=max(24, min(72, int(raw_synth.get("root", 36)))),
            scale=tuple(int(i) for i in raw_scale) or SCALE_PHRYGIAN,
            muted=bool(raw_synth.get("muted", False)),
            locked=bool(raw_synth.get("locked", False)),
            resync_bars=int(s_resync) if s_resync is not None else None,
        )

    return Pattern(
        name=str(data.get("name", "scene")),
        seed=int(data.get("seed", 1312)),
        bpm=float(data.get("bpm", 132.0)),
        swing=max(0.5, min(0.66, float(data.get("swing", 0.52)))),
        density=max(0.0, min(1.0, float(data.get("density", 1.0)))),
        tracks=tracks,
        lfos=lfos,
        synth=synth,
    )


def save_scene(pattern: Pattern, name: str, scenes_dir: Path = DEFAULT_SCENES_DIR) -> Path:
    """Save a pattern snapshot to `scenes_dir/<name>.json`."""
    safe_name = _sanitize_scene_name(name)
    scenes_dir.mkdir(parents=True, exist_ok=True)
    path = scenes_dir / f"{safe_name}.json"
    payload = pattern_to_dict(pattern)
    payload["name"] = safe_name
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def load_scene(name: str, scenes_dir: Path = DEFAULT_SCENES_DIR) -> Pattern:
    """Load a pattern snapshot from `scenes_dir/<name>.json`."""
    safe_name = _sanitize_scene_name(name)
    path = scenes_dir / f"{safe_name}.json"
    if not path.exists():
        raise FileNotFoundError(f"Scene {safe_name!r} not found in {scenes_dir}")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return pattern_from_dict(data)


def list_scenes(scenes_dir: Path = DEFAULT_SCENES_DIR) -> list[str]:
    """Return sorted scene names available in `scenes_dir`."""
    if not scenes_dir.exists():
        return []
    return sorted(p.stem for p in scenes_dir.glob("*.json"))
