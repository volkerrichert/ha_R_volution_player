"""API class for communication with the R Volution Player via HTTP."""

import logging
from collections.abc import Callable
from typing import Any

import aiohttp
import async_timeout
from yarl import URL

from .const import (
    COLLECTION_API_CERT_SHA256,
    IR_CODES,
    MAX_COLLECTION_MODULES_RETRIES,
)

_LOGGER = logging.getLogger(__name__)


class RVolutionPlayerClient:
    """Class for communication with the R Volution Player via HTTP."""

    def __init__(self, host: str, session: aiohttp.ClientSession | None = None):
        """Initialize the API client."""
        self._host = host
        self._session = session  # Do not create session here
        self._base_url = f"http://{host}/cgi-bin/do"
        self._data = None

    async def close(self) -> None:
        """Close the session."""
        if self._session:
            await self._session.close()
            self._session = None

    async def async_update_status(self) -> dict[str, Any]:
        """Asynchronously retrieves the player status from the remote server."""

        try:
            async with async_timeout.timeout(10), aiohttp.ClientSession() as session:
                response = await session.get(
                    f"{self._base_url}",
                    params={"cmd": "status", "result_syntax": "json"},
                )
                response.raise_for_status()
                self._data = await response.json()
                return self._data
        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.info("Error retrieving player status: %s", err)
            return {}

    async def async_product_name(self) -> str:
        """Asynchronously retrieves the product name of the player.

        Returns:
            str: The product name of the player.

        """
        if self._data is None:
            await self.async_update_status()

        return self._data["product_name"]

    async def async_android_app_active(self) -> str:
        """Asynchronously retrieves the product name of the player.

        Returns:
            str: The product name of the player.

        """
        if self._data is None:
            await self.async_update_status()

        return self._data["android_app_active"] == "1"

    async def async_get_serial_number(self) -> str:
        """Asynchronously retrieves the serial number of the player.

        Returns:
            str: The serial number of the player.

        """
        if self._data is None:
            await self.async_update_status()

        return self._data["serial_number"]

    async def async_get_firmware_version(self) -> str:
        """Asynchronously retrieves the firmware version of the player.

        Returns:
            str: The firmware version of the player.

        """
        if self._data is None:
            await self.async_update_status()

        return self._data["firmware_version"]

    async def async_get_product_id(self) -> str | None:
        """Asynchronously retrieves the product ID of the player.

        Returns:
            str: The product ID of the player.

        """
        if self._data is None:
            await self.async_update_status()

        return self._data.get("product_id", None)

    async def async_play(self) -> bool:
        """Start playback."""
        return await self._send_ip_command(IR_CODES["play"])

    async def async_pause(self) -> bool:
        """Pause playback."""
        return await self._send_ip_command("pause")

    async def async_stop(self) -> bool:
        """Stop playback."""
        return await self._send_ip_command("stop")

    async def async_next_track(self) -> bool:
        """Skip to the next track."""
        return await self._send_ip_command("next")

    async def async_previous_track(self) -> bool:
        """Go back to the previous track."""
        return await self._send_ip_command("prev")

    async def async_mute(self, mute: bool = True) -> bool:
        """Toggle mute on or off."""
        return await self._send_ip_command("mute")

    async def async_volume_up(self, mute: bool = True) -> bool:
        """Increase the volume."""
        return await self._send_ip_command("volume_up")

    async def async_volume_down(self, mute: bool = True) -> bool:
        """Decrease the volume."""
        return await self._send_ip_command("volume_down")

    async def async_set_volume(self, volume: int) -> bool:
        """Set the volume to a specific level (0-100)."""
        try:
            async with async_timeout.timeout(10), aiohttp.ClientSession() as session:
                url = self._base_url
                query_params = {
                    "cmd": "set_playback_state",
                    "volume": str(volume),
                    "result_syntax": "json",
                }

                response = await session.get(url, params=query_params)
                response.raise_for_status()

                # Parse response to check success
                self._data = await response.json()
                return self._data.get("command_status", False) == "ok"

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error setting volume to %s: %s", volume, err)
            return False

    async def async_seek(self, position: int) -> bool:
        """Seek to a specific position in seconds."""
        try:
            async with async_timeout.timeout(10), aiohttp.ClientSession() as session:
                url = self._base_url
                query_params = {
                    "cmd": "set_playback_state",
                    "position": str(position),
                    "result_syntax": "json",
                }

                response = await session.get(url, params=query_params)
                response.raise_for_status()

                # Parse response to check success
                self._data = await response.json()
                return self._data.get("command_status", False) == "ok"

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error seeking to position %s: %s", position, err)
            return False

    async def async_power_off(self) -> bool:
        """Turn off the player."""
        return await self._send_ip_command("power_off")

    async def async_home(self) -> bool:
        """Go to the home screen."""
        return await self._send_ip_command("home")

    async def async_r_video(self) -> bool:
        """Start R_Video."""
        return await self._send_ip_command("r_video")

    async def _send_ip_command(
        self, command: str, params: dict[str, Any] = None
    ) -> bool:
        """Send a command to the player."""
        try:
            async with async_timeout.timeout(10), aiohttp.ClientSession() as session:
                url = self._base_url
                query_params = {"cmd": "ir_code", "result_syntax": "json"}
                query_params["ir_code"] = IR_CODES.get(command, command)

                if params:
                    query_params.update(params)

                response = await session.get(url, params=query_params)
                response.raise_for_status()

                # Parse response to check success
                self._data = await response.json()
                return self._data.get("command_status", False) == "ok"

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error sending command %s: %s", command, err)
            return False

    async def async_select_audio_track(self, track_id: str) -> bool:
        """Select a specific audio track by ID."""
        try:
            async with async_timeout.timeout(10), aiohttp.ClientSession() as session:
                url = self._base_url
                query_params = {
                    "cmd": "set_playback_state",
                    "audio_track": track_id,
                    "result_syntax": "json",
                }

                response = await session.get(url, params=query_params)
                response.raise_for_status()

                # Parse response to check success
                self._data = await response.json()
                return self._data.get("command_status", False) == "ok"

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error selecting audio track %s: %s", track_id, err)
            return False

    async def async_select_subtitle_track(self, track_id: str) -> bool:
        """Select a specific subtitle track by ID."""
        try:
            async with async_timeout.timeout(10), aiohttp.ClientSession() as session:
                url = self._base_url
                query_params = {
                    "cmd": "set_playback_state",
                    "subtitles_track": track_id,
                    "result_syntax": "json",
                }

                response = await session.get(url, params=query_params)
                response.raise_for_status()

                # Parse response to check success
                self._data = await response.json()
                return self._data.get("command_status", False) == "ok"

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error selecting audio track %s: %s", track_id, err)
            return False

    async def async_set_playback_speed(
        self, speed: int
    ) -> bool:  # Korrigiert: "speed" statt "spped"
        """Set playback speed."""
        try:
            async with async_timeout.timeout(10), aiohttp.ClientSession() as session:
                url = self._base_url
                query_params = {
                    "cmd": "set_playback_state",
                    "speed": speed,
                    "result_syntax": "json",
                }

                response = await session.get(url, params=query_params)
                response.raise_for_status()

                # Parse response to check success
                self._data = await response.json()
                return self._data.get("command_status", False) == "ok"

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error(
                "Error setting playback speed to %s: %s", speed, err
            )  # Korrigiert: "speed" statt "track_id"
            return False


