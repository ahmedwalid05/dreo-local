"""Config flow: paste the factory license, choose model, validate against the Dreo API."""
import json
import logging

import voluptuous as vol
from homeassistant import config_entries

from .const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_FAN_HOST,
    CONF_FAN_NAME,
    CONF_LICENSE,
    CONF_MODEL,
    CONF_REGION,
    CONF_USER_ID,
    DEFAULT_MODEL,
    DEFAULT_REGION,
    DEFAULT_UID,
    DEVAPI,
    DOMAIN,
    MODELS,
)

_LOGGER = logging.getLogger(__name__)


def _parse_license(raw: str) -> dict:
    lic = json.loads(raw)
    if not isinstance(lic, dict) or "sn" not in lic or "signature" not in lic:
        raise ValueError("missing sn/signature")
    return lic


class DreoAppBridgeConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        errors = {}
        if user_input is not None:
            try:
                lic = _parse_license(user_input[CONF_LICENSE])
            except Exception:
                errors["base"] = "bad_license"
                lic = None
            if lic and not errors:
                # Auto-fill client_id / client_secret from license.json if omitted in form
                cid = (user_input.get(CONF_CLIENT_ID) or lic.get("client_id") or "").strip()
                csec = (user_input.get(CONF_CLIENT_SECRET) or lic.get("client_secret") or "").strip()
                if not (cid and csec):
                    errors["base"] = "missing_client_creds"
                else:
                    await self.async_set_unique_id(lic["sn"])
                    self._abort_if_unique_id_configured()
                    merged = {**user_input, CONF_CLIENT_ID: cid, CONF_CLIENT_SECRET: csec}
                    ok = await self.hass.async_add_executor_job(self._validate, merged, lic)
                    if ok:
                        fan_name = (merged.get(CONF_FAN_NAME) or "").strip() or lic["sn"][:22]
                        model = merged.get(CONF_MODEL, DEFAULT_MODEL)
                        return self.async_create_entry(
                            title=f"Dreo App Bridge — {fan_name} ({model})",
                            data={
                                **merged,
                                CONF_FAN_NAME: fan_name,
                                "sn": lic["sn"],
                                "signature": lic["signature"],
                            },
                        )
                    errors["base"] = "register_failed"
        ui = user_input or {}
        model_choices = {k: v["label"] for k, v in MODELS.items()}
        schema = vol.Schema({
            vol.Required(CONF_MODEL, default=ui.get(CONF_MODEL, DEFAULT_MODEL)): vol.In(model_choices),
            vol.Optional(CONF_FAN_NAME, default=ui.get(CONF_FAN_NAME, "")): str,
            vol.Required(CONF_LICENSE): str,
            vol.Required(CONF_FAN_HOST, default=ui.get(CONF_FAN_HOST, "dreo-fan.local")): str,
            vol.Required(CONF_USER_ID, default=ui.get(CONF_USER_ID, DEFAULT_UID)): str,
            vol.Optional(CONF_CLIENT_ID, default=ui.get(CONF_CLIENT_ID, "")): str,
            vol.Optional(CONF_CLIENT_SECRET, default=ui.get(CONF_CLIENT_SECRET, "")): str,
            vol.Required(CONF_REGION, default=ui.get(CONF_REGION, DEFAULT_REGION)): vol.In({"eu": "EU", "us": "US"}),
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    def _validate(user_input: dict, lic: dict) -> bool:
        from .bridge import register
        try:
            register(
                DEVAPI[user_input[CONF_REGION]],
                lic["sn"],
                lic["signature"],
                user_input[CONF_USER_ID],
                user_input[CONF_CLIENT_ID],
                user_input[CONF_CLIENT_SECRET],
                model=user_input.get(CONF_MODEL, DEFAULT_MODEL),
            )
            return True
        except Exception as err:
            _LOGGER.warning("dreo_app_bridge validation failed: %s", err)
            return False
