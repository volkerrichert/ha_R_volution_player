"""Tests for the sensors."""

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from custom_components.r_volution_player.const import DOMAIN
from custom_components.r_volution_player.sensor import (
    SENSOR_DESCRIPTIONS,
    RVolutionPlayerSensor,
)

from .common import IDLE_STATUS, MOVIE, PLAYING_STATUS, UID, FakePlayer

DESCRIPTIONS = {description.key: description for description in SENSOR_DESCRIPTIONS}


def sensor(key: str, status: dict | None = None, media: dict | None = None):
    """Return a sensor for the given player status and media."""
    coordinator = SimpleNamespace(
        data=PLAYING_STATUS if status is None else status,
        media_info=MOVIE if media is None else media,
        device_info=None,
    )
    return RVolutionPlayerSensor(coordinator, DESCRIPTIONS[key], UID)


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("Title", "Example Film"),
        ("Synopsis", "Nothing happens."),
        ("media_type", "movie"),
        ("series", None),
        ("season", None),
        ("episode", None),
        ("release_date", date(2000, 1, 1)),
        ("rating", 76),
        ("directors", "Director One"),
        ("actors", "Actor One, Actor Two"),
        ("duration", 6000),
        ("position", 1500),
        ("remaining", 4500),
        ("progress", 25.0),
        ("video_resolution", "3840×2160"),
        ("video_codec", "HEVC"),
        ("hdr", "HDR10"),
        ("frame_rate", 23.976),
        ("audio_track", "ENG · AC3 · 2.0"),
        ("bitrate", 25.5),
        ("file_name", "Example Film.mkv"),
    ],
)
def test_playing(key: str, expected) -> None:
    """Every sensor reports its value while a film plays."""
    assert sensor(key).native_value == expected


@pytest.mark.parametrize("key", DESCRIPTIONS)
@pytest.mark.parametrize("status", [IDLE_STATUS, {}])
def test_nothing_playing(key: str, status: dict) -> None:
    """No sensor reports a value if nothing plays or the player is off."""
    idle = sensor(key, status, {})
    assert idle.native_value is None
    assert idle.extra_state_attributes == {}


@pytest.mark.parametrize("key", DESCRIPTIONS)
def test_playing_without_details(key: str) -> None:
    """A file without any details does not break a sensor."""
    bare = {"player_state": "file_playback", "playback_state": "playing"}
    assert sensor(key, bare, {}).native_value is None


@pytest.mark.parametrize(
    ("key", "status", "media", "expected"),
    [
        ("season", {}, {"Season": 2}, 2),
        ("episode", {}, {"Episode": "3"}, 3),
        ("episode", {}, {"Episode": "x"}, None),
        ("series", {}, {"TvShowName": "Example Show"}, "Example Show"),
        ("media_type", {}, {"Type": "TVShowEpisode"}, "episode"),
        ("media_type", {}, {"Type": "Other"}, None),
        ("hdr", {}, {"TechnicalInfo": {"HDR": "_"}}, None),
        ("frame_rate", {}, {"TechnicalInfo": {"VideoFramerate": "x"}}, None),
        ("position", {"playback_position": "x"}, {}, None),
        ("position", {"playback_position": "0"}, {}, 0),
        ("progress", {"playback_position": "9000"}, {}, 100),
        ("remaining", {"playback_position": "9000"}, {}, 0),
        # Without a video size in the status, that of the media is used.
        ("video_resolution", {"playback_video_width": "0"}, MOVIE, "1920×1080"),
    ],
)
def test_special_values(key: str, status: dict, media: dict, expected) -> None:
    """Unusual values are handled."""
    assert sensor(key, PLAYING_STATUS | status, media).native_value == expected


@pytest.mark.freeze_time("2030-01-01 12:00:40")
def test_end_time() -> None:
    """The end time is rounded to the minute and only known while playing."""
    assert sensor("end_time").native_value == datetime(2030, 1, 1, 13, 16, tzinfo=UTC)
    paused = PLAYING_STATUS | {"playback_state": "paused"}
    assert sensor("end_time", paused).native_value is None


def test_long_text_is_truncated() -> None:
    """A text beyond the state limit is cut, the full one is an attribute."""
    synopsis = sensor("Synopsis", media={"Synopsis": "x" * 300})
    assert synopsis.native_value == "x" * 252 + "..."
    assert synopsis.extra_state_attributes == {"full_text": "x" * 300, "truncated": True}


def test_long_cast_is_cut_at_a_name() -> None:
    """A long cast list ends with a complete name, the attribute has all."""
    actors = [f"Actor {number:03}" for number in range(50)]
    cast = sensor("actors", media={"Actors": actors})
    assert cast.native_value == ", ".join(actors[:23])
    assert cast.extra_state_attributes == {"actors": actors}
    assert sensor("actors", media={"Actors": ["x" * 300]}).native_value is None


async def test_states(
    hass: HomeAssistant, player: FakePlayer, setup, entity_id
) -> None:
    """All sensors are created and follow the player."""
    player.status = PLAYING_STATUS
    await setup()
    ids = [entity_id("sensor", f"{UID}_{key}") for key in DESCRIPTIONS]
    title = ids[0]
    assert all(hass.states.get(sensor_id) for sensor_id in ids)
    assert hass.states.get(title).state == "Example Film"

    player.status = IDLE_STATUS
    await hass.data[DOMAIN][UID].async_refresh()
    await hass.async_block_till_done()
    assert all(hass.states.get(sensor_id).state == STATE_UNKNOWN for sensor_id in ids)
