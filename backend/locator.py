from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import numpy as np

from .config import AnchorConfig, ModelConfig


@dataclass
class PositionEstimate:
    tag_id: str
    ts: str
    x: Optional[float]
    y: Optional[float]
    zone: Optional[str]
    distances: Dict[str, float]
    residual: Optional[float]
    covariance: Optional[list[list[float]]]
    sigma_x: Optional[float]
    sigma_y: Optional[float]
    gdop: Optional[float]
    confidence: float
    valid_anchor_count: int
    is_valid: bool
    reason: Optional[str] = None
    truth_x: Optional[float] = None
    truth_y: Optional[float] = None
    truth_error: Optional[float] = None

    def to_dict(self) -> dict:
        return {
            "tag_id": self.tag_id,
            "ts": self.ts,
            "x": self.x,
            "y": self.y,
            "zone": self.zone,
            "distances": self.distances,
            "residual": self.residual,
            "covariance": self.covariance,
            "sigma_x": self.sigma_x,
            "sigma_y": self.sigma_y,
            "gdop": self.gdop,
            "confidence": self.confidence,
            "valid_anchor_count": self.valid_anchor_count,
            "is_valid": self.is_valid,
            "reason": self.reason,
            "truth_x": self.truth_x,
            "truth_y": self.truth_y,
            "truth_error": self.truth_error,
        }


def rssi_to_distance(
    rssi: float,
    reference_rssi: float,
    path_loss_exponent: float,
) -> float:
    return float(10 ** ((reference_rssi - rssi) / (10.0 * path_loss_exponent)))


def assign_zone(x: float, y: float, room_width: float, room_height: float, zones_x: int, zones_y: int) -> str:
    zone_x = min(zones_x - 1, max(0, int((x / room_width) * zones_x)))
    zone_y = min(zones_y - 1, max(0, int((y / room_height) * zones_y)))
    return f"Z{zone_y * zones_x + zone_x + 1}"


def _build_system(
    anchors: Dict[str, AnchorConfig],
    distances: Dict[str, float],
) -> Tuple[np.ndarray, np.ndarray]:
    ordered = [(anchor_id, anchors[anchor_id], distances[anchor_id]) for anchor_id in distances]
    ref_anchor_id, ref_anchor, ref_distance = ordered[0]
    rows = []
    rhs = []
    for anchor_id, anchor, distance in ordered[1:]:
        rows.append(
            [
                2.0 * (anchor.x - ref_anchor.x),
                2.0 * (anchor.y - ref_anchor.y),
            ]
        )
        rhs.append(
            anchor.x**2
            - ref_anchor.x**2
            + anchor.y**2
            - ref_anchor.y**2
            + ref_distance**2
            - distance**2
        )
    if not rows:
        raise ValueError(f"Need more than one anchor, got reference {ref_anchor_id}")
    return np.array(rows, dtype=float), np.array(rhs, dtype=float)


def solve_position(
    tag_id: str,
    ts: str,
    anchors: Dict[str, AnchorConfig],
    rssis: Dict[str, Optional[float]],
    model: ModelConfig,
    room_width: float,
    room_height: float,
    zones_x: int,
    zones_y: int,
    truth_x: Optional[float] = None,
    truth_y: Optional[float] = None,
) -> PositionEstimate:
    valid_rssis = {anchor_id: value for anchor_id, value in rssis.items() if value is not None and anchor_id in anchors}
    distances = {
        anchor_id: rssi_to_distance(value, model.reference_rssi, model.path_loss_exponent)
        for anchor_id, value in valid_rssis.items()
    }
    if len(distances) < 3:
        return PositionEstimate(
            tag_id=tag_id,
            ts=ts,
            x=None,
            y=None,
            zone=None,
            distances=distances,
            residual=None,
            covariance=None,
            sigma_x=None,
            sigma_y=None,
            gdop=None,
            confidence=0.0,
            valid_anchor_count=len(distances),
            is_valid=False,
            reason="need_at_least_3_anchors",
            truth_x=truth_x,
            truth_y=truth_y,
            truth_error=None,
        )

    ordered_ids = sorted(distances.keys())
    ordered_distances = {anchor_id: distances[anchor_id] for anchor_id in ordered_ids}
    A, b = _build_system(anchors, ordered_distances)
    rank = int(np.linalg.matrix_rank(A))
    if rank < 2:
        return PositionEstimate(
            tag_id=tag_id,
            ts=ts,
            x=None,
            y=None,
            zone=None,
            distances=ordered_distances,
            residual=None,
            covariance=None,
            sigma_x=None,
            sigma_y=None,
            gdop=None,
            confidence=0.0,
            valid_anchor_count=len(ordered_distances),
            is_valid=False,
            reason="degenerate_anchor_geometry",
            truth_x=truth_x,
            truth_y=truth_y,
            truth_error=None,
        )

    solution, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
    x, y = float(solution[0]), float(solution[1])
    predicted = {
        anchor_id: math.dist((x, y), (anchors[anchor_id].x, anchors[anchor_id].y))
        for anchor_id in ordered_distances
    }
    residual_vector = np.array(
        [predicted[anchor_id] - ordered_distances[anchor_id] for anchor_id in ordered_distances],
        dtype=float,
    )
    residual = float(np.sum(np.square(residual_vector)))
    dof = max(1, len(ordered_distances) - 2)
    sigma2 = residual / dof

    ata = A.T @ A
    try:
        covariance_matrix = sigma2 * np.linalg.inv(ata)
        covariance = covariance_matrix.tolist()
        sigma_x = float(math.sqrt(max(covariance_matrix[0, 0], 0.0)))
        sigma_y = float(math.sqrt(max(covariance_matrix[1, 1], 0.0)))
    except np.linalg.LinAlgError:
        covariance = None
        sigma_x = None
        sigma_y = None

    geometry_rows = []
    for anchor_id in ordered_distances:
        dx = x - anchors[anchor_id].x
        dy = y - anchors[anchor_id].y
        radius = max(math.hypot(dx, dy), 1e-6)
        geometry_rows.append([dx / radius, dy / radius])
    G = np.array(geometry_rows, dtype=float)
    try:
        gdop = float(math.sqrt(np.trace(np.linalg.inv(G.T @ G))))
    except np.linalg.LinAlgError:
        gdop = None

    anchor_factor = len(ordered_distances) / 4.0
    residual_factor = math.exp(-residual / 6.0)
    gdop_factor = 1.0 / (1.0 + max((gdop or 1.0) - 1.0, 0.0))
    confidence = max(0.0, min(1.0, anchor_factor * residual_factor * gdop_factor))

    is_valid = residual <= model.residual_reject_threshold
    if not (0.0 <= x <= room_width and 0.0 <= y <= room_height):
        confidence *= 0.5

    truth_error = None
    if truth_x is not None and truth_y is not None:
        truth_error = float(math.dist((x, y), (truth_x, truth_y)))

    zone = assign_zone(x, y, room_width, room_height, zones_x, zones_y)
    return PositionEstimate(
        tag_id=tag_id,
        ts=ts,
        x=x,
        y=y,
        zone=zone,
        distances=ordered_distances,
        residual=residual,
        covariance=covariance,
        sigma_x=sigma_x,
        sigma_y=sigma_y,
        gdop=gdop,
        confidence=confidence,
        valid_anchor_count=len(ordered_distances),
        is_valid=is_valid,
        reason=None if is_valid else "residual_too_large",
        truth_x=truth_x,
        truth_y=truth_y,
        truth_error=truth_error,
    )

