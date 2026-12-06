"""Wheat-season irrigation simulation reconstructed from the project report."""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
from itertools import combinations


ACRE_MM_M3 = 4.046856
APPLICATION_EFFICIENCY = 0.75
DAYS_PER_SEASON = 147
TURNS_PER_SEASON = 21
TURN_INTERVAL_DAYS = 7
KARMA_LOT_M3 = 100.0
INITIAL_KARMA = 20.0
TOTAL_AVAILABLE_WATER_MM = 150.0
STRESS_DEPLETION_FRACTION = 0.55
YIELD_RESPONSE_FACTOR = 1.0
UNSTRESSED_VALUE_PER_ACRE = 1000.0
PUMPING_PRICE = 0.02
POTENTIAL_SEASONAL_ET_MM = 258.55
SEASONAL_RAIN_MM = 20.8
WEATHER_SEED = 2026

FARM_AREAS_ACRES = (5.0, 10.0, 15.0)
INITIAL_MOISTURE = (0.23, 0.19, 0.15)
BASELINE_SOIL_LIMITS = ((0.12, 0.27),) * 3
HETEROGENEOUS_SOIL_LIMITS = ((0.17, 0.32), (0.12, 0.27), (0.08, 0.20))


@dataclass(frozen=True)
class Scenario:
    name: str
    canal_supply_mm_week: float = 20.0
    pump_cap_mm_week: float = 5.0
    soil_limits: tuple[tuple[float, float], ...] = BASELINE_SOIL_LIMITS
    redistribution: str = "uniform"


@dataclass
class RunResult:
    scenario: str
    policy: str
    mean_yield: float
    minimum_yield: float
    welfare: float
    social_cost: float
    groundwater_m3: float
    auction_payments: float
    karma_payments_credits: float
    farm_yields: tuple[float, ...]
    daily_rows: list[dict[str, float | int | str]]
    weekly_rows: list[dict[str, float | int | str]]


def crop_coefficients(days: int = DAYS_PER_SEASON) -> list[float]:
    """Build a four-stage wheat Kc curve using FAO-56 stage proportions.

    FAO-56 gives indicative stage lengths of 25/35/65/40 days for small
    grains in Pakistan's arid region. They are scaled to the report's
    147-day synthetic season. The report's 1 m root depth is held constant.
    """
    source_stages = (25.0, 35.0, 65.0, 40.0)
    total = sum(source_stages)
    stage_ends = []
    elapsed = 0.0
    for stage in source_stages:
        elapsed += stage * days / total
        stage_ends.append(elapsed)

    kc_initial = 0.7
    kc_mid = 1.15
    kc_end = 0.4
    values = []
    for day in range(days):
        if day < stage_ends[0]:
            value = kc_initial
        elif day < stage_ends[0] + stage_ends[1] - stage_ends[0]:
            progress = (day - stage_ends[0]) / (stage_ends[1] - stage_ends[0])
            value = kc_initial + (kc_mid - kc_initial) * progress
        elif day < stage_ends[2]:
            value = kc_mid
        else:
            progress = (day - stage_ends[2]) / (days - stage_ends[2])
            value = kc_mid + (kc_end - kc_mid) * progress
        values.append(value)
    return values


def make_weather(seed: int = WEATHER_SEED) -> tuple[list[float], list[float]]:
    """Create deterministic synthetic rain and ETc matching the report totals.

    The PDF specifies the seed and seasonal totals, but not the daily weather
    vectors. Rainfall is therefore generated and normalized to the reported
    total. A constant reference ET0 is chosen so the FAO-56 Kc curve sums to
    the reported potential seasonal ET.
    """
    rng = random.Random(seed)
    raw_rain = [
        rng.expovariate(1.0) if rng.random() < 0.25 else 0.0
        for _ in range(DAYS_PER_SEASON)
    ]
    if not any(raw_rain):
        raw_rain[rng.randrange(DAYS_PER_SEASON)] = 1.0
    raw_total = sum(raw_rain)
    rainfall = [amount * SEASONAL_RAIN_MM / raw_total for amount in raw_rain]

    kc = crop_coefficients()
    eto = POTENTIAL_SEASONAL_ET_MM / sum(kc)
    etc = [coefficient * eto for coefficient in kc]
    return rainfall, etc


def water_demand_m3(area_acres: float, depletion_mm: float) -> float:
    """Gross refill demand in m3, including application losses."""
    return area_acres * ACRE_MM_M3 * max(0.0, depletion_mm) / APPLICATION_EFFICIENCY


