# Report-based wheat water-allocation simulation

This folder is a separate implementation of the nine-page progress report. It
does not replace the original `simulate/` prototype. Run it from the repository
root with:

```powershell
python -B -m report.experiment
```

## Related project documents

- [Coalition interim report (PDF)](Karma_Coalition_Report.pdf)
- [Literature review: 15 references with summaries](karma_irrigation_15_references_with_summaries.txt)

By default, the command runs 18 seasonal policy/scenario combinations, checks
water and Karma invariants, enumerates the 125 one-week bid profiles for each
of the three continuation values, prints summaries, and writes:

- `report/outputs/seasonal_summary.csv`
- `report/outputs/daily_farm_trajectories.csv`
- `report/outputs/weekly_allocations.csv`
- `report/outputs/one_week_payoffs.csv`
- `report/outputs/one_week_equilibria.csv`

Use `--no-csv` to print without writing files, or `--output-dir PATH` to choose
another output directory.

## Units in calculations and outputs

The physical conversion is `1 acre-mm = 4.046856 m3`. Canal supply and pumping
caps are gross volumes (`area * depth * 4.046856`); refill demand additionally
divides by the 0.75 application efficiency. Thus 20 mm/week over 30 acres is
2,428.11 m3/week. Seasonal CSV yields are fractions (`1.0` means 100%), while
the terminal summary displays percentages. Welfare, social cost, VCG payments,
and continuation values are in scenario units (SU); Karma balances, payments,
and rewards are credits. Bid rates are credits per 100 m3, and continuation
values are SU per credit. Soil moisture is volumetric water content (m3/m3).
CSV column names include these units where applicable.

## Coalition bidding: Shapley and MCU cost shares

Run the coalition extension with:

```powershell
python -B -m report.coalition
```

It uses the report's three farmers, original weekly demands, urgency bids,
Karma balances, and allocation routine. For each of the five possible
partitions, members pool their Karma and use a demand-weighted bid rate
`sum(d_i * b_i) / sum(d_i)`. The existing paid-quota-then-residual allocation
is applied to coalitions. Each coalition then distributes its water
proportionally to `d_i * b_i`; any share exceeding a member's demand is
reallocated among the other members using the same weights.

The coalition's Karma payment is allocated using two cost-sharing methods,
reported in sequence:

- **Shapley:** For each subset `T` of a coalition `S`, the cost `c(T)` is the
  payment made by `T` when it bids as a group, members in `S - T` bid
  independently, and other coalitions remain competitors. Shapley cost shares
  sum to the coalition's actual payment. A share can be negative when joining
  reduces the coalition's total charge; this is recorded as a credit.
- **MCU:** Each member's raw marginal contribution is
  `c(S) - c(S - {i})`. Raw values may be negative or fail to sum to the actual
  coalition payment. Final MCU charges are therefore capped at each member's
  available Karma; any remaining payment is reassigned among members with
  Karma available, weighted by positive raw MCU values where possible and
  otherwise by remaining balances. Final charges sum to the coalition payment
  without making an individual balance negative.

The existing report Karma redistribution is applied after cost-sharing.
Therefore, the all-singleton partition reproduces the individual Karma model
exactly under both methods. No Shapley benefit/reward allocation is applied.

The runner covers baseline, scarce supply, 40 mm/week supply, heterogeneous
soils, and the 15 mm/week pumping-cap scenarios. It prints an individual-Karma
reference and all five coalition partitions for each scenario, with Shapley
results before MCU results. Seasonal summaries and per-turn allocations,
including raw marginal shares and final charged shares, are written to
`report/coalition_outputs/`.

After the three-farmer scenarios and partitions, `report.coalition` appends a
10-farmer, baseline-only grand-coalition ablation, then a five-farmer
baseline-only sweep of all 52 coalition partitions. Both use Shapley followed
by MCU. The five-farmer sweep also includes an individual-Karma reference and
reports yield, welfare, cost, groundwater, and Karma-spending differences
relative to it. It also checks conservation by comparing the sum of Karma
balances before turn 1 with the sum after turn 21 for every partition, reports
the deviation, and summarizes status by cost method. The five- and ten-farmer
profiles repeat the original 5/10/15-acre farm sizes and initial-moisture
values cyclically, use baseline soil limits, and scale canal supply with total
area. Results are appended to
`coalition_results.csv`; per-farmer raw/final cost shares and allocations are
included in `coalition_weekly_allocations.csv`.

## Exploratory analysis draft

[analysis.py](analysis.py) sketches additional three-, five-, and ten-farmer
comparisons and one-week coalition bidding analysis, with intended results in
`results.json`. It is not yet a supported runner: it requests a
`shapley_raw` cost method that the current simulator does not implement, and
its package-relative import prevents running it as `python -m report.analysis`.
Use `python -B -m report.coalition` for the supported seasonal Shapley/MCU
results described above.

## Implemented from the report

- Three farms of 5, 10, and 15 acres; 147 daily steps and 21 turns, with turns
  on days 0, 7, ..., 140.
