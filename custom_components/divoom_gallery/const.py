"""Constants for the Divoom Gallery integration."""

DOMAIN = "divoom_gallery"

CONF_EMAIL = "email"
CONF_PASSWORD = "password"  # stored as the MD5 hex the Divoom API expects
CONF_START_TIME = "start_time"
CONF_ESPHOME_DEVICE = "esphome_device"

DEFAULT_START_TIME = "03:00:00"
DEFAULT_ESPHOME_DEVICE = "divoom"

# ESPHome API action registered by the bridge: esphome.<device>_divoom_send_raw
ESPHOME_SERVICE_SUFFIX = "divoom_send_raw"
# Event the bridge fires with everything the device sends back ({"hex": "..."})
DEVICE_RX_EVENT = "esphome.divoom_rx"

# Downloaded Hot files, named by SHA1, under the HA config directory
CACHE_DIR = "divoom_gallery_cache/hot"

# Hot list DeviceType for 16x16 devices (Ditoo, Pixoo, Tivoo, Timoo, Timebox Evo)
HOT_DEVICE_TYPE_16 = 1

SIGNAL_UPDATED = f"{DOMAIN}_updated"
