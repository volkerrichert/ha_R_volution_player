"""R_volution player sensor platform."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any, Final

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry, ConfigEntryError
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfDataRate,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import RVolutionCoordinator
from .tracks import AUDIO, selected_track

_LOGGER = logging.getLogger(__name__)

MAX_STATE_LENGTH: Final = 255

# .NET ticks (100 ns since 0001-01-01) at the Unix epoch.
_DOTNET_EPOCH_TICKS: Final = 621_355_968_000_000_000

_MEDIA_TYPES: Final = {"Movie": "movie", "TVShowEpisode": "episode"}


# --------------------------------------------------------------------------- #
# Value helpers


def _media(coordinator: RVolutionCoordinator) -> dict[str, Any]:
    """Return the media reported by R_Video (empty if nothing plays)."""
    return coordinator.media_info or {}


def _technical(coordinator: RVolutionCoordinator) -> dict[str, Any]:
    """Return the technical info of the playing media."""
    return _media(coordinator).get("TechnicalInfo") or {}


def _status(coordinator: RVolutionCoordinator) -> dict[str, Any]:
    """Return the player status while a file plays, else an empty dict."""
    data = coordinator.data or {}
    return data if data.get("player_state") == "file_playback" else {}


def _positive(value: Any) -> int | None:
    """Return a positive number, or None for 0 / missing values."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _join_limited(names: list[str]) -> str | None:
    """Join as many names as fit into a sensor state."""
    result = ""
    for name in names:
        candidate = f"{result}, {name}" if result else name
        if len(candidate) > MAX_STATE_LENGTH:
            break
        result = candidate
    return result or None


def _release_date(coordinator: RVolutionCoordinator) -> date | None:
    ticks = _media(coordinator).get("ReleaseDate")
    if not ticks:
        return None
    seconds = (int(ticks) - _DOTNET_EPOCH_TICKS) / 10_000_000
    return (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)).date()


def _resolution(coordinator: RVolutionCoordinator) -> str | None:
    status = _status(coordinator)
    width = _positive(status.get("playback_video_width"))
    height = _positive(status.get("playback_video_height"))
    if not (width and height):
        technical = _technical(coordinator)
        width = _positive(technical.get("Width"))
        height = _positive(technical.get("Height"))
    return f"{width}×{height}" if width and height else None


def _hdr(coordinator: RVolutionCoordinator) -> str | None:
    value = _technical(coordinator).get("HDR")
    return value.lstrip("_") or None if value else None


def _frame_rate(coordinator: RVolutionCoordinator) -> float | None:
    try:
        return round(float(_technical(coordinator).get("VideoFramerate")), 3)
    except (TypeError, ValueError):
        return None


def _duration(coordinator: RVolutionCoordinator) -> int | None:
    return _positive(_status(coordinator).get("playback_duration"))


def _position(coordinator: RVolutionCoordinator) -> int | None:
    status = _status(coordinator)
    try:
        return int(status["playback_position"]) if status else None
    except (KeyError, TypeError, ValueError):
        return None


def _remaining(coordinator: RVolutionCoordinator) -> int | None:
    duration, position = _duration(coordinator), _position(coordinator)
    if duration is None or position is None:
        return None
    return max(duration - position, 0)


def _progress(coordinator: RVolutionCoordinator) -> float | None:
    duration, position = _duration(coordinator), _position(coordinator)
    if not duration or position is None:
        return None
    return round(min(position / duration, 1) * 100, 1)


def _end_time(coordinator: RVolutionCoordinator) -> datetime | None:
    """Return when the playing file ends; only while it plays (not paused)."""
    if _status(coordinator).get("playback_state") != "playing":
        return None
    if (remaining := _remaining(coordinator)) is None:
        return None
    end = dt_util.utcnow() + timedelta(seconds=remaining)
    # Round to the minute so the state doesn't drift by seconds on every update.
    return (end + timedelta(seconds=30)).replace(second=0, microsecond=0)


def _bitrate(coordinator: RVolutionCoordinator) -> float | None:
    bits = _positive(_status(coordinator).get("playback_current_bitrate"))
    return round(bits / 1_000_000, 1) if bits else None


def _file_name(coordinator: RVolutionCoordinator) -> str | None:
    url = _status(coordinator).get("playback_url")
    return PurePosixPath(url).name if url else None


# --------------------------------------------------------------------------- #
# Descriptions


@dataclass(frozen=True, kw_only=True)
class RVolutionSensorEntityDescription(SensorEntityDescription):
    """Class describing RVolution Sensor entities."""

    value_fn: Callable[[RVolutionCoordinator], StateType | date | datetime]
    attr_fn: Callable[[RVolutionCoordinator], dict[str, Any]] | None = None


