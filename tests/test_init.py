"""Tests for setup, migration, unload and the coordinator."""

from unittest.mock import patch

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryError, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.r_volution_player import (
    async_migrate_entry,
    async_unload_entry,
    media_player,
    remote,
    select,
    sensor,
)
from custom_components.r_volution_player.const import DOMAIN
from custom_components.r_volution_player.coordinator import (
    COLLECTION_LOGIN_RETRY_INTERVAL,
    EXPECTED_MEDIA_TIMEOUT,
    RVolutionCoordinator,
)

from .common import (
    API_URL,
    CREDENTIALS,
    ENTRY_DATA,
    MEDIA_ID,
    MOVIE,
    OTHER_MEDIA_ID,
    PLAYING_STATUS,
    RVIDEO_URL,
    UID,
    FakeHttp,
    FakePlayer,
    fingerprint_mismatch,
    raw_reply,
    reply,
)

AUTH_URL = f"{API_URL}Auth"


async def test_setup_and_unload(hass: HomeAssistant, player: FakePlayer, setup) -> None:
    """The entry can be set up and unloaded."""
    entry = await setup()
    assert entry.state is ConfigEntryState.LOADED
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.identifiers == {(DOMAIN, UID)}
    assert device.model == "Test Player (rvr008)"
    assert device.sw_version == "1.2.3"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert hass.data[DOMAIN] == {}


async def test_unload_fails(hass: HomeAssistant, player: FakePlayer, setup) -> None:
    """The coordinator is kept if the platforms cannot be unloaded."""
    entry = await setup()
    with patch.object(
        hass.config_entries, "async_unload_platforms", return_value=False
    ):
        assert not await async_unload_entry(hass, entry)
    assert UID in hass.data[DOMAIN]


async def test_setup_player_off(hass: HomeAssistant, player: FakePlayer, setup) -> None:
    """A player that is switched off does not prevent the setup."""
    player.status = TimeoutError()
    entry = await setup()
    assert entry.state is ConfigEntryState.LOADED


async def test_setup_invalid_status(
    hass: HomeAssistant, player: FakePlayer, setup
) -> None:
    """An unreadable answer is retried later."""
    player.status = raw_reply(b"{broken", "application/json")
    entry = await setup()
    assert entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize(
    ("unique_id", "data"),
    [
        pytest.param(None, ENTRY_DATA, id="no_unique_id"),
        pytest.param(UID, {}, id="no_host"),
    ],
)
async def test_setup_invalid_entry(hass: HomeAssistant, unique_id, data) -> None:
    """A broken entry is reported as an error."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=unique_id, data=data, minor_version=2
    )
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR


async def test_entry_without_unique_id(hass: HomeAssistant) -> None:
    """The coordinator and every platform refuse an entry without unique id."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=None, data=ENTRY_DATA)
    with pytest.raises(ConfigEntryError):
        RVolutionCoordinator(hass, entry)
    for platform in (media_player, remote, select, sensor):
        with pytest.raises(ConfigEntryError):
            await platform.async_setup_entry(hass, entry, None)


async def test_migrate(hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp) -> None:
    """Credentials move from the data to the options."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=UID,
        version=1,
        minor_version=1,
        data=ENTRY_DATA | CREDENTIALS,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.minor_version == 2
    assert entry.data == ENTRY_DATA
    assert entry.options == CREDENTIALS


async def test_migrate_without_credentials(hass: HomeAssistant) -> None:
    """An entry without credentials is migrated; a current one stays as it is."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=UID, version=1, minor_version=1, data=ENTRY_DATA
    )
    entry.add_to_hass(hass)
    for _ in range(2):
        assert await async_migrate_entry(hass, entry)
        assert entry.minor_version == 2
        assert entry.data == ENTRY_DATA
        assert entry.options == {}


