# Firmware Notes

This folder contains two ESP-IDF projects:

- `anchor/`: fixed base station, AP + STA mode
- `tag/`: mobile tag, STA mode, scans anchor SSIDs

## Before flashing

Set your own values in the source code:

- uplink Wi-Fi SSID and password
- MQTT broker URI
- anchor ID, SSID, and coordinates
- tag ID and anchor SSID whitelist

## Build

```powershell
cd firmware\anchor
idf.py set-target esp32
idf.py build
```

```powershell
cd firmware\tag
idf.py set-target esp32
idf.py build
```

## Limitation

This is a demo project for RSSI-based positioning. It is sensitive to room layout, anchor placement, and signal reflection.
