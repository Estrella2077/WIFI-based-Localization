# WIFI-based-Localization

This is a small ESP32 Wi-Fi indoor positioning experiment.

## What it does

- 4 ESP32 anchors broadcast fixed SSIDs
- 1 ESP32 tag scans RSSI from those anchors
- The PC converts RSSI to distance and estimates `(x, y)` with least squares
- MQTT and a web dashboard show the live chain

## Limitations

- This is a prototype, not a production-grade positioning system
- RSSI is noisy and indoor multipath can cause large errors
- Accuracy depends heavily on anchor placement and calibration
- The default parameters are only for demo use

## Layout

- `backend/`: Python MQTT bridge, solver, and dashboard
- `firmware/anchor/`: ESP32 anchor firmware
- `firmware/tag/`: ESP32 tag firmware
- `infra/`: local MQTT configs
- `docs/`: chain explanation and usage notes
- `run.py`: local backend entry point

## Quick start

```powershell
python run.py --simulate
```

Open:

```text
http://127.0.0.1:8000
```

## MQTT topics

- `wifi-pos/anchors/<anchor_id>/heartbeat`
- `wifi-pos/tag/<tag_id>/scan`
- `wifi-pos/tag/<tag_id>/estimate`
- `wifi-pos/sim/tag/<tag_id>/scan`

## Notes

If you want to use real hardware, update the Wi-Fi uplink SSID/password and MQTT broker address in the firmware before flashing.
