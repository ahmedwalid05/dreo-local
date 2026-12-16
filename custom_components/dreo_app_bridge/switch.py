"""Toggle switch to enable/pause the Dreo cloud bridge per fan."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import CONF_FAN_NAME, CONF_MODEL, DEFAULT_MODEL, DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([DreoBridgeSwitch(entry, data)])


class DreoBridgeSwitch(SwitchEntity, RestoreEntity):
    _attr_has_entity_name = True
    _attr_name = "Cloud Bridge"
    _attr_icon = "mdi:cloud-sync"

    def __init__(self, entry: ConfigEntry, data: dict):
        self._entry = entry
        self._enabled = data["enabled"]
        self._attr_unique_id = f"{entry.entry_id}_cloud_bridge"
        fan_name = entry.data.get(CONF_FAN_NAME) or entry.data["sn"][:16]
        model = entry.data.get(CONF_MODEL, DEFAULT_MODEL)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data["sn"])},
            name=f"Dreo App Bridge ({fan_name})",
            manufacturer="Dreo (ESPHome bridge)",
            model=model,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "off":
            self._enabled.clear()
        else:
            self._enabled.set()

    @property
    def is_on(self) -> bool:
        return self._enabled.is_set()

    async def async_turn_on(self, **kwargs) -> None:
        self._enabled.set()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self._enabled.clear()
        self.async_write_ha_state()
