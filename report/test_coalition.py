"""Tests for coalition bidding and Shapley cost allocation."""

from contextlib import redirect_stdout
import csv
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from report.coalition import SCENARIOS, run
from report.simulation import (
    FARM_AREAS_ACRES,
    INITIAL_KARMA,
    Scenario,
    aggregate_coalition_bid,
    all_partitions,
    allocate_coalition_karma,
    cap_mcu_cost_shares,
    distribute_coalition_water,
    simulate,
    validate_run,
)


class CoalitionSimulationTests(unittest.TestCase):
    def test_three_farmers_have_five_coalition_partitions(self):
        partitions = all_partitions(tuple(range(len(FARM_AREAS_ACRES))))
        self.assertEqual(len(partitions), 5)

    def test_bid_aggregation_is_demand_weighted(self):
        self.assertAlmostEqual(
            aggregate_coalition_bid((0, 1), [100.0, 300.0, 0.0], [0.2, 0.8, 0.0]),
            0.65,
        )

    def test_internal_water_follows_demand_times_bid_weights(self):
        allocation = distribute_coalition_water(
            (0, 1),
            100.0,
            [100.0, 100.0, 0.0],
            [1.0, 2.0, 0.0],
        )
        self.assertAlmostEqual(allocation[0], 100.0 / 3.0)
        self.assertAlmostEqual(allocation[1], 200.0 / 3.0)

    def test_shapley_cost_shares_sum_to_the_pooled_payment(self):
        allocations, cost_shares, groups = allocate_coalition_karma(
            ((0, 1), (2,)),
            [300.0, 500.0, 700.0],
            [20.0, 20.0, 20.0],
            [0.3, 0.5, 0.8],
            900.0,
        )
        for group in groups:
            members = group["members"]
            self.assertAlmostEqual(
                sum(cost_shares[farmer] for farmer in members),
                group["payment"],
            )
            self.assertAlmostEqual(
                sum(group["raw_cost_shares"].values()),
                group["cost_game"][members],
            )
        self.assertLessEqual(sum(allocations), 900.0 + 1e-7)
        self.assertTrue(all(allocations[i] <= [300.0, 500.0, 700.0][i] + 1e-7 for i in range(3)))

    def test_mcu_caps_charges_and_reassigns_unpaid_cost(self):
        shares = cap_mcu_cost_shares(
            (0, 1, 2),
            {0: 8.0, 1: 2.0, 2: -1.0},
            [2.0, 10.0, 10.0],
            6.0,
        )
        self.assertEqual(shares[0], 2.0)
        self.assertAlmostEqual(shares[1], 4.0)
        self.assertAlmostEqual(sum(shares.values()), 6.0)
        self.assertTrue(all(shares[i] <= [2.0, 10.0, 10.0][i] for i in range(3)))
        self.assertTrue(all(value >= 0.0 for value in shares.values()))

    def test_mcu_raw_shares_are_marginal_costs(self):
        _, charges, groups = allocate_coalition_karma(
            ((0, 1), (2,)),
            [300.0, 500.0, 700.0],
            [20.0, 20.0, 20.0],
            [0.3, 0.5, 0.8],
            900.0,
            cost_method="mcu",
        )
        for group in groups:
            members = group["members"]
            actual_payment = group["cost_game"][members]
            for farmer in members:
                others = tuple(member for member in members if member != farmer)
                self.assertAlmostEqual(
                    group["raw_cost_shares"][farmer],
                    actual_payment - group["cost_game"][others],
                )
            self.assertAlmostEqual(
                sum(charges[farmer] for farmer in members),
                group["payment"],
            )
            self.assertEqual(group["cost_allocation_method"], "mcu")

    def test_coalition_policy_runs_with_individual_karma_as_reference(self):
        scenario = Scenario("coalition_test", 8.0, 5.0)
        partition = ((0, 1), (2,))
        result = simulate(scenario, "coalition_karma", partition)
        validate_run(result)
        self.assertEqual(len(result.weekly_rows), 21 * 3)
        self.assertTrue(
            all(
                row["cost_allocation_method"] == "shapley"
                and "raw_cost_share_credits" in row
                and "allocated_cost_share_credits" in row
                for row in result.weekly_rows
            )
        )
        baseline = simulate(scenario, "karma")
        validate_run(baseline)
        self.assertGreaterEqual(
            result.karma_payments_credits,
            0.0,
        )

    def test_singleton_coalitions_exactly_match_individual_karma(self):
        singleton_partition = ((0,), (1,), (2,))
        compared_metrics = (
            "mean_yield",
            "minimum_yield",
            "welfare",
            "social_cost",
            "groundwater_m3",
            "karma_payments_credits",
            "farm_yields",
        )
        compared_turn_fields = (
            "demand_m3",
            "canal_m3",
            "groundwater_m3",
            "unmet_m3",
            "karma_payment_credits",
            "karma_balance",
        )
        for scenario in SCENARIOS:
            individual = simulate(scenario, "karma")
            for method in ("shapley", "mcu"):
                singleton = simulate(
                    scenario,
                    "coalition_karma",
                    coalition_partition=singleton_partition,
                    coalition_cost_method=method,
                )
                validate_run(singleton)
                for metric in compared_metrics:
                    self.assertEqual(
                        getattr(singleton, metric),
                        getattr(individual, metric),
                        (scenario.name, method, metric),
                    )
                for coalition_row, individual_row in zip(
                    singleton.weekly_rows,
                    individual.weekly_rows,
                ):
                    for field in compared_turn_fields:
                        self.assertEqual(
                            coalition_row[field],
                            individual_row[field],
                            (
                                scenario.name,
                                method,
                                coalition_row["turn"],
                                field,
                            ),
                        )

    def test_coalition_runner_exports_partition_results(self):
        with TemporaryDirectory() as output:
            captured = StringIO()
            with redirect_stdout(captured):
                counts = run(Path(output))
            self.assertEqual(counts["partitions"], 5)
            self.assertEqual(counts["runs"], 162)
            self.assertEqual(counts["ten_farmer_runs"], 2)
            self.assertEqual(counts["five_farmer_partitions"], 52)
            self.assertEqual(counts["five_farmer_runs"], 105)
            self.assertEqual(
                counts["weekly_farmer_rows"],
                2 * 5 * 5 * 21 * 3 + 2 * 21 * 10 + 21 * 5 * 105,
            )
            self.assertEqual(len(list(Path(output).glob("*.csv"))), 2)
            output_text = captured.getvalue()
            self.assertIn("Shapley vs MCU cost allocation", output_text)
            self.assertLess(
                output_text.index("shapley"),
                output_text.index("mcu"),
            )
            self.assertIn("\n\nscarce", output_text)
            self.assertGreater(
                output_text.index("Additional ablation: 10-farmer"),
                output_text.index("pump_cap_15mm"),
            )
            self.assertGreater(
                output_text.index("Additional ablation: five farmers"),
                output_text.index("Additional ablation: 10-farmer"),
            )
            self.assertIn(
                "Deltas are relative to the five-farmer individual-Karma reference.",
                output_text,
            )
            self.assertIn(
                "Karma conservation check across all five-farmer partitions",
                output_text,
            )
            self.assertIn("Max |deviation|", output_text)
            with (Path(output) / "coalition_results.csv").open(
                newline="",
                encoding="utf-8",
            ) as file:
                summaries = list(csv.DictReader(file))
            self.assertEqual(
                [
                    (row["scenario"], row["cost_method"], row["farmer_count"])
                    for row in summaries[-107:-105]
                ],
                [
                    ("baseline_10_farm", "shapley", "10"),
                    ("baseline_10_farm", "mcu", "10"),
                ],
            )
            five_farmer_rows = summaries[-105:]
            self.assertEqual(five_farmer_rows[0]["arrangement"], "individual_karma")
            shapley_rows = five_farmer_rows[1:53]
            mcu_rows = five_farmer_rows[53:]
            self.assertEqual(len(shapley_rows), 52)
            self.assertEqual(len(mcu_rows), 52)
            self.assertEqual(
                {row["arrangement"] for row in shapley_rows},
                {row["arrangement"] for row in mcu_rows},
            )
            self.assertTrue(
                all(
                    row["comparison_reference"] == "individual_karma"
                    for row in five_farmer_rows
                )
            )
            for row in five_farmer_rows[1:]:
                starting_total = float(row["karma_before_total_credits"])
                ending_total = float(row["karma_after_total_credits"])
                deviation = float(
                    row["karma_conservation_deviation_credits"]
                )
                self.assertEqual(row["karma_conserved"], "True")
                self.assertAlmostEqual(
                    starting_total,
                    INITIAL_KARMA * 5,
                )
                self.assertLessEqual(abs(ending_total - starting_total), 1e-7)
                self.assertLessEqual(abs(deviation), 1e-7)
            self.assertNotEqual(five_farmer_rows[-1]["farmer_5_yield"], "")


if __name__ == "__main__":
    unittest.main()
