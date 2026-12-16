"""Connected status for the Dreo App Bridge."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass, BinarySensorEntity)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_FAN_HOST, CONF_FAN_NAME, CONF_MODEL, CONF_REGION, DEFAULT_MODEL, DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    status = hass.data[DOMAIN][entry.entry_id]["status"]
    async_add_entities([DreoBridgeConnected(hass, entry, status)])


class DreoBridgeConnected(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_name = "Connected"

    def __init__(self, hass, entry, status):
        self._hass = hass
        self._entry = entry
        self._status = status
        self._attr_unique_id = f"{entry.entry_id}_connected"
        fan_name = entry.data.get(CONF_FAN_NAME) or entry.data["sn"][:16]
        model = entry.data.get(CONF_MODEL, DEFAULT_MODEL)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data["sn"])},
            name=f"Dreo App Bridge ({fan_name})",
            manufacturer="Dreo (ESPHome bridge)",
            model=model,
        )

    @property
    def is_on(self) -> bool:
        return self._status.get("state") == "connected"

    @property
    def extra_state_attributes(self):
        return {
            "state": self._status.get("state"),
            "error": self._status.get("error"),
            "sn": self._status.get("sn"),
            "model": self._entry.data.get(CONF_MODEL, DEFAULT_MODEL),
            "region": self._entry.data.get(CONF_REGION),
            "fan_host": self._entry.data.get(CONF_FAN_HOST),
            "ota_blocked": True,
        }
