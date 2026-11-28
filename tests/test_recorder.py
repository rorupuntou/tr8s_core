"""Unit tests for PipeWire TR-8S source parsing in AudioRecorder."""

from tr8s_core.recorder import parse_node_name_from_inspect, parse_source_id_from_wpctl

SAMPLE_WPCTL_STATUS = """
PipeWire 'pipewire-0' [1.6.9, roru@nixos]
Audio
 ├─ Devices:
 │     199. TR-8S                               [alsa]
 ├─ Sinks:
 │     189. TR-8S Analog Stereo                 [vol: 0.40]
 ├─ Sources:
 │      70. Core Ultra 200H/200V Stereo Microphone [vol: 1.00]
 │  *   71. Core Ultra 200H/200V Digital Microphone [vol: 1.00]
 │     193. TR-8S Analog Stereo                 [vol: 1.00]
 ├─ Filters:
 └─ Streams:
Video
 ├─ Sources:
 │  *  156. Integrated Camera (V4L2)
"""

SAMPLE_WPCTL_INSPECT = """
id 193, type PipeWire:Interface:Node
  * media.class = "Audio/Source"
  * node.description = "TR-8S Analog Stereo"
  * node.name = "alsa_input.usb-Roland_TR-8S-01.analog-stereo"
"""


def test_parse_tr8s_source_id_ignores_sink_and_video() -> None:
    assert parse_source_id_from_wpctl(SAMPLE_WPCTL_STATUS, hint="TR-8S") == "193"
    assert parse_source_id_from_wpctl(SAMPLE_WPCTL_STATUS, hint="nonexistent") is None


def test_parse_node_name_from_inspect() -> None:
    assert (
        parse_node_name_from_inspect(SAMPLE_WPCTL_INSPECT)
        == "alsa_input.usb-Roland_TR-8S-01.analog-stereo"
    )
