"""Tests for the remote entity."""

import pytest
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant

from custom_components.r_volution_player.const import DOMAIN, IR_CODES

from .common import UID, FakePlayer


@pytest.fixture
async def remote_id(player: FakePlayer, setup, entity_id) -> str:
    """Set up the integration and return the remote's entity id."""
    entry = await setup()
    return entity_id("remote", f"{entry.entry_id}_remote")


def codes(player: FakePlayer) -> list[str]:
    """Return the IR codes the player received."""
    return [command["ir_code"] for command in player.commands]


async def test_state(hass: HomeAssistant, player: FakePlayer, remote_id: str) -> None:
    """The remote is on while the player answers."""
    assert hass.states.get(remote_id).state == STATE_ON
    player.status = TimeoutError()
    await hass.data[DOMAIN][UID].async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(remote_id).state == STATE_OFF


@pytest.mark.parametrize("power", ["on", "off"])
async def test_power(
    hass: HomeAssistant, player: FakePlayer, remote_id: str, power: str
) -> None:
    """The player can be switched on and off."""
    await hass.services.async_call(
        "remote", f"turn_{power}", {"entity_id": remote_id}, blocking=True
    )
    assert codes(player) == [IR_CODES[f"power_{power}"]]


async def test_send_command(
    hass: HomeAssistant, player: FakePlayer, remote_id: str, sleeps: list[float]
) -> None:
    """Named and raw commands are repeated with a pause in between."""
    await hass.services.async_call(
        "remote",
        "send_command",
        {
            "entity_id": remote_id,
            "command": ["up", "ABCD4040"],
            "num_repeats": 2,
            "delay_secs": 0.7,
        },
        blocking=True,
    )
    assert codes(player) == [IR_CODES["up"], "ABCD4040"] * 2
    assert sleeps.count(0.7) == 3
