"""Shared test data and fakes. All names, ids and credentials are invented."""

import inspect
from typing import Any
from unittest.mock import Mock

import aiohttp
from homeassistant.const import (
    ATTR_MODEL,
    ATTR_MODEL_ID,
    ATTR_SERIAL_NUMBER,
    CONF_API_KEY,
    CONF_EMAIL,
    CONF_HOST,
    CONF_PASSWORD,
)
from homeassistant.util.json import json_loads
from yarl import URL

try:
    from pytest_homeassistant.common import MockConfigEntry
    from pytest_homeassistant.test_util.aiohttp import AiohttpClientMockResponse
except ModuleNotFoundError:
    # The predecessor, for Home Assistant versions before pytest-homeassistant.
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from pytest_homeassistant_custom_component.test_util.aiohttp import (
        AiohttpClientMockResponse,
    )

__all__ = ["MockConfigEntry"]  # for the test modules

HOST = "192.0.2.10"  # TEST-NET-1, never routed
SERIAL = "0000-1111"
UID = f"rvr008-{SERIAL}"

PLAYER_URL = f"http://{HOST}/cgi-bin/do"
RVIDEO_URL = f"http://{HOST}:8990"
ENDPOINT_URL = "https://rvolutiontoolsapi.azurewebsites.net/Swagger/GetApiEndPoint"
API_URL = "https://collection.invalid/api/1.2/"

CREDENTIALS = {
    CONF_EMAIL: "user@example.com",
    CONF_PASSWORD: "test-password",
    CONF_API_KEY: "test-api-key",
}
ENTRY_DATA = {
    CONF_HOST: HOST,
    ATTR_MODEL: "Test Player",
    ATTR_SERIAL_NUMBER: SERIAL,
    ATTR_MODEL_ID: "rvr008",
}

MEDIA_ID = "aaaaaaaa-0000-0000-0000-000000000001"
OTHER_MEDIA_ID = "bbbbbbbb-0000-0000-0000-000000000002"

IDLE_STATUS = {
    "command_status": "ok",
    "protocol_version": "6",
    "android_app_active": "0",
    "player_state": "navigator",
    "playback_volume": "40",
    "playback_mute": "0",
    "product_id": "rvr008",
    "serial_number": SERIAL,
    "firmware_version": "1.2.3",
    "product_name": "Test Player",
}
PLAYING_STATUS = IDLE_STATUS | {
    "player_state": "file_playback",
    "playback_state": "playing",
    "playback_url": "/mnt/films/Example Film.mkv",
    "playback_duration": "6000",
    "playback_position": "1500",
    "playback_video_width": "3840",
    "playback_video_height": "2160",
    "playback_current_bitrate": "25460000",
    "audio_track": "1",
    "audio_track.0.lang": "deu",
    "audio_track.0.codec": "DTS",
    "audio_track.0.channels": "6",
    "audio_track.1.lang": "eng",
    "audio_track.1.codec": "AC3",
    "audio_track.1.channels": "2",
    "subtitles_track": "0",
    "subtitles_track.0.lang": "deu",
    "subtitles_track.0.codec": "PGS",
    "subtitles_track.1.lang": "eng",
    "subtitles_track.1.codec": "PGS",
}
MOVIE = {
    "Id": MEDIA_ID,
    "Type": "Movie",
    "Title": "Example Film",
    "Synopsis": "Nothing happens.",
    "ReleaseDate": 630_822_816_000_000_000,  # 2000-01-01
    "Rating100": 76,
    "Directors": ["Director One"],
    "Actors": ["Actor One", "Actor Two"],
    "BackgroundUrl": "http://cdn.rvolution.com/background",
    "PosterUrl": "http://cdn.rvolution.com/poster",
    "TechnicalInfo": {
        "VideoCodec": "HEVC",
        "HDR": "_HDR10",
        "VideoFramerate": "23.976",
        "Width": 1920,
        "Height": 1080,
    },
}


class Response(AiohttpClientMockResponse):
    """Mock response that checks the content type like aiohttp does."""

    async def json(
        self, encoding=None, content_type="application/json", loads=json_loads
    ) -> Any:
        """Decode the body, rejecting a wrong content type."""
        if content_type is not None and self.content_type != content_type:
            raise aiohttp.ContentTypeError(
                Mock(real_url=self.url), (), message=f"unexpected mimetype: {self.content_type}"
            )
        return await super().json(encoding, content_type, loads)


def reply(body: Any = None, status: int = 200) -> Response:
    """Return a JSON response."""
    return Response(
        "GET",
        URL("http://mock.invalid"),
        status=status,
        json=body,
        headers={"content-type": "application/json"},
    )


def raw_reply(body: bytes, content_type: str, status: int = 200) -> Response:
    """Return a response with an arbitrary body."""
    return Response(
        "GET",
        URL("http://mock.invalid"),
        status=status,
        response=body,
        headers={"content-type": content_type},
    )


def fingerprint_mismatch() -> aiohttp.ServerFingerprintMismatch:
    """Return the error aiohttp raises for a certificate that is not pinned."""
    return aiohttp.ServerFingerprintMismatch(
        b"\x01" * 32, b"\x02" * 32, "collection.invalid", 443
    )


class FakeHttp:
    """Answers every aiohttp request of the integration, without any network.

    An answer is a JSON body, a Response, an exception to raise, or a function
    of the request's keyword arguments returning one of these. Several answers
    are given one after the other; the last one is repeated.
    """

    def __init__(self) -> None:
        """Initialize without any known URL."""
        self.answers: dict[tuple[str, str], list[Any]] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def on(self, method: str, url: str, *answers: Any) -> None:
        """Set the answers for an URL (without query string)."""
        self.answers[method, url] = list(answers)

    def requests(self, url: str) -> list[dict[str, Any]]:
        """Return the keyword arguments of all requests to an URL."""
        return [kwargs for _, called, kwargs in self.calls if called == url]

    async def request(self, method: str, url: URL, **kwargs: Any) -> Response:
        """Answer a request."""
        plain = str(url.with_query(None))
        self.calls.append((method, plain, kwargs | {"url": url}))
        assert (method, plain) in self.answers, f"Unexpected request: {method} {url}"
        answers = self.answers[method, plain]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if callable(answer):
            answer = answer(kwargs)
            if inspect.isawaitable(answer):
                answer = await answer
        if isinstance(answer, BaseException):
            raise answer
        return answer if isinstance(answer, Response) else reply(answer)


class FakePlayer:
    """The player's HTTP API: reports a status and records the commands."""

    def __init__(self) -> None:
        """Initialize an idle player."""
        self.status: Any = dict(IDLE_STATUS)
        self.command_answer: Any = {"command_status": "ok"}
        self.commands: list[dict[str, Any]] = []

    def __call__(self, kwargs: dict[str, Any]) -> Any:
        """Answer a request."""
        params = dict(kwargs["params"])
        assert params.pop("result_syntax") == "json"
        if params == {"cmd": "status"}:
            return self.status
        self.commands.append(params)
        if callable(self.command_answer):
            return self.command_answer(params)
        return self.command_answer