- Baseline soil limits `(theta_wp, theta_fc) = (0.12, 0.27)`, initial moisture
  `(0.23, 0.19, 0.15)`, one-metre root zone, stress threshold `p = 0.55`, and
  75% application efficiency.
- Baseline canal supply of 20 mm/week over the combined area; the scarcity
  scenario uses 8 mm/week. Pumping is capped at 5 mm/week per farm, except
  for the 15 mm/week ablation.
- Daily root-zone depletion, effective rainfall, net irrigation, stress
  coefficient, actual evapotranspiration, and seasonal yield-response
  calculations; the three policies are run against the same weather.
- Simplified area-based Warabandi, the piecewise-value VCG allocation with
  Clarke-pivot payments, and the paid-quota/residual-water Karma rule.
- Uniform and verified-need Karma redistribution.
- The report's four ablations (40 mm/week supply, heterogeneous soil limits,
  15 mm/week pump cap, and verified-need redistribution).
- The one-week grid game with the report's demands, balances, supply, and
  continuation values.

## Weather and crop-profile reconstruction

The report gives seasonal rainfall (20.8 mm), potential seasonal crop
evapotranspiration (258.55 mm), and rainfall seed 2026, but not the daily
weather vectors or the exact daily Kc/ET0 series. To make the simulation
deterministic without presenting invented daily values as recovered source
data, rainfall is generated from seed 2026 and normalized to 20.8 mm. The
wheat Kc curve uses FAO-56's indicative small-grain stage proportions for the
Pakistan/arid-region example, scaled to 147 days, with wheat coefficients
0.7/1.15/0.4. A constant ET0 is chosen so the sum of daily Kc·ET0 is exactly
258.55 mm. The final-season coefficient 0.4 is the upper end of FAO-56's
reported 0.25–0.4 range for winter wheat.

Consequently, the generated seasonal results are a deterministic
reconstruction of the described model, **not an exact reproduction of the
PDF's Table II/III values**. Exact matching requires the original daily
weather and crop-coefficient series, as well as any implementation details
not stated in the report. The output retains the report's stated totals and
assumptions and makes this limitation visible.

The one-week equilibrium counts match the report's 9/5/1 for lambda 2/10/50.
The displayed demands and Karma balances in the PDF are rounded, so the
reconstructed unilateral-gain values can differ slightly from its table.

## Reported values for reference

The following are transcribed from the PDF; they are not hard-coded as
simulation output.

| Supply | Policy | Pumped (m³) | Mean yield (%) | Minimum yield (%) | Welfare (SU) | Social cost (SU) | Auction (SU) |
|---|---|---:|---:|---:|---:|---:|---:|
| Baseline | Simplified warabandi | 7,305 | 99.60 | 99.21 | 29,734.79 | 265.21 | 0.00 |
| Baseline | VCG | 7,080 | 99.91 | 99.82 | 29,831.02 | 168.98 | 4,689.29 |
| Baseline | Karma | 5,080 | 99.91 | 99.82 | 29,871.02 | 128.98 | 0.00 |
| Scarce | Simplified warabandi | 12,328 | 90.14 | 83.45 | 26,795.34 | 3,204.66 | 0.00 |
| Scarce | VCG | 12,748 | 91.73 | 90.06 | 27,264.15 | 2,735.85 | 6,734.24 |
| Scarce | Karma | 12,748 | 89.36 | 78.83 | 26,553.08 | 3,446.92 | 0.00 |

| Ablation | Warabandi (SU) | VCG (SU) | Karma (SU) |
|---|---:|---:|---:|
| Canal supply 40 mm/week | 29,939.24 | 29,963.58 | 29,949.94 |
| Heterogeneous soil limits | 29,872.10 | 29,872.10 | 29,894.16 |
| Pumping cap 15 mm/week | 29,671.10 | 29,722.74 | 29,752.89 |
| Verified-need redistribution | 29,734.79 | 29,831.02 | 29,849.23 |

## References used

1. W. Hassan, T. Manzoor, H. Jaleel, and A. Muhammad, “Demand-based water
   allocation in irrigation systems using mechanism design: A case study
   from Pakistan,” *Agricultural Water Management*, 256, 107075 (2021).
   https://doi.org/10.1016/j.agwat.2021.107075
2. W. Hassan, T. Manzoor, and A. Muhammad, “Improving equity in demand-driven
   irrigation systems through a rights-preserving water allocation
   mechanism,” *Agricultural Water Management*, 287, 108443 (2023).
   https://doi.org/10.1016/j.agwat.2023.108443
3. E. Elokda et al., “A self-contained karma economy for the dynamic
   allocation of common resources,” *Dynamic Games and Applications*, 14,
   578–610 (2024). https://doi.org/10.1007/s13235-023-00503-0
4. R. G. Allen et al., *Crop Evapotranspiration: Guidelines for Computing Crop
   Water Requirements*, FAO Irrigation and Drainage Paper 56 (1998),
   especially Chapters 6 and 8.
   https://www.fao.org/4/X0490E/x0490e0b.htm
5. J. Doorenbos and A. H. Kassam, *Yield Response to Water*, FAO Irrigation
   and Drainage Paper 33 (1979).

