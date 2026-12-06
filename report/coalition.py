"""Seasonal coalition bidding with Shapley and MCU cost-share comparisons."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from .simulation import (
    BASELINE_SOIL_LIMITS,
    FARM_AREAS_ACRES,
    INITIAL_MOISTURE,
    Scenario,
    all_partitions,
    reported_scenarios,
    simulate,
    validate_run,
)


SCENARIOS = tuple(
    scenario
    for scenario in reported_scenarios()
    if scenario.name != "verified_need"
)

FIVE_FARMER_COUNT = 5
TEN_FARMER_COUNT = 10


def _partition_label(partition: tuple[tuple[int, ...], ...]) -> str:
    return "|".join(
        "+".join(str(farmer + 1) for farmer in coalition)
        for coalition in partition
    )


def _karma_conservation(result) -> dict[str, float | bool]:
    starting_rows = [
        row for row in result.weekly_rows
        if int(row["turn"]) == 1
    ]
    if not starting_rows:
        raise AssertionError("Karma conservation requires a starting record")
    final_turn = max(int(row["turn"]) for row in result.weekly_rows)
    ending_rows = [
        row for row in result.weekly_rows
        if int(row["turn"]) == final_turn
    ]
    if not ending_rows:
        raise AssertionError("Karma conservation requires a final record")
    starting_total = sum(float(row["karma_before"]) for row in starting_rows)
    ending_total = sum(float(row["karma_balance"]) for row in ending_rows)
    deviation = ending_total - starting_total
    return {
        "karma_before_total_credits": starting_total,
        "karma_after_total_credits": ending_total,
        "karma_conservation_deviation_credits": deviation,
        "karma_conserved": abs(deviation) <= 1e-7,
    }


def _cyclic_farm_profile(farmer_count: int) -> tuple[tuple[float, ...], tuple[float, ...]]:
    return (
        tuple(
            FARM_AREAS_ACRES[index % len(FARM_AREAS_ACRES)]
            for index in range(farmer_count)
        ),
        tuple(
            INITIAL_MOISTURE[index % len(INITIAL_MOISTURE)]
            for index in range(farmer_count)
        ),
    )


def _baseline_scenario(name: str, farmer_count: int) -> Scenario:
    baseline = next(scenario for scenario in SCENARIOS if scenario.name == "baseline")
    return Scenario(
        name,
        canal_supply_mm_week=baseline.canal_supply_mm_week,
        pump_cap_mm_week=baseline.pump_cap_mm_week,
        soil_limits=(BASELINE_SOIL_LIMITS[0],) * farmer_count,
        redistribution=baseline.redistribution,
    )


def _summary_row(
    result,
    arrangement: str,
    cost_method: str,
    reference=None,
) -> dict:
    row = {
        "scenario": result.scenario,
        "farmer_count": len(result.farm_yields),
        "cost_method": cost_method,
        "arrangement": arrangement,
        "mean_yield": result.mean_yield,
        "minimum_yield": result.minimum_yield,
        "welfare_su": result.welfare,
        "social_cost_su": result.social_cost,
        "groundwater_m3": result.groundwater_m3,
        "karma_cost_credits": result.karma_payments_credits,
        **{
            f"farmer_{farmer}_yield": result.farm_yields[farmer - 1]
            for farmer in range(1, len(result.farm_yields) + 1)
        },
    }
    if reference is not None:
        row["comparison_reference"] = "individual_karma"
        row.update({
            "delta_mean_yield_pp": (
                result.mean_yield - reference.mean_yield
            ) * 100.0,
            "delta_minimum_yield_pp": (
                result.minimum_yield - reference.minimum_yield
            ) * 100.0,
            "delta_welfare_su": result.welfare - reference.welfare,
            "delta_social_cost_su": result.social_cost - reference.social_cost,
            "delta_groundwater_m3": (
                result.groundwater_m3 - reference.groundwater_m3
            ),
            "delta_karma_cost_credits": (
                result.karma_payments_credits
                - reference.karma_payments_credits
            ),
            **{
                f"farmer_{farmer}_yield_delta_pp": (
                    result.farm_yields[farmer - 1]
                    - reference.farm_yields[farmer - 1]
                ) * 100.0
                for farmer in range(1, len(result.farm_yields) + 1)
            },
        })
    return row


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as file:
        fieldnames = list(dict.fromkeys(
            key for row in rows for key in row
        ))
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def run(output_dir: Path) -> dict[str, int]:
    partitions = all_partitions(tuple(range(len(FARM_AREAS_ACRES))))
    summaries = []
    weekly_rows = []
    for scenario in SCENARIOS:
        individual = simulate(scenario, "karma")
        validate_run(individual)
        summaries.append(
            _summary_row(individual, "individual_karma", "individual")
        )

        for cost_method in ("shapley", "mcu"):
            for partition in partitions:
                result = simulate(
                    scenario,
                    "coalition_karma",
                    coalition_partition=partition,
                    coalition_cost_method=cost_method,
                )
                validate_run(result)
                label = _partition_label(partition)
                summaries.append(
                    _summary_row(result, label, cost_method)
                )
                weekly_rows.extend(
                    {
                        "partition": label,
                        "farmer_count": len(result.farm_yields),
                        **row,
                    }
                    for row in result.weekly_rows
                )

    ten_farm_areas, ten_farm_initial_moisture = _cyclic_farm_profile(
        TEN_FARMER_COUNT
    )
    ten_farm_scenario = _baseline_scenario(
        "baseline_10_farm",
        TEN_FARMER_COUNT,
    )
    ten_farm_partition = (tuple(range(TEN_FARMER_COUNT)),)
    ten_farm_label = _partition_label(ten_farm_partition)
    for cost_method in ("shapley", "mcu"):
        result = simulate(
            ten_farm_scenario,
            "coalition_karma",
            coalition_partition=ten_farm_partition,
            coalition_cost_method=cost_method,
            farm_areas_acres=ten_farm_areas,
            initial_moisture=ten_farm_initial_moisture,
        )
        validate_run(result)
        summaries.append(
            _summary_row(result, ten_farm_label, cost_method)
        )
        weekly_rows.extend(
            {
                "partition": ten_farm_label,
                "farmer_count": TEN_FARMER_COUNT,
                **row,
            }
            for row in result.weekly_rows
        )

    five_farm_areas, five_farm_initial_moisture = _cyclic_farm_profile(
        FIVE_FARMER_COUNT
    )
    five_farm_scenario = _baseline_scenario(
        "baseline_5_farm",
        FIVE_FARMER_COUNT,
    )
    individual = simulate(
        five_farm_scenario,
        "karma",
        farm_areas_acres=five_farm_areas,
        initial_moisture=five_farm_initial_moisture,
    )
    validate_run(individual)
    five_farmer_start = len(summaries)
    summaries.append(
        _summary_row(
            individual,
            "individual_karma",
            "individual",
            reference=individual,
        )
    )
    weekly_rows.extend(
        {
            "partition": "individual_karma",
            "farmer_count": FIVE_FARMER_COUNT,
            "comparison_reference": "individual_karma",
            "cost_allocation_method": "individual",
            **row,
        }
        for row in individual.weekly_rows
    )

    five_partitions = all_partitions(tuple(range(FIVE_FARMER_COUNT)))
    conservation_by_method = {"shapley": [], "mcu": []}
    for cost_method in ("shapley", "mcu"):
        for partition in five_partitions:
            result = simulate(
                five_farm_scenario,
                "coalition_karma",
                coalition_partition=partition,
                coalition_cost_method=cost_method,
                farm_areas_acres=five_farm_areas,
                initial_moisture=five_farm_initial_moisture,
            )
            validate_run(result)
            label = _partition_label(partition)
            summary_row = _summary_row(
                result,
                label,
                cost_method,
                reference=individual,
            )
            conservation = _karma_conservation(result)
            summary_row.update(conservation)
            summaries.append(summary_row)
            conservation_by_method[cost_method].append((label, conservation))
            weekly_rows.extend(
                {
                    "partition": label,
                    "farmer_count": FIVE_FARMER_COUNT,
                    "comparison_reference": "individual_karma",
                    **row,
                }
                for row in result.weekly_rows
            )

    output_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(output_dir / "coalition_results.csv", summaries)
    _write_csv(output_dir / "coalition_weekly_allocations.csv", weekly_rows)

    print("Coalition bidding: Shapley vs MCU cost allocation")
    print(
        f"Three-farmer results: {len(SCENARIOS)} scenarios; "
        f"{len(partitions)} partitions per method and scenario. "
        "Ten- and five-farmer ablations appended."
    )
    header = (
        f"{'Scenario':<22} {'Method':<12} {'Arrangement':<18} "
        f"{'Mean yield':>12} {'Welfare SU':>12} "
        f"{'Social cost':>12} {'Karma spent':>12}"
    )
    print(header)
    previous_scenario = None
    for row in summaries[:five_farmer_start]:
        if row["farmer_count"] == TEN_FARMER_COUNT and previous_scenario != "baseline_10_farm":
            print("\nAdditional ablation: 10-farmer grand coalition (baseline only)")
            print(header)
            previous_scenario = None
        if (
            previous_scenario is not None
            and row["scenario"] != previous_scenario
        ):
            print()
        print(
            f"{row['scenario']:<22} {row['cost_method']:<12} "
            f"{row['arrangement']:<18} "
            f"{row['mean_yield'] * 100:12.2f} "
            f"{row['welfare_su']:12.2f} "
            f"{row['social_cost_su']:12.2f} "
            f"{row['karma_cost_credits']:12.2f}"
        )
        previous_scenario = row["scenario"]
    print(
        "\nAdditional ablation: five farmers; all coalition partitions "
        "(baseline only)"
    )
    print("Deltas are relative to the five-farmer individual-Karma reference.")
    print(
        f"{'Arrangement':<24} {'Method':<10} {'Mean yield d pp':>16} "
        f"{'Min yield d pp':>15} {'Welfare d SU':>14} "
        f"{'Social cost d':>14} {'Groundwater d':>15} {'Karma spent d':>14}"
    )
    previous_method = None
    for row in summaries[five_farmer_start:]:
        if previous_method is not None and row["cost_method"] != previous_method:
            print()
        print(
            f"{row['arrangement']:<24} {row['cost_method']:<10} "
            f"{row['delta_mean_yield_pp']:16.3f} "
            f"{row['delta_minimum_yield_pp']:15.3f} "
            f"{row['delta_welfare_su']:14.2f} "
            f"{row['delta_social_cost_su']:14.2f} "
            f"{row['delta_groundwater_m3']:15.2f} "
            f"{row['delta_karma_cost_credits']:14.2f}"
        )
        previous_method = row["cost_method"]
    print("\nKarma conservation check across all five-farmer partitions")
    print("Sum of turn-1 starting balances vs. sum of turn-21 ending balances.")
    print(
        f"{'Method':<10} {'Runs':>6} {'Karma before range':>31} "
        f"{'Karma after range':>31} {'Max |deviation|':>18} {'Status':>16}"
    )
    for cost_method in ("shapley", "mcu"):
        cases = conservation_by_method[cost_method]
        starting_totals = [
            float(metrics["karma_before_total_credits"])
            for _, metrics in cases
        ]
        ending_totals = [
            float(metrics["karma_after_total_credits"])
            for _, metrics in cases
        ]
        max_deviation = max(
            abs(float(metrics["karma_conservation_deviation_credits"]))
            for _, metrics in cases
        )
        status = (
            "Conserved"
            if all(bool(metrics["karma_conserved"]) for _, metrics in cases)
            else "NOT CONSERVED"
        )
        print(
            f"{cost_method:<10} {len(cases):6d} "
            f"{min(starting_totals):12.6f}..{max(starting_totals):12.6f} "
            f"{min(ending_totals):12.6f}..{max(ending_totals):12.6f} "
            f"{max_deviation:18.3e} {status:>16}"
        )
    print(f"\nCSV outputs written to {output_dir.resolve()}")
    return {
        "scenarios": len(SCENARIOS),
        "partitions": len(partitions),
        "runs": len(summaries),
        "weekly_farmer_rows": len(weekly_rows),
        "ten_farmer_runs": 2,
        "five_farmer_partitions": len(five_partitions),
        "five_farmer_runs": 1 + 2 * len(five_partitions),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare Shapley and MCU coalition Karma cost shares"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).parent / "coalition_outputs",
        help="directory for coalition CSV outputs",
    )
    args = parser.parse_args()
    run(args.output_dir)


if __name__ == "__main__":
    main()
