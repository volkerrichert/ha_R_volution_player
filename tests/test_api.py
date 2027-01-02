"""Tests for the HTTP clients."""

import json

import aiohttp
import pytest

from custom_components.r_volution_player.api import (
    CollectionCertificateError,
    RVideoClient,
    RVolutionCollectionClient,
    RVolutionPlayerClient,
)
from custom_components.r_volution_player.const import (
    IR_CODES,
    MAX_COLLECTION_MODULES_RETRIES,
)

from .common import (
    API_URL,
    ENDPOINT_URL,
    HOST,
    IDLE_STATUS,
    MEDIA_ID,
    MOVIE,
    PLAYER_URL,
    RVIDEO_URL,
    FakeHttp,
    FakePlayer,
    fingerprint_mismatch,
    raw_reply,
    reply,
)

AUTH_URL = f"{API_URL}Auth"
MENU_URL = f"{API_URL}Menu"
MODULES_URL = f"{API_URL}Modules"

# Every way a request can fail below the JSON level.
NETWORK_ERRORS = [
    pytest.param(TimeoutError(), id="timeout"),
    pytest.param(aiohttp.ClientConnectionError("refused"), id="connection"),
    pytest.param(raw_reply(b"<html>", "text/html"), id="not_json"),
]
HTTP_ERRORS = [*NETWORK_ERRORS, pytest.param(reply({}, 500), id="http_500")]


# ---- Player ----


@pytest.fixture
def client() -> RVolutionPlayerClient:
    """Return a player client."""
    return RVolutionPlayerClient(HOST)


async def test_status(client: RVolutionPlayerClient, player: FakePlayer) -> None:
    """The status is returned as the player reports it."""
    assert await client.async_update_status() == IDLE_STATUS


@pytest.mark.parametrize("error", HTTP_ERRORS)
async def test_status_error(
    client: RVolutionPlayerClient, player: FakePlayer, error
) -> None:
    """An unreachable player has an empty status."""
    player.status = error
    assert await client.async_update_status() == {}


async def test_status_invalid_json(
    client: RVolutionPlayerClient, player: FakePlayer
) -> None:
    """A broken JSON body is passed on to the caller."""
    player.status = raw_reply(b"{broken", "application/json")
    with pytest.raises(json.JSONDecodeError):
        await client.async_update_status()


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("async_product_name", "Test Player"),
        ("async_android_app_active", False),
        ("async_get_serial_number", IDLE_STATUS["serial_number"]),
        ("async_get_firmware_version", "1.2.3"),
        ("async_get_product_id", "rvr008"),
    ],
)
async def test_status_fields(
    client: RVolutionPlayerClient,
    http: FakeHttp,
    player: FakePlayer,
    method: str,
    expected,
) -> None:
    """Single fields fetch the status once and then reuse it."""
    assert await getattr(client, method)() == expected
    assert await getattr(client, method)() == expected
    assert len(http.requests(PLAYER_URL)) == 1


def ir(name: str) -> dict[str, str]:
    """Return the request parameters of an IR command."""
    return {"cmd": "ir_code", "ir_code": IR_CODES[name]}


def playback(**params) -> dict:
    """Return the request parameters of a playback command."""
    return {"cmd": "set_playback_state", **params}


COMMANDS = [
    ("async_play", (), ir("play")),
    ("async_pause", (), ir("pause")),
    ("async_stop", (), ir("stop")),
    ("async_next_track", (), ir("next")),
    ("async_previous_track", (), ir("prev")),
    ("async_mute", (), ir("mute")),
    ("async_volume_up", (), ir("volume_up")),
    ("async_volume_down", (), ir("volume_down")),
    ("async_power_off", (), ir("power_off")),
    ("async_home", (), ir("home")),
    ("async_r_video", (), ir("r_video")),
    ("async_set_volume", (55,), playback(volume="55")),
    ("async_seek", (90,), playback(position="90")),
    ("async_select_audio_track", ("2",), playback(audio_track="2")),
    ("async_select_subtitle_track", ("3",), playback(subtitles_track="3")),
    ("async_set_playback_speed", (256,), playback(speed=256)),
]


@pytest.mark.parametrize(("method", "args", "params"), COMMANDS)
async def test_command(
    client: RVolutionPlayerClient, player: FakePlayer, method: str, args, params
) -> None:
    """Commands send the right parameters and report what the player answers."""
    assert await getattr(client, method)(*args) is True
    assert player.commands == [params]

    for refused in ({"command_status": "failed"}, {}):
        player.command_answer = refused
        assert await getattr(client, method)(*args) is False