def urgency(depletion_mm: float, available_water_mm: float = TOTAL_AVAILABLE_WATER_MM) -> float:
    return min(1.0, max(0.0, depletion_mm / available_water_mm))


def _allocate_by_value(
    demand: list[float],
    high_segments: list[float],
    high_values: list[float],
    supply: float,
) -> list[float]:
    segments: list[tuple[float, int, int, float]] = []
    for farmer, amount in enumerate(demand):
        high_amount = min(max(0.0, amount), max(0.0, high_segments[farmer]))
        low_amount = max(0.0, amount - high_amount)
        if high_amount:
            segments.append((high_values[farmer], farmer, 0, high_amount))
        if low_amount:
            segments.append((PUMPING_PRICE, farmer, 1, low_amount))
    segments.sort(key=lambda item: (-item[0], item[1], item[2]))

    allocations = [0.0] * len(demand)
    remaining = max(0.0, supply)
    for _, farmer, _, capacity in segments:
        if remaining <= 1e-10:
            break
        amount = min(capacity, remaining)
        allocations[farmer] += amount
        remaining -= amount
    return allocations


def _value_of_allocation(
    allocation: list[float],
    high_segments: list[float],
    high_values: list[float],
) -> float:
    total = 0.0
    for amount, high_amount, high_value in zip(allocation, high_segments, high_values):
        high_used = min(amount, high_amount)
        total += high_used * high_value
        total += max(0.0, amount - high_used) * PUMPING_PRICE
    return total


def allocate_vcg(
    demand: list[float],
    pump_caps: list[float],
    urgencies: list[float],
    supply: float,
) -> tuple[list[float], list[float]]:
    """Allocate by the report's piecewise values and compute pivot payments."""
    gamma = (
        APPLICATION_EFFICIENCY
        * YIELD_RESPONSE_FACTOR
        * UNSTRESSED_VALUE_PER_ACRE
        / (POTENTIAL_SEASONAL_ET_MM * ACRE_MM_M3)
    )
    high_segments = [
        max(0.0, amount - pump_cap)
        for amount, pump_cap in zip(demand, pump_caps)
    ]
    high_values = [max(gamma * item, PUMPING_PRICE) for item in urgencies]
    allocation = _allocate_by_value(demand, high_segments, high_values, supply)
    payments = [0.0] * len(demand)
    for excluded in range(len(demand)):
        without_farmer = _allocate_by_value(
            [amount if i != excluded else 0.0 for i, amount in enumerate(demand)],
            high_segments,
            high_values,
            supply,
        )
        others_without = sum(
            without_farmer[i] * high_values[i]
            if without_farmer[i] <= high_segments[i]
            else high_segments[i] * high_values[i]
            + (without_farmer[i] - high_segments[i]) * PUMPING_PRICE
            for i in range(len(demand))
            if i != excluded
        )
        others_with = sum(
            min(allocation[i], high_segments[i]) * high_values[i]
            + max(0.0, allocation[i] - high_segments[i]) * PUMPING_PRICE
            for i in range(len(demand))
            if i != excluded
        )
        payments[excluded] = max(0.0, others_without - others_with)
    return allocation, payments


def allocate_karma(
    demand: list[float],
    balances: list[float],
    bids: list[float],
    supply: float,
) -> tuple[list[float], list[float]]:
    """Allocate paid bid quotas first, then unmet demand at zero price."""
    order = sorted(range(len(demand)), key=lambda i: (-bids[i], i))
    quotas = [
        amount if bid <= 0.0 else min(amount, KARMA_LOT_M3 * balance / bid)
        for amount, balance, bid in zip(demand, balances, bids)
    ]
    paid = [0.0] * len(demand)
    remaining = max(0.0, supply)
    for farmer in order:
        if remaining <= 1e-10:
            break
        paid[farmer] = min(quotas[farmer], remaining)
        remaining -= paid[farmer]

    allocation = paid.copy()
    for farmer in order:
        if remaining <= 1e-10:
            break
        residual = max(0.0, demand[farmer] - allocation[farmer])
        extra = min(residual, remaining)
        allocation[farmer] += extra
        remaining -= extra

    payments = [
        bid * paid_amount / KARMA_LOT_M3
        for bid, paid_amount in zip(bids, paid)
    ]
    return allocation, payments


def canonical_partition(
    partition: tuple[tuple[int, ...], ...],
) -> tuple[tuple[int, ...], ...]:
    return tuple(
        sorted(
            (tuple(sorted(group)) for group in partition),
            key=lambda group: group[0],
        )
    )


