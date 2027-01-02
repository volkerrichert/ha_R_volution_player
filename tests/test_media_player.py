"""Tests for the media player entity."""

import logging
from unittest.mock import patch

import aiohttp
import pytest
from homeassistant.components.media_player import (
    BrowseError,
    MediaClass,
    MediaPlayerEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceNotSupported,
    ServiceValidationError,
)
from homeassistant.helpers import issue_registry as ir

from custom_components.r_volution_player.const import DOMAIN, IR_CODES
from custom_components.r_volution_player.media_player import (
    RVolutionPlayer,
    RVolutionPlayerEntityDescription,
)

from .common import (
    API_URL,
    IDLE_STATUS,
    MEDIA_ID,
    OTHER_MEDIA_ID,
    PLAYING_STATUS,
    RVIDEO_URL,
    UID,
    FakeHttp,
    FakePlayer,
    fingerprint_mismatch,
    raw_reply,
)

AUTH_URL = f"{API_URL}Auth"
MENU_URL = f"{API_URL}Menu"
START_URL = f"{RVIDEO_URL}/StartVideo"
CDN = "https://cdn.rvolution.com"
PNG = raw_reply(b"image", "image/png")


@pytest.fixture(autouse=True)
def _fast(sleeps: list[float]) -> None:
    """Do not really wait after commands."""


@pytest.fixture
def load(hass: HomeAssistant, setup, entity_id):
    """Return a function that sets up the integration and returns the entity."""

    async def _load(collection: bool = False) -> RVolutionPlayer:
        entry = await setup(collection)
        found = entity_id("media_player", f"{entry.entry_id}_media_player")
        return hass.data["entity_components"]["media_player"].get_entity(found)

    return _load


async def refresh(hass: HomeAssistant) -> None:
    """Poll the player."""
    await hass.data[DOMAIN][UID].async_refresh()
    await hass.async_block_till_done()


async def call(hass: HomeAssistant, entity, service: str, **data) -> None:
    """Call a media player service."""
    await hass.services.async_call(
        "media_player", service, {"entity_id": entity.entity_id, **data}, blocking=True
    )


# ---- State ----


async def test_state_playing(hass: HomeAssistant, player: FakePlayer, load) -> None:
    """A playing film is shown with its details."""
    player.status = PLAYING_STATUS
    entity = await load()
    state = hass.states.get(entity.entity_id)
    assert state.state == "playing"
    attributes = state.attributes
    assert attributes["media_title"] == "Example Film"
    assert attributes["media_content_type"] == "movie"
    assert attributes["media_duration"] == 6000
    assert attributes["media_position"] == 1500
    assert attributes["volume_level"] == 0.4
    assert attributes["sound_mode"] == "ENG · AC3 · 2.0"
    assert attributes["sound_mode_list"] == ["DEU · DTS · 5.1", "ENG · AC3 · 2.0"]
    assert entity.supported_features & MediaPlayerEntityFeature.SELECT_SOUND_MODE
    assert not entity.supported_features & MediaPlayerEntityFeature.BROWSE_MEDIA

    player.status = IDLE_STATUS
    await refresh(hass)
    state = hass.states.get(entity.entity_id)
    assert state.state == "idle"
    assert "media_title" not in state.attributes


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ({"playback_state": "paused"}, "paused"),
        ({"playback_state": "buffering"}, "buffering"),
        ({"playback_state": "initializing"}, "buffering"),
        ({"playback_state": "other"}, "unknown"),
        ({"player_state": "navigator"}, "idle"),
        ({"player_state": "standby"}, "idle"),
    ],
)
async def test_states(
    hass: HomeAssistant, player: FakePlayer, load, status, expected
) -> None:
    """The state of the player is translated."""
    player.status = PLAYING_STATUS | status
    entity = await load()
    assert hass.states.get(entity.entity_id).state == expected


async def test_state_off(hass: HomeAssistant, player: FakePlayer, load) -> None:
    """A player that does not answer is off and comes back."""
    player.status = TimeoutError()
    entity = await load()
    assert hass.states.get(entity.entity_id).state == "off"
    assert entity.supported_features == 0
    player.status = IDLE_STATUS
    await refresh(hass)
    assert hass.states.get(entity.entity_id).state == "idle"