class CollectionCertificateError(Exception):
    """The collection API server presented a certificate other than the pinned one."""


class RVolutionCollectionClient:
    """Class for communication with the R Volution Collection via HTTP."""

    def __init__(
        self,
        username: str,
        password: str,
        apiKey: str,
        session: aiohttp.ClientSession,
        on_certificate_mismatch: Callable[[], None] | None = None,
    ):
        """Initialize the API client.

        The session is Home Assistant's shared client session
        (``async_get_clientsession(hass)``); it is not owned or closed here.
        """
        self._username = username
        self._password = password
        self._apiKey = apiKey
        self._session = session
        self._base_url: str | None = None
        self._collections: dict[str, str] = {}
        self._modules: dict[str, list[dict[str, Any]] | None] = {}
        self._ssl = aiohttp.Fingerprint(
            bytes.fromhex(COLLECTION_API_CERT_SHA256.replace(":", ""))
        )
        self._on_certificate_mismatch = on_certificate_mismatch
        self._certificate_mismatch_reported = False

    @property
    def ssl(self) -> aiohttp.Fingerprint:
        """Return the pinned certificate to use for requests to the API server."""
        return self._ssl

    def handle_error(self, err: BaseException) -> bool:
        """Report a changed server certificate once; return True if err is one."""
        if not isinstance(err, aiohttp.ServerFingerprintMismatch):
            return False
        if not self._certificate_mismatch_reported:
            self._certificate_mismatch_reported = True
            _LOGGER.error(
                "The certificate of the R_volution collection server %s has changed "
                "(SHA-256 %s, expected %s). The collection is unavailable until "
                "the integration is updated",
                err.host,
                err.got.hex(),
                err.expected.hex(),
            )
            if self._on_certificate_mismatch:
                self._on_certificate_mismatch()
        return True

    async def async_auth(self):
        """Authenticate with the R Volution Collection API."""

        session = await self.async_get_session()
        try:
            response = await session.post(
                self._url("Auth"),
                json={
                    "Email": self._username,
                    "Password": self._password,
                    "ApiKey": self._apiKey,
                },
                ssl=self._ssl,
            )
        except aiohttp.ServerFingerprintMismatch as err:
            self.handle_error(err)
            raise CollectionCertificateError from err

        result = await response.json()
        self._auth_key = result.get("Key", None)
        if not self._auth_key:
            _LOGGER.error("Authentication failed, no AuthKey returned.")
            return None

        # Extract collections with Collection as key and Alias as value
        self._collections = {}
        self._modules = {}
        for collection_info in result.get("CollectionInfos", []):
            collection_id = collection_info.get("Collection")
            alias = collection_info.get("Alias")
            if collection_id and alias:
                self._collections[collection_id] = alias
                self._modules[collection_id] = await self.async_get_collection_modules(collection_id)

        return self

    def get_collections(self) -> dict[str, str]:
        """Get the collections."""
        if not self._collections:
            return {}

        return self._collections

    def get_collection(self, collection_id: str) -> str | None:
        """Get a specific collection by ID."""
        return self._collections.get(collection_id, None)

    async def async_get_collection_modules(
        self, collection_id: str
    ) -> dict | None:
        """Fetch the enabled modules of a collection, retrying on errors."""
        count: int = 0
        modules = None
        session = await self.async_get_session()
        while modules is None and count < MAX_COLLECTION_MODULES_RETRIES:
            try:
                count += 1
                with async_timeout.timeout(30):
                    response = await session.post(
                        self._url("Modules"),
                        json={
                            "AuthKey": self._auth_key,
                            "Collection": collection_id,
                            "ApiKey": self._apiKey,
                            "ModuleRequestSubSet": "EnabledModules",
                            "IsSearchEnabled": False,
                            "IsModePlayer": True,
                            "IsFavouriteScenesAvailable": True
                        },
                        ssl=self._ssl,
                    )
                if (response.status == 200):
                    modules = (await response.json()).get("Modules", None)
                    # Filter modules: only keep those that are not disabled and not legacy

            except Exception as err:
                if self.handle_error(err):
                    break
                _LOGGER.warning(
                    "Error fetching collection modules (attempt %d/%d): %s",
                    count, MAX_COLLECTION_MODULES_RETRIES, err,
                )

        return [
            module for module in modules
            if not module.get("IsDisabled", False)
        ] if modules else None

    async def async_get_modules(
        self, collection_id: str
    ) -> dict | None:
        """Return the cached modules of a collection."""
        return self._modules.get(collection_id, [])

    async def async_get_menu(
        self, collection_id: str, type: str, id: str = None, name: str = None
    ) -> dict[str, Any] | None:
        """Get a specific module from the collection."""

        session = await self.async_get_session()
        try:
            with async_timeout.timeout(10):
                response = await session.post(
                    self._url("Menu"),
                    json={
                        "AuthKey": self._auth_key,
                        "Collection": collection_id,
                        "ById": id,
                        "ByName": name,
                        "Type": type,
                        "IsParentalControlActive": False,
                        "ApiKey": self._apiKey,
                    },
                    ssl=self._ssl,
                )

            decoded: dict[str, Any] = await response.json()
            return decoded.get("Menu", None)
        except Exception as err:
            if not self.handle_error(err):
                _LOGGER.error("Error retrieving menu %s: %s", name, err)
            return None

    async def async_get_items(
        self, collection_id: str, id: str
    ) -> dict[str, Any] | None:
        """Get a specific module from the collection."""

        session = await self.async_get_session()
        try:
            with async_timeout.timeout(10):
                response = await session.post(
                    self._url("Menu"),
                    json={
                        "AuthKey": self._auth_key,
                        "Collection": collection_id,
                        "ById": id,
                        "Type": "Item",
                        "IsParentalControlActive": False,
                        "ApiKey": self._apiKey,
                    },
                    ssl=self._ssl,
                )

            decoded: dict[str, Any] = await response.json()
            return decoded.get("Menu", None)
        except (TimeoutError, aiohttp.ClientError) as err:
            if not self.handle_error(err):
                _LOGGER.error("Error retrieving items %s: %s", id, err)
            return None

    async def async_get_category(
        self, collection_id: str, id: str
    ) -> dict[str, Any] | None:
        """Get a specific module from the collection."""

        session = await self.async_get_session()
        try:
            with async_timeout.timeout(10):
                response = await session.post(
                    self._url("Menu"),
                    json={
                        "AuthKey": self._auth_key,
                        "Collection": collection_id,
                        "ById": id,
                        "Type": "Category",
                        "IsParentalControlActive": False,
                        "ApiKey": self._apiKey,
                    },
                    ssl=self._ssl,
                )

            decoded: dict[str, Any] = await response.json()
            return decoded.get("Menu", None)
        except (TimeoutError, aiohttp.ClientError) as err:
            if not self.handle_error(err):
                _LOGGER.error("Error retrieving items %s: %s", id, err)
            return None


    def _url(self, path: str) -> str:
        """Build an absolute URL for an endpoint relative to the API base URL."""
        return str(URL(self._base_url).join(URL(path)))

    async def async_get_session(self) -> aiohttp.ClientSession:
        """Return the session, resolving the API base URL on first use."""
        if self._base_url is None:
            try:
                async with self._session.get(
                    "https://rvolutiontoolsapi.azurewebsites.net/Swagger/GetApiEndPoint",
                ) as resp:
                    resp.raise_for_status()
                    result = await resp.json()
                    self._base_url = result["ApiUrl"]
            except (TimeoutError, aiohttp.ClientError) as err:
                _LOGGER.error("Error getting base url: %s", err)
                raise ValueError(f"Error getting base url: {err}") from err

        return self._session

    async def async_get_collections(self) -> dict[str, Any]:
        """Get the R Volution Collection."""
        session = await self.async_get_session()
        if not self._base_url:
            raise RuntimeError("Base URL is not set.")

        try:
            with async_timeout.timeout(10):
                response = await session.get(
                    f"{self._base_url}/api/Collection",
                    params={
                        "username": self._username,
                        "password": self._password,
                        "apiKey": self._apiKey,
                    },
                    ssl=self._ssl,
                )
                response.raise_for_status()
                return await response.json()

        except (TimeoutError, aiohttp.ClientError) as err:
            if not self.handle_error(err):
                _LOGGER.error("Error retrieving collection: %s", err)
            return {}

