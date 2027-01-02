"""Tests for the config, reconfigure and options flow."""

import aiohttp
import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_API_KEY, CONF_EMAIL, CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.r_volution_player.const import DOMAIN

from .common import (
    API_URL,
    CREDENTIALS,
    ENTRY_DATA,
    HOST,
    IDLE_STATUS,
    PLAYER_URL,
    UID,
    FakeHttp,
    FakePlayer,
    fingerprint_mismatch,
    raw_reply,
    reply,
)

NO_SERIAL = {k: v for k, v in IDLE_STATUS.items() if k != "serial_number"}
PLAYER_ERRORS = [
    pytest.param(TimeoutError(), "cannot_connect", id="timeout"),
    pytest.param(aiohttp.ClientConnectionError(), "cannot_connect", id="connection"),
    pytest.param(reply({}, 500), "cannot_connect", id="http_500"),
    pytest.param(
        raw_reply(b"{broken", "application/json"), "cannot_connect", id="invalid_json"
    ),
    pytest.param(NO_SERIAL, "player_not_ready", id="no_serial"),
]


async def start_user_flow(hass: HomeAssistant) -> str:
    """Open the user form and return the flow id."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}
    return result["flow_id"]


async def test_user(hass: HomeAssistant, player: FakePlayer) -> None:
    """A reachable player is added with its reported data."""
    flow_id = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_HOST: HOST})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test Player"
    assert result["data"] == ENTRY_DATA
    assert result["result"].unique_id == UID
    assert result["result"].state is ConfigEntryState.LOADED


@pytest.mark.parametrize(("status", "error"), PLAYER_ERRORS)
async def test_user_error(
    hass: HomeAssistant, player: FakePlayer, status, error: str
) -> None:
    """An error is shown and the flow can be completed afterwards."""
    player.status = status
    flow_id = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_HOST: HOST})
    assert result["errors"] == {"base": error}

    player.status = IDLE_STATUS
    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_HOST: HOST})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_already_configured(
    hass: HomeAssistant, player: FakePlayer, setup
) -> None:
    """A player can only be added once."""
    await setup()
    flow_id = await start_user_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_HOST: HOST})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


NEW_HOST = "192.0.2.11"


@pytest.fixture
def moved_player(http: FakeHttp, player: FakePlayer) -> FakePlayer:
    """Return the player as it answers at its new address."""
    moved = FakePlayer()
    http.on("GET", PLAYER_URL.replace(HOST, NEW_HOST), moved)
    return moved


async def test_reconfigure(
    hass: HomeAssistant, moved_player: FakePlayer, setup
) -> None:
    """The host of a player can be changed."""
    entry = await setup()
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == ENTRY_DATA | {CONF_HOST: NEW_HOST}


@pytest.mark.parametrize(("status", "error"), PLAYER_ERRORS)
async def test_reconfigure_error(
    hass: HomeAssistant, moved_player: FakePlayer, setup, status, error: str
) -> None:
    """An error keeps the old host."""
    entry = await setup()
    moved_player.status = status
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST}
    )
    assert result["errors"] == {"base": error}
    assert entry.data[CONF_HOST] == HOST


async def test_reconfigure_other_player(
    hass: HomeAssistant, moved_player: FakePlayer, setup
) -> None:
    """The address of a different player is refused."""
    entry = await setup()
    moved_player.status = IDLE_STATUS | {"serial_number": "9999"}
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: NEW_HOST}
    )
    assert result["reason"] == "unique_id_mismatch"
    assert entry.data[CONF_HOST] == HOST


async def submit_options(hass: HomeAssistant, entry, user_input: dict):
    """Open the options and submit them."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


async def test_options(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup
) -> None:
    """Valid credentials are stored and can be removed again."""
    entry = await setup()
    result = await submit_options(hass, entry, CREDENTIALS)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == CREDENTIALS
    assert hass.data[DOMAIN][UID].collection_client.get_collections()

    await submit_options(hass, entry, {})
    assert entry.options == {}
    assert hass.data[DOMAIN][UID].collection_client is None


async def test_options_incomplete(
    hass: HomeAssistant, player: FakePlayer, setup
) -> None:
    """All three credentials are needed."""
    entry = await setup()
    result = await submit_options(
        hass, entry, {k: CREDENTIALS[k] for k in (CONF_EMAIL, CONF_API_KEY)}
    )
    assert result["errors"] == {"base": "incomplete_credentials"}


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({}, "invalid_auth"),
        (fingerprint_mismatch(), "certificate_changed"),
        (TimeoutError(), "cannot_connect"),
        (aiohttp.ClientConnectionError(), "cannot_connect"),
        (raw_reply(b"<html>", "text/html", 500), "cannot_connect"),
    ],
)
async def test_options_error(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup, answer, error
) -> None:
    """Credentials that do not work are not stored."""
    cloud.on("POST", f"{API_URL}Auth", answer)
    entry = await setup()
    result = await submit_options(hass, entry, CREDENTIALS)
    assert result["errors"] == {"base": error}
    assert entry.options == {}