def all_partitions(
    farmers: tuple[int, ...] = (1, 2, 3),
) -> list[tuple[tuple[int, ...], ...]]:
    """Enumerate all unique coalition structures for the supplied farmers."""
    if not farmers:
        return [()]
    first, *rest = farmers
    result = set()
    for partition in all_partitions(tuple(rest)):
        result.add(canonical_partition(((first,),) + partition))
        for index, group in enumerate(partition):
            expanded = (
                partition[:index]
                + (tuple(sorted((first,) + group)),)
                + partition[index + 1 :]
            )
            result.add(canonical_partition(expanded))
    return sorted(result)


def aggregate_coalition_bid(
    members: tuple[int, ...],
    demands: list[float],
    bids: list[float],
) -> float:
    """Aggregate member bid rates using demand as the weight."""
    if len(members) == 1:
        return bids[members[0]]
    total_demand = sum(demands[farmer] for farmer in members)
    if total_demand <= 0.0:
        return 0.0
    return sum(
        demands[farmer] * bids[farmer]
        for farmer in members
    ) / total_demand


def distribute_coalition_water(
    members: tuple[int, ...],
    water: float,
    demands: list[float],
    bids: list[float],
) -> dict[int, float]:
    """Split coalition water by d_i*b_i, re-sharing any demand-capped excess."""
    allocations = {farmer: 0.0 for farmer in members}
    if len(members) == 1:
        farmer = members[0]
        allocations[farmer] = min(
            max(0.0, water),
            max(0.0, demands[farmer]),
        )
        return allocations
    remaining = min(
        max(0.0, water),
        sum(max(0.0, demands[farmer]) for farmer in members),
    )
    active = [
        farmer for farmer in members
        if demands[farmer] > 0.0
    ]
    while active and remaining > 1e-10:
        weights = {
            farmer: max(0.0, demands[farmer] * bids[farmer])
            for farmer in active
        }
        if sum(weights.values()) <= 1e-10:
            weights = {
                farmer: max(0.0, demands[farmer])
                for farmer in active
            }
        total_weight = sum(weights.values())
        proposed = {
            farmer: remaining * weights[farmer] / total_weight
            for farmer in active
        }
        capped = [
            farmer for farmer in active
            if proposed[farmer]
            >= demands[farmer] - allocations[farmer] - 1e-10
        ]
        if not capped:
            for farmer in active:
                allocations[farmer] += proposed[farmer]
            remaining = 0.0
            break
        for farmer in capped:
            amount = max(0.0, demands[farmer] - allocations[farmer])
            allocations[farmer] += amount
            remaining -= amount
        active = [farmer for farmer in active if farmer not in capped]
    return allocations


def _allocate_partition(
    partition: tuple[tuple[int, ...], ...],
    demands: list[float],
    balances: list[float],
    bids: list[float],
    supply: float,
) -> list[dict]:
    canonical = canonical_partition(partition)
    group_demands = [
        sum(demands[farmer] for farmer in group)
        for group in canonical
    ]
    group_balances = [
        max(0.0, sum(balances[farmer] for farmer in group))
        for group in canonical
    ]
    group_bids = [
        aggregate_coalition_bid(group, demands, bids)
        for group in canonical
    ]
    water, payments = allocate_karma(
        group_demands, group_balances, group_bids, supply
    )
    return [
        {
            "members": group,
            "demand": group_demands[index],
            "balance": group_balances[index],
            "bid": group_bids[index],
            "water": water[index],
            "payment": payments[index],
            "farmer_water": distribute_coalition_water(
                group, water[index], demands, bids
            ),
        }
        for index, group in enumerate(canonical)
    ]


def _partition_with_subset(
    partition: tuple[tuple[int, ...], ...],
    coalition: tuple[int, ...],
    subset: tuple[int, ...],
) -> tuple[tuple[int, ...], ...]:
    remaining_members = tuple(
        (farmer,) for farmer in coalition if farmer not in subset
    )
    groups = tuple(group for group in partition if group != coalition)
    if subset:
        groups += (subset,)
    return canonical_partition(groups + remaining_members)


