"""Lightweight JSON scene & group/setlist persistence for tr8s_core patterns."""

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
_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_VALID_WAVEFORMS: set[str] = {"sine", "tri", "saw", "sh"}


def _sanitize_segment(segment: str, *, label: str = "name") -> str:
    cleaned = segment.strip()
    if not _SEGMENT_RE.match(cleaned):
        raise ValueError(
            f"Invalid {label} {segment!r}. Use 1..64 alphanumeric, '-' or '_' characters."
        )
    return cleaned


def _sanitize_scene_name(name: str) -> str:
    """Validate `<scene>` or `<group>/<scene>` without allowing path traversal."""
    cleaned = name.strip().strip("/")
    if not cleaned:
        raise ValueError(f"Invalid scene name {name!r}.")
    parts = cleaned.split("/")
    if len(parts) == 1:
        return _sanitize_segment(parts[0], label="scene name")
    if len(parts) == 2:
        grp = _sanitize_segment(parts[0], label="group name")
        scn = _sanitize_segment(parts[1], label="scene name")
        return f"{grp}/{scn}"
    raise ValueError(f"Invalid scene name {name!r}. Use '<scene>' or '<group>/<scene>'.")


def _scene_path(name: str, scenes_dir: Path) -> tuple[str, Path]:
    safe_name = _sanitize_scene_name(name)
    return safe_name, scenes_dir / f"{safe_name}.json"


def _synth_to_dict(synth: SynthTrack | None) -> dict[str, Any] | None:
    if synth is None:
        return None
    return {
        "name": synth.name,
        "channel": synth.channel,
        "root": synth.root,
        "scale": list(synth.scale),
        "muted": synth.muted,
        "locked": synth.locked,
        "resync_bars": synth.resync_bars,
        "steps": [
            {
                "notes": list(s.notes),
                "velocity": s.velocity,
                "probability": s.probability,
                "gate_steps": s.gate_steps,
                "micro_offset": s.micro_offset,
            }
            for s in synth.steps
        ],
    }


def _synth_from_dict(
    raw_synth: Any,
    *,
    default_name: str = "MS-5",
    default_channel: int = 0,
) -> SynthTrack | None:
    if not isinstance(raw_synth, dict):
        return None
    s_steps = [
        SynthStep(
            notes=tuple(max(0, min(127, int(n))) for n in s.get("notes", [])),
            velocity=max(0, min(127, int(s.get("velocity", 100)))),
            probability=max(0.0, min(1.0, float(s.get("probability", 1.0)))),
            gate_steps=max(0.1, min(8.0, float(s.get("gate_steps", 0.65)))),
            micro_offset=max(-0.45, min(0.95, float(s.get("micro_offset", 0.0)))),
        )
        for s in raw_synth.get("steps", [])
    ]
    s_resync = raw_synth.get("resync_bars")
    raw_scale = raw_synth.get("scale", list(SCALE_PHRYGIAN))
    return SynthTrack(
        name=str(raw_synth.get("name", default_name)),
        channel=max(0, min(15, int(raw_synth.get("channel", default_channel)))),
        steps=s_steps or [SynthStep() for _ in range(16)],
        root=max(24, min(72, int(raw_synth.get("root", 36)))),
        scale=tuple(int(i) for i in raw_scale) or SCALE_PHRYGIAN,
        muted=bool(raw_synth.get("muted", False)),
        locked=bool(raw_synth.get("locked", False)),
        resync_bars=int(s_resync) if s_resync is not None else None,
    )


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
                        "micro_offset": s.micro_offset,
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
        "synth": _synth_to_dict(pattern.synth),
        "poly": _synth_to_dict(pattern.poly),
        "acid": _synth_to_dict(pattern.acid),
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
                micro_offset=max(-0.45, min(0.95, float(s.get("micro_offset", 0.0)))),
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

    synth = _synth_from_dict(data.get("synth"), default_name="MS-5", default_channel=0)
    poly = _synth_from_dict(data.get("poly"), default_name="Poly", default_channel=14)
    acid = _synth_from_dict(data.get("acid"), default_name="TD-3", default_channel=1)

    return Pattern(
        name=str(data.get("name", "scene")),
        seed=int(data.get("seed", 1312)),
        bpm=float(data.get("bpm", 132.0)),
        swing=max(0.5, min(0.66, float(data.get("swing", 0.52)))),
        density=max(0.0, min(1.0, float(data.get("density", 1.0)))),
        tracks=tracks,
        lfos=lfos,
        synth=synth,
        poly=poly,
        acid=acid,
    )


