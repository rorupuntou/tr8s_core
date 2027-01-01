"""Zero-GIL external audio recorder delegating 100% of audio capture to PipeWire `pw-record`."""

from __future__ import annotations

import re
import shutil
import signal
import subprocess
from datetime import datetime
from pathlib import Path

DEFAULT_RECORDINGS_DIR = Path("recordings")

_SOURCE_LINE_RE = re.compile(r"^\s*[│|*]?\s*\*?\s*(\d+)\.\s+(.+?)\s*(?:\[|$)")
_NODE_NAME_RE = re.compile(r'node\.name\s*=\s*"([^"]+)"')


def parse_source_id_from_wpctl(status_output: str, hint: str = "TR-8S") -> str | None:
    """Extract the PipeWire Audio Source ID matching `hint` from `wpctl status` output."""
    in_audio = False
    in_sources = False
    needle = hint.lower()

    for line in status_output.splitlines():
        stripped = line.strip()
        if stripped == "Audio":
            in_audio = True
            in_sources = False
            continue
        if stripped in ("Video", "Settings"):
            in_audio = False
            in_sources = False
            continue
        if not in_audio:
            continue
        if "Sources:" in stripped:
            in_sources = True
            continue
        if in_sources and (
            "Filters:" in stripped or "Streams:" in stripped or "Sinks:" in stripped
        ):
            in_sources = False
            continue
        if not in_sources:
            continue

        match = _SOURCE_LINE_RE.match(line)
        if match:
            node_id, desc = match.group(1), match.group(2)
            if needle in desc.lower():
                return node_id
    return None


def parse_node_name_from_inspect(inspect_output: str) -> str | None:
    """Extract `node.name` from `wpctl inspect <id>` output."""
    match = _NODE_NAME_RE.search(inspect_output)
    return match.group(1) if match else None


def find_pipewire_source(hint: str = "auto") -> str:
    """Resolve the live PipeWire `node.name` for recording (auto: Volt 276 -> TR-8S)."""
    if shutil.which("wpctl") is None:
        raise RuntimeError("`wpctl` not found in PATH.")

    status = subprocess.run(
        ["wpctl", "status"],
        capture_output=True,
        text=True,
        check=True,
        timeout=5.0,
    )
    hints = ("Volt 276", "TR-8S") if hint.lower() == "auto" else (hint,)
    node_id: str | None = None
    for candidate in hints:
        node_id = parse_source_id_from_wpctl(status.stdout, hint=candidate)
        if node_id is not None:
            break
    if node_id is None:
        raise LookupError(f"No PipeWire Audio/Source matching {hint!r} found in `wpctl status`.")

    inspect = subprocess.run(
        ["wpctl", "inspect", node_id],
        capture_output=True,
        text=True,
        check=True,
        timeout=5.0,
    )
    node_name = parse_node_name_from_inspect(inspect.stdout)
    if node_name is None:
        raise LookupError(f"Could not read node.name for PipeWire source {node_id}.")
    return node_name


class AudioRecorder:
    """Manages an external `pw-record` process so Python handles 0% of audio samples."""

    def __init__(self, source_hint: str = "auto") -> None:
        self._source_hint = source_hint
        self._proc: subprocess.Popen[bytes] | None = None
        self._current_path: Path | None = None

    @property
    def is_recording(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def current_path(self) -> Path | None:
        return self._current_path

    def start(
        self,
        output_dir: Path = DEFAULT_RECORDINGS_DIR,
        *,
        prefix: str = "tr8s",
    ) -> Path:
        """Start recording 24-bit / 48 kHz stereo WAV from the TR-8S PipeWire source."""
        if self.is_recording:
            raise RuntimeError("Recorder is already active.")
        if shutil.which("pw-record") is None:
            raise RuntimeError("`pw-record` not found in PATH.")

        target_node = find_pipewire_source(self._source_hint)
        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", prefix).strip("_") or "tr8s"
        out_path = output_dir / f"{safe_prefix}_{stamp}.wav"

        self._proc = subprocess.Popen(
            [
                "pw-record",
                "--target",
                target_node,
                "--format",
                "s24",
                "--rate",
                "48000",
                str(out_path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self._current_path = out_path
        return out_path

    def stop(self) -> tuple[Path | None, int]:
        """Stop `pw-record` cleanly with SIGINT so the WAV header is finalized."""
        proc = self._proc
        path = self._current_path
        self._proc = None
        self._current_path = None

        if proc is not None and proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=2.0)

        size = path.stat().st_size if (path is not None and path.exists()) else 0
        return path, size

    def toggle(
        self,
        output_dir: Path = DEFAULT_RECORDINGS_DIR,
        *,
        prefix: str = "tr8s",
    ) -> str:
        """Toggle recording on/off and return a concise status string for the dashboard."""
        if self.is_recording:
            path, size = self.stop()
            mb = size / (1024 * 1024)
            name = str(path) if path is not None else "unknown"
            return f"REC stopped -> {name} ({mb:.2f} MB)"
        path = self.start(output_dir=output_dir, prefix=prefix)
        return f"REC started -> {path}"