@pytest.mark.parametrize(
    ("value", "expected"), [("0", "off"), ("1", "all"), ("2", "one"), ("7", "off")]
)
async def test_repeat_shuffle_mute(
    hass: HomeAssistant, player: FakePlayer, load, value, expected
) -> None:
    """Repeat, shuffle and mute are shown."""
    player.status = IDLE_STATUS | {
        "playback_repeat": value,
        "playback_shuffle": "1",
        "playback_mute": "1",
    }
    entity = await load()
    assert entity.repeat == expected
    assert entity.shuffle is True
    assert entity.is_volume_muted is True


async def test_episode(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load
) -> None:
    """An episode is shown with its series; missing times and images are fine."""
    player.status = {"player_state": "file_playback", "playback_state": "playing"}
    episode = {
        "Id": MEDIA_ID,
        "Type": "TVShowEpisode",
        "Title": "Pilot",
        "TvShowName": "Example Show",
        "Season": 1,
        "Episode": 2,
    }
    http.on(
        "GET", f"{RVIDEO_URL}/LastMedia", {"ErrorCode": "None", "Media": episode}
    )
    entity = await load()
    assert entity.media_content_type == "tvshow"
    assert entity.media_series_title == "Example Show"
    assert (entity.media_season, entity.media_episode) == (1, 2)
    assert entity.media_duration is None
    assert entity.media_image_url is None
    assert await entity.async_get_media_image() == (None, None)


async def test_explicit_device_info(
    hass: HomeAssistant, player: FakePlayer, load
) -> None:
    """A device info given by the caller wins."""
    await load()
    entity = RVolutionPlayer(
        hass.data[DOMAIN][UID],
        RVolutionPlayerEntityDescription(key="x"),
        "entry",
        {"name": "Other"},
    )
    assert entity.device_info == {"name": "Other"}


# ---- Commands ----


@pytest.mark.parametrize(
    ("service", "data", "expected"),
    [
        ("media_play", {}, {"ir_code": IR_CODES["play"]}),
        ("media_pause", {}, {"ir_code": IR_CODES["pause"]}),
        ("media_stop", {}, {"ir_code": IR_CODES["stop"]}),
        ("volume_up", {}, {"ir_code": IR_CODES["volume_up"]}),
        ("volume_down", {}, {"ir_code": IR_CODES["volume_down"]}),
        ("volume_mute", {"is_volume_muted": True}, {"ir_code": IR_CODES["mute"]}),
        ("turn_off", {}, {"ir_code": IR_CODES["power_off"]}),
        ("volume_set", {"volume_level": 0.5}, {"volume": "50"}),
        ("media_seek", {"seek_position": 90.9}, {"position": "90"}),
        (
            "select_sound_mode",
            {"sound_mode": "DEU · DTS · 5.1"},
            {"audio_track": "0"},
        ),
    ],
)
async def test_commands(
    hass: HomeAssistant, player: FakePlayer, load, service, data, expected
) -> None:
    """Services send the matching command and poll the player afterwards."""
    player.status = PLAYING_STATUS
    entity = await load()
    player.status = PLAYING_STATUS | {"playback_volume": "77"}
    await call(hass, entity, service, **data)
    (command,) = player.commands
    command.pop("cmd")
    assert command == expected
    assert hass.states.get(entity.entity_id).attributes["volume_level"] == 0.77


@pytest.mark.parametrize(
    ("service", "action"),
    [("media_next_track", "next"), ("media_previous_track", "prev")],
)
async def test_next_and_previous(
    hass: HomeAssistant, player: FakePlayer, load, service, action
) -> None:
    """Next and previous are only offered while a file is playing."""
    entity = await load()
    with pytest.raises(ServiceNotSupported):
        await call(hass, entity, service)
    assert player.commands == []

    player.status = PLAYING_STATUS
    await entity.coordinator.async_refresh()
    await call(hass, entity, service)
    assert player.commands == [{"cmd": "playback_action", "action": action}]


async def test_select_sound_mode_error(
    hass: HomeAssistant, player: FakePlayer, load
) -> None:
    """Unknown tracks and refused changes are reported."""
    player.status = PLAYING_STATUS
    entity = await load()
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, entity, "select_sound_mode", sound_mode="FRA")
    assert err.value.translation_key == "unknown_audio_track"

    player.command_answer = {"command_status": "failed"}
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, entity, "select_sound_mode", sound_mode="DEU · DTS · 5.1")
    assert err.value.translation_key == "select_track_failed"


