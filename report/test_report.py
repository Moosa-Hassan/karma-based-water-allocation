"""Focused tests for the standalone report reconstruction."""

from contextlib import redirect_stdout
import csv
from io import StringIO
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from report.equilibrium import enumerate_game
from report.experiment import run
from report.simulation import (
    DAYS_PER_SEASON,
    INITIAL_KARMA,
    TURNS_PER_SEASON,
    Scenario,
    allocate_karma,
    all_reported_runs,
    make_weather,
    simulate,
    validate_run,
)


class ReportReconstructionTests(unittest.TestCase):
    def test_weather_matches_reported_seasonal_totals(self):
        rainfall, etc = make_weather()
        self.assertEqual(len(rainfall), DAYS_PER_SEASON)
        self.assertAlmostEqual(sum(rainfall), 20.8, places=10)
        self.assertAlmostEqual(sum(etc), 258.55, places=10)
        self.assertEqual((rainfall, etc), make_weather())

    def test_karma_caps_paid_quota_and_conserves_balances(self):
        allocation, payments = allocate_karma(
            demand=[1000.0, 1000.0, 1000.0],
            balances=[20.0, 20.0, 20.0],
            bids=[0.0, 0.5, 1.0],
            supply=500.0,
        )
        self.assertLessEqual(sum(allocation), 500.0 + 1e-9)
        self.assertLessEqual(payments[2], 20.0 + 1e-9)
        self.assertTrue(all(math.isfinite(value) for value in allocation + payments))

    def test_single_run_has_expected_turns_and_conserves_karma(self):
        result = simulate(Scenario("test", 8.0, 5.0), "karma")
        validate_run(result)
        self.assertEqual(len(result.daily_rows), DAYS_PER_SEASON * 3)
        self.assertEqual(len(result.weekly_rows), TURNS_PER_SEASON * 3)
        last_turn = [
            row for row in result.weekly_rows if row["turn"] == TURNS_PER_SEASON
        ]
        self.assertAlmostEqual(
            sum(float(row["karma_balance"]) for row in last_turn),
            INITIAL_KARMA * 3,
            places=7,
        )

    def test_all_reported_policy_scenario_runs_validate(self):
        results = all_reported_runs()
        self.assertEqual(len(results), 18)
        for result in results:
            validate_run(result)
        karma_baseline = next(
            result for result in results
            if result.scenario == "baseline" and result.policy == "karma"
        )
        self.assertEqual(karma_baseline.auction_payments, 0.0)
        self.assertGreater(karma_baseline.karma_payments_credits, 0.0)

    def test_one_week_game_enumerates_reported_continuation_values(self):
        payoff_rows, summary_rows = enumerate_game()
        self.assertEqual(len(payoff_rows), 3 * 125 * 3)
        self.assertEqual([row["lambda"] for row in summary_rows], [2.0, 10.0, 50.0])
        self.assertEqual([row["pure_equilibria"] for row in summary_rows], [9, 5, 1])

    def test_experiment_writes_csv_outputs(self):
        with TemporaryDirectory() as output:
            with redirect_stdout(StringIO()):
                summary = run(Path(output))
            self.assertEqual(len(summary), 18)
            self.assertEqual(
                len(list(Path(output).glob("*.csv"))),
                5,
            )
            with (Path(output) / "seasonal_summary.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                summary_columns = next(csv.reader(file))
            self.assertIn("mean_yield_fraction", summary_columns)
            self.assertIn("welfare_su", summary_columns)
            self.assertIn("auction_payments_su", summary_columns)

            with (Path(output) / "daily_farm_trajectories.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                daily_columns = next(csv.reader(file))
            self.assertIn("soil_moisture_m3_per_m3", daily_columns)
            self.assertIn("karma_balance_credits", daily_columns)

            with (Path(output) / "weekly_allocations.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                weekly_columns = next(csv.reader(file))
            self.assertIn("bid_rate_credits_per_100m3", weekly_columns)
            self.assertIn("karma_balance_credits", weekly_columns)

            with (Path(output) / "one_week_payoffs.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                payoff_columns = next(csv.reader(file))
            self.assertIn("bid_1_credits_per_100m3", payoff_columns)
            self.assertIn("utility_su", payoff_columns)

            with (Path(output) / "one_week_equilibria.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                equilibrium_columns = next(csv.reader(file))
            self.assertIn("lambda_su_per_credit", equilibrium_columns)


if __name__ == "__main__":
    unittest.main()
