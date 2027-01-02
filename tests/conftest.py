"""Fixtures for the R_volution Player tests."""

import asyncio
from collections.abc import Awaitable, Callable, Generator
from unittest.mock import patch

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.r_volution_player.const import DOMAIN

from .common import (
    API_URL,
    CREDENTIALS,
    ENDPOINT_URL,
    ENTRY_DATA,
    MOVIE,
    PLAYER_URL,
    RVIDEO_URL,
    UID,
    FakeHttp,
    FakePlayer,
)


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from this repository."""


@pytest.fixture(autouse=True)
def http() -> Generator[FakeHttp]:
    """Answer all aiohttp requests; an unknown URL fails the test."""
    fake = FakeHttp()

    async def request(self: aiohttp.ClientSession, method, url, **kwargs):
        return await fake.request(method, self._build_url(url), **kwargs)

    with patch("aiohttp.ClientSession._request", request):
        yield fake


@pytest.fixture
def player(http: FakeHttp) -> FakePlayer:
    """Return a reachable player, including its R_Video app."""
    fake = FakePlayer()
    http.on("GET", PLAYER_URL, fake)
    http.on("GET", f"{RVIDEO_URL}/IsAlive", {"ErrorCode": "None"})
    http.on("GET", f"{RVIDEO_URL}/LastMedia", {"ErrorCode": "None", "Media": MOVIE})
    http.on("POST", f"{RVIDEO_URL}/StartVideo", {"ErrorCode": "None"})
    return fake


@pytest.fixture
def cloud(http: FakeHttp) -> FakeHttp:
    """Return a reachable collection server with one collection."""
    http.on("GET", ENDPOINT_URL, {"ApiUrl": API_URL})
    http.on(
        "POST",
        f"{API_URL}Auth",
        {
            "Key": "test-auth-key",
            "CollectionInfos": [{"Collection": "col1", "Alias": "Test Collection"}],
        },
    )
    http.on("POST", f"{API_URL}Modules", {"Modules": [{"Id": "m1"}]})
    return http


@pytest.fixture
def sleeps() -> Generator[list[float]]:
    """Make asyncio.sleep return at once; return the requested delays."""
    delays: list[float] = []
    real_sleep = asyncio.sleep

    async def sleep(delay: float, result: object = None) -> object:
        delays.append(delay)
        return await real_sleep(0, result)

    with patch("asyncio.sleep", sleep):
        yield delays


type Setup = Callable[..., Awaitable[MockConfigEntry]]


@pytest.fixture
def setup(hass: HomeAssistant) -> Setup:
    """Return a function that adds and sets up a config entry."""

    async def _setup(collection: bool = False) -> MockConfigEntry:
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="Test Player",
            unique_id=UID,
            version=1,
            minor_version=2,
            data=ENTRY_DATA,
            options=CREDENTIALS if collection else {},
        )
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        return entry

    return _setup


@pytest.fixture
def entity_id(hass: HomeAssistant) -> Callable[[str, str], str]:
    """Return a function that finds an entity by platform and unique id."""

    def _entity_id(platform: str, unique_id: str) -> str:
        found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)
        assert found, f"No {platform} entity {unique_id}"
        return found

    return _entity_id
