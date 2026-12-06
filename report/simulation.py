"""Wheat-season irrigation simulation reconstructed from the project report."""

from __future__ import annotations

from dataclasses import dataclass
import math
import random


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


def redistribute(
    balances: list[float],
    payments: list[float],
    needs: list[float],
    mode: str,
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
    return [
        max(0.0, balance - payment + reward)
        for balance, payment, reward in zip(balances, payments, rewards)
    ]


def _validate_scenario(scenario: Scenario) -> None:
    if scenario.canal_supply_mm_week < 0 or scenario.pump_cap_mm_week < 0:
        raise ValueError("supply and pumping cap must be non-negative")
    if len(scenario.soil_limits) != len(FARM_AREAS_ACRES):
        raise ValueError("one soil-limit pair is required per farm")
    for (wilting, field_capacity), initial in zip(scenario.soil_limits, INITIAL_MOISTURE):
        if not 0.0 < wilting < initial < field_capacity < 1.0:
            raise ValueError("soil limits must bracket initial moisture")
    if scenario.redistribution not in {"uniform", "verified_need"}:
        raise ValueError("redistribution must be uniform or verified_need")


def simulate(scenario: Scenario, policy: str) -> RunResult:
    """Run one policy/scenario for 147 daily steps and 21 weekly turns."""
    _validate_scenario(scenario)
    if policy not in {"warabandi", "vcg", "karma"}:
        raise ValueError("policy must be warabandi, vcg, or karma")

    rainfall, etc = make_weather()
    areas = list(FARM_AREAS_ACRES)
    soil_limits = list(scenario.soil_limits)
    depletions = [
        (field_capacity - initial) * 1000.0
        for (_, field_capacity), initial in zip(soil_limits, INITIAL_MOISTURE)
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
        pumped = [0.0] * len(areas)
        demand = [0.0] * len(areas)
        bid_rates = [0.0] * len(areas)
        balances_before = balances.copy()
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
            elif policy == "karma":
                karma_payment_total += sum(payments)
            groundwater_total += sum(pumped)

            if policy == "karma":
                needs = [
                    max(0.0, need - surface - ground)
                    for need, surface, ground in zip(demand, allocated, pumped)
                ]
                balances = redistribute(
                    balances, payments, needs, scenario.redistribution
                )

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
                weekly_rows.append({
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
                    "karma_payment_credits": payments[farm] if policy == "karma" else 0.0,
                    "karma_balance": balances[farm],
                })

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
    if len(result.weekly_rows) != TURNS_PER_SEASON * len(FARM_AREAS_ACRES):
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
    for rows in rows_by_turn.values():
        canal_total = sum(float(row["canal_m3"]) for row in rows)
        supply = float(rows[0]["canal_supply_m3"])
        if canal_total > supply + 1e-7:
            raise AssertionError("canal allocation exceeds available supply")
    if result.policy == "karma":
        for balances in balances_by_turn.values():
            if not math.isclose(sum(balances), initial_karma * 3, abs_tol=1e-7):
                raise AssertionError("Karma balances are not conserved")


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

