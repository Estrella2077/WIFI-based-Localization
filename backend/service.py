from __future__ import annotations

import json
import threading
import time
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Deque, Dict, Optional

from .config import AnchorConfig, SystemConfig
from .locator import PositionEstimate, solve_position


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AnchorState:
    anchor_id: str
    ssid: str
    x: float
    y: float
    channel: int
    tx_power: int
    status: str = "offline"
    ip: Optional[str] = None
    last_seen: Optional[float] = None

    def to_dict(self, timeout_seconds: float) -> dict:
        online = self.last_seen is not None and (time.time() - self.last_seen) <= timeout_seconds
        payload = asdict(self)
        payload["online"] = online
        payload["last_seen_age_s"] = None if self.last_seen is None else round(time.time() - self.last_seen, 2)
        return payload


class PositioningService:
    def __init__(self, config: SystemConfig) -> None:
        self.config = config
        self.anchor_config_map = config.anchor_map()
        self.lock = threading.RLock()
        self.anchors: Dict[str, AnchorState] = {
            anchor.anchor_id: AnchorState(
                anchor_id=anchor.anchor_id,
                ssid=anchor.ssid,
                x=anchor.x,
                y=anchor.y,
                channel=anchor.channel,
                tx_power=anchor.tx_power,
            )
            for anchor in config.anchors
        }
        self.rssi_windows: Dict[str, Dict[str, Deque[float]]] = defaultdict(
            lambda: defaultdict(lambda: deque(maxlen=self.config.model.smoothing_window))
        )
        self.rssi_history: Dict[str, Deque[dict]] = defaultdict(lambda: deque(maxlen=self.config.model.max_history))
        self.position_history: Dict[str, Deque[dict]] = defaultdict(
            lambda: deque(maxlen=self.config.model.max_history)
        )
        self.metrics: Dict[str, dict] = defaultdict(lambda: {"truth_errors": deque(maxlen=500)})
        self.latest_scan: Dict[str, dict] = {}
        self.latest_estimate: Dict[str, PositionEstimate] = {}
        self.manual_truth: Dict[str, Optional[dict]] = defaultdict(lambda: None)
        self.event_counter = 0

    def ingest_anchor_heartbeat(self, payload: dict) -> dict:
        anchor_id = payload["anchor_id"]
        with self.lock:
            anchor = self.anchors.get(anchor_id)
            if anchor is None:
                anchor = AnchorState(
                    anchor_id=anchor_id,
                    ssid=payload.get("ssid", anchor_id),
                    x=float(payload.get("x", 0.0)),
                    y=float(payload.get("y", 0.0)),
                    channel=int(payload.get("channel", 1)),
                    tx_power=int(payload.get("tx_power", 20)),
                )
                self.anchors[anchor_id] = anchor
            anchor.status = payload.get("status", "online")
            anchor.ip = payload.get("ip")
            anchor.last_seen = time.time()
            if anchor_id not in self.anchor_config_map:
                self.anchor_config_map[anchor_id] = AnchorConfig(
                    anchor_id=anchor.anchor_id,
                    ssid=anchor.ssid,
                    x=anchor.x,
                    y=anchor.y,
                    channel=anchor.channel,
                    tx_power=anchor.tx_power,
                )
            self.event_counter += 1
            return anchor.to_dict(self.config.model.anchor_timeout_seconds)

    def set_manual_truth(self, tag_id: str, x: Optional[float], y: Optional[float]) -> None:
        with self.lock:
            if x is None or y is None:
                self.manual_truth[tag_id] = None
            else:
                self.manual_truth[tag_id] = {"x": float(x), "y": float(y)}
            self.event_counter += 1

    def _smooth_rssis(self, tag_id: str, rssis: Dict[str, Optional[float]]) -> Dict[str, Optional[float]]:
        smoothed: Dict[str, Optional[float]] = {}
        for anchor_id, value in rssis.items():
            if value is None:
                smoothed[anchor_id] = None
                continue
            window = self.rssi_windows[tag_id][anchor_id]
            window.append(float(value))
            smoothed[anchor_id] = round(sum(window) / len(window), 2)
        return smoothed

    def _smooth_position(self, tag_id: str, estimate: PositionEstimate) -> PositionEstimate:
        if estimate.x is None or estimate.y is None:
            return estimate
        history = self.position_history[tag_id]
        history.append({"x": estimate.x, "y": estimate.y, "ts": estimate.ts})
        points = list(history)[-self.config.model.position_smoothing_window :]
        if not points:
            return estimate
        estimate.x = round(sum(point["x"] for point in points) / len(points), 3)
        estimate.y = round(sum(point["y"] for point in points) / len(points), 3)
        estimate.zone = estimate.zone or ""
        return estimate

    def ingest_scan(self, payload: dict) -> dict:
        tag_id = payload.get("tag_id", self.config.tag_id)
        ts = payload.get("ts", utc_now())
        truth = self.manual_truth.get(tag_id)
        truth_x = payload.get("truth_x")
        truth_y = payload.get("truth_y")
        if truth is not None and truth_x is None and truth_y is None:
            truth_x = truth["x"]
            truth_y = truth["y"]

        rssis = payload.get("rssis", {})
        normalized_rssis = {
            anchor_id: (None if value is None else float(value))
            for anchor_id, value in rssis.items()
        }
        smoothed = self._smooth_rssis(tag_id, normalized_rssis)
        estimate = solve_position(
            tag_id=tag_id,
            ts=ts,
            anchors=self.anchor_config_map,
            rssis=smoothed,
            model=self.config.model,
            room_width=self.config.room.width,
            room_height=self.config.room.height,
            zones_x=self.config.room.zones_x,
            zones_y=self.config.room.zones_y,
            truth_x=truth_x,
            truth_y=truth_y,
        )
        estimate = self._smooth_position(tag_id, estimate)

        with self.lock:
            self.latest_scan[tag_id] = {
                "tag_id": tag_id,
                "ts": ts,
                "rssis": smoothed,
                "raw_rssis": normalized_rssis,
            }
            self.latest_estimate[tag_id] = estimate
            self.rssi_history[tag_id].append({"ts": ts, "rssis": smoothed})
            if estimate.truth_error is not None:
                self.metrics[tag_id]["truth_errors"].append(estimate.truth_error)
            self.event_counter += 1
            return estimate.to_dict()

    def metrics_summary(self, tag_id: str) -> dict:
        truth_errors = list(self.metrics[tag_id]["truth_errors"])
        if not truth_errors:
            return {"count": 0, "mean_error": None, "max_error": None, "rmse": None}
        squared_mean = sum(value * value for value in truth_errors) / len(truth_errors)
        return {
            "count": len(truth_errors),
            "mean_error": round(sum(truth_errors) / len(truth_errors), 3),
            "max_error": round(max(truth_errors), 3),
            "rmse": round(squared_mean**0.5, 3),
        }

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "config": self.config.to_dict(),
                "anchors": {
                    anchor_id: anchor.to_dict(self.config.model.anchor_timeout_seconds)
                    for anchor_id, anchor in self.anchors.items()
                },
                "latest_scan": self.latest_scan,
                "latest_estimate": {
                    tag_id: estimate.to_dict() for tag_id, estimate in self.latest_estimate.items()
                },
                "rssi_history": {tag_id: list(history) for tag_id, history in self.rssi_history.items()},
                "position_history": {
                    tag_id: list(history) for tag_id, history in self.position_history.items()
                },
                "metrics": {tag_id: self.metrics_summary(tag_id) for tag_id in self.metrics},
                "manual_truth": self.manual_truth,
                "event_counter": self.event_counter,
                "server_time": utc_now(),
            }

    def export_estimate_message(self, tag_id: str) -> Optional[str]:
        estimate = self.latest_estimate.get(tag_id)
        if estimate is None:
            return None
        return json.dumps(estimate.to_dict(), ensure_ascii=False)