@pytest.mark.parametrize("error", HTTP_ERRORS)
@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("async_play", ()),
        ("async_set_volume", (55,)),
        ("async_seek", (90,)),
        ("async_select_audio_track", ("2",)),
        ("async_select_subtitle_track", ("3",)),
        ("async_set_playback_speed", (256,)),
    ],
)
async def test_command_error(
    client: RVolutionPlayerClient, player: FakePlayer, method: str, args, error, caplog
) -> None:
    """A failed request is logged and reported as not successful."""
    player.command_answer = error
    assert await getattr(client, method)(*args) is False
    assert "Error s" in caplog.text


async def test_raw_command_with_params(
    client: RVolutionPlayerClient, player: FakePlayer
) -> None:
    """Unknown commands are sent as raw IR codes, with additional parameters."""
    assert await client._send_ip_command("ABCD4040", {"extra": "1"})
    assert player.commands == [{"cmd": "ir_code", "ir_code": "ABCD4040", "extra": "1"}]


@pytest.mark.parametrize("client_class", [RVolutionPlayerClient, RVideoClient])
async def test_close(client_class) -> None:
    """Closing releases the session and may be repeated."""
    session = aiohttp.ClientSession()
    client = client_class(HOST, session)
    await client.close()
    await client.close()
    assert session.closed


# ---- Collection ----


@pytest.fixture
async def collection(cloud: FakeHttp):
    """Return a collection client that is not logged in."""
    async with aiohttp.ClientSession() as session:
        yield RVolutionCollectionClient("user@example.com", "pw", "key", session)


async def test_auth(collection: RVolutionCollectionClient, cloud: FakeHttp) -> None:
    """Login loads the usable collections and their enabled modules."""
    cloud.on(
        "POST",
        AUTH_URL,
        {
            "Key": "auth",
            "CollectionInfos": [
                {"Collection": "col1", "Alias": "One"},
                {"Collection": "no-alias"},
                {"Alias": "No id"},
            ],
        },
    )
    cloud.on(
        "POST", MODULES_URL, {"Modules": [{"Id": "on"}, {"Id": "off", "IsDisabled": True}]}
    )
    assert collection.get_collections() == {}

    assert await collection.async_auth() is collection

    assert collection.get_collections() == {"col1": "One"}
    assert collection.get_collection("col1") == "One"
    assert collection.get_collection("other") is None
    assert await collection.async_get_modules("col1") == [{"Id": "on"}]
    assert await collection.async_get_modules("other") == []
    assert len(cloud.requests(ENDPOINT_URL)) == 1
    (request,) = cloud.requests(AUTH_URL)
    assert request["json"] == {
        "Email": "user@example.com",
        "Password": "pw",
        "ApiKey": "key",
    }


async def test_certificate_is_pinned(
    collection: RVolutionCollectionClient, cloud: FakeHttp
) -> None:
    """Every request to the collection server checks the pinned certificate."""
    cloud.on("POST", MENU_URL, {"Menu": {}})
    cloud.on("GET", f"{API_URL}/api/Collection", {})
    await collection.async_auth()
    await collection.async_get_menu("col1", "Menu", name="Movies")
    await collection.async_get_items("col1", "1")
    await collection.async_get_category("col1", "1")
    await collection.async_get_collections()

    requests = [kw for _, url, kw in cloud.calls if url.startswith(API_URL)]
    assert len(requests) == 6
    assert all(kw["ssl"] is collection.ssl for kw in requests)


async def test_auth_rejected(
    collection: RVolutionCollectionClient, cloud: FakeHttp
) -> None:
    """Wrong credentials yield no key and no collections."""
    cloud.on("POST", AUTH_URL, {"Key": None})
    assert await collection.async_auth() is None
    assert collection.get_collections() == {}


@pytest.mark.parametrize("error", NETWORK_ERRORS)
async def test_auth_error(
    collection: RVolutionCollectionClient, cloud: FakeHttp, error
) -> None:
    """Connection errors during the login are passed on."""
    cloud.on("POST", AUTH_URL, error)
    with pytest.raises((TimeoutError, aiohttp.ClientError)):
        await collection.async_auth()


@pytest.mark.parametrize("error", HTTP_ERRORS)
async def test_endpoint_error_is_retried(
    collection: RVolutionCollectionClient, cloud: FakeHttp, error
) -> None:
    """Without the server address login fails, but the next attempt asks again."""
    cloud.on("GET", ENDPOINT_URL, error, {"ApiUrl": API_URL})
    with pytest.raises(ValueError, match="Error getting base url"):
        await collection.async_auth()
    assert await collection.async_auth() is collection