SENSOR_DESCRIPTIONS: Final[tuple[RVolutionSensorEntityDescription, ...]] = (
    # Keys "Title" and "Synopsis" are part of existing unique ids: keep them.
    RVolutionSensorEntityDescription(
        key="Title",
        translation_key="media_info_title",
        icon="mdi:text-box",
        value_fn=lambda c: _media(c).get("Title"),
    ),
    RVolutionSensorEntityDescription(
        key="Synopsis",
        translation_key="media_info_synopsis",
        icon="mdi:text-box",
        value_fn=lambda c: _media(c).get("Synopsis"),
    ),
    RVolutionSensorEntityDescription(
        key="media_type",
        translation_key="media_type",
        icon="mdi:filmstrip",
        device_class=SensorDeviceClass.ENUM,
        options=list(_MEDIA_TYPES.values()),
        value_fn=lambda c: _MEDIA_TYPES.get(_media(c).get("Type")),
    ),
    RVolutionSensorEntityDescription(
        key="series",
        translation_key="series",
        icon="mdi:television-classic",
        value_fn=lambda c: _media(c).get("TvShowName") or None,
    ),
    RVolutionSensorEntityDescription(
        key="season",
        translation_key="season",
        icon="mdi:numeric",
        value_fn=lambda c: _positive(_media(c).get("Season")),
    ),
    RVolutionSensorEntityDescription(
        key="episode",
        translation_key="episode",
        icon="mdi:numeric",
        value_fn=lambda c: _positive(_media(c).get("Episode")),
    ),
    RVolutionSensorEntityDescription(
        key="release_date",
        translation_key="release_date",
        device_class=SensorDeviceClass.DATE,
        value_fn=_release_date,
    ),
    RVolutionSensorEntityDescription(
        key="rating",
        translation_key="rating",
        icon="mdi:star",
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda c: _positive(_media(c).get("Rating100")),
    ),
    RVolutionSensorEntityDescription(
        key="directors",
        translation_key="directors",
        icon="mdi:movie-open-star",
        value_fn=lambda c: _join_limited(_media(c).get("Directors") or []),
    ),
    RVolutionSensorEntityDescription(
        key="actors",
        translation_key="actors",
        icon="mdi:account-group",
        value_fn=lambda c: _join_limited(_media(c).get("Actors") or []),
        attr_fn=lambda c: (
            {"actors": actors} if (actors := _media(c).get("Actors")) else {}
        ),
    ),
    RVolutionSensorEntityDescription(
        key="duration",
        translation_key="duration",
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value_fn=_duration,
    ),
    RVolutionSensorEntityDescription(
        key="position",
        translation_key="position",
        icon="mdi:play-circle-outline",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value_fn=_position,
    ),
    RVolutionSensorEntityDescription(
        key="remaining",
        translation_key="remaining",
        icon="mdi:timer-sand",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value_fn=_remaining,
    ),
    RVolutionSensorEntityDescription(
        key="progress",
        translation_key="progress",
        icon="mdi:progress-clock",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value_fn=_progress,
    ),
    RVolutionSensorEntityDescription(
        key="end_time",
        translation_key="end_time",
        icon="mdi:clock-end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_end_time,
    ),
    RVolutionSensorEntityDescription(
        key="video_resolution",
        translation_key="video_resolution",
        icon="mdi:monitor-screenshot",
        value_fn=_resolution,
    ),
    RVolutionSensorEntityDescription(
        key="video_codec",
        translation_key="video_codec",
        icon="mdi:video-box",
        value_fn=lambda c: _technical(c).get("VideoCodec") or None,
    ),
    RVolutionSensorEntityDescription(
        key="hdr",
        translation_key="hdr",
        icon="mdi:hdr",
        value_fn=_hdr,
    ),
    RVolutionSensorEntityDescription(
        key="frame_rate",
        translation_key="frame_rate",
        icon="mdi:filmstrip-box",
        native_unit_of_measurement="fps",
        value_fn=_frame_rate,
    ),
    RVolutionSensorEntityDescription(
        key="audio_track",
        translation_key="audio_track",
        icon="mdi:surround-sound",
        value_fn=lambda c: selected_track(_status(c), AUDIO),
    ),
    RVolutionSensorEntityDescription(
        key="bitrate",
        translation_key="bitrate",
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        suggested_display_precision=1,
        value_fn=_bitrate,
    ),
    RVolutionSensorEntityDescription(
        key="file_name",
        translation_key="file_name",
        icon="mdi:file-video",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_file_name,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Initialize Sensor Platform."""
    if not isinstance(entry.unique_id, str):
        raise ConfigEntryError("Invalid unique_id in config entry")
    coordinator: RVolutionCoordinator = hass.data[DOMAIN][entry.unique_id]
    async_add_entities(
        RVolutionPlayerSensor(coordinator, description, entry.unique_id)
        for description in SENSOR_DESCRIPTIONS
    )


class RVolutionPlayerSensor(CoordinatorEntity[RVolutionCoordinator], SensorEntity):
    """Sensor for details of the media playing on an R_volution player."""

    _attr_has_entity_name = True
    # Long texts and cast lists don't belong in the recorder database.
    _unrecorded_attributes = frozenset({"full_text", "actors"})
    entity_description: RVolutionSensorEntityDescription

    def __init__(
        self,
        coordinator: RVolutionCoordinator,
        description: RVolutionSensorEntityDescription,
        uid: str,
    ) -> None:
        """Initialize the Sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{uid}_{description.key}"

    @property
    def native_value(self) -> StateType | date | datetime:
        """Return the reported sensor value."""
        value = self.entity_description.value_fn(self.coordinator)
        # Truncate state to 255 characters to comply with Home Assistant limits
        if isinstance(value, str) and len(value) > MAX_STATE_LENGTH:
            return value[: MAX_STATE_LENGTH - 3] + "..."
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional state attributes."""
        attributes = (
            self.entity_description.attr_fn(self.coordinator)
            if self.entity_description.attr_fn
            else {}
        )
        value = self.entity_description.value_fn(self.coordinator)
        # Store full value in attributes if it exceeds state limit
        if isinstance(value, str) and len(value) > MAX_STATE_LENGTH:
            attributes |= {"full_text": value, "truncated": True}
        return attributes

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device information."""
        return self.coordinator.device_info
