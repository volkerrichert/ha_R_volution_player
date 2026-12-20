"""Constants for the r_volution player integration."""

from typing import Final
from homeassistant.const import CONF_API_KEY, CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.components.media_player import (
    MediaClass,
)

ATTR_MANUFACTURER: Final = "R_Volution"
DOMAIN: Final = "r_volution_player"
DEFAULT_NAME: Final = "R_Volution Player"

PLATFORMS: list[Platform] = [
    Platform.MEDIA_PLAYER,
    Platform.REMOTE,
    Platform.SELECT,
    Platform.SENSOR,
]

# Optional R_volution collection credentials, stored in the entry options.
CREDENTIAL_KEYS: Final = (CONF_EMAIL, CONF_PASSWORD, CONF_API_KEY)

IR_CODES = {
    "3d": "ED124040",
    "audio": "E6194040",
    "down": "F10E4040",
    "enter": "F20D4040",
    "left": "EF104040",
    "right": "EE114040",
    "up": "F40B4040",
    "delete": "F30C4040",
    "0": "FF004040",
    "1": "FE014040",
    "2": "FD024040",
    "3": "FC034040",
    "4": "FB044040",
    "5": "FA054040",
    "6": "F9064040",
    "7": "F8074040",
    "8": "F7084040",
    "9": "F6094040",
    "dimmer": "A45B4040",
    "explorer": "EA164040",
    "format": "EB144040",
    "green": "F50A4040",
    "yellow": "BE414040",
    "red": "A68E4040",
    "blue": "AB544040",
    "home": "E51A4040",
    "info": "BB444040",
    "menu": "BA454040",
    "mouse": "B98F4040",
    "mute": "BC434040",
    "page_down": "DB204040",
    "page_up": "BF404040",
    "play_pause": "AC534040",
    "power": "B24D4040",
    "power_off": "4AB54040",
    "power_on": "4CB34040",
    "repeat": "B9464040",
    "return": "BD424040",
    "r_video": "EC134040",
    "subtitle": "E41B4040",
    "volume_down": "E8174040",
    "volume_up": "E7184040",
    "zoom": "E21D4040",
    # Standard Media Player Befehle
    "play": "AC534040",
    "pause": "AC534040",
    "stop": "BD424040",
    "next": "BF404040",
    "prev": "DB204040",
}

ERROR_CANNOT_CONNECT = "cannot_connect"

MAX_COLLECTION_MODULES_RETRIES: Final = 20

# The R_volution collection API server presents a self-signed certificate that
# is issued for a different host name (CN=rvolution-server-1-0.cloudapp.net), so
# regular verification cannot succeed. Instead of disabling verification, the
# exact certificate is pinned by its SHA-256 fingerprint. The certificate expired
# on 2026-02-05 but is still served; fingerprint pinning does not check expiry.
COLLECTION_API_CERT_SHA256: Final = (
    "D7:72:3F:D9:63:CB:36:27:F1:44:24:D2:B6:24:07:74:"
    "8A:A4:2D:BA:50:7F:1E:C9:D3:4B:14:46:DD:04:DC:26"
)

AFTER_REQUEST_SLEEP = (
    0.5  # seconds to wait after a request before refreshing the coordinator
)

DEFAULT_COLLECTION_MENU = [
     {
        "Title": "all",
        "ByName": "All",
        "media_class": MediaClass.VIDEO,
    },
    {
        "Title": "movies",
        "ByName": "Movies",
        "media_class": MediaClass.MOVIE,
    },
    {
        "Title": "tv_shows",
        "ByName": "TVShows",
        "media_class": MediaClass.TV_SHOW,
    },
    {
        "Title": "categories",
        "ByName": "Categories",
        "media_class": MediaClass.GENRE,
    },
]
