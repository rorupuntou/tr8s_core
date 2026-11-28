"""Unit tests for polymetric patterns, Euclidean rhythms, mutations, and JSON scenes."""

from pathlib import Path

import pytest

from tr8s_core.patterns import build_archetype, euclidean, mutate_pattern
from tr8s_core.scenes import list_scenes, load_scene, save_scene
from tr8s_core.tr8s_map import Instrument


def test_euclidean_distribution() -> None:
    assert euclidean(0, 8) == [False] * 8
    assert euclidean(8, 8) == [True] * 8
    mask = euclidean(5, 16)
    assert len(mask) == 16
    assert sum(mask) == 5
    assert mask[0] is True


def test_archetypes_build_and_have_polymetry() -> None:
    testbed = build_archetype("testbed", seed=1312)
    assert testbed.tracks[Instrument.BD].length == 16
    assert testbed.tracks[Instrument.HT].length == 12
    assert testbed.tracks[Instrument.RS].length == 7

    drex = build_archetype("drexciya", seed=1312)
    assert drex.tracks[Instrument.LT].length == 14
    assert drex.tracks[Instrument.MT].length == 11

    surg = build_archetype("surgical", seed=1312)
    assert surg.bpm == 136.0


def test_mutate_respects_locked_tracks() -> None:
    pat = build_archetype("testbed", seed=100)
    pat.tracks[Instrument.BD].locked = True
    pat.tracks[Instrument.HT].locked = True
    original_bd = [(s.active, s.velocity, s.probability) for s in pat.tracks[Instrument.BD].steps]
    original_ht = [
        (s.active, s.velocity, dict(s.cc_locks)) for s in pat.tracks[Instrument.HT].steps
    ]

    mutated = mutate_pattern(pat, intensity=0.9, seed=999)
    after_bd = [(s.active, s.velocity, s.probability) for s in mutated.tracks[Instrument.BD].steps]
    after_ht = [
        (s.active, s.velocity, dict(s.cc_locks)) for s in mutated.tracks[Instrument.HT].steps
    ]
    assert after_bd == original_bd
    assert after_ht == original_ht
    assert mutated.seed == 999


def test_scene_roundtrip(tmp_path: Path) -> None:
    pat = build_archetype("drexciya", seed=4242)
    pat.tracks[Instrument.BD].locked = True
    pat.tracks[Instrument.CH].muted = True

    saved_path = save_scene(pat, "live_set_01", scenes_dir=tmp_path)
    assert saved_path.exists()
    assert list_scenes(tmp_path) == ["live_set_01"]

    reloaded = load_scene("live_set_01", scenes_dir=tmp_path)
    assert reloaded.name == "live_set_01"
    assert reloaded.seed == 4242
    assert reloaded.bpm == pat.bpm
    assert reloaded.tracks[Instrument.BD].locked is True
    assert reloaded.tracks[Instrument.CH].muted is True
    assert reloaded.tracks[Instrument.LT].length == 14


def test_scene_rejects_unsafe_name(tmp_path: Path) -> None:
    pat = build_archetype("testbed")
    with pytest.raises(ValueError, match="Invalid scene name"):
        save_scene(pat, "../escape", scenes_dir=tmp_path)
