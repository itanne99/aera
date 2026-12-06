"""Constants for the Aera custom integration."""

from __future__ import annotations

DOMAIN = "aera"
MANUFACTURER = "Prolitec (Aera)"

REGION_US = "us"
REGION_EU = "eu"

AYLA_USER_URLS: dict[str, str] = {
    REGION_US: "https://user-field.aylanetworks.com",
    REGION_EU: "https://user-field-eu.aylanetworks.com",
}

AYLA_ADS_URLS: dict[str, str] = {
    REGION_US: "https://ads-field.aylanetworks.com",
    REGION_EU: "https://ads-eu.aylanetworks.com",
}

DEFAULT_AYLA_APP_ID = "android-id-id"
DEFAULT_AYLA_APP_SECRET = "android-id-oYOAkxPCU46_E04WxtwfOYatrUI"

APPLE_SERVICE_ID = "com.prolitec.services.AeraCompanion"
APPLE_CALLBACK_PATH = "/users/apple_callback"
APPLE_AUTH_URL = "https://appleid.apple.com/auth/authorize"

GOOGLE_OAUTH_CLIENT_ID = (
    "318612771264-nver410v0csvf94k9d5l3pgg8s8sb9oq.apps.googleusercontent.com"
)
GOOGLE_OAUTH_REDIRECT_URI = "http://localhost:9000/"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"

AUTH_TYPE_PASSWORD = "password"
AUTH_TYPE_APPLE = "apple"
AUTH_TYPE_GOOGLE = "google"
AUTH_TYPE_REFRESH_TOKEN = "refresh_token"

PROVIDER_GOOGLE = "google_provider"
PROVIDER_APPLE = "apple_provider"

CONF_AUTH_TYPE = "auth_type"
CONF_REGION = "region"
CONF_APP_ID = "app_id"
CONF_APP_SECRET = "app_secret"
CONF_ACCESS_TOKEN = "access_token"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_TOKEN_EXPIRES_AT = "token_expires_at"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_AUTH_RESPONSE = "auth_response"

DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 15
MAX_SCAN_INTERVAL = 3600

ROOM_METADATA_CACHE_TTL = 3600
ROOM_METADATA_ERROR_RETRY_TTL = 300
COMMAND_REFRESH_DELAY = 2.5
DEVICE_METADATA_DATUM_KEY = "device_data_table"

# Ayla properties read from device
PROP_POWER_STATE = "power_state"
PROP_INTENSITY_STATE = "intensity_state"
PROP_CARTRIDGE_PRESENT = "cartridge_present"
PROP_CARTRIDGE_USAGE = "cartridge_usage"
PROP_FRAGRANCE_NAME = "fragrance_name"
PROP_ERROR_CONDITION = "error_condition"
PROP_INTERRUPT_SCHEDULE = "interrupt_schedule"
PROP_SESSION_STATE = "session_state"
PROP_SESSION_TIME_LEFT = "session_time_left"
PROP_PUMP_LIFE_TIME = "pump_life_time"
PROP_PUMP_LIFE_TIME_QR_SCANNED = "pump_life_time_qr_scanned"
PROP_DEVICE_FW_VERSION = "device_fw_version"

# Ayla properties written to device
WRITE_PROP_POWER_STATE = "set_power_state"
WRITE_PROP_INTENSITY_MANUAL = "set_intensity_manual"
WRITE_PROP_SESSION_LENGTH = "set_session_length"

# Model metadata
MODEL_DISPLAY_NAMES: dict[str, str] = {
    "aera1": "Aera 1",
    "aera2": "Aera 2",
    "aera3": "Aera 3",
    "aera31": "Aera 3.1",
    "aeramini": "Aera Mini",
}

SESSION_CAPABLE_MODELS: frozenset[str] = frozenset({"aera3", "aera31", "aeramini"})

INTENSITY_MAX_FULL = 10
INTENSITY_MAX_MINI = 5

# Timed session options (minutes)
SESSION_OPTION_OFF = "off"
SESSION_OPTION_2_HOURS = "2_hours"
SESSION_OPTION_4_HOURS = "4_hours"
SESSION_OPTION_8_HOURS = "8_hours"

SESSION_OPTIONS: dict[str, int] = {
    SESSION_OPTION_OFF: 0,
    SESSION_OPTION_2_HOURS: 120,
    SESSION_OPTION_4_HOURS: 240,
    SESSION_OPTION_8_HOURS: 480,
}

SESSION_MINUTES_TO_OPTION: dict[int, str] = {
    minutes: option for option, minutes in SESSION_OPTIONS.items()
}
