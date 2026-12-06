"""Run the report's wheat-only seasonal experiments and export their data."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from .equilibrium import enumerate_game
from .simulation import all_reported_runs


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _print_seasonal_table(rows: list[dict[str, float | int | str]]) -> None:
    print("Seasonal results (reconstructed weather; yields in percent)")
    print(
        f"{'Scenario':<22} {'Policy':<12} {'Pumped m3':>11} "
        f"{'Mean %':>9} {'Min %':>9} {'Welfare SU':>12} "
        f"{'Cost SU':>11} {'Auction SU':>12}"
    )
    print()
    previous_scenario = None
    for row in rows:
        if previous_scenario is not None and row["scenario"] != previous_scenario:
            print()
        print(
            f"{str(row['scenario']):<22} {str(row['policy']):<12} "
            f"{float(row['groundwater_m3']):11.2f} "
            f"{100 * float(row['mean_yield']):9.2f} "
            f"{100 * float(row['minimum_yield']):9.2f} "
            f"{float(row['welfare']):12.2f} "
            f"{float(row['social_cost']):11.2f} "
            f"{float(row['auction_payments']):12.2f}"
        )
        previous_scenario = row["scenario"]


def run(output_dir: Path | None = None) -> list[dict]:
    runs = all_reported_runs()
    summary = [
        {
            "scenario": result.scenario,
            "policy": result.policy,
            "mean_yield": result.mean_yield,
            "minimum_yield": result.minimum_yield,
            "welfare": result.welfare,
            "social_cost": result.social_cost,
            "groundwater_m3": result.groundwater_m3,
            "auction_payments": result.auction_payments,
            "karma_payments_credits": result.karma_payments_credits,
            "farm_1_yield": result.farm_yields[0],
            "farm_2_yield": result.farm_yields[1],
            "farm_3_yield": result.farm_yields[2],
        }
        for result in runs
    ]
    payoff_rows, equilibrium_rows = enumerate_game()

    _print_seasonal_table(summary)
    print("\nOne-week bid-game enumeration")
    print(
        f"{'Lambda':>8} {'Equilibria':>12} {'Farm 1 gain':>14} "
        f"{'Farm 2 gain':>14} {'Farm 3 gain':>14}"
    )
    for row in equilibrium_rows:
        print(
            f"{float(row['lambda']):8.2f} {int(row['pure_equilibria']):12d} "
            f"{float(row['best_gain_farm_1_su']):14.2f} "
            f"{float(row['best_gain_farm_2_su']):14.2f} "
            f"{float(row['best_gain_farm_3_su']):14.2f}"
        )

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        _write_csv(output_dir / "seasonal_summary.csv", summary)
        _write_csv(
            output_dir / "daily_farm_trajectories.csv",
            [row for result in runs for row in result.daily_rows],
        )
        _write_csv(
            output_dir / "weekly_allocations.csv",
            [row for result in runs for row in result.weekly_rows],
        )
        _write_csv(output_dir / "one_week_payoffs.csv", payoff_rows)
        _write_csv(output_dir / "one_week_equilibria.csv", equilibrium_rows)
        print(f"\nCSV outputs written to {output_dir.resolve()}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the report's wheat-only water-allocation experiments"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).parent / "outputs",
        help="directory for CSV outputs (default: report/outputs)",
    )
    parser.add_argument(
        "--no-csv",
        action="store_true",
        help="print results without writing CSV files",
    )
    args = parser.parse_args()
    run(None if args.no_csv else args.output_dir)


if __name__ == "__main__":
    main()