class RVideoClient:
    """Class for communication with the R Volution Video API."""

    def __init__(self, host: str, session: aiohttp.ClientSession | None = None):
        """Initialize the API client."""

        self._host = host
        self._session = session  # Do not create session here
        self._base_url = f"http://{host}:8990"

    async def async_get_session(self) -> aiohttp.ClientSession:
        """Get or create an aiohttp session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(base_url=self._base_url)
        return self._session

    async def close(self) -> None:
        """Close the session."""
        if self._session:
            await self._session.close()
            self._session = None


    async def async_is_alive(
        self,
    ) -> bool:
        """Check if the R Volution Collection API is reachable."""
        try:
            async with (
                async_timeout.timeout(2),
                await self.async_get_session() as session,
            ):
                response = await session.get(
                    "/IsAlive",
                    ssl=False,
                )
                response.raise_for_status()
                result = await response.json(content_type=None)
                return result.get("ErrorCode", "") == "None"

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error checking API health: %s", err)
            return False


    async def async_start_video(self, media_id: str) -> None:
        """Start the video client and fetch the base URL."""
        if (not media_id) or (media_id.strip() == ""):
            raise ValueError("Media ID cannot be empty.")
        if (not await self.async_is_alive()):
            raise ValueError("R Video API is not reachable.")

        try:
            async with (
                async_timeout.timeout(5),
                await self.async_get_session() as session,
            ):
                resp = await session.post(
                    "/StartVideo", json={"MediaId": media_id}, verify_ssl=False
                )
                result = await resp.json(content_type=None)
                if result.get("ErrorCode") != "None":
                    raise ValueError(
                        f"Error starting video client: {result.get('ErrorMessage', 'Unknown error')}"
                    )

        except (TimeoutError) as err:
            raise err
        except aiohttp.ServerDisconnectedError:
            # R_Video often drops the connection while it switches to the new
            # media; the request has been received and the media usually starts.
            _LOGGER.debug("R_Video closed the connection after StartVideo for %s", media_id)
        except ( aiohttp.ClientError) as err:
            _LOGGER.error("Error starting video client: %s", err)
            raise ValueError(f"Error starting video client: {err}") from err

    async def async_get_media_info(self) -> dict[str, Any]:
        """Get the last media info from the R Video API."""
        try:
            async with (
                async_timeout.timeout(10),
                await self.async_get_session() as session,
            ):
                resp = await session.get("/LastMedia", verify_ssl=False)
                result = await resp.json(content_type=None)
                return (
                    result.get("Media", {}) if result.get("ErrorCode") == "None" else {}
                )

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error retrieving last media info: %s", err)
            return {}
