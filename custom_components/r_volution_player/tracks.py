"""Audio and subtitle tracks as reported in the player status."""

from __future__ import annotations

import re
from typing import Any, Final

AUDIO: Final = "audio_track"
SUBTITLES: Final = "subtitles_track"
# The status counts subtitle tracks from 0 and reports "off" as -1, while
# set_playback_state counts from 1 and takes 0 for "off" (it rejects -1).
SUBTITLES_OFF: Final = "-1"


def subtitle_requests(status_index: str) -> tuple[str, ...]:
    """Return the values to try for a subtitle status index, most likely first.

    The 0-based value is a fallback in case a firmware counts like the status.
    """
    if status_index == SUBTITLES_OFF:
        return ("0", "65535")
    return (str(int(status_index) + 1), status_index)

_CHANNEL_LAYOUTS: Final = {"1": "1.0", "2": "2.0", "3": "2.1", "6": "5.1", "8": "7.1"}


def _label(kind: str, fields: dict[str, str]) -> str:
    """Build a readable label such as 'DEU · Dolby Digital · 5.1'."""
    parts = [(fields.get("lang") or "").upper(), fields.get("codec")]
    if kind == AUDIO and (channels := fields.get("channels")):
        parts.append(_CHANNEL_LAYOUTS.get(channels, f"{channels} ch"))
    return " · ".join(part for part in parts if part)


def get_tracks(status: dict[str, Any], kind: str) -> dict[str, str]:
    """Return the tracks of one kind as {label: index}, in track order.

    Labels are unique: a repeated label gets a counter, e.g. 'DEU · PGS (2)'.
    """
    pattern = re.compile(rf"{re.escape(kind)}\.(\d+)\.")
    indices = sorted({int(m.group(1)) for key in status if (m := pattern.match(key))})
    tracks: dict[str, str] = {}
    for index in indices:
        prefix = f"{kind}.{index}."
        fields = {
            key[len(prefix) :]: value
            for key, value in status.items()
            if key.startswith(prefix)
        }
        base = _label(kind, fields) or f"#{index + 1}"
        label, counter = base, 2
        while label in tracks:
            label, counter = f"{base} ({counter})", counter + 1
        tracks[label] = str(index)
    return tracks


def selected_track(status: dict[str, Any], kind: str) -> str | None:
    """Return the label of the selected track, or None if none is selected."""
    index = status.get(kind)
    for label, track_index in get_tracks(status, kind).items():
        if track_index == index:
            return label
    return None
