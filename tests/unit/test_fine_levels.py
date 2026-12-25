"""Opt-in fine Heating/Cooling levels (0.5 = 25 %) used by the RL agents; the default stays qualified."""

import unittest

import numpy as np

from ecobuilding.actions import HVACController
from ecobuilding.cooling import FINE_LEVELS
from ecobuilding.observations import _valid_hvac_action
from test_actions import Exchange


class FineLevelTests(unittest.TestCase):
    def setUp(self):
        self.api = Exchange()
        self.fine = HVACController(self.api, cooling_setpoint_c=25, fine_levels=True)
        self.fine.initialize(1)

    def test_default_controller_still_rejects_fine_levels(self):
        qualified = HVACController(Exchange(), cooling_setpoint_c=25)
        qualified.initialize(1)
        for bad in ((0.5, 0, 0), (0, 0.5, 0), (1.0, 0, 0)):
            with self.subTest(action=bad), self.assertRaises(ValueError):
                qualified.apply(bad)

    def test_fine_validation_and_normalization(self):
        self.assertEqual(FINE_LEVELS, (0, 0.5, 1, 2))
        self.assertEqual(HVACController.validate_action((0.5, 0, 1), True), (0.5, 0, 1))
        self.assertEqual(HVACController.validate_action(np.array([2.0, 0.0, 2.0]), True), (2, 0, 2))
        normalized = HVACController.validate_action((1.0, 0.5, 0), True)
        self.assertIs(type(normalized[0]), int)
        self.assertIs(type(normalized[1]), float)
        for bad in ((0.25, 0, 0), (0, 1.5, 0), (0, 0, 0.5), (True, 0, 0), (0, 0, 3), (float("nan"), 0, 0), (0, 0)):
            with self.subTest(action=bad), self.assertRaises(ValueError):
                HVACController.validate_action(bad, True)

    def test_quarter_heating_writes_a_quarter_of_the_power(self):
        self.fine.apply((0.5, 0, 0))
        heating_write = self.api.calls[0]
        self.assertEqual(heating_write[2], 0.25)                     # 25 % of 2 000 W = 500 W

    def test_quarter_cooling_requests_dx_speed_value_half(self):
        self.api.load = -500.0                                       # cooling load: the DX may run
        self.fine.apply((0, 0.5, 0))
        self.fine.synchronize_cooling()
        self.assertEqual(self.fine.cooling_speed_override, 0.5)
        self.assertEqual(self.api.calls[-1][2], 0.5)

    def test_integer_levels_write_exactly_as_in_qualified_mode(self):
        qualified_api = Exchange()
        qualified = HVACController(qualified_api, cooling_setpoint_c=25)
        qualified.initialize(1)
        for action in ((2, 0, 1), (0, 2, 2), (1, 1, 0), (0, 0, 0)):
            qualified_api.load = self.api.load = -300.0
            qualified.apply(action)
            self.fine.apply(action)
            qualified.synchronize_cooling()
            self.fine.synchronize_cooling()
        self.assertEqual([c[1:] for c in qualified_api.calls], [c[1:] for c in self.api.calls])

    def test_observation_validator(self):
        self.assertTrue(_valid_hvac_action((0.5, 0.5, 2)))
        self.assertTrue(_valid_hvac_action((2, 0, 1)))
        self.assertFalse(_valid_hvac_action((0, 0, 0.5)))
        self.assertFalse(_valid_hvac_action((0.25, 0, 0)))
        self.assertFalse(_valid_hvac_action((1.0, 0, 0)))


if __name__ == "__main__":
    unittest.main()
