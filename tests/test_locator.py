import math
import unittest

from backend.config import SystemConfig
from backend.locator import rssi_to_distance, solve_position


class LocatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = SystemConfig()
        self.anchor_map = self.config.anchor_map()

    def test_rssi_to_distance_increases_when_signal_weakens(self) -> None:
        near = rssi_to_distance(-50, -45, 2.4)
        far = rssi_to_distance(-70, -45, 2.4)
        self.assertLess(near, far)

    def test_solver_recovers_known_position(self) -> None:
        truth = (2.5, 1.2)
        rssis = {}
        for anchor_id, anchor in self.anchor_map.items():
            distance = math.dist(truth, (anchor.x, anchor.y))
            rssis[anchor_id] = self.config.model.reference_rssi - 10.0 * self.config.model.path_loss_exponent * math.log10(
                distance
            )
        estimate = solve_position(
            tag_id="T1",
            ts="2026-05-03T00:00:00Z",
            anchors=self.anchor_map,
            rssis=rssis,
            model=self.config.model,
            room_width=self.config.room.width,
            room_height=self.config.room.height,
            zones_x=self.config.room.zones_x,
            zones_y=self.config.room.zones_y,
            truth_x=truth[0],
            truth_y=truth[1],
        )
        self.assertTrue(estimate.is_valid)
        self.assertAlmostEqual(estimate.x, truth[0], places=6)
        self.assertAlmostEqual(estimate.y, truth[1], places=6)
        self.assertAlmostEqual(estimate.truth_error, 0.0, places=6)

    def test_solver_rejects_too_few_anchors(self) -> None:
        estimate = solve_position(
            tag_id="T1",
            ts="2026-05-03T00:00:00Z",
            anchors=self.anchor_map,
            rssis={"A1": -50.0, "A2": -60.0},
            model=self.config.model,
            room_width=self.config.room.width,
            room_height=self.config.room.height,
            zones_x=self.config.room.zones_x,
            zones_y=self.config.room.zones_y,
        )
        self.assertFalse(estimate.is_valid)
        self.assertEqual(estimate.reason, "need_at_least_3_anchors")


if __name__ == "__main__":
    unittest.main()
