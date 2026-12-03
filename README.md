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
