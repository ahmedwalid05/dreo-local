"""The Dreo App Bridge: keeps the official Dreo app working for an
ESPHome-flashed Dreo device by impersonating it to the Dreo cloud — running
inside Home Assistant instead of on a desktop."""
import asyncio
import logging
import threading

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_FAN_HOST,
    CONF_MODEL,
    CONF_REGION,
    CONF_USER_ID,
    DEFAULT_MODEL,
    DEVAPI,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["binary_sensor", "switch"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    lic = {"sn": entry.data["sn"], "signature": entry.data["signature"]}
    esp = entry.data[CONF_FAN_HOST]
    if not esp.startswith("http"):
        esp = "http://" + esp
    model = entry.data.get(CONF_MODEL, DEFAULT_MODEL)
    status: dict = {"state": "starting", "error": None, "sn": lic["sn"]}
    stop = threading.Event()
    enabled = threading.Event()
    # switch.py restores the user's previous on/off state during platform setup
    # before the worker thread starts, so a paused bridge stays silent across reboots.

    async def _async_set_preset(mac_hex: str, preset: str) -> bool:
        if len(mac_hex) != 12:
            return False
        mac_colon = ":".join(mac_hex[i:i + 2] for i in range(0, 12, 2))
        dev_reg = dr.async_get(hass)
        ent_reg = er.async_get(hass)
        dev = dev_reg.async_get_device(connections={(dr.CONNECTION_NETWORK_MAC, mac_colon)})
        if not dev:
            return False
        for ent in er.async_entries_for_device(ent_reg, dev.id):
            if ent.domain == "fan" and not ent.disabled:
                await hass.services.async_call(
                    "fan",
                    "set_preset_mode",
                    {"entity_id": ent.entity_id, "preset_mode": preset},
                    blocking=True,
                )
                return True
        return False

    def _set_preset_cb(mac_hex: str, preset: str) -> bool:
        try:
            fut = asyncio.run_coroutine_threadsafe(_async_set_preset(mac_hex, preset), hass.loop)
            return bool(fut.result(timeout=5))
        except Exception as exc:
            _LOGGER.warning("dreo_app_bridge: set_preset_mode(%s) failed: %s", preset, exc)
            return False

    from .bridge import run_bridge
    thread = threading.Thread(
        target=run_bridge,
        args=(
            DEVAPI[entry.data[CONF_REGION]],
            esp,
            lic,
            entry.data[CONF_USER_ID],
            entry.data[CONF_CLIENT_ID],
            entry.data[CONF_CLIENT_SECRET],
            stop,
            status,
        ),
        kwargs={"model": model, "enabled": enabled, "set_preset_cb": _set_preset_cb},
        name=f"dreo_app_bridge_{lic['sn'][:12]}",
        daemon=True,
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "thread": thread,
        "stop": stop,
        "enabled": enabled,
        "status": status,
    }
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    thread.start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = hass.data[DOMAIN].pop(entry.entry_id, None)
    if data:
        data["stop"].set()
        data["thread"].join(timeout=15)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
