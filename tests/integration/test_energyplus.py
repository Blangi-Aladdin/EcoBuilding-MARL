"""Exercise all configured scenarios in a single EnergyPlus API process."""

import json
from datetime import datetime, timedelta
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/validation"))
from checks import analyze
from run import CONFIG, ROOT, run_cases


class EnergyPlusIntegration(unittest.TestCase):
    def test_direct_year_end(self):
        from pyenergyplus.api import EnergyPlusAPI
        from ecobuilding.simulation import Scenario, SimulationRunner

        config = json.loads(CONFIG.read_bytes())
        runner = SimulationRunner(EnergyPlusAPI(), cooling_setpoint_c=config["cooling_setpoint_c"])
        scenario = Scenario("year-end", (12, 18, 12, 31), (12, 25), (None,) * 672)
        with TemporaryDirectory() as temporary:
            rows = runner.run(ROOT / config["model"], ROOT / config["weather"],
                              Path(temporary) / "year-end", scenario)
        self.assertEqual(len(rows), 672)
        start = datetime(rows[0]["time"]["year"], 12, 25)
        for row in rows:
            self.assertEqual(row["time"]["year"], start.year)
            self.assertEqual(row["time"]["start"], start.isoformat())
            start += timedelta(minutes=15)
            self.assertEqual(row["time"]["end"], start.isoformat())
        self.assertEqual((start.month, start.day, start.hour, start.minute), (1, 1, 0, 0))

    def test_full_replay(self):
        config = json.loads(CONFIG.read_bytes())
        with TemporaryDirectory() as temporary:
            output = Path(os.environ.get("ECOBUILDING_VALIDATION_OUTPUT", temporary))
            run_cases(config, output, config["cases"])
            analyze(output, ROOT / config["model"], ROOT / config["weather"], config["cases"])
