"""One-week karma-game enumeration described in the project report."""

from __future__ import annotations

from itertools import product

from .simulation import (
    ACRE_MM_M3,
    APPLICATION_EFFICIENCY,
    KARMA_LOT_M3,
    PUMPING_PRICE,
    POTENTIAL_SEASONAL_ET_MM,
    UNSTRESSED_VALUE_PER_ACRE,
    YIELD_RESPONSE_FACTOR,
    allocate_karma,
)


DEMAND_M3 = (1151.0, 2236.0, 4161.0)
BALANCES = (34.46, 24.39, 1.15)
AREAS = (5.0, 10.0, 15.0)
SUPPLY_M3 = 971.25
BID_GRID = (0.0, 0.25, 0.50, 0.75, 1.00)
CONTINUATION_VALUES = (2.0, 10.0, 50.0)

DEPLETION_MM = tuple(
    demand * APPLICATION_EFFICIENCY / (area * ACRE_MM_M3)
    for demand, area in zip(DEMAND_M3, AREAS)
)
URGENCIES = tuple(min(1.0, depletion / 150.0) for depletion in DEPLETION_MM)
PUMP_CAPS_M3 = tuple(5.0 * area * ACRE_MM_M3 for area in AREAS)
GAMMA = (
    APPLICATION_EFFICIENCY
    * YIELD_RESPONSE_FACTOR
    * UNSTRESSED_VALUE_PER_ACRE
    / (POTENTIAL_SEASONAL_ET_MM * ACRE_MM_M3)
)
HIGH_SEGMENTS = tuple(
    max(0.0, demand - pump_cap)
    for demand, pump_cap in zip(DEMAND_M3, PUMP_CAPS_M3)
)
HIGH_VALUES = tuple(max(GAMMA * value, PUMPING_PRICE) for value in URGENCIES)


def _value(farmer: int, amount: float) -> float:
    high = min(amount, HIGH_SEGMENTS[farmer])
    return (
        high * HIGH_VALUES[farmer]
        + max(0.0, amount - high) * PUMPING_PRICE
    )


def settle(bids: tuple[float, ...]) -> tuple[list[float], list[float], list[float]]:
    allocation, payments = allocate_karma(
        list(DEMAND_M3), list(BALANCES), list(bids), SUPPLY_M3
    )
    rewards = [sum(payments) / len(payments)] * len(payments)
    return allocation, payments, rewards


def payoffs(bids: tuple[float, ...], continuation_value: float) -> tuple[float, ...]:
    allocation, payments, rewards = settle(bids)
    return tuple(
        _value(i, allocation[i])
        + continuation_value * (rewards[i] - payments[i])
        for i in range(3)
    )


def enumerate_game() -> tuple[list[dict[str, float | int | str]], list[dict[str, float | int | str]]]:
    """Return payoff rows and summary rows for all 125 grid profiles."""
    profiles = list(product(BID_GRID, repeat=3))
    payoff_rows: list[dict[str, float | int | str]] = []
    summary_rows: list[dict[str, float | int | str]] = []
    heuristic = URGENCIES

    for continuation_value in CONTINUATION_VALUES:
        profile_payoffs = {
            bids: payoffs(bids, continuation_value)
            for bids in profiles
        }
        equilibria = []
        for bids in profiles:
            current = profile_payoffs[bids]
            is_equilibrium = True
            for farmer in range(3):
                for alternative in BID_GRID:
                    deviation = list(bids)
                    deviation[farmer] = alternative
                    if profile_payoffs[tuple(deviation)][farmer] > current[farmer] + 1e-9:
                        is_equilibrium = False
                        break
                if not is_equilibrium:
                    break
            if is_equilibrium:
                equilibria.append(bids)
            allocation, payments, rewards = settle(bids)
            for farmer in range(3):
                payoff_rows.append({
                    "lambda": continuation_value,
                    "bid_1": bids[0],
                    "bid_2": bids[1],
                    "bid_3": bids[2],
                    "farm": farmer + 1,
                    "allocation_m3": allocation[farmer],
                    "payment_credits": payments[farmer],
                    "reward_credits": rewards[farmer],
                    "utility_su": current[farmer],
                    "pure_nash_equilibrium": int(bids in equilibria),
                })

        heuristic_profile = tuple(heuristic)
        base_utility = payoffs(heuristic_profile, continuation_value)
        gains = [0.0, 0.0, 0.0]
        for farmer in range(3):
            candidate_bids = set(BID_GRID)
            candidate_bids.add(heuristic[farmer])
            best = base_utility[farmer]
            for alternative in candidate_bids:
                deviation = list(heuristic_profile)
                deviation[farmer] = alternative
                best = max(
                    best,
                    payoffs(tuple(deviation), continuation_value)[farmer],
                )
            gains[farmer] = best - base_utility[farmer]

        summary_rows.append({
            "lambda": continuation_value,
            "pure_equilibria": len(equilibria),
            "best_gain_farm_1_su": gains[0],
            "best_gain_farm_2_su": gains[1],
            "best_gain_farm_3_su": gains[2],
            "heuristic_bid_1": heuristic[0],
            "heuristic_bid_2": heuristic[1],
            "heuristic_bid_3": heuristic[2],
        })
    return payoff_rows, summary_rows