def coalition_cost_game(
    partition: tuple[tuple[int, ...], ...],
    coalition: tuple[int, ...],
    demands: list[float],
    balances: list[float],
    bids: list[float],
    supply: float,
) -> tuple[float, dict[tuple[int, ...], float]]:
    """Return each subset's payment with the other coalitions held fixed."""
    coalition = tuple(sorted(coalition))
    canonical = canonical_partition(partition)
    actual = _allocate_partition(canonical, demands, balances, bids, supply)
    actual_payment = next(
        row["payment"] for row in actual
        if row["members"] == coalition
    )
    costs = {(): 0.0}
    for size in range(1, len(coalition) + 1):
        for subset in combinations(coalition, size):
            if subset == coalition:
                costs[subset] = actual_payment
                continue
            candidate_partition = _partition_with_subset(
                canonical, coalition, subset
            )
            outcome = _allocate_partition(
                candidate_partition, demands, balances, bids, supply
            )
            costs[subset] = next(
                row["payment"] for row in outcome
                if row["members"] == subset
            )

    return actual_payment, costs


def shapley_cost_shares(
    coalition: tuple[int, ...],
    costs: dict[tuple[int, ...], float],
) -> dict[int, float]:
    """Allocate a coalition's payment by Shapley marginal cost."""
    shares = {}
    member_count = len(coalition)
    factorial_count = math.factorial(member_count)
    for farmer in coalition:
        others = tuple(member for member in coalition if member != farmer)
        share = 0.0
        for size in range(member_count):
            for subset in combinations(others, size):
                joined = tuple(sorted(subset + (farmer,)))
                weight = (
                    math.factorial(size)
                    * math.factorial(member_count - size - 1)
                    / factorial_count
                )
                share += weight * (costs[joined] - costs[subset])
        shares[farmer] = share
    return shares


def cap_mcu_cost_shares(
    coalition: tuple[int, ...],
    raw_shares: dict[int, float],
    balances: list[float],
    actual_payment: float,
) -> dict[int, float]:
    """Cap MCU charges at balances and reassign the remaining pooled cost."""
    if len(coalition) == 1:
        farmer = coalition[0]
        if actual_payment > balances[farmer] + 1e-7:
            raise AssertionError("MCU cost exceeds individual spendable Karma")
        return {farmer: actual_payment}
    shares = {farmer: 0.0 for farmer in coalition}
    remaining = max(0.0, actual_payment)
    active = [
        farmer for farmer in coalition
        if balances[farmer] > 1e-10
    ]
    while active and remaining > 1e-10:
        weights = {
            farmer: max(0.0, raw_shares[farmer])
            for farmer in active
        }
        if sum(weights.values()) <= 1e-10:
            weights = {
                farmer: max(0.0, balances[farmer] - shares[farmer])
                for farmer in active
            }
        total_weight = sum(weights.values())
        proposed = {
            farmer: remaining * weights[farmer] / total_weight
            for farmer in active
        }
        capped = [
            farmer for farmer in active
            if proposed[farmer]
            >= balances[farmer] - shares[farmer] - 1e-10
        ]
        if not capped:
            for farmer in active:
                shares[farmer] += proposed[farmer]
            remaining = 0.0
            break
        for farmer in capped:
            capacity = max(0.0, balances[farmer] - shares[farmer])
            shares[farmer] += capacity
            remaining -= capacity
        active = [farmer for farmer in active if farmer not in capped]
    if remaining > 1e-7:
        raise AssertionError("MCU cost exceeds pooled spendable Karma")
    return shares


def allocate_coalition_karma(
    partition: tuple[tuple[int, ...], ...],
    demands: list[float],
    balances: list[float],
    bids: list[float],
    supply: float,
    cost_method: str = "shapley",
) -> tuple[list[float], list[float], list[dict]]:
    """Allocate coalition water and attribute its Karma cost."""
    if cost_method not in {"shapley", "mcu"}:
        raise ValueError("cost_method must be shapley or mcu")
    canonical = canonical_partition(partition)
    expected_farmers = list(range(len(demands)))
    if sorted(farmer for group in canonical for farmer in group) != expected_farmers:
        raise ValueError("partition must contain each farmer exactly once")
    if not (len(demands) == len(balances) == len(bids)):
        raise ValueError("demands, balances, and bids must have equal lengths")

    groups = _allocate_partition(canonical, demands, balances, bids, supply)
    allocations = [0.0] * len(demands)
    cost_shares = [0.0] * len(demands)
    for group in groups:
        allocations_by_farmer = group["farmer_water"]
        for farmer, amount in allocations_by_farmer.items():
            allocations[farmer] = amount
        actual_payment, cost_game = coalition_cost_game(
            canonical,
            group["members"],
            demands,
            balances,
            bids,
            supply,
        )
        if not math.isclose(
            actual_payment,
            group["payment"],
            abs_tol=1e-7,
        ):
            raise AssertionError("cost game differs from actual coalition payment")
        if cost_method == "shapley":
            raw_shares = shapley_cost_shares(group["members"], cost_game)
            shares = raw_shares.copy()
        else:
            members = group["members"]
            raw_shares = {
                farmer: actual_payment
                - cost_game[
                    tuple(member for member in members if member != farmer)
                ]
                for farmer in members
            }
            shares = cap_mcu_cost_shares(
                members,
                raw_shares,
                balances,
                actual_payment,
            )
        if not math.isclose(sum(shares.values()), actual_payment, abs_tol=1e-7):
            raise AssertionError("cost shares do not sum to coalition payment")
        for farmer, amount in shares.items():
            cost_shares[farmer] = amount
        group["raw_cost_shares"] = raw_shares
        group["cost_shares"] = shares
        group["cost_game"] = cost_game
        group["cost_allocation_method"] = cost_method
    return allocations, cost_shares, groups


