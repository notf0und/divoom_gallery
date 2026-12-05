# Divoom Gallery

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=notf0und&repository=divoom_gallery&category=integration)

A Home Assistant integration that keeps a Divoom Ditoo's **Hot** animations up to date every day, the way the
Divoom phone app does when it connects. The new animations appear in the Ditoo's own loop (clock → weather →
calendar → animations) when "Hot" is enabled, so nothing takes over the screen.

The Ditoo speaks Bluetooth Classic, so Home Assistant reaches it through an ESPHome ESP32 bridge running the
`esp32_divoom` component.

## Requirements

- A Divoom account (the integration logs in to the Divoom cloud to download the Hot animations).
- An ESP32 (not S3/C3: Bluetooth Classic is needed) running ESPHome with the `esp32_divoom` component, connected to
  the Ditoo, with:

  ```yaml
  api:
    actions:
      - action: divoom_send_raw
        variables:
          hex_data: string
        then:
          - esp32_divoom.send_raw:
              hex_data: !lambda "return hex_data;"

  esp32_divoom:
    # ...
    on_command:
      then:
        - homeassistant.event:
            event: esphome.divoom_rx
            data:
              hex: !lambda "return command;"
  ```

- In Home Assistant, on the bridge's ESPHome device: **Configure → Allow the device to make Home Assistant service
  calls** enabled, or the Ditoo's replies never arrive.

## Installation

1. Click the button above, or in HACS add `https://github.com/notf0und/divoom_gallery` as a custom repository (type
   *Integration*), then download **Divoom Gallery**.
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → Divoom Gallery**.
4. Log in with your Divoom account, then pick the ESPHome bridge and the time of the daily update.

## Usage

- Runs every day at the configured time (default 03:00).
- `divoom_gallery.sync_hot` runs it now and returns the result. Optional `block_delay_ms` (default 25) sets the gap
  between data blocks, to test which value causes the fewest retransmits.
- `sensor.divoom_gallery_status`: last result (`up_to_date`, `no_reply`, `fetch_failed`, ...) with the details as
  attributes. `sensor.divoom_hot_version`: Hot version the device holds. `sensor.divoom_hot_retransmits`:
  retransmitted blocks (%) of the last sync that sent data, with the block delay and counts as attributes; it only
  changes when blocks are sent, so its history is a per-transfer record.
- The first sync on a device that is far behind takes a few minutes (23 files, ~1.1 MB, ~4 min on a Ditoo).

## Protocol

See the top of `custom_components/divoom_gallery/hot_sync.py`.
