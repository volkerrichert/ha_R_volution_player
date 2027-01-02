"""Tests for the audio and subtitle track helpers."""

import pytest

from custom_components.r_volution_player.tracks import (
    AUDIO,
    SUBTITLES,
    get_tracks,
    selected_track,
    subtitle_requests,
)


def test_labels() -> None:
    """Labels are built from what is known and made unique."""
    status = {
        "audio_track.10.lang": "fra",
        "audio_track.0.lang": "deu",
        "audio_track.0.codec": "DTS",
        "audio_track.0.channels": "8",
        "audio_track.1.lang": "deu",
        "audio_track.1.codec": "DTS",
        "audio_track.1.channels": "8",
        "audio_track.2.lang": "deu",
        "audio_track.2.codec": "DTS",
        "audio_track.2.channels": "8",
        "audio_track.3.channels": "4",
        "audio_track.4.lang": None,
        "subtitles_track.0.lang": "eng",
        "unrelated": "x",
    }
    assert get_tracks(status, AUDIO) == {
        "DEU · DTS · 7.1": "0",
        "DEU · DTS · 7.1 (2)": "1",
        "DEU · DTS · 7.1 (3)": "2",
        "4 ch": "3",
        "#5": "4",
        "FRA": "10",
    }
    assert get_tracks(status, SUBTITLES) == {"ENG": "0"}


def test_selected_track() -> None:
    """The label of the selected track is returned if there is one."""
    status = {"audio_track": "1", "audio_track.1.lang": "deu"}
    assert selected_track(status, AUDIO) == "DEU"
    assert selected_track(status | {"audio_track": "7"}, AUDIO) is None
    assert selected_track({}, AUDIO) is None


@pytest.mark.parametrize(
    ("index", "expected"), [("-1", ("0", "65535")), ("0", ("1", "0")), ("4", ("5", "4"))]
)
def test_subtitle_requests(index: str, expected: tuple[str, str]) -> None:
    """Status indices are converted to the values the player accepts."""
    assert subtitle_requests(index) == expected
