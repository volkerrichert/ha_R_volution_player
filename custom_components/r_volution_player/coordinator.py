"""Coordinator for R_volution Player integration.

This module defines the RVolutionCoordinator class, which manages data updates and service calls
for the R_volution Player integration in Home Assistant.
"""

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryError
from homeassistant.const import (
    ATTR_MODEL,
    ATTR_MODEL_ID,
    ATTR_SERIAL_NUMBER,
    CONF_API_KEY,
    CONF_EMAIL,
    CONF_HOST,
    CONF_PASSWORD,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    CollectionCertificateError,
    RVideoClient,
    RVolutionCollectionClient,
    RVolutionPlayerClient,
)
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Seconds to wait for R_Video to report a media started via Home Assistant.
EXPECTED_MEDIA_TIMEOUT = 120

# Seconds to wait before trying to log in to the collection again.
COLLECTION_LOGIN_RETRY_INTERVAL = 300


def _normalize_media_id(media_id: str | None) -> str | None:
    """Return a media id without dashes and in lower case, for comparisons."""
    return media_id.replace("-", "").lower() if media_id else None


class RVolutionCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """RVolution Coordinator, fetches all relevant data and provides proxies for all service calls."""

    _attr_device_info: DeviceInfo | None = None
    media_info: dict[str, Any] = {}

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        """Initialize E3DC Coordinator and connect."""

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=10),
            config_entry=config_entry,
        )

        if not isinstance(config_entry.unique_id, str):
            raise ConfigEntryError("Invalid unique_id in config entry")
        self.uid: str = config_entry.unique_id
        self.host = config_entry.data.get(CONF_HOST, None)
        self._model = config_entry.data.get(ATTR_MODEL)
        self._model_id = config_entry.data.get(ATTR_MODEL_ID)
        self._serial_number = config_entry.data.get(ATTR_SERIAL_NUMBER)

        if not self.host:
            raise ConfigEntryError("Host must be provided in the configuration entry.")

        self._apiKey = config_entry.options.get(CONF_API_KEY)
        self._email = config_entry.options.get(CONF_EMAIL)
        self._password = config_entry.options.get(CONF_PASSWORD)
        self._attr_device_info = None

        self.api = RVolutionPlayerClient(self.host)
        self.collection_client = (
            RVolutionCollectionClient(
                self._email,
                self._password,
                self._apiKey,
                async_get_clientsession(hass),
                self._async_certificate_mismatch,
            )
            if self._email and self._password and self._apiKey
            else None
        )
        self.rvideo_client = RVideoClient(self.host)

        self.media_info: dict[str, Any] = {}
        self._expected_media_id: str | None = None
        self._expected_media_until: float = 0.0
        self.media_pending: bool = False
        self.player_running: bool = False

    @property
    def _certificate_issue_id(self) -> str:
        return f"collection_certificate_{self.config_entry.entry_id}"

    @callback
    def _async_certificate_mismatch(self) -> None:
        """Raise a repair issue when the collection server certificate changed."""
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._certificate_issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="collection_certificate_changed",
            translation_placeholders={"name": self.config_entry.title},
        )

    async def _async_setup(self) -> None:
        """Log in to the collection without holding up the local player."""
        if self.collection_client:
            self.config_entry.async_create_background_task(
                self.hass,
                self._async_login_collection(self.collection_client),
                f"{DOMAIN} collection login",
            )

    async def _async_login_collection(self, client: RVolutionCollectionClient) -> None:
        """Log in to the collection, retrying while the server is unavailable."""
        failed = False
        while True:
            try:
                await client.async_auth()
            except CollectionCertificateError:
                # Already reported; only an update of the integration helps.
                return
            except Exception as err:
                if not failed:
                    failed = True
                    _LOGGER.warning(
                        "The R_volution collection is unavailable, retrying every "
                        "%d seconds: %r",
                        COLLECTION_LOGIN_RETRY_INTERVAL,
                        err,
                    )
                await asyncio.sleep(COLLECTION_LOGIN_RETRY_INTERVAL)
            else:
                break

        ir.async_delete_issue(self.hass, DOMAIN, self._certificate_issue_id)
        # Let the media player offer browsing right away.
        self.async_update_listeners()

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from the R_volution Player API."""
        try:
            current_url = self.data.get("playback_url", None) if self.data else None

            data = await self.api.async_update_status()

            self.player_running = (data.get("android_app_active", "0") == "1")

            if self._expected_media_id and time.monotonic() > self._expected_media_until:
                self._expected_media_id = None
                self.media_pending = False

            if data.get("player_state", None) == "file_playback":
                self.media_info = await self._async_get_media_info(
                    url_changed=current_url != data.get("playback_url", None)
                )
            else:
                self.media_info = {}
                # Still waiting for a media started via Home Assistant to begin.
                self.media_pending = self._expected_media_id is not None

            self._update_device_info(data)
            return data
        except Exception as err:
            _LOGGER.error("Error fetching player data: %s", err)
            raise UpdateFailed(f"Error fetching player data: {err}")

    def _update_device_info(self, data: dict[str, Any]) -> None:
        """Keep the device up to date; the player may be off at startup."""
        firmware = data.get("firmware_version")
        if self._attr_device_info and (
            not firmware or firmware == self._attr_device_info.get("sw_version")
        ):
            return

        self._attr_device_info = DeviceInfo(
            manufacturer="R_volution",
            model=f"{self._model} ({self._model_id})",
            name=data.get("product_name") or self._model or "R_volution Player",
            serial_number=self._serial_number,
            identifiers={(DOMAIN, self.uid)},
        )
        # Without an answer, the version known from an earlier start is kept.
        if firmware:
            self._attr_device_info["sw_version"] = firmware
        dr.async_get(self.hass).async_get_or_create(
            config_entry_id=self.config_entry.entry_id, **self._attr_device_info
        )

    async def _async_get_media_info(self, url_changed: bool) -> dict[str, Any]:
        """Fetch the playing media from R_Video, hiding a stale answer.

        R_Video takes a moment to report a newly started media and meanwhile
        still reports the previous one. Polling on every update corrects the
        title by itself; until then, an answer that is known to be stale is
        replaced by an empty one so the previous title is not shown.
        """
        previous_id = self.media_info.get("Id")
        media_info = await self.rvideo_client.async_get_media_info()
        media_id = media_info.get("Id")

        if self._expected_media_id:
            # Started via Home Assistant: wait until R_Video reports the started
            # media. Its ids carry dashes, the browse ids don't.
            if _normalize_media_id(media_id) != self._expected_media_id:
                _LOGGER.debug(
                    "Waiting for R_Video to report media %s, still reports %s",
                    self._expected_media_id,
                    media_id,
                )
                self.media_pending = True
                return {}
            _LOGGER.debug(
                "R_Video reports media %s (started: %s)", media_id, self._expected_media_id
            )
            self._expected_media_id = None
        elif url_changed and previous_id and media_id == previous_id:
            # Started on the player: a different file, but still the old media.
            self.media_pending = True
            return {}
        self.media_pending = False
        return media_info

    def cancel_expected_media(
        self, previous: tuple[str | None, float] = (None, 0.0)
    ) -> None:
        """Stop waiting for a media that failed to start.

        ``previous`` is what expect_media returned, to go on waiting for the
        media started before.
        """
        self._expected_media_id, self._expected_media_until = previous
        self.media_pending = self._expected_media_id is not None

    def expect_media(self, media_id: str) -> tuple[str | None, float]:
        """Note the media that is about to be started; return the previous one."""
        previous = (self._expected_media_id, self._expected_media_until)
        self._expected_media_id = _normalize_media_id(media_id)
        self._expected_media_until = time.monotonic() + EXPECTED_MEDIA_TIMEOUT
        self.media_info = {}
        self.media_pending = True
        return previous

    @property
    def device_info(self) -> DeviceInfo:
        """Return default device info structure."""
        return self._attr_device_info

    @property
    def apiKey(self) -> str:
        """Return the API key."""
        return self._apiKey

    @property
    def email(self) -> str:
        """Return the email used for authentication."""
        return self._email if self._email else None
