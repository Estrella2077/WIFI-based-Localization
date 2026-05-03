from __future__ import annotations

import math
import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from .config import SystemConfig
from .service import PositioningService


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SimulatorState:
    running: bool = False
    t: float = 0.0


class Simulator:
    def __init__(self, config: SystemConfig, service: PositioningService, interval_seconds: float = 1.0) -> None:
        self.config = config
        self.service = service
        self.interval_seconds = interval_seconds
        self.state = SimulatorState()
        self.thread: Optional[threading.Thread] = None
        self.stop_event = threading.Event()

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            self.state.running = True
            return
        self.stop_event.clear()
        self.state.running = True
        self.thread = threading.Thread(target=self._run, name="wifi-pos-simulator", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.state.running = False
        self.stop_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2.0)

    def _truth_position(self, t: float) -> tuple[float, float]:
        width = self.config.room.width
        height = self.config.room.height
        x = width * (0.5 + 0.32 * math.sin(t / 4.0))
        y = height * (0.5 + 0.28 * math.sin(t / 6.0 + math.pi / 5.0))
        return max(0.2, min(width - 0.2, x)), max(0.2, min(height - 0.2, y))

    def _distance_to_rssi(self, distance: float) -> float:
        model = self.config.model
        return model.reference_rssi - 10.0 * model.path_loss_exponent * math.log10(max(distance, 0.1))

    def _run(self) -> None:
        anchor_map = self.config.anchor_map()
        while not self.stop_event.is_set():
            if not self.state.running:
                time.sleep(0.2)
                continue
            self.state.t += self.interval_seconds
            truth_x, truth_y = self._truth_position(self.state.t)
            for anchor in self.config.anchors:
                self.service.ingest_anchor_heartbeat(
                    {
                        "anchor_id": anchor.anchor_id,
                        "ssid": anchor.ssid,
                        "x": anchor.x,
                        "y": anchor.y,
                        "channel": anchor.channel,
                        "tx_power": anchor.tx_power,
                        "status": "online",
                        "ip": f"192.168.4.{int(anchor.anchor_id[1:])}",
                    }
                )

            rssis = {}
            for anchor_id, anchor in anchor_map.items():
                distance = math.dist((truth_x, truth_y), (anchor.x, anchor.y))
                ideal_rssi = self._distance_to_rssi(distance)
                noise = random.gauss(0.0, 2.0)
                if random.random() < 0.04:
                    rssis[anchor_id] = None
                else:
                    rssis[anchor_id] = round(ideal_rssi + noise, 1)

            self.service.ingest_scan(
                {
                    "tag_id": self.config.tag_id,
                    "ts": utc_now(),
                    "rssis": rssis,
                    "truth_x": round(truth_x, 3),
                    "truth_y": round(truth_y, 3),
                }
            )
            time.sleep(self.interval_seconds)

