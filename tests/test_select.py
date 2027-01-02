"""Tests for the subtitle select entity."""

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.r_volution_player.const import DOMAIN

from .common import IDLE_STATUS, PLAYING_STATUS, UID, FakePlayer


@pytest.fixture
async def select_id(player: FakePlayer, setup, entity_id, sleeps) -> str:
    """Set up a playing player and return the select's entity id."""
    player.status = dict(PLAYING_STATUS)
    await setup()
    return entity_id("select", f"{UID}_subtitles_select")


async def choose(hass: HomeAssistant, select_id: str, option: str) -> None:
    """Select a subtitle track."""
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": select_id, "option": option},
        blocking=True,
    )


async def test_state(hass: HomeAssistant, player: FakePlayer, select_id: str) -> None:
    """The tracks of the playing file are offered."""
    state = hass.states.get(select_id)
    assert state.state == "DEU · PGS"
    assert state.attributes["options"] == ["off", "DEU · PGS", "ENG · PGS"]

    for status, expected in (
        (PLAYING_STATUS | {"subtitles_track": "-1"}, "off"),
        (PLAYING_STATUS | {"subtitles_track": "9"}, STATE_UNKNOWN),
        (IDLE_STATUS, STATE_UNAVAILABLE),
        (TimeoutError(), STATE_UNAVAILABLE),
    ):
        player.status = status
        await hass.data[DOMAIN][UID].async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(select_id).state == expected


@pytest.mark.parametrize(
    ("option", "accepted", "index", "sent"),
    [
        ("ENG · PGS", "2", "1", ["2"]),
        ("ENG · PGS", "1", "1", ["2", "1"]),
        ("off", "0", "-1", ["0"]),
        ("off", "65535", "-1", ["0", "65535"]),
    ],
)
async def test_select(
    hass: HomeAssistant, player: FakePlayer, select_id: str, option, accepted, index, sent
) -> None:
    """Both ways of counting are tried until the player has switched."""

    def command(params: dict[str, str]) -> dict[str, str]:
        if params["subtitles_track"] == accepted:
            player.status["subtitles_track"] = index
        return {"command_status": "ok"}

    player.command_answer = command
    await choose(hass, select_id, option)
    assert [c["subtitles_track"] for c in player.commands] == sent


@pytest.mark.parametrize("answer", [{"command_status": "failed"}, TimeoutError()])
async def test_select_fails(
    hass: HomeAssistant, player: FakePlayer, select_id: str, answer
) -> None:
    """An error is raised if the player does not switch."""
    player.command_answer = answer
    with pytest.raises(HomeAssistantError) as err:
        await choose(hass, select_id, "ENG · PGS")
    assert err.value.translation_key == "select_track_failed"


async def test_select_track_disappeared(
    hass: HomeAssistant, player: FakePlayer, select_id: str
) -> None:
    """A track that no longer exists is refused."""
    entity = hass.data["entity_components"]["select"].get_entity(select_id)
    with pytest.raises(ServiceValidationError) as err:
        await entity.async_select_option("FRA")
    assert err.value.translation_key == "unknown_subtitle_track"
    assert player.commands == []


async def test_no_option_while_idle(
    hass: HomeAssistant, player: FakePlayer, select_id: str
) -> None:
    """Without a playing file only 'off' is offered and nothing is selected."""
    player.status = IDLE_STATUS
    await hass.data[DOMAIN][UID].async_refresh()
    entity = hass.data["entity_components"]["select"].get_entity(select_id)
    assert entity.options == ["off"]
    assert entity.current_option is None