async def test_auth_certificate_changed(cloud: FakeHttp, caplog) -> None:
    """A changed certificate is reported only once."""
    reports = []
    cloud.on("POST", AUTH_URL, fingerprint_mismatch())
    async with aiohttp.ClientSession() as session:
        client = RVolutionCollectionClient(
            "user@example.com", "pw", "key", session, lambda: reports.append(1)
        )
        for _ in range(2):
            with pytest.raises(CollectionCertificateError):
                await client.async_auth()
    assert reports == [1]
    assert caplog.text.count("has changed") == 1


async def test_modules_retry(
    collection: RVolutionCollectionClient, cloud: FakeHttp
) -> None:
    """Modules are requested again after an error or a bad status."""
    cloud.on(
        "POST", MODULES_URL, TimeoutError(), reply({}, 500), {"Modules": [{"Id": "m"}]}
    )
    await collection.async_auth()
    assert await collection.async_get_modules("col1") == [{"Id": "m"}]
    assert len(cloud.requests(MODULES_URL)) == 3


async def test_modules_give_up(
    collection: RVolutionCollectionClient, cloud: FakeHttp
) -> None:
    """The login succeeds without modules after the last attempt."""
    cloud.on("POST", MODULES_URL, TimeoutError())
    assert await collection.async_auth() is collection
    assert await collection.async_get_modules("col1") is None
    assert len(cloud.requests(MODULES_URL)) == MAX_COLLECTION_MODULES_RETRIES


async def test_modules_certificate_changed(
    collection: RVolutionCollectionClient, cloud: FakeHttp
) -> None:
    """A changed certificate is not retried."""
    cloud.on("POST", MODULES_URL, fingerprint_mismatch())
    await collection.async_auth()
    assert len(cloud.requests(MODULES_URL)) == 1


MENU_METHODS = [
    ("async_get_menu", ("col1", "Menu", "id1", "Movies"), "Menu"),
    ("async_get_items", ("col1", "id1"), "Item"),
    ("async_get_category", ("col1", "id1"), "Category"),
]


@pytest.mark.parametrize(("method", "args", "kind"), MENU_METHODS)
async def test_menu(
    collection: RVolutionCollectionClient, cloud: FakeHttp, method, args, kind
) -> None:
    """Menus are requested with the login key."""
    cloud.on("POST", MENU_URL, {"Menu": {"Name": "x"}}, {})
    await collection.async_auth()
    assert await getattr(collection, method)(*args) == {"Name": "x"}
    assert await getattr(collection, method)(*args) is None
    body = cloud.requests(MENU_URL)[0]["json"]
    assert body["AuthKey"] == "test-auth-key"
    assert body["Collection"] == "col1"
    assert body["ById"] == "id1"
    assert body["Type"] == kind


@pytest.mark.parametrize("error", NETWORK_ERRORS)
@pytest.mark.parametrize(("method", "args", "kind"), MENU_METHODS)
async def test_menu_error(
    collection: RVolutionCollectionClient,
    cloud: FakeHttp,
    method,
    args,
    kind,
    error,
    caplog,
) -> None:
    """A failed menu request is logged and yields nothing."""
    cloud.on("POST", MENU_URL, error)
    await collection.async_auth()
    assert await getattr(collection, method)(*args) is None
    assert "Error retrieving" in caplog.text


@pytest.mark.parametrize(("method", "args", "kind"), MENU_METHODS)
async def test_menu_certificate_changed(
    collection: RVolutionCollectionClient, cloud: FakeHttp, method, args, kind, caplog
) -> None:
    """A changed certificate is reported as such."""
    cloud.on("POST", MENU_URL, fingerprint_mismatch())
    await collection.async_auth()
    assert await getattr(collection, method)(*args) is None
    assert "has changed" in caplog.text
    assert "Error retrieving" not in caplog.text


async def test_get_collections(
    collection: RVolutionCollectionClient, cloud: FakeHttp, caplog
) -> None:
    """The collection list is empty if it cannot be loaded."""
    cloud.on(
        "GET",
        f"{API_URL}/api/Collection",
        {"a": 1},
        reply({}, 500),
        fingerprint_mismatch(),
    )
    assert await collection.async_get_collections() == {"a": 1}
    assert await collection.async_get_collections() == {}
    assert "Error retrieving collection" in caplog.text
    assert await collection.async_get_collections() == {}
    assert "has changed" in caplog.text


async def test_get_collections_without_address(
    collection: RVolutionCollectionClient, cloud: FakeHttp
) -> None:
    """An empty server address is refused."""
    cloud.on("GET", ENDPOINT_URL, {"ApiUrl": ""})
    with pytest.raises(RuntimeError):
        await collection.async_get_collections()