def create_group(group: str, scenes_dir: Path = DEFAULT_SCENES_DIR) -> Path:
    """Create a named scene group / setlist directory under `scenes_dir`."""
    safe_group = _sanitize_segment(group, label="group name")
    group_dir = scenes_dir / safe_group
    group_dir.mkdir(parents=True, exist_ok=True)
    return group_dir


def list_groups(scenes_dir: Path = DEFAULT_SCENES_DIR) -> list[str]:
    """Return sorted group/setlist folder names under `scenes_dir`."""
    if not scenes_dir.exists():
        return []
    return sorted(p.name for p in scenes_dir.iterdir() if p.is_dir() and _SEGMENT_RE.match(p.name))


def save_scene(
    pattern: Pattern,
    name: str,
    scenes_dir: Path = DEFAULT_SCENES_DIR,
    *,
    group: str | None = None,
) -> Path:
    """Save a pattern snapshot to `scenes_dir/<name>.json` or `scenes_dir/<group>/<name>.json`."""
    full_name = f"{group}/{name}" if (group is not None and "/" not in name) else name
    safe_name, path = _scene_path(full_name, scenes_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = pattern_to_dict(pattern)
    payload["name"] = safe_name
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def load_scene(name: str, scenes_dir: Path = DEFAULT_SCENES_DIR) -> Pattern:
    """Load a pattern snapshot from `scenes_dir/<name>.json` (supports `<group>/<scene>`)."""
    safe_name, path = _scene_path(name, scenes_dir)
    if not path.exists():
        raise FileNotFoundError(f"Scene {safe_name!r} not found in {scenes_dir}")
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    pat = pattern_from_dict(data)
    pat.name = safe_name
    return pat


def rename_scene(
    old_name: str,
    new_name: str,
    scenes_dir: Path = DEFAULT_SCENES_DIR,
) -> str:
    """Rename or move a scene (supports moving across groups via `<group>/<name>`)."""
    safe_old, old_path = _scene_path(old_name, scenes_dir)
    safe_new, new_path = _scene_path(new_name, scenes_dir)
    if not old_path.exists():
        raise FileNotFoundError(f"Scene {safe_old!r} not found in {scenes_dir}")
    if new_path.exists():
        raise FileExistsError(f"Target scene {safe_new!r} already exists.")
    data: dict[str, Any] = json.loads(old_path.read_text(encoding="utf-8"))
    data["name"] = safe_new
    new_path.parent.mkdir(parents=True, exist_ok=True)
    new_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    old_path.unlink()
    return safe_new


def delete_scene(name: str, scenes_dir: Path = DEFAULT_SCENES_DIR) -> Path:
    """Delete a saved scene JSON file from `scenes_dir`."""
    safe_name, path = _scene_path(name, scenes_dir)
    if not path.exists():
        raise FileNotFoundError(f"Scene {safe_name!r} not found in {scenes_dir}")
    path.unlink()
    return path


def prune_generated_scenes(scenes_dir: Path = DEFAULT_SCENES_DIR) -> int:
    """Delete all uncurated root-level `gen_*.json` scenes; returns count removed."""
    if not scenes_dir.exists():
        return 0
    removed = 0
    for path in list(scenes_dir.glob("gen_*.json")):
        if path.is_file():
            path.unlink()
            removed += 1
    return removed


def list_scenes(
    scenes_dir: Path = DEFAULT_SCENES_DIR,
    *,
    group: str | None = None,
) -> list[str]:
    """Return sorted scene names (`<scene>` and `<group>/<scene>`) in `scenes_dir`."""
    if not scenes_dir.exists():
        return []
    if group is not None:
        safe_group = _sanitize_segment(group, label="group name")
        gdir = scenes_dir / safe_group
        if not gdir.is_dir():
            return []
        return sorted(f"{safe_group}/{p.stem}" for p in gdir.glob("*.json"))

    names: list[str] = [p.stem for p in scenes_dir.glob("*.json")]
    for gname in list_groups(scenes_dir):
        gdir = scenes_dir / gname
        names.extend(f"{gname}/{p.stem}" for p in gdir.glob("*.json"))
    return sorted(names)