# ---- Play media ----


async def play(hass: HomeAssistant, entity, media_id=f"Movie/col1/{MEDIA_ID}") -> None:
    """Play a film of the collection."""
    await call(
        hass,
        entity,
        "play_media",
        media_content_type="movie",
        media_content_id=media_id,
    )


async def test_play_media(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load
) -> None:
    """A film is started and shown as buffering until the player plays it."""
    entity = await load()
    await play(hass, entity)
    assert http.requests(START_URL)[0]["json"] == {"MediaId": MEDIA_ID}
    assert player.commands == []
    assert hass.states.get(entity.entity_id).state == "buffering"

    player.status = PLAYING_STATUS
    await refresh(hass)
    assert hass.states.get(entity.entity_id).state == "playing"


async def test_play_media_stops_current(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load
) -> None:
    """The current playback is stopped before the next film starts."""
    player.status = PLAYING_STATUS
    entity = await load()
    polls = iter([PLAYING_STATUS, IDLE_STATUS])

    def command(params: dict[str, str]) -> dict[str, str]:
        player.status = lambda: next(polls, IDLE_STATUS)
        return {"command_status": "ok"}

    original = player.__call__
    http.on(
        "GET",
        f"http://{entity._host}/cgi-bin/do",
        lambda kw: status() if callable(status := original(kw)) else status,
    )
    player.command_answer = command
    await play(hass, entity)
    assert [c["ir_code"] for c in player.commands] == [IR_CODES["stop"]]
    assert len(http.requests(START_URL)) == 1


async def test_play_media_current_does_not_stop(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load
) -> None:
    """A player that keeps playing does not block the start forever."""
    player.status = PLAYING_STATUS
    entity = await load()
    with patch(
        "custom_components.r_volution_player.media_player.TIMEOUT_PLAYBACK_STOP", 0.01
    ):
        await play(hass, entity)
    assert len(http.requests(START_URL)) == 1


@pytest.mark.parametrize(
    "answer",
    [
        aiohttp.ClientConnectionError("refused"),
        raw_reply(b"{broken", "text/plain"),
    ],
)
async def test_play_media_error(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load, answer
) -> None:
    """A film that cannot be started is reported and no longer expected."""
    http.on("POST", START_URL, answer)
    entity = await load()
    with pytest.raises(HomeAssistantError) as err:
        await play(hass, entity)
    assert err.value.translation_key == "start_video_failed"
    assert not hass.data[DOMAIN][UID].media_pending


async def test_play_media_rejected(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load, caplog
) -> None:
    """A refused start is reported with its code; the details are logged."""
    http.on("POST", START_URL, {"ErrorCode": "X", "ErrorMessage": "No such media"})
    entity = await load()
    with pytest.raises(HomeAssistantError) as err:
        await play(hass, entity)
    assert err.value.translation_key == "start_video_failed"
    assert err.value.translation_placeholders == {"error": "X"}
    assert "No such media" in caplog.text
    assert not hass.data[DOMAIN][UID].media_pending


async def test_play_media_rejected_while_pending(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load
) -> None:
    """A refused second start does not end the wait for the first one.

    The first one may still begin, for example once the question on the screen
    whether to resume is answered.
    """
    http.on("POST", START_URL, {"ErrorCode": "None"}, {"ErrorCode": "X"})
    entity = await load()
    await play(hass, entity)
    with pytest.raises(HomeAssistantError) as err:
        await play(hass, entity, f"TVShowEpisode/col1/{OTHER_MEDIA_ID}")
    assert err.value.translation_key == "start_video_failed"
    await refresh(hass)
    assert hass.states.get(entity.entity_id).state == "buffering"

    player.status = PLAYING_STATUS
    await refresh(hass)
    assert hass.states.get(entity.entity_id).state == "playing"


async def test_play_media_timeout(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load, caplog
) -> None:
    """A slow R_Video may still start the film, so it stays expected."""
    http.on("POST", START_URL, TimeoutError())
    entity = await load()
    await play(hass, entity)
    assert "may still start" in caplog.text
    assert hass.states.get(entity.entity_id).state == "buffering"


async def test_play_media_empty_id(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load
) -> None:
    """Without a media id nothing is started."""
    entity = await load()
    await play(hass, entity, "Movie/col1/")
    assert not http.requests(START_URL)


# ---- Browse ----


