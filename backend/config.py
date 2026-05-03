from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List


@dataclass(frozen=True)
class AnchorConfig:
    anchor_id: str
    ssid: str
    x: float
    y: float
    channel: int
    tx_power: int = 20


@dataclass(frozen=True)
class ModelConfig:
    reference_rssi: float = -45.0
    path_loss_exponent: float = 2.4
    smoothing_window: int = 5
    position_smoothing_window: int = 3
    max_history: int = 120
    residual_reject_threshold: float = 8.0
    anchor_timeout_seconds: float = 10.0


@dataclass(frozen=True)
class RoomConfig:
    width: float = 6.0
    height: float = 4.0
    zones_x: int = 3
    zones_y: int = 2


@dataclass(frozen=True)
class TopicConfig:
    anchor_heartbeat_prefix: str = "wifi-pos/anchors"
    tag_scan_prefix: str = "wifi-pos/tag"
    tag_estimate_prefix: str = "wifi-pos/tag"
    sim_scan_prefix: str = "wifi-pos/sim/tag"


@dataclass(frozen=True)
class SystemConfig:
    room: RoomConfig = field(default_factory=RoomConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    topics: TopicConfig = field(default_factory=TopicConfig)
    tag_id: str = "T1"
    anchors: List[AnchorConfig] = field(
        default_factory=lambda: [
            AnchorConfig("A1", "POS_A1", 0.0, 0.0, 1),
            AnchorConfig("A2", "POS_A2", 6.0, 0.0, 1),
            AnchorConfig("A3", "POS_A3", 6.0, 4.0, 1),
            AnchorConfig("A4", "POS_A4", 0.0, 4.0, 1),
        ]
    )

    def anchor_map(self) -> Dict[str, AnchorConfig]:
        return {anchor.anchor_id: anchor for anchor in self.anchors}

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["anchors"] = [asdict(anchor) for anchor in self.anchors]
        return payload

