"""Unit tests for live-set tracks, Euclidean rhythms, mutations, and JSON scenes."""

from pathlib import Path

import pytest

from tr8s_core.patterns import (
    ARCHETYPE_NAMES,
    LEGACY_ARCHETYPE_NAMES,
    build_archetype,
    euclidean,
    generate_acid_track,
    mutate_pattern,
)
from tr8s_core.scenes import (
    create_group,
    delete_scene,
    list_groups,
    list_scenes,
    load_scene,
    prune_generated_scenes,
    rename_scene,
    save_scene,
)
from tr8s_core.tr8s_map import Instrument


def test_euclidean_distribution() -> None:
    assert euclidean(0, 8) == [False] * 8
    assert euclidean(8, 8) == [True] * 8
    mask = euclidean(5, 16)
    assert len(mask) == 16
    assert sum(mask) == 5
    assert mask[0] is True


def test_all_sixteen_acid_and_legacy_tracks_build_with_drums_ms5_polyd_and_td3() -> None:
    assert len(ARCHETYPE_NAMES) == 16
    assert len(LEGACY_ARCHETYPE_NAMES) == 12
    signatures: set[tuple[tuple[bool, ...], tuple[tuple[int, ...], ...]]] = set()
    for name in ARCHETYPE_NAMES:
        pat = build_archetype(name, seed=1312)
        assert pat.name == name
        assert pat.tracks[Instrument.BD].steps[0].active is True
        assert pat.synth is not None
        assert pat.synth.steps[0].active is True
        assert pat.poly is not None
        assert pat.poly.steps[0].active is True
        assert len(pat.poly.steps[0].notes) >= 3
        assert pat.acid is not None
        assert pat.acid.channel == 1
        assert pat.acid.steps[0].active is True
        bd_sig = tuple(s.active for s in pat.tracks[Instrument.BD].steps)
        acid_sig = tuple(s.notes for s in pat.acid.steps)
        signatures.add((bd_sig, acid_sig))
    assert len(signatures) == 16


def test_acid_house_has_four_on_the_floor_and_303_accents_and_slides() -> None:
    pat = build_archetype("01_acid_house", seed=1312)
    assert pat.bpm == 126.0
    for step_idx in (0, 4, 8, 12, 16, 20, 24, 28):
        assert pat.tracks[Instrument.BD].steps[step_idx].active is True
    assert pat.acid is not None
    has_accent = any(s.active and s.velocity >= 110 for s in pat.acid.steps)
    has_unaccent = any(s.active and s.velocity < 100 for s in pat.acid.steps)
    has_slide = any(s.active and s.gate_steps > 1.0 for s in pat.acid.steps)
    assert has_accent and has_unaccent and has_slide


def test_mutate_is_groove_safe_and_respects_locked_tracks() -> None:
    pat = build_archetype("02_drexciya", seed=100)
    pat.tracks[Instrument.LT].locked = True
    original_lt = [
        (s.active, s.velocity, dict(s.cc_locks)) for s in pat.tracks[Instrument.LT].steps
    ]

    cur = pat
    for i in range(12):
        cur = mutate_pattern(cur, intensity=0.8, seed=200 + i)
        assert cur.tracks[Instrument.BD].steps[0].active is True
        assert cur.tracks[Instrument.BD].steps[4].active is False
        assert cur.tracks[Instrument.BD].steps[12].active is False
        assert cur.tracks[Instrument.SD].steps[4].active is True
        assert cur.tracks[Instrument.SD].steps[12].active is True

    after_lt = [(s.active, s.velocity, dict(s.cc_locks)) for s in cur.tracks[Instrument.LT].steps]
    assert after_lt == original_lt


def test_scene_roundtrip(tmp_path: Path) -> None:
    pat = build_archetype("02_drexciya", seed=4242)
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
    assert reloaded.synth is not None
    assert reloaded.synth.root == 37
    assert reloaded.acid is not None
    assert reloaded.acid.channel == 1
    assert reloaded.acid.root == 37


def test_scene_rejects_unsafe_name(tmp_path: Path) -> None:
    pat = build_archetype("01_boot")
    with pytest.raises(ValueError, match=r"Invalid (scene|group) name"):
        save_scene(pat, "../escape", scenes_dir=tmp_path)


def test_procedural_acid_generator_builds_distinct_valid_tracks() -> None:
    seen_names: set[str] = set()
    for i in range(16):
        pat = generate_acid_track(seed=7000 + i)
        assert pat.name.startswith("gen_")
        assert pat.name not in seen_names
        seen_names.add(pat.name)
        assert 124.0 <= pat.bpm <= 136.0
        assert pat.tracks[Instrument.BD].steps[0].active is True
        assert pat.acid is not None and pat.acid.steps[0].active is True
        assert pat.poly is not None and any(s.active for s in pat.poly.steps)
        assert pat.synth is not None and pat.synth.steps[0].active is True


def test_scene_groups_rename_delete_and_prune(tmp_path: Path) -> None:
    create_group("club_2027", scenes_dir=tmp_path)
    assert list_groups(tmp_path) == ["club_2027"]

    gen1 = generate_acid_track(seed=101)
    gen2 = generate_acid_track(seed=202)
    save_scene(gen1, gen1.name, scenes_dir=tmp_path)
    save_scene(gen2, gen2.name, scenes_dir=tmp_path)

    # Move gen1 into club_2027 with a clean custom name.
    moved = rename_scene(gen1.name, "club_2027/opener_acid", scenes_dir=tmp_path)
    assert moved == "club_2027/opener_acid"
    assert list_scenes(tmp_path, group="club_2027") == ["club_2027/opener_acid"]
    reloaded = load_scene("club_2027/opener_acid", scenes_dir=tmp_path)
    assert reloaded.name == "club_2027/opener_acid"

    # Prune deletes uncurated root gen_* scenes without touching club_2027/.
    pruned = prune_generated_scenes(tmp_path)
    assert pruned == 1
    assert list_scenes(tmp_path) == ["club_2027/opener_acid"]

    # Delete removes the curated scene cleanly.
    delete_scene("club_2027/opener_acid", scenes_dir=tmp_path)
    assert list_scenes(tmp_path, group="club_2027") == []