def redistribute(
    balances: list[float],
    payments: list[float],
    needs: list[float],
    mode: str,
    clamp_balances: bool = True,
) -> list[float]:
    pool = sum(payments)
    if mode == "uniform":
        rewards = [pool / len(balances)] * len(balances)
    elif mode == "verified_need":
        total_need = sum(needs)
        if total_need > 0.0:
            rewards = [pool * need / total_need for need in needs]
        else:
            rewards = [pool / len(balances)] * len(balances)
    else:
        raise ValueError(f"Unknown redistribution mode: {mode}")
    updated = [
        balance - payment + reward
        for balance, payment, reward in zip(balances, payments, rewards)
    ]
    return [max(0.0, balance) for balance in updated] if clamp_balances else updated


def _validate_scenario(
    scenario: Scenario,
    farm_count: int,
    initial_moisture: tuple[float, ...],
) -> None:
    if scenario.canal_supply_mm_week < 0 or scenario.pump_cap_mm_week < 0:
        raise ValueError("supply and pumping cap must be non-negative")
    if len(scenario.soil_limits) != farm_count:
        raise ValueError("one soil-limit pair is required per farm")
    if len(initial_moisture) != farm_count:
        raise ValueError("one initial soil-moisture value is required per farm")
    for (wilting, field_capacity), initial in zip(
        scenario.soil_limits,
        initial_moisture,
    ):
        if not 0.0 < wilting < initial < field_capacity < 1.0:
            raise ValueError("soil limits must bracket initial moisture")
    if scenario.redistribution not in {"uniform", "verified_need"}:
        raise ValueError("redistribution must be uniform or verified_need")


