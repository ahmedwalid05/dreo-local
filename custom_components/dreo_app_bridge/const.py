DOMAIN = "dreo_app_bridge"
CONF_LICENSE = "license_json"
CONF_FAN_HOST = "fan_host"
CONF_FAN_NAME = "fan_name"
CONF_MODEL = "model"
CONF_USER_ID = "user_id"
CONF_REGION = "region"
CONF_CLIENT_ID = "client_id"
CONF_CLIENT_SECRET = "client_secret"

DEFAULT_REGION = "eu"
DEFAULT_MODEL = "DR-HCF001S"
# No personal defaults are shipped. Supply these in the config flow.
DEFAULT_UID = ""

DEVAPI = {
    "eu": "https://device-api-eu.dreo-cloud.com",
    "us": "https://device-api-us.dreo-cloud.com",
}
UA = "dreo/hefi 1.0.3"

# Legacy ceiling-fan constants kept for backwards compatibility
META = {
    "moduleHardwareModel": "HeFi",
    "moduleFirmwareVersion": "3.8.13",
    "mcuHardwareModel": "FP6063U/EU",
    "mcuFirmwareVersion": "3.6.4",
}
ACTUATED = ("lighton", "windlevel", "colortemp", "fanon", "brightness", "mode", "muteon")
MIRROR_DEFAULTS = {"scheid": 0, "scheon": False}

MODELS = {
    "DR-HCF001S": {
        "label": "Ceiling Fan (DR-HCF001S)",
        "family": "ceiling_fan",
        "meta": dict(META),
        "actuated": ACTUATED,
        "mirror_defaults": dict(MIRROR_DEFAULTS),
    },
    "DR-HPF017S": {
        "label": "PolyFan 517S (DR-HPF017S)",
        "family": "pedestal_circulator",
        "meta": {
            "moduleHardwareModel": "HeFi",
            "moduleFirmwareVersion": "3.8.3",
            "mcuHardwareModel": "DR-HPF017S",
            "mcuFirmwareVersion": "1.0.0",
        },
        "max_speed": 12,
        "modes": {
            1: "Normal",
            2: "Auto",
            3: "Sleep",
            4: "Natural",
            5: "Turbo",
            6: "Custom",
        },
        "has_display_light": True,
        "actuated": (
            "fanon", "mode", "windlevel", "oscmode", "cruiseconf", "fixedconf",
            "muteon", "alignon", "timeron", "timeroff", "timeron.du", "timeroff.du",
            "lighton", "childlockon", "tempoffset",
            "atmon", "atmmode", "atmbri", "atmspeed", "atmcolor",
        ),
        "mirror_defaults": {"scheid": 0, "scheon": False},
    },
    "DR-HPF008S": {
        "label": "PolyFan 508S (DR-HPF008S)",
        "family": "pedestal_circulator",
        "meta": {
            "moduleHardwareModel": "HeFi",
            "moduleFirmwareVersion": "3.8.3",
            "mcuHardwareModel": "DR-HPF008S",
            "mcuFirmwareVersion": "1.0.0",
        },
        "max_speed": 9,
        "modes": {
            1: "Normal",
            2: "Natural",
            3: "Sleep",
            4: "Auto",
            5: "Turbo",
        },
        "has_display_light": False,
        "actuated": (
            "fanon", "mode", "windlevel", "oscmode", "cruiseconf", "fixedconf",
            "muteon", "alignon", "timeron", "timeroff", "timeron.du", "timeroff.du",
            "childlockon", "tempoffset",
            "atmon", "atmmode", "atmbri", "atmspeed", "atmcolor",
        ),
        "mirror_defaults": {"scheid": 0, "scheon": False},
    },
}
