from __future__ import annotations

import argparse
from urllib.parse import urlparse

from backend.config import SystemConfig
from backend.mqtt_bridge import MqttBridge
from backend.server import run_server
from backend.service import PositioningService
from backend.simulator import Simulator

DEFAULT_MQTT_BROKER = "mqtt://127.0.0.1:1884"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ESP32 WiFi positioning demo server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--simulate", action="store_true", help="Start the virtual data simulator on boot")
    parser.add_argument(
        "--mqtt-broker",
        default=DEFAULT_MQTT_BROKER,
        help=f"MQTT broker URI, default {DEFAULT_MQTT_BROKER}",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = SystemConfig()
    service = PositioningService(config)
    simulator = Simulator(config, service)

    mqtt_bridge = None
    if args.mqtt_broker:
        parsed = urlparse(args.mqtt_broker)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 1883
        mqtt_bridge = MqttBridge(config=config, service=service, broker_host=host, broker_port=port)
        if not mqtt_bridge.available():
            print("paho-mqtt not installed, MQTT bridge disabled")
            mqtt_bridge = None
        else:
            try:
                mqtt_bridge.start()
                print(f"MQTT bridge connected to {host}:{port}")
            except OSError as exc:
                print(f"MQTT bridge failed to connect: {exc}")
                mqtt_bridge = None

    if args.simulate:
        simulator.start()

    server = run_server(service, simulator, args.host, args.port)
    print(f"Dashboard listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        simulator.stop()
        if mqtt_bridge is not None:
            mqtt_bridge.stop()
        server.server_close()


if __name__ == "__main__":
    main()
