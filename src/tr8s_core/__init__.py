"""tr8s_core: bare-metal electro MIDI sequencer for the Roland TR-8S."""

from tr8s_core.clock import ClockEngine, ClockStats, EventPriority
from tr8s_core.engine import EngineSnapshot, SequencerEngine
from tr8s_core.midi_out import MidiOut, list_output_ports, resolve_port_name
from tr8s_core.patterns import (
    ARCHETYPE_NAMES,
    LfoSpec,
    Pattern,
    Step,
    Track,
    build_archetype,
    euclidean,
    mutate_pattern,
)
from tr8s_core.scenes import list_scenes, load_scene, save_scene
from tr8s_core.tr8s_map import GlobalCC, Instrument, InstrumentSpec, TR8SMap, load_tr8s_map

__all__ = [
    "ARCHETYPE_NAMES",
    "ClockEngine",
    "ClockStats",
    "EngineSnapshot",
    "EventPriority",
    "GlobalCC",
    "Instrument",
    "InstrumentSpec",
    "LfoSpec",
    "MidiOut",
    "Pattern",
    "SequencerEngine",
    "Step",
    "TR8SMap",
    "Track",
    "build_archetype",
    "euclidean",
    "list_output_ports",
    "list_scenes",
    "load_scene",
    "load_tr8s_map",
    "mutate_pattern",
    "resolve_port_name",
    "save_scene",
]