def button(kind: str, icon: str | None = "icon1") -> dict[str, str]:
    """Return a menu item of the collection."""
    item = {"Id": f"id-{kind}", "Type": kind, "Text": f"A {kind}"}
    return item | {"Icon": icon} if icon else item


MENU = {
    "Menu": {
        "Title": "Example Menu",
        "Buttons": [
            button(kind)
            for kind in (
                "Movie",
                "TVShow",
                "TVShowSeason",
                "TVShowEpisode",
                "CustomGroup",
                "Category",
                "Other",
            )
        ],
    }
}


@pytest.fixture
async def browser(player: FakePlayer, cloud: FakeHttp, load) -> RVolutionPlayer:
    """Return the entity with a collection."""
    cloud.on("POST", MENU_URL, MENU)
    entity = await load(collection=True)
    assert entity.supported_features & MediaPlayerEntityFeature.BROWSE_MEDIA
    return entity


@pytest.mark.parametrize(
    ("kind", "media_id"),
    [(None, None), ("video", "media-source://x/y"), ("app", "col1"), ("channels", "col1")],
)
async def test_browse_collection(browser: RVolutionPlayer, kind, media_id) -> None:
    """A single collection is shown right away."""
    result = await browser.async_browse_media(kind, media_id)
    assert result.title == "Test Collection"
    assert [child.media_content_id for child in result.children] == [
        f"StartMenuByName/col1/{name}"
        for name in ("All", "Movies", "TVShows", "Categories")
    ]


async def test_browse_several_collections(
    player: FakePlayer, cloud: FakeHttp, load
) -> None:
    """Several collections are listed first."""
    cloud.on(
        "POST",
        AUTH_URL,
        {
            "Key": "auth",
            "CollectionInfos": [
                {"Collection": "col1", "Alias": "One"},
                {"Collection": "col2", "Alias": "Two"},
            ],
        },
    )
    entity = await load(collection=True)
    result = await entity.async_browse_media()
    assert {c.media_content_id: c.title for c in result.children} == {
        "col1": "One",
        "col2": "Two",
    }


@pytest.mark.parametrize(
    ("kind", "media_id", "request_type", "by_id", "by_name"),
    [
        ("channels", "Home/col1/a", "Menu", "a", None),
        ("channels", "StartMenu/col1/a", "Menu", "a", None),
        ("channels", "StartMenuByName/col1/Movies", "Menu", None, "Movies"),
        ("channels", "StartCategory/col1/a", "Category", "a", None),
        ("channel", "TVShowSeason/col1/a", "Item", "a", None),
        ("tvshow", "TVShow/col1/a", "Item", "a", None),
        ("season", "TVShowSeason/col1/a", "Item", "a", None),
        ("playlist", "CustomGroup/col1/a", "Item", "a", None),
        ("genre", "Category/col1/a", "Category", "a", None),
    ],
)
async def test_browse_menu(
    browser: RVolutionPlayer, cloud: FakeHttp, kind, media_id, request_type, by_id, by_name
) -> None:
    """Every kind of folder requests the right menu."""
    result = await browser.async_browse_media(kind, media_id)
    body = cloud.requests(MENU_URL)[-1]["json"]
    assert (body["Type"], body["ById"], body.get("ByName")) == (
        request_type,
        by_id,
        by_name,
    )
    assert result.title == "Example Menu"
    assert len(result.children) == 7


async def test_browse_children(browser: RVolutionPlayer) -> None:
    """Films and episodes can be played, everything else opened."""
    result = await browser.async_browse_media("channels", "StartMenu/col1/a")
    children = {c.media_content_id.split("/")[0]: c for c in result.children}
    assert {kind for kind, c in children.items() if c.can_play} == {
        "Movie",
        "TVShowEpisode",
    }
    assert all(c.can_expand is not c.can_play for c in children.values())
    assert children["TVShow"].media_class == MediaClass.TV_SHOW
    assert children["Movie"].thumbnail == f"{CDN}/pictures/480x720_100/icon1"
    assert "browse_media/tvshow/col1" in children["TVShow"].thumbnail
    assert children["Category"].thumbnail is None