def simulate(
    scenario: Scenario,
    policy: str,
    coalition_partition: tuple[tuple[int, ...], ...] | None = None,
    coalition_cost_method: str = "shapley",
    farm_areas_acres: tuple[float, ...] = FARM_AREAS_ACRES,
    initial_moisture: tuple[float, ...] = INITIAL_MOISTURE,
) -> RunResult:
    """Run one policy/scenario for 147 daily steps and 21 weekly turns."""
    if not farm_areas_acres or any(area <= 0.0 for area in farm_areas_acres):
        raise ValueError("farm areas must be positive and non-empty")
    areas = list(farm_areas_acres)
    _validate_scenario(scenario, len(areas), initial_moisture)
    if policy not in {"warabandi", "vcg", "karma", "coalition_karma"}:
        raise ValueError(
            "policy must be warabandi, vcg, karma, or coalition_karma"
        )
    if policy == "coalition_karma":
        if coalition_cost_method not in {"shapley", "mcu"}:
            raise ValueError("coalition_cost_method must be shapley or mcu")
        if coalition_partition is None:
            raise ValueError("coalition_karma requires a coalition partition")
        coalition_partition = canonical_partition(coalition_partition)
        if sorted(
            farmer
            for group in coalition_partition
            for farmer in group
        ) != list(range(len(areas))):
            raise ValueError("partition must contain each farmer exactly once")
    elif coalition_partition is not None:
        raise ValueError("coalition_partition is only valid for coalition_karma")
    elif coalition_cost_method != "shapley":
        raise ValueError(
            "coalition_cost_method is only valid for coalition_karma"
        )

    rainfall, etc = make_weather()
    soil_limits = list(scenario.soil_limits)
    depletions = [
        (field_capacity - initial) * 1000.0
        for (_, field_capacity), initial in zip(soil_limits, initial_moisture)
    ]
    available = [
        (field_capacity - wilting) * 1000.0
        for wilting, field_capacity in soil_limits
    ]
    stress_limits = [STRESS_DEPLETION_FRACTION * item for item in available]
    pump_caps = [
        scenario.pump_cap_mm_week * area * ACRE_MM_M3
        for area in areas
    ]
    balances = [INITIAL_KARMA] * len(areas)
    seasonal_et = [0.0] * len(areas)
    seasonal_potential_et = [0.0] * len(areas)
    groundwater_total = 0.0
    auction_total = 0.0
    karma_payment_total = 0.0
    daily_rows: list[dict[str, float | int | str]] = []
    weekly_rows: list[dict[str, float | int | str]] = []

    turn_supply = (
        scenario.canal_supply_mm_week
        * sum(areas)
        * ACRE_MM_M3
    )
    for day in range(DAYS_PER_SEASON):
        allocated = [0.0] * len(areas)
        payments = [0.0] * len(areas)
        rewards = [0.0] * len(areas)
        pumped = [0.0] * len(areas)
        demand = [0.0] * len(areas)
        bid_rates = [0.0] * len(areas)
        balances_before = balances.copy()
        coalition_details_by_farmer = {}
        turn = day % TURN_INTERVAL_DAYS == 0

        if turn:
            demand = [
                water_demand_m3(area, depletion)
                for area, depletion in zip(areas, depletions)
            ]
            urgency_values = [
                urgency(depletion, water)
                for depletion, water in zip(depletions, available)
            ]
            if policy == "karma":
                bid_rates = urgency_values.copy()
            elif policy == "coalition_karma":
                bid_rates = urgency_values.copy()
            if policy == "warabandi":
                total_area = sum(areas)
                allocated = [
                    turn_supply * area / total_area
                    for area in areas
                ]
            elif policy == "vcg":
                allocated, payments = allocate_vcg(
                    demand, pump_caps, urgency_values, turn_supply
                )
            elif policy == "coalition_karma":
                if coalition_partition is None:
                    raise AssertionError(
                        "coalition partition is missing during allocation"
                    )
                allocated, payments, coalition_groups = allocate_coalition_karma(
                    coalition_partition,
                    demand,
                    balances,
                    urgency_values,
                    turn_supply,
                    coalition_cost_method,
                )
                for group in coalition_groups:
                    for farmer in group["members"]:
                        coalition_details_by_farmer[farmer] = group
            else:
                allocated, payments = allocate_karma(
                    demand, balances, urgency_values, turn_supply
                )

            pumped = [
                min(cap, max(0.0, need - surface))
                for cap, need, surface in zip(pump_caps, demand, allocated)
            ]
            if policy == "vcg":
                auction_total += sum(payments)
            elif policy in {"karma", "coalition_karma"}:
                karma_payment_total += sum(payments)
            groundwater_total += sum(pumped)

            if policy in {"karma", "coalition_karma"}:
                needs = [
                    max(0.0, need - surface - ground)
                    for need, surface, ground in zip(demand, allocated, pumped)
                ]
                balances_after_cost = [
                    balance - payment
                    for balance, payment in zip(balances, payments)
                ]
                balances = redistribute(
                    balances,
                    payments,
                    needs,
                    scenario.redistribution,
                    clamp_balances=policy != "coalition_karma",
                )
                rewards = [
                    balance - after_cost
                    for balance, after_cost in zip(balances, balances_after_cost)
                ]

        daily_rain = rainfall[day]
        for farm in range(len(areas)):
            irrigation_gross_mm = (
                allocated[farm] + pumped[farm]
            ) / (areas[farm] * ACRE_MM_M3)
            net_irrigation_mm = APPLICATION_EFFICIENCY * irrigation_gross_mm
            effective_rain_mm = 0.8 * daily_rain
            runoff_mm = daily_rain - effective_rain_mm
            water_input_mm = net_irrigation_mm + effective_rain_mm
            depletion_before_et = max(0.0, depletions[farm] - water_input_mm)
            deep_percolation_mm = max(0.0, water_input_mm - depletions[farm])
            stress = (
                1.0
                if depletions[farm] <= stress_limits[farm]
                else max(
                    0.0,
                    min(
                        1.0,
                        (available[farm] - depletions[farm])
                        / (available[farm] - stress_limits[farm]),
                    ),
                )
            )
            actual_et = min(
                stress * etc[day],
                max(0.0, available[farm] - depletion_before_et),
            )
            depletions[farm] = min(
                available[farm],
                depletion_before_et + actual_et,
            )
            seasonal_et[farm] += actual_et
            seasonal_potential_et[farm] += etc[day]

            daily_rows.append({
                "scenario": scenario.name,
                "policy": policy,
                "day": day,
                "farm": farm + 1,
                "depletion_mm": depletions[farm],
                "soil_moisture": soil_limits[farm][1] - depletions[farm] / 1000.0,
                "rain_mm": daily_rain,
                "effective_rain_mm": effective_rain_mm,
                "runoff_mm": runoff_mm,
                "canal_m3": allocated[farm],
                "groundwater_m3": pumped[farm],
                "irrigation_loss_mm": irrigation_gross_mm - net_irrigation_mm,
                "deep_percolation_mm": deep_percolation_mm,
                "etc_mm": etc[day],
                "eta_mm": actual_et,
                "stress_coefficient": stress,
                "karma_balance": balances[farm],
            })

        if turn:
            for farm in range(len(areas)):
                row = {
                    "scenario": scenario.name,
                    "policy": policy,
                    "turn": day // TURN_INTERVAL_DAYS + 1,
                    "day": day,
                    "farm": farm + 1,
                    "demand_m3": demand[farm],
                    "canal_m3": allocated[farm],
                    "groundwater_m3": pumped[farm],
                    "unmet_m3": max(
                        0.0, demand[farm] - allocated[farm] - pumped[farm]
                    ),
                    "canal_supply_m3": turn_supply,
                    "pump_cap_m3": pump_caps[farm],
                    "bid_rate": bid_rates[farm],
                    "karma_before": balances_before[farm],
                    "auction_payment_su": payments[farm] if policy == "vcg" else 0.0,
                    "karma_payment_credits": (
                        payments[farm]
                        if policy in {"karma", "coalition_karma"}
                        else 0.0
                    ),
                    "karma_reward_credits": rewards[farm],
                    "karma_balance": balances[farm],
                }
                if policy == "coalition_karma":
                    group = coalition_details_by_farmer[farm]
                    row.update({
                        "coalition": "+".join(
                            str(member + 1) for member in group["members"]
                        ),
                        "coalition_bid_rate": group["bid"],
                        "coalition_demand_m3": group["demand"],
                        "coalition_karma_before": group["balance"],
                        "coalition_water_m3": group["water"],
                        "coalition_payment_credits": group["payment"],
                        "cost_allocation_method": group[
                            "cost_allocation_method"
                        ],
                        "raw_cost_share_credits": group[
                            "raw_cost_shares"
                        ][farm],
                        "allocated_cost_share_credits": payments[farm],
                        "coalition_karma_after": sum(
                            balances[member] for member in group["members"]
                        ),
                    })
                weekly_rows.append(row)

    farm_yields = tuple(
        max(
            0.0,
            1.0
            - YIELD_RESPONSE_FACTOR
            * (
                1.0 - seasonal_et[i] / seasonal_potential_et[i]
            ),
        )
        for i in range(len(areas))
    )
    weighted_yield = sum(
        area * farm_yield for area, farm_yield in zip(areas, farm_yields)
    ) / sum(areas)
    welfare = sum(
        UNSTRESSED_VALUE_PER_ACRE * area * farm_yield
        for area, farm_yield in zip(areas, farm_yields)
    ) - PUMPING_PRICE * groundwater_total
    return RunResult(
        scenario=scenario.name,
        policy=policy,
        mean_yield=weighted_yield,
        minimum_yield=min(farm_yields),
        welfare=welfare,
        social_cost=UNSTRESSED_VALUE_PER_ACRE * sum(areas) - welfare,
        groundwater_m3=groundwater_total,
        auction_payments=auction_total,
        karma_payments_credits=karma_payment_total,
        farm_yields=farm_yields,
        daily_rows=daily_rows,
        weekly_rows=weekly_rows,
    )