# ---- R_Video ----


@pytest.fixture
def rvideo(player: FakePlayer) -> RVideoClient:
    """Return an R_Video client."""
    return RVideoClient(HOST)


@pytest.mark.parametrize(
    ("answer", "alive"),
    [
        ({"ErrorCode": "None"}, True),
        # R_Video does not declare its answers as JSON.
        (raw_reply(b'{"ErrorCode": "None"}', "text/plain"), True),
        ({"ErrorCode": "Busy"}, False),
        ({}, False),
        (reply({}, 500), False),
        (TimeoutError(), False),
        (aiohttp.ClientConnectionError(), False),
    ],
)
async def test_is_alive(rvideo: RVideoClient, http: FakeHttp, answer, alive) -> None:
    """R_Video is only alive if it reports no error."""
    http.on("GET", f"{RVIDEO_URL}/IsAlive", answer)
    assert await rvideo.async_is_alive() is alive


async def test_open_session_is_used(player: FakePlayer) -> None:
    """A session given by the caller is used while it is open."""
    async with aiohttp.ClientSession(base_url=RVIDEO_URL) as session:
        assert await RVideoClient(HOST, session).async_get_session() is session


async def test_start_video(rvideo: RVideoClient, http: FakeHttp) -> None:
    """The media id is sent to R_Video."""
    await rvideo.async_start_video(MEDIA_ID)
    (request,) = http.requests(f"{RVIDEO_URL}/StartVideo")
    assert request["json"] == {"MediaId": MEDIA_ID}


@pytest.mark.parametrize("media_id", [None, "", "  "])
async def test_start_video_without_id(rvideo: RVideoClient, media_id) -> None:
    """An empty media id is refused."""
    with pytest.raises(ValueError, match="cannot be empty"):
        await rvideo.async_start_video(media_id)


async def test_start_video_not_alive(rvideo: RVideoClient, http: FakeHttp) -> None:
    """Nothing is started if R_Video does not answer."""
    http.on("GET", f"{RVIDEO_URL}/IsAlive", TimeoutError())
    with pytest.raises(ValueError, match="not reachable"):
        await rvideo.async_start_video(MEDIA_ID)
    assert not http.requests(f"{RVIDEO_URL}/StartVideo")


@pytest.mark.parametrize(
    ("answer", "error", "message"),
    [
        ({"ErrorCode": "X", "ErrorMessage": "No such media"}, ValueError, "No such"),
        ({"ErrorCode": "X"}, ValueError, "Unknown error"),
        (aiohttp.ClientConnectionError("refused"), ValueError, "refused"),
        (TimeoutError(), TimeoutError, None),
    ],
)
async def test_start_video_error(
    rvideo: RVideoClient, http: FakeHttp, answer, error, message
) -> None:
    """Errors when starting are passed on."""
    http.on("POST", f"{RVIDEO_URL}/StartVideo", answer)
    with pytest.raises(error, match=message):
        await rvideo.async_start_video(MEDIA_ID)


async def test_start_video_disconnect(rvideo: RVideoClient, http: FakeHttp) -> None:
    """A dropped connection while R_Video switches media is no error."""
    http.on("POST", f"{RVIDEO_URL}/StartVideo", aiohttp.ServerDisconnectedError())
    await rvideo.async_start_video(MEDIA_ID)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ({"ErrorCode": "None", "Media": MOVIE}, MOVIE),
        ({"ErrorCode": "None"}, {}),
        ({"ErrorCode": "X", "Media": MOVIE}, {}),
        (TimeoutError(), {}),
        (aiohttp.ClientConnectionError(), {}),
    ],
)
async def test_media_info(
    rvideo: RVideoClient, http: FakeHttp, answer, expected
) -> None:
    """The last media is returned, or nothing after an error."""
    http.on("GET", f"{RVIDEO_URL}/LastMedia", answer)
    assert await rvideo.async_get_media_info() == expected


# ---- Known bugs ----


@pytest.mark.xfail(strict=True, raises=TypeError, reason="Known bug: no status stored")
@pytest.mark.parametrize(
    "method",
    [
        "async_product_name",
        "async_android_app_active",
        "async_get_serial_number",
        "async_get_firmware_version",
    ],
)
async def test_status_fields_unreachable(
    client: RVolutionPlayerClient, player: FakePlayer, method: str
) -> None:
    """Single fields should not crash if the player is unreachable."""
    player.status = TimeoutError()
    await getattr(client, method)()
