"""Constants for the Divoom Gallery integration."""

DOMAIN = "divoom_gallery"

# Config entry keys
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_DEVICE_TYPE = "device_type"
CONF_CATEGORY = "category"
CONF_GIFS_PER_DAY = "gifs_per_day"
CONF_START_TIME = "start_time"
CONF_ESPHOME_DEVICE = "esphome_device"

# Defaults
DEFAULT_GIFS_PER_DAY = 15
DEFAULT_START_TIME = "07:00"
DEFAULT_CATEGORY = "recommend"
DEFAULT_DEVICE_TYPE = "ditoo"
DEFAULT_ESPHOME_DEVICE = "divoom"

# Cache directory under HA config for downloaded gallery files
CACHE_DIR = "divoom_gallery_cache"

# Gallery categories (maps UI label → Divoom GalleryCategory int value)
GALLERY_CATEGORIES = {
    "recommend": 18,
    "top": 14,
    "new": 0,
    "character": 3,
    "emoji": 4,
    "daily": 5,
    "nature": 6,
    "pattern": 8,
    "creative": 9,
    "festival": 17,
    "animal": 32,
    "food": 35,
    "person": 33,
}

# Device type → (pixel width, pixel height, GalleryDimension value)
# GalleryDimension: W16H16=1, W32H32=2, W64H64=4
DEVICE_TYPE_INFO = {
    "pixoo":        (16, 16, 1),
    "ditoo":        (16, 16, 1),
    "tivoo":        (16, 16, 1),
    "timoo":        (16, 16, 1),
    "timebox_mini": (16, 16, 1),
    "pixoo32":      (32, 32, 2),
    "pixoo64":      (64, 64, 4),
}

# ESPHome api.service suffix registered in the device YAML
ESPHOME_SERVICE_SUFFIX = "divoom_send_raw"

# HA service name constant: filled with device name at setup time
_ESPHOME_SERVICE = ""
