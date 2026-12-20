"""R_volution player select platform: subtitle track."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry, ConfigEntryError
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import RVolutionCoordinator
from .tracks import (
    SUBTITLES,
    SUBTITLES_OFF,
    get_tracks,
    selected_track,
    subtitle_requests,
)

OPTION_OFF = "off"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the select platform."""
    if not isinstance(entry.unique_id, str):
        raise ConfigEntryError("Invalid unique_id in config entry")
    coordinator: RVolutionCoordinator = hass.data[DOMAIN][entry.unique_id]
    async_add_entities([RVolutionSubtitleSelect(coordinator, entry.unique_id)])


class RVolutionSubtitleSelect(CoordinatorEntity[RVolutionCoordinator], SelectEntity):
    """Select the subtitle track of the playing file."""

    _attr_has_entity_name = True
    _attr_translation_key = "subtitles"
    _attr_icon = "mdi:subtitles"

    def __init__(self, coordinator: RVolutionCoordinator, uid: str) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{uid}_subtitles_select"

    @property
    def _status(self) -> dict[str, Any]:
        """Return the player status while a file plays, else an empty dict."""
        data = self.coordinator.data or {}
        return data if data.get("player_state") == "file_playback" else {}

    @property
    def available(self) -> bool:
        """Subtitles can only be chosen while a file plays."""
        return super().available and bool(self._status)

    @property
    def options(self) -> list[str]:
        """Return 'off' and the subtitle tracks of the playing file."""
        return [OPTION_OFF, *get_tracks(self._status, SUBTITLES)]

    @property
    def current_option(self) -> str | None:
        """Return the selected subtitle track."""
        if not (status := self._status):
            return None
        if status.get(SUBTITLES, SUBTITLES_OFF) == SUBTITLES_OFF:
            return OPTION_OFF
        return selected_track(status, SUBTITLES)

    async def async_select_option(self, option: str) -> None:
        """Switch to the given subtitle track and check that the player did so."""
        if option == OPTION_OFF:
            index = SUBTITLES_OFF
        elif (index := get_tracks(self._status, SUBTITLES).get(option)) is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_subtitle_track",
                translation_placeholders={"option": option},
            )

        api = self.coordinator.api
        try:
            for value in subtitle_requests(index):
                await api.async_select_subtitle_track(value)
                await asyncio.sleep(1)
                if (await api.async_update_status()).get(SUBTITLES) == index:
                    return
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="select_track_failed",
            )
        finally:
            await self.coordinator.async_request_refresh()

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device information."""
        return self.coordinator.device_info