def validate_run(result: RunResult, initial_karma: float = INITIAL_KARMA) -> None:
    """Check canal, pumping, and conservation invariants in one simulation."""
    if len(result.weekly_rows) != TURNS_PER_SEASON * len(result.farm_yields):
        raise AssertionError("unexpected number of weekly allocation records")
    balances_by_turn: dict[int, list[float]] = {}
    rows_by_turn: dict[int, list[dict[str, float | int | str]]] = {}
    for row in result.weekly_rows:
        turn = int(row["turn"])
        rows_by_turn.setdefault(turn, []).append(row)
        ground = float(row["groundwater_m3"])
        pump_cap = float(row["pump_cap_m3"])
        demand = float(row["demand_m3"])
        canal = float(row["canal_m3"])
        unmet = float(row["unmet_m3"])
        if ground < -1e-9 or ground > pump_cap + 1e-7:
            raise AssertionError("groundwater allocation violates pump limits")
        if unmet < -1e-9:
            raise AssertionError("negative unmet demand")
        if not math.isclose(
            unmet, max(0.0, demand - canal - ground), abs_tol=1e-7
        ):
            raise AssertionError("water accounting does not balance")
        if result.policy == "karma":
            if (
                float(row["karma_payment_credits"])
                > float(row["karma_before"]) + 1e-7
            ):
                raise AssertionError("Karma payment exceeds prior balance")
            if float(row["karma_balance"]) < -1e-9:
                raise AssertionError("negative Karma balance")
            balances_by_turn.setdefault(turn, []).append(
                float(row["karma_balance"])
            )
        elif result.policy == "coalition_karma":
            balances_by_turn.setdefault(turn, []).append(
                float(row["karma_balance"])
            )
    for rows in rows_by_turn.values():
        canal_total = sum(float(row["canal_m3"]) for row in rows)
        supply = float(rows[0]["canal_supply_m3"])
        if canal_total > supply + 1e-7:
            raise AssertionError("canal allocation exceeds available supply")
    if result.policy == "karma":
        for balances in balances_by_turn.values():
            if not math.isclose(
                sum(balances),
                initial_karma * len(result.farm_yields),
                abs_tol=1e-7,
            ):
                raise AssertionError("Karma balances are not conserved")
    elif result.policy == "coalition_karma":
        cumulative_cost = 0.0
        cumulative_rewards = 0.0
        for turn, rows in sorted(rows_by_turn.items()):
            coalitions = {}
            for row in rows:
                label = str(row["coalition"])
                coalitions.setdefault(label, []).append(row)
            for members in coalitions.values():
                first = members[0]
                payment = float(first["coalition_payment_credits"])
                balance = float(first["coalition_karma_before"])
                balance_after = float(first["coalition_karma_after"])
                if payment > balance + 1e-7:
                    raise AssertionError("coalition payment exceeds pooled Karma")
                if balance_after < -1e-7:
                    raise AssertionError("coalition pooled Karma became negative")
                shares = sum(
                    float(member["allocated_cost_share_credits"])
                    for member in members
                )
                if not math.isclose(shares, payment, abs_tol=1e-7):
                    raise AssertionError("cost shares do not sum to payment")
                if str(first["cost_allocation_method"]) == "mcu":
                    if any(
                        float(member["allocated_cost_share_credits"])
                        > float(member["karma_before"]) + 1e-7
                        or float(member["karma_balance"]) < -1e-7
                        for member in members
                    ):
                        raise AssertionError(
                            "MCU cost share exceeds an individual Karma balance"
                        )
                cumulative_cost += payment
            turn_rewards = sum(
                float(row["karma_reward_credits"])
                for row in rows
            )
            cumulative_rewards += turn_rewards
            if not math.isclose(
                turn_rewards,
                sum(
                    float(members[0]["coalition_payment_credits"])
                    for members in coalitions.values()
                ),
                abs_tol=1e-7,
            ):
                raise AssertionError("Karma redistribution does not return the pool")
            if not math.isclose(
                sum(balances_by_turn[turn]),
                initial_karma * len(result.farm_yields)
                - cumulative_cost
                + cumulative_rewards,
                abs_tol=1e-7,
            ):
                raise AssertionError("coalition Karma cost accounting does not balance")
            if not math.isclose(
                sum(balances_by_turn[turn]),
                initial_karma * len(result.farm_yields),
                abs_tol=1e-7,
            ):
                raise AssertionError("coalition Karma pool is not conserved")


def reported_scenarios() -> list[Scenario]:
    return [
        Scenario("baseline", 20.0, 5.0),
        Scenario("scarce", 8.0, 5.0),
        Scenario("supply_40mm", 40.0, 5.0),
        Scenario("heterogeneous_soils", 20.0, 5.0, HETEROGENEOUS_SOIL_LIMITS),
        Scenario("pump_cap_15mm", 20.0, 15.0),
        Scenario("verified_need", 20.0, 5.0, redistribution="verified_need"),
    ]


def all_reported_runs() -> list[RunResult]:
    results = []
    for scenario in reported_scenarios():
        for policy in ("warabandi", "vcg", "karma"):
            result = simulate(scenario, policy)
            validate_run(result)
            results.append(result)
    return results

