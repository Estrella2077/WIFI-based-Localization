from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from .config import SystemConfig
from .service import PositioningService

try:
    import paho.mqtt.client as mqtt
except ImportError:  # pragma: no cover
    mqtt = None


@dataclass
class MqttBridge:
    config: SystemConfig
    service: PositioningService
    broker_host: str = "127.0.0.1"
    broker_port: int = 1883
    client_id: str = "wifi-pos-backend"
    client: Optional[object] = None

    def available(self) -> bool:
        return mqtt is not None

    def start(self) -> bool:
        if mqtt is None:
            return False
        self.client = mqtt.Client(client_id=self.client_id)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.connect(self.broker_host, self.broker_port, keepalive=30)
        self.client.loop_start()
        return True

    def stop(self) -> None:
        if self.client is None:
            return
        self.client.loop_stop()
        self.client.disconnect()

    def publish_estimate(self, tag_id: str) -> None:
        if self.client is None:
            return
        message = self.service.export_estimate_message(tag_id)
        if message is None:
            return
        topic = f"{self.config.topics.tag_estimate_prefix}/{tag_id}/estimate"
        self.client.publish(topic, message, qos=0, retain=False)

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:  # pragma: no cover
        client.subscribe(f"{self.config.topics.anchor_heartbeat_prefix}/+/heartbeat")
        client.subscribe(f"{self.config.topics.tag_scan_prefix}/+/scan")
        client.subscribe(f"{self.config.topics.sim_scan_prefix}/+/scan")

    def _on_message(self, client, userdata, msg) -> None:  # pragma: no cover
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except json.JSONDecodeError:
            return
        if "/anchors/" in f"/{msg.topic}/" or msg.topic.startswith(self.config.topics.anchor_heartbeat_prefix):
            self.service.ingest_anchor_heartbeat(payload)
            return
        if "/scan" in msg.topic:
            estimate = self.service.ingest_scan(payload)
            if estimate.get("tag_id"):
                self.publish_estimate(estimate["tag_id"])