async def test_browse_sparse_menu(browser: RVolutionPlayer, cloud: FakeHttp) -> None:
    """Missing images, titles and ids are replaced."""
    kinds = ("Movie", "TVShow", "TVShowSeason", "TVShowEpisode", "CustomGroup")
    cloud.on(
        "POST",
        MENU_URL,
        {"Menu": {"Buttons": [*(button(kind, None) for kind in kinds), {}]}},
        {"Menu": {}},
    )
    result = await browser.async_browse_media("channels", "StartMenu/col1/a")
    assert result.title == "Unknown"
    assert all(child.thumbnail is None for child in result.children)
    assert result.children[-1].media_content_id == "Unknown/col1/Unknown"
    result = await browser.async_browse_media("genre", "Category/col1/a")
    assert result.children == []


@pytest.mark.parametrize(
    ("kind", "media_id", "error"),
    [
        ("channels", "Other/col1/a", "unknown_media"),
        ("music", "x", "unsupported_media_type"),
        ("app", "other", "collection_not_found"),
        ("channels", "other", "collection_not_found"),
        ("genre", "Category/other/a", "collection_not_found"),
    ],
)
async def test_browse_error(browser: RVolutionPlayer, kind, media_id, error) -> None:
    """Unknown items are reported."""
    with pytest.raises(BrowseError) as err:
        await browser.async_browse_media(kind, media_id)
    assert err.value.translation_key == error


@pytest.mark.parametrize("answer", [TimeoutError(), {}, fingerprint_mismatch()])
@pytest.mark.parametrize(
    ("kind", "media_id"), [("channels", "StartMenu/col1/a"), ("genre", "Category/col1/a")]
)
async def test_browse_request_failed(
    browser: RVolutionPlayer, cloud: FakeHttp, kind, media_id, answer
) -> None:
    """A failed request is reported instead of an empty folder."""
    cloud.on("POST", MENU_URL, answer)
    with pytest.raises(BrowseError) as err:
        await browser.async_browse_media(kind, media_id)
    assert err.value.translation_key == "collection_request_failed"


@pytest.mark.parametrize("credentials", [False, True])
async def test_browse_without_collection(
    player: FakePlayer, cloud: FakeHttp, load, credentials: bool
) -> None:
    """Without credentials or after a rejected login there is nothing to browse."""
    cloud.on("POST", AUTH_URL, {})
    entity = await load(collection=credentials)
    assert not entity.supported_features & MediaPlayerEntityFeature.BROWSE_MEDIA
    with pytest.raises(BrowseError) as err:
        await entity.async_browse_media()
    assert err.value.translation_key == "no_collections"


# ---- Images ----


async def test_media_image(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load, caplog
) -> None:
    """The poster is used without a warning if there is no background."""
    player.status = PLAYING_STATUS
    entity = await load()
    http.on("GET", f"{CDN}/background", raw_reply(b"", "text/html", 404), PNG)
    http.on("GET", f"{CDN}/poster", PNG)
    assert await entity.async_get_media_image() == (b"image", "image/png")
    assert http.calls[-1][1] == f"{CDN}/poster"
    assert not [
        r
        for r in caplog.records
        if r.levelno >= logging.WARNING and "Error retrieving" in r.message
    ]
    assert await entity.async_get_media_image() == (b"image", "image/png")
    assert http.calls[-1][1] == f"{CDN}/background"


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (raw_reply(b"", "text/html", 404), "HTTP 404"),
        (TimeoutError(), "timeout"),
        (aiohttp.ClientConnectionError(), "ClientConnectionError"),
    ],
)
async def test_media_image_error(
    player: FakePlayer, http: FakeHttp, load, caplog, answer, reason
) -> None:
    """Without any image the last failure is logged."""
    player.status = PLAYING_STATUS
    entity = await load()
    http.on("GET", f"{CDN}/background", answer)
    http.on("GET", f"{CDN}/poster", answer)
    assert await entity.async_get_media_image() == (None, None)
    assert f"poster ({reason})" in caplog.text


async def test_foreign_image_url_is_kept(
    player: FakePlayer, http: FakeHttp, load
) -> None:
    """Only images of the R_volution CDN are switched to HTTPS."""
    url = "http://images.invalid/poster"
    media = {"Id": MEDIA_ID, "PosterUrl": url}
    http.on("GET", f"{RVIDEO_URL}/LastMedia", {"ErrorCode": "None", "Media": media})
    player.status = PLAYING_STATUS
    assert (await load()).media_image_url == url