async def test_migrate_newer_version(hass: HomeAssistant) -> None:
    """An entry of a newer integration version is not touched."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=UID, version=2, data=ENTRY_DATA)
    entry.add_to_hass(hass)
    assert not await async_migrate_entry(hass, entry)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR


# ---- Collection login ----


@pytest.mark.parametrize(
    "error", [TimeoutError(), aiohttp.ClientConnectionError("down")]
)
async def test_login_retry(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup, sleeps, caplog, error
) -> None:
    """The login is repeated until the server answers, and logged once."""
    ok = cloud.answers["POST", AUTH_URL][0]
    cloud.on("POST", AUTH_URL, error, error, ok)
    entry = await setup(collection=True)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.data[DOMAIN][UID].collection_client.get_collections()
    assert sleeps.count(COLLECTION_LOGIN_RETRY_INTERVAL) == 2
    assert caplog.text.count("collection is unavailable, retrying") == 1


async def test_login_certificate_changed(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup
) -> None:
    """A changed certificate raises a repair issue until a login succeeds."""
    ok = cloud.answers["POST", AUTH_URL][0]
    cloud.on("POST", AUTH_URL, fingerprint_mismatch(), ok)
    entry = await setup(collection=True)
    issue = (DOMAIN, f"collection_certificate_{entry.entry_id}")
    assert entry.state is ConfigEntryState.LOADED
    assert ir.async_get(hass).async_get_issue(*issue)
    assert len(cloud.requests(AUTH_URL)) == 1

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert ir.async_get(hass).async_get_issue(*issue) is None


async def test_login_rejected(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup
) -> None:
    """Rejected credentials leave the player usable and are not retried."""
    cloud.on("POST", AUTH_URL, {})
    entry = await setup(collection=True)
    assert entry.state is ConfigEntryState.LOADED
    assert len(cloud.requests(AUTH_URL)) == 1


async def test_credential_properties(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup
) -> None:
    """The coordinator exposes the credentials, if there are any."""
    await setup()
    coordinator = hass.data[DOMAIN][UID]
    assert coordinator.email is None
    assert coordinator.apiKey is None
    assert coordinator.authKey is None


@pytest.mark.xfail(
    strict=True, raises=AttributeError, reason="Known bug: client has no authKey"
)
async def test_auth_key_with_collection(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup
) -> None:
    """The coordinator should expose the key of the collection login."""
    await setup(collection=True)
    assert hass.data[DOMAIN][UID].authKey == "test-auth-key"


@pytest.mark.xfail(strict=True, reason="Known bug: the HTTP status is not checked")
async def test_login_retry_after_server_error(
    hass: HomeAssistant, player: FakePlayer, cloud: FakeHttp, setup, sleeps
) -> None:
    """A server error with a JSON body should be retried like other outages."""
    ok = cloud.answers["POST", AUTH_URL][0]
    cloud.on("POST", AUTH_URL, reply({"Message": "down"}, 503), ok)
    await setup(collection=True)
    assert hass.data[DOMAIN][UID].collection_client.get_collections()


@pytest.mark.xfail(strict=True, reason="Known bug: device info is only built once")
async def test_device_info_after_player_was_off(
    hass: HomeAssistant, player: FakePlayer, setup
) -> None:
    """The firmware version should appear once the player is switched on."""
    good, player.status = player.status, TimeoutError()
    await setup()
    coordinator = hass.data[DOMAIN][UID]
    player.status = good
    await coordinator.async_refresh()
    assert coordinator.device_info["sw_version"] == "1.2.3"


# ---- Media info ----


def last_media(http: FakeHttp, media_id: str | None) -> None:
    """Let R_Video report a media."""
    media = MOVIE | {"Id": media_id} if media_id else {}
    http.on("GET", f"{RVIDEO_URL}/LastMedia", {"ErrorCode": "None", "Media": media})


async def test_update_fails_and_recovers(
    hass: HomeAssistant, player: FakePlayer, setup
) -> None:
    """An unreadable status marks the update as failed until the next success."""
    await setup()
    coordinator = hass.data[DOMAIN][UID]
    good, player.status = player.status, raw_reply(b"{broken", "application/json")
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    player.status = good
    await coordinator.async_refresh()
    assert coordinator.last_update_success


async def test_stale_media_is_hidden(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, setup
) -> None:
    """After a new file started, the previous media is not shown."""
    player.status = PLAYING_STATUS
    await setup()
    coordinator = hass.data[DOMAIN][UID]
    assert coordinator.media_info["Id"] == MEDIA_ID

    player.status = PLAYING_STATUS | {"playback_url": "/mnt/other.mkv"}
    await coordinator.async_refresh()
    assert coordinator.media_info == {}
    assert coordinator.media_pending

    last_media(http, OTHER_MEDIA_ID)
    await coordinator.async_refresh()
    assert coordinator.media_info["Id"] == OTHER_MEDIA_ID
    assert not coordinator.media_pending


async def test_expected_media(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, setup
) -> None:
    """A media started via Home Assistant is pending until R_Video reports it."""
    await setup()
    coordinator = hass.data[DOMAIN][UID]
    last_media(http, OTHER_MEDIA_ID)
    coordinator.expect_media(MEDIA_ID.replace("-", "").upper())
    await coordinator.async_refresh()
    assert coordinator.media_pending  # still in the navigator

    player.status = PLAYING_STATUS
    await coordinator.async_refresh()
    assert coordinator.media_pending
    assert coordinator.media_info == {}

    last_media(http, MEDIA_ID)
    await coordinator.async_refresh()
    assert not coordinator.media_pending
    assert coordinator.media_info["Id"] == MEDIA_ID


async def test_expected_media_times_out(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, setup
) -> None:
    """Waiting for a media that never starts ends after a while."""
    await setup()
    coordinator = hass.data[DOMAIN][UID]
    coordinator.expect_media(MEDIA_ID)
    coordinator._expected_media_until -= EXPECTED_MEDIA_TIMEOUT + 1
    await coordinator.async_refresh()
    assert not coordinator.media_pending


