# Divoom Gallery

Home Assistant integration that keeps a Divoom Ditoo's **Hot** animations up to
date every day, the way the Divoom phone app does when it connects. The
animations appear in the Ditoo's own clock loop (clock → weather → calendar →
animations) when "Hot" is enabled.

The Ditoo speaks Bluetooth Classic, so Home Assistant talks to it through an
ESPHome ESP32 bridge (`esp32_divoom` component) that exposes a
`divoom_send_raw` action and fires `esphome.divoom_rx` events with whatever the
Ditoo sends back.

## Requirements

- A Divoom account (the integration logs in to the Divoom cloud).
- An ESP32 (not S3/C3: Bluetooth Classic is needed) running ESPHome with the
  `esp32_divoom` component, an API action `divoom_send_raw(hex_data)` and an
  `on_command` that fires `esphome.divoom_rx` with `hex: command`.
- In Home Assistant, the ESPHome device option **"Allow the device to make Home
  Assistant service calls"** enabled, or the device replies never arrive.

## Protocol

See the top of `custom_components/divoom_gallery/hot_sync.py`.

## Usage

- Runs every day at the configured time (default 03:00).
- `divoom_gallery.sync_hot` runs it now and returns the result.
- `sensor.divoom_gallery_status`: last result (`up_to_date`, `no_reply`, `fetch_failed`, ...) with the details as
  attributes. `sensor.divoom_hot_version`: Hot version the device holds.
- The first sync on a device that is far behind takes a few minutes (23 files, ~1.1 MB, took ~4 min on a Ditoo).