async def test_browse_image(browser: RVolutionPlayer, cloud: FakeHttp) -> None:
    """Images come from the CDN, the integration or the collection server."""
    cloud.on("GET", f"{CDN}/pictures/480x720_100/hash", PNG)
    cloud.on("GET", f"{API_URL}Picture", PNG)
    image = (b"image", "image/png")
    assert await browser.async_get_browse_image("movie", "col1", "hash") == image
    assert await browser.async_get_browse_image("tvshow", "col1", "hash") == image
    request = cloud.requests(f"{API_URL}Picture")[0]
    assert request["ssl"] is browser._collection_client.ssl
    assert request["url"].query["AuthKey"] == "test-auth-key"

    content, content_type = await browser.async_get_browse_image(
        "genre", "col1", "component/Themes/Categories/Indiana"
    )
    assert content.startswith(b"\x89PNG")
    assert content_type == "image/png"


async def test_browse_image_error(
    browser: RVolutionPlayer, cloud: FakeHttp, caplog
) -> None:
    """A missing image never raises, and no key ends up in the log."""
    none = (None, None)
    cloud.on("GET", f"{API_URL}Picture", TimeoutError(), RuntimeError("boom"))
    assert await browser.async_get_browse_image("genre", "col1", "missing") == none
    assert "Icon file not found" in caplog.text
    with patch(
        "custom_components.r_volution_player.media_player.aiofiles.open",
        side_effect=PermissionError("denied"),
    ):
        assert await browser.async_get_browse_image("genre", "col1", "x") == none
    assert "Error loading icon file" in caplog.text
    assert await browser.async_get_browse_image("tvshow", "col1", "hash") == none
    assert await browser.async_get_browse_image("tvshow", "col1", "hash") == none
    assert "Error fetching browse image" in caplog.text
    assert "test-auth-key" not in caplog.text
    assert "test-api-key" not in caplog.text


# ---- Regressions ----


@pytest.mark.parametrize(("level", "sent"), [(0.29, "29"), (0.57, "57"), (1, "100")])
async def test_volume_is_rounded(
    hass: HomeAssistant, player: FakePlayer, load, level: float, sent: str
) -> None:
    """The volume is not cut off: 0.29 * 100 is 28.999… as a float."""
    await call(hass, await load(), "volume_set", volume_level=level)
    assert player.commands[0]["volume"] == sent


@pytest.mark.parametrize("muted", [True, False])
@pytest.mark.parametrize("wanted", [True, False])
async def test_mute(
    hass: HomeAssistant, player: FakePlayer, load, muted: bool, wanted: bool
) -> None:
    """The mute key toggles, so it is only sent if the state has to change."""
    entity = await load()
    # Changed with the remote control, not yet known to Home Assistant.
    player.status = IDLE_STATUS | {"playback_mute": "1" if muted else "0"}
    await call(hass, entity, "volume_mute", is_volume_muted=wanted)
    assert len(player.commands) == (muted != wanted)


async def test_repeat_is_not_offered(
    hass: HomeAssistant, player: FakePlayer, load
) -> None:
    """The player has no command to set a repeat mode."""
    entity = await load()
    assert not entity.supported_features & MediaPlayerEntityFeature.REPEAT_SET


async def test_play_media_malformed_id(
    hass: HomeAssistant, player: FakePlayer, http: FakeHttp, load
) -> None:
    """A malformed media id is reported and nothing is started."""
    with pytest.raises(HomeAssistantError) as err:
        await play(hass, await load(), "nonsense")
    assert err.value.translation_key == "unknown_media"
    assert not http.requests(START_URL)


@pytest.mark.parametrize("kind", ["tvshow", "genre", "channels"])
async def test_browse_malformed_id(browser: RVolutionPlayer, kind: str) -> None:
    """A malformed folder id is reported as a browse error."""
    with pytest.raises(BrowseError) as err:
        await browser.async_browse_media(kind, "non/sense")
    assert err.value.translation_key == "unknown_media"


async def test_browse_image_certificate_changed(
    hass: HomeAssistant, browser: RVolutionPlayer, cloud: FakeHttp, caplog
) -> None:
    """A changed certificate is reported for images, too."""
    cloud.on("GET", f"{API_URL}Picture", fingerprint_mismatch())
    image = await browser.async_get_browse_image("tvshow", "col1", "hash")
    assert image == (None, None)
    assert "has changed" in caplog.text
    assert "Error retrieving proxied image" not in caplog.text
    issue = f"collection_certificate_{browser._entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue)
