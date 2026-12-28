# Power budget - light-switch events (design v1)

Companion to bench unit U4 (deep-sleep current) and Issue #2. The
battery estimator (`firmware/battery_estimator.h`) works with
per-event charge placeholders; this sheet separates the light-switch
events from the lock events so the lifetime estimate can be updated
once the light side is measured, without waiting for the lock side
(on hold).

## Event costs

| Event | Placeholder (mAh) | Measured current | Duration | Measured (mAh) | Source |
|---|---|---|---|---|---|
| Light press (9 g servo) | 0.4 | TBD at U6 | TBD at U6 | TBD | U6 record sheet (supply + log) |
| WiFi notify (Low/Replace only) | 1.5 | TBD | TBD | TBD | Bench, when notifications are enabled |
| Timer wake (check only) | 0.3 | TBD at U4/U2 | TBD | TBD | U4 configurations |
| Lock event (MG946R) | 1.0 | on hold | on hold | on hold | Issue #3, on hold |

## Standing drain

- Deep-sleep current (3 configurations) comes from U4; pass line
  0.2 mA or less (about 200+ days of standing budget against the
  2000 mAh alkaline profile).
- Divider standing current is about 27 uA by design (220 kohm total).
  `tools/battery_lifecycle.py` reports this as a labelled divider
  standing-drain estimate next to its U4 sleep-current sensitivity and splits
  a sleep input into divider share versus board share. By default or with a
  zero divider input, pass the total sleep current to `--sleep-ma`. Pass
  board-only current to `--sleep-ma` when adding a separate divider component
  with `--divider-drain` (nominal estimate) or `--divider-drain-ma` (custom
  analysis input). The divider shares are estimates based on design assumptions.

## Lifetime model (to update after U4 + U6)

Assumed usage for the estimate (state the assumption with the
result): light presses __ per day, timer wakes 4 per day,
notifications only on Low/Replace. Lifetime = usable capacity /
(sleep drain x 24 h + sum of event costs per day). The estimator's
level thresholds (OK 40% / Low 15%) are unchanged by this sheet.

See the [light-press crossover summary](#light-press-crossover-summary) for
the modeled comparison by daily press count.

### Self-discharge in the lifecycle estimate

`tools/battery_lifecycle.py` accepts a separate assumed monthly percentage
for each profile. Both default to 0% for the nominal event and sleep scenarios.
The tool adds a constant daily loss in both the OK and Low phases and in the
sleep-current sensitivity table. It calculates that loss in mAh/day as
`nominal pack capacity × (monthly percentage / 100) / 30`. The assumption
uses nominal capacity throughout the estimate.

To compare the profiles under the same standby usage, run the following example
with the firmware's normal timer rate, no light presses or notifications, and
an assumed 0.2 mA sleep current.

```sh
python3 tools/battery_lifecycle.py --light-presses 0 --sleep-ma 0.2 \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25
```

The example rates are analysis assumptions. They use manufacturer storage
figures at 20 °C as a basis and linearly divide the reported annual loss by
12. The project has no self-discharge measurements for these packs.

- **Alkaline AA x4, 0.25% per month.** Energizer reports about 3% annual
  capacity loss for cylindrical alkaline cells in storage. [Energizer Alkaline Handbook, Shelf Life](https://energizer.com/wp-content/uploads/2024/05/alkaline_appman.pdf#page=12)
- **NiMH AA x5, 1.25% per month.** Panasonic estimates 85% capacity retention
  after one year for eneloop pro, a specific low-self-discharge NiMH cell.
  Use a rate suited to the intended cells and storage conditions. [Panasonic eneloop lineup, storage retention](https://www.panasonic.com/global/energy/products/eneloop/en/lineup.html)

### Storage before installation

Repeat `--storage-months` to compare estimated starting percentages at
installation for both packs. Storage starts at full nominal capacity and
uses the configured self-discharge rates and the divider standing drain for
each 30-day month. The divider estimate uses the nominal resistor pair or
the supplied pair. `--divider-drain-ma` overrides that current for storage,
including `0` for a disconnected divider. Board sleep, event costs and
temperature derating apply to the in-use views. A zero-only storage request
produces the usual report.

```sh
python3 tools/battery_lifecycle.py \
  --storage-months 0 --storage-months 3 --storage-months 6 --storage-months 12 \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25
```

### Starting charge at installation

Repeat `--start-charge-pct` (0–100%) to compare moderate-use Low and Replace
day estimates for both packs starting from stated installation percentages
instead of 100%. The comparison uses the existing coulomb-count model
(offsetting initial counted consumption at installation) with moderate use
(4 light presses per day, the firmware timer rate, zero notifications and
zero lock cycles) and the report's sleep, divider and self-discharge inputs
at nominal capacity. A 100%-only request reproduces existing outputs exactly.
These are estimates from existing assumptions and placeholder event costs.

```sh
python3 tools/battery_lifecycle.py --sleep-ma 0.2 \
  --start-charge-pct 100 --start-charge-pct 95 --start-charge-pct 90
```

### Temperature derating in the lifecycle estimate

Each profile accepts an assumed percentage reduction in usable capacity at
0 °C (winter) and 40 °C (summer), relative to the 20–25 °C nominal case.
Each input defaults to 0% and accepts finite values from 0% up to, but excluding,
100%. When any selected profile has a nonzero assumption, each usage scenario
shows the estimated days to Low and Replace at all three temperatures.

The temperature comparison uses `nominal capacity × (1 − derating percentage / 100)`
for the estimator's coulomb count. It holds event costs, sleep and divider drain,
the nominal-capacity basis for self-discharge, and level thresholds fixed. The
U4 sleep-current sensitivity table uses nominal capacity.

The following example uses illustrative what-if assumptions for both packs and
0.2 mA sleep current, with only the default timer wakes. The project has no
pack capacity measurements at these temperatures.

```sh
python3 tools/battery_lifecycle.py --light-presses 0 --sleep-ma 0.2 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3
```

| Profile | Nominal (20–25 °C), Low / Replace days | Winter (0 °C), assumed derating and Low / Replace days | Summer (40 °C), assumed derating and Low / Replace days |
|---|---:|---:|---:|
| Alkaline AA x4 | 201 / 284 | 20%, 161 / 227 | 5%, 191 / 270 |
| NiMH AA x5 | 191 / 270 | 10%, 172 / 243 | 3%, 185 / 262 |

Add `--profile-compare` to append a table with both packs' Low / Replace days
side by side at each temperature for every report scenario, followed by a
crossover summary. The estimates use placeholder event costs, shared usage,
sleep and divider inputs, and each pack's configured self-discharge and
derating. `--profile` still controls the main report, and the comparison
always shows both packs.

Repeat `--compare-sleep-ma` (in mA, >= 0) with `--profile-compare` to also
compare both packs at stated non-default sleep currents, reusing the
sleep-current sensitivity input framing (24 h standing drain; board sleep plus
separate divider drain when `--divider-drain` or `--divider-drain-ma` is
enabled). Omitting `--compare-sleep-ma`, or stating only the report's current
sleep input, reproduces the default comparison output exactly.

```sh
python3 tools/battery_lifecycle.py --light-presses 4 \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --profile-compare --compare-sleep-ma 0.2 --compare-sleep-ma 0.5
```

Repeat `--compare-temperature` (`nominal`, `winter`, `summer`) with
`--profile-compare` to compare both packs at the stated temperature regime(s),
reusing the configured `--derating-{alkaline,nimh}-pct-at-{0c,40c}` inputs,
standalone or alongside `--compare-sleep-ma`. Omitting `--compare-temperature`,
or selecting all three regimes, reproduces the default comparison output
exactly.

```sh
python3 tools/battery_lifecycle.py --light-presses 4 \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --profile-compare --compare-sleep-ma 0.2 --compare-sleep-ma 0.5 \
  --compare-temperature winter
```

Repeat `--compare-usage-pattern` (`idle`, `light`, `moderate`, `heavy`) with
`--profile-compare` to compare both packs under the stated built-in usage
pattern(s) from `--usage-patterns` (0, 2, 4 or 10 light presses/day with the
firmware timer rate, zero notifications and zero lock cycles), standalone or
alongside `--compare-sleep-ma` and `--compare-temperature`. Omitting
`--compare-usage-pattern` reproduces the default comparison output exactly.

```sh
python3 tools/battery_lifecycle.py \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --profile-compare --compare-usage-pattern moderate --compare-usage-pattern heavy \
  --compare-sleep-ma 0.2 --compare-sleep-ma 0.5 \
  --compare-temperature winter
```

Repeat `--compare-start-charge-pct` (0–100%) with `--profile-compare` to also
compare both packs from stated starting installation charge percentage(s),
reusing the starting-charge coulomb-count model from `--start-charge-pct`
(offsetting initial counted consumption at installation; Day 0 means the
estimator reports that level or a more severe level at installation),
standalone or alongside `--compare-sleep-ma`, `--compare-temperature` and
`--compare-usage-pattern`. Omitting `--compare-start-charge-pct`, or stating
only 100%, reproduces the default comparison output exactly.

```sh
python3 tools/battery_lifecycle.py \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --profile-compare --compare-usage-pattern moderate --compare-usage-pattern heavy \
  --compare-sleep-ma 0.2 --compare-sleep-ma 0.5 \
  --compare-temperature winter \
  --compare-start-charge-pct 90
```

Pass `--compare-divider-drain` (to add the resistor-based divider standing
drain estimate from the nominal 120 kohm / 100 kohm divider or a supplied
`--divider-top-ohm` / `--divider-bottom-ohm` pair) and/or repeat
`--compare-divider-drain-ma` (in mA, >= 0) with `--profile-compare` to also
compare both packs across stated divider standing drain component(s), reusing
the separate divider drain framing (nonzero divider drain added to board-only
sleep; 0 mA excludes a separate divider component), standalone or alongside
`--compare-sleep-ma`, `--compare-temperature`, `--compare-usage-pattern` and
`--compare-start-charge-pct`. Omitting both, or stating only the report's
current divider drain, reproduces the default comparison output exactly.

```sh
python3 tools/battery_lifecycle.py \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --profile-compare --compare-usage-pattern moderate --compare-usage-pattern heavy \
  --compare-sleep-ma 0.2 --compare-sleep-ma 0.5 \
  --compare-divider-drain --compare-divider-drain-ma 0.05 \
  --compare-temperature winter \
  --compare-start-charge-pct 90
```

Repeat `--compare-notification-cadence` (assumed notification attempts/day once
Low/Replace, >= 0, e.g. the `0`, `1`, `4` and `24` cadences from
`--notification-cadence`) with `--profile-compare` to also compare both packs
across stated notification cadence(s), reusing the placeholder `MAH_PER_NOTIFY`
cost starting on the day the estimator reaches Low, standalone or alongside
`--compare-sleep-ma`, `--compare-temperature`, `--compare-usage-pattern`,
`--compare-start-charge-pct` and `--compare-divider-drain` /
`--compare-divider-drain-ma`. Omitting `--compare-notification-cadence`, or
stating only a cadence that matches every compared scenario's notification rate,
reproduces the default comparison output exactly.

```sh
python3 tools/battery_lifecycle.py \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --profile-compare --compare-usage-pattern moderate --compare-usage-pattern heavy \
  --compare-sleep-ma 0.2 --compare-sleep-ma 0.5 \
  --compare-divider-drain --compare-divider-drain-ma 0.05 \
  --compare-temperature winter \
  --compare-start-charge-pct 90 \
  --compare-notification-cadence 1 --compare-notification-cadence 4
```

Repeat `--compare-held-button-drain` (assumed extra light-press wake cycles/day
from limitation #117, >= 0, e.g. the `0`, `10` and `60` extra cycles/day from
`--held-button-drain`) with `--profile-compare` to also compare both packs
across stated held-button drain(s), adding each extra wake cycle at the
placeholder `MAH_PER_LIGHT_PUSH` cost on top of each baseline scenario's light
presses/day, standalone or alongside `--compare-sleep-ma`,
`--compare-temperature`, `--compare-usage-pattern`,
`--compare-start-charge-pct`, `--compare-divider-drain` /
`--compare-divider-drain-ma` and `--compare-notification-cadence`. Omitting
`--compare-held-button-drain`, or stating only `0`, reproduces the default
comparison output exactly.

```sh
python3 tools/battery_lifecycle.py \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --profile-compare --compare-usage-pattern moderate --compare-usage-pattern heavy \
  --compare-sleep-ma 0.2 --compare-sleep-ma 0.5 \
  --compare-divider-drain --compare-divider-drain-ma 0.05 \
  --compare-temperature winter \
  --compare-start-charge-pct 90 \
  --compare-notification-cadence 1 --compare-notification-cadence 4 \
  --compare-held-button-drain 10 --compare-held-button-drain 60
```

Repeat `--compare-storage-months` (storage duration before installation in
30-day months, >= 0, e.g. the `0`, `3`, `6` and `12` months from
`--storage-months`) with `--profile-compare` to also compare both packs after
stated storage period(s), reusing the storage-period model (each pack's
configured self-discharge rate and the resistor-based divider standing drain,
or `--divider-drain-ma` including `0` for a disconnected divider), standalone
or alongside `--compare-sleep-ma`, `--compare-temperature`,
`--compare-usage-pattern`, `--compare-start-charge-pct`,
`--compare-divider-drain` / `--compare-divider-drain-ma`,
`--compare-notification-cadence` and `--compare-held-button-drain`. When
combined with `--compare-start-charge-pct`, storage loss adds to each stated
starting-charge offset before installation. Omitting
`--compare-storage-months`, or stating only `0`, reproduces the default
comparison output exactly.

```sh
python3 tools/battery_lifecycle.py \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --profile-compare --compare-usage-pattern moderate --compare-usage-pattern heavy \
  --compare-sleep-ma 0.2 --compare-sleep-ma 0.5 \
  --compare-divider-drain --compare-divider-drain-ma 0.05 \
  --compare-temperature winter \
  --compare-start-charge-pct 90 \
  --compare-notification-cadence 1 --compare-notification-cadence 4 \
  --compare-held-button-drain 10 --compare-held-button-drain 60 \
  --compare-storage-months 6
```

Repeat `--compare-timer-wake-duration-s` (assumed active timer wake duration
in seconds, 0–86400, e.g. the `1`, `5`, `10` and `20` s durations from
`--timer-wake-duration-s`) with `--profile-compare` to also compare both packs
at stated timer wake duration(s), reusing the timer wake duration assumption
(treating the parsed `MAH_PER_TIMER_WAKE` placeholder as a 10 s baseline and
scaling wake charge linearly with duration while keeping deep-sleep standing
drain on the 24 h basis), standalone or alongside `--compare-sleep-ma`,
`--compare-temperature`, `--compare-usage-pattern`,
`--compare-start-charge-pct`, `--compare-divider-drain` /
`--compare-divider-drain-ma`, `--compare-notification-cadence`,
`--compare-held-button-drain` and `--compare-storage-months`. Omitting
`--compare-timer-wake-duration-s`, or stating only `10`, reproduces the default
comparison output exactly.

```sh
python3 tools/battery_lifecycle.py \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --profile-compare --compare-usage-pattern moderate --compare-usage-pattern heavy \
  --compare-sleep-ma 0.2 --compare-sleep-ma 0.5 \
  --compare-divider-drain --compare-divider-drain-ma 0.05 \
  --compare-temperature winter \
  --compare-start-charge-pct 90 \
  --compare-notification-cadence 1 --compare-notification-cadence 4 \
  --compare-held-button-drain 10 --compare-held-button-drain 60 \
  --compare-storage-months 6 \
  --compare-timer-wake-duration-s 20
```

Repeat `--compare-load-collapse-threshold-v` (assumed threshold in V per cell,
0 or more, e.g. the values from `--load-collapse-threshold-v`) with
`--profile-compare` to also compare both packs at stated load-collapse
threshold(s), reusing the load-collapse threshold assumption (a daily load
check that models loaded voltage from the profile curve at the counted charge
minus the illustrative load drop; the assumed check adds zero daily drain),
standalone or alongside every other `--compare-*` option. The default
count-only comparison stays as a `none` baseline row. Omitting
`--compare-load-collapse-threshold-v` reproduces the default comparison output
exactly.

```sh
python3 tools/battery_lifecycle.py \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25 \
  --profile-compare --compare-usage-pattern moderate \
  --compare-load-collapse-threshold-v 1.0 --compare-load-collapse-threshold-v 1.2
```

Repeat `--compare-divider-top-ohm` with `--compare-divider-bottom-ohm` (ohms,
above 0, paired in order) with `--profile-compare` to also compare both packs
at stated divider resistor pairs, reusing the measured-resistor model from
`--divider-top-ohm` / `--divider-bottom-ohm`: the pair's ratio error against the
2.20 design ratio applies, and a separate divider drain component becomes the
pair's resistor-based estimate (total sleep inputs keep their stated drain); the
divider drain columns show the drain each row used. The
default comparison stays as a `report` baseline row, works standalone or
alongside every other `--compare-*` option, and stating only the nominal
120000/100000 pair reproduces the default comparison output exactly.

```sh
python3 tools/battery_lifecycle.py \
  --divider-drain --profile-compare --compare-usage-pattern moderate \
  --compare-divider-top-ohm 110000 --compare-divider-bottom-ohm 90000
```

<a name="light-press-crossover-summary"></a>

The crossover summary sweeps 0–100 light presses per day (step 1) with all
other inputs held identical and reports, at each temperature, the press-count
ranges where each pack has the longer days-to-Replace, any equal press counts,
and the crossover press count if one exists in range. In the example that
compares 0.2 mA and 0.5 mA without a temperature filter, the 0.2 mA rows use
self-discharge of 0.25% / 1.25% per month and temperature derating of
20% / 5% and 10% / 3%. Alkaline AA x4 is longer across
0–100 presses/day at Nominal and Summer; at Winter (0 °C), Alkaline AA x4 is
longer across 0–5 presses/day, both packs are equal across 6–9 presses/day,
and NiMH AA x5 is longer across 10–100 presses/day (crossover at 10).

Add `--weekly-rhythm` with any nonzero temperature derating input to append a
temperature sensitivity table for the built-in weekday/weekend press rhythms
for both packs (reusing the same capacity-derating model, with nominal-capacity
self-discharge held fixed). When all derating inputs are 0% (neutral
temperature), `--weekly-rhythm` keeps the nominal-only table unchanged.

### Year-profile estimate

Use `--year-profile` for 12 month-end percentage estimates and the first
month each pack reaches Low or Replace. The view always includes both
profiles. It uses the existing 30-day model months, with the first month
starting on Monday and the weekly rhythm continuing across months.

The default rhythm is flat moderate use. Select `--year-rhythm weekend-heavy`
or `--year-rhythm same-total` to use either weekend-heavy pattern from
`--weekly-rhythm`. All three use the firmware timer rate, zero notifications
and lock cycles, and the report's sleep, divider and self-discharge inputs.

Repeat `--winter-month` and `--summer-month` to apply the corresponding
configured derating rates to months 1 through 12. Each month can have one
season assignment. Months without an assignment use nominal capacity.
Self-discharge still uses nominal capacity, and accumulated drain carries
forward. A later month can show a higher estimated percentage when usable
capacity recovers. The first crossing remains recorded.

```sh
python3 tools/battery_lifecycle.py --year-profile --year-rhythm weekend-heavy \
  --winter-month 1 --winter-month 2 --winter-month 12 --summer-month 8 \
  --sleep-ma 0.2 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25
```

These are estimates from stated assumptions and placeholder event costs.
With flat moderate use, no season assignments and zero self-discharge, the
percentages and crossing months follow the existing moderate-use estimate.

Pass `--away-month` (1–12, repeatable) with `--year-profile` to apply the
holiday away pattern (timer wakes only, no light presses, no notifications and
no lock cycles; sleep, divider drain, self-discharge and any seasonal derating
continue) to the stated month(s), while the other months follow the configured
rhythm and season composition for both packs. Omitting `--away-month`
reproduces the existing year-profile output exactly.

```sh
python3 tools/battery_lifecycle.py --year-profile --year-rhythm weekend-heavy \
  --winter-month 1 --winter-month 2 --winter-month 12 --summer-month 8 \
  --away-month 8 --sleep-ma 0.2 \
  --derating-alkaline-pct-at-0c 20 --derating-alkaline-pct-at-40c 5 \
  --derating-nimh-pct-at-0c 10 --derating-nimh-pct-at-40c 3 \
  --alkaline-self-discharge-pct-per-month 0.25 --nimh-self-discharge-pct-per-month 1.25
```

Repeat `--away-days` (0–360 days per 360-day model year) to compare holiday
away periods against 0 away-days next to the year profile for both packs.
Away days consume timer wakes only (no light presses, no notifications and
no lock cycles; sleep, divider drain and self-discharge continue), spread
evenly across the year. A zero-only request reproduces existing outputs
exactly.

```sh
python3 tools/battery_lifecycle.py --year-profile --sleep-ma 0.2 \
  --away-days 0 --away-days 14 --away-days 30
```

### Divider-ratio error assumptions for U5

Repeat `--divider-ratio-error-pct` to compare assumed ratio errors with 0%.
With no nonzero error, the lifecycle report is unchanged.

```sh
python3 tools/battery_lifecycle.py --light-presses 4 --sleep-ma 0.2 \
  --divider-ratio-error-pct -5 --divider-ratio-error-pct -2 \
  --divider-ratio-error-pct +2 --divider-ratio-error-pct +5
```

The assumed actual ratio is `2.20 × (1 + error / 100)`, so the voltage
seen by the estimator is `true pack voltage / (1 + error / 100)`.
To model a specific U5 resistor pair, use
`100 × ((1 + R_TOP / R_BOT) / 2.20 − 1)` as the error percentage.
The report shows the voltage-based percentage and its change at the six U5
supply points for each selected profile.

For the Low and Replace day estimates, the analysis assumes resting voltage
follows the profile curve at the remaining charge from coulomb counting.
It applies the voltage error and takes the lower of the voltage-based and
coulomb-count percentages. A low-reading voltage can bring the transitions
forward. A high-reading voltage still leaves coulomb count as the limit.
The day table uses each report scenario at nominal capacity, including its
sleep, divider standing drain, self-discharge and notification assumptions.
In the example above, a +2% actual ratio error moves the NiMH estimate from
151 / 213 to 120 / 193 days (Low / Replace). These are illustrative estimates
for U5 tolerance planning. The U5 verification criteria still apply.

### Load-collapse threshold assumptions

Repeat `--load-collapse-threshold-v` to compare analysis assumptions in volts
per cell against the firmware value of 1.00 V per cell. The existing report
is unchanged when the option is omitted or only the firmware value is supplied.
The sensitivity tables always show both profiles, even when `--profile`
selects one for the main report.

```sh
python3 tools/battery_lifecycle.py --light-presses 4 --sleep-ma 0.2 \
  --load-collapse-threshold-v 0.90 --load-collapse-threshold-v 1.00 \
  --load-collapse-threshold-v 1.10
```

The percentage table treats the six U5 pack voltages as resting voltages
with zero counted consumption. It assumes a 0.15 V per-cell drop under load
and reports the percentage and its change from the baseline in percentage
points. The estimator returns 0% when the modeled loaded voltage is strictly
below the assumed threshold.

The day table assumes a daily load check. It uses the profile's resting
voltage curve at the counted charge and applies the same assumed voltage
drop to model the loaded voltage. The check adds zero charge consumption.
Each report scenario keeps its usage, sleep, divider drain, self-discharge
and notifications at nominal capacity, with shifts shown relative to the
baseline assumption. In the example above, the 1.10 V per-cell assumption
moves Alkaline from 158 / 224 to 158 / 211 days and NiMH from 151 / 213 to
126 / 126 days (Low / Replace). These illustrative estimates use placeholder
event costs. The firmware threshold and verification criteria still apply.

### Timer wake duration assumptions

Repeat `--timer-wake-duration-s` to compare assumed active timer wake
durations (in seconds, from 0 to 86400) against the firmware placeholder timer
event cost. When omitted (the default setting), the lifecycle report is
unchanged.

```sh
python3 tools/battery_lifecycle.py --light-presses 4 --sleep-ma 0.2 \
  --timer-wake-duration-s 1 --timer-wake-duration-s 5 --timer-wake-duration-s 20
```

Because `docs/POWER_BUDGET.md` and `firmware/door_lock.ino` do not specify a
measured wake current or active wake duration, the analysis does not invent an
independent active current. Instead, it states the following assumption chain
explicitly:

1. **Firmware placeholder cost.** Starts from the parsed `MAH_PER_TIMER_WAKE`
   placeholder (`0.3 mAh` per wake) and timer rate (`TIMER_WAKEUP_US`, 6 h =
   4 wakes/day by default).
2. **Assumed baseline duration.** Assumes that `0.3 mAh` placeholder represents
   a `10 s` active wake duration (analysis assumption, not a measurement),
   which implies an average active wake current of
   `0.3 mAh / (10 s / 3600 s/h) = 108 mA`.
3. **Linear duration scaling.** For any stated wake duration `d`, scales the
   assumed wake charge linearly as `0.3 mAh × (d / 10 s)`, so `10 s`
   reproduces the firmware placeholder cost exactly and `0 s` gives zero
   timer wake drain.
4. **24 h standing sleep framing.** Keeps deep-sleep standing drain on the
   tool's existing 24 h basis (`sleep mA × 24 h`, plus separate divider drain
   if enabled) without subtracting active wake seconds from 24 h, so the 10 s
   baseline matches the main report identically.

The report appends three tables: timer wake daily drain versus standing
deep-sleep drain across the U4 sleep-current bands (plus any custom
`--sleep-ma` input), each scenario's OK-phase daily drain with the timer wake
share, and estimated Low / Replace days with shifts relative to the 10 s
baseline. At 4 timer wakes/day and 0.2 mA deep-sleep current (4.8 mAh/day),
timer wakes account for 2.4% of combined timer + sleep drain at 1 s
(0.12 mAh/day), 11.1% at 5 s (0.6 mAh/day), 20.0% at the 10 s baseline
(1.2 mAh/day), and 33.3% at 20 s (2.4 mAh/day). In the moderate-use example
above, Alkaline Low / Replace moves from 158 / 224 days at 10 s to 185 / 261
at 1 s and 137 / 194 at 20 s (NiMH from 151 / 213 to 175 / 248 and 130 / 184).
These are illustrative analysis estimates only; measure actual timer wake
duration and current at U4 before replacing the firmware placeholder.

### Held-button drain what-if (#117)

A light button held HIGH can repeatedly wake the board and alternate rocker
presses, as described in the [firmware safety audit](../firmware/README.md#static-safety-audit-103).
Run `python3 tools/battery_lifecycle.py --held-button-drain` to append Low and
Replace day estimates for both profiles. The table assumes 0, 10 or 60 extra
light-press wake cycles per day on top of moderate use (4 light presses per day,
the firmware timer rate, zero notifications and zero lock cycles). Each extra
cycle uses the placeholder light-press cost parsed from the firmware. The table
uses the report's sleep, divider and self-discharge inputs at nominal capacity.

### Notification cadence estimate (#303)

Run `python3 tools/battery_lifecycle.py --usage-patterns --notification-cadence`
to show the cadence estimate alongside the usage patterns. The cadence table
uses moderate use (4 light presses per day, the firmware timer rate and zero
lock cycles) and the report's sleep, divider and self-discharge inputs at
nominal capacity. It shows both profiles at 0, 1, 4 and 24 assumed notification
attempts per day.

Added drain is the assumed attempts per day multiplied by the placeholder
`MAH_PER_NOTIFY` cost parsed from the firmware. The lifecycle replay applies
this drain starting on the day the pack reaches Low. The zero-attempt row
matches the moderate-use baseline. Days to Low stay the same across cadences,
and the table shows how many days earlier Replace is estimated to occur.

## Notes

- If a light press browns out the ESP32 on the bench supply, record
  the supply, the current peak if measurable, and the boot log on
  the U6 record sheet - that separates a power problem from a
  mechanics problem before anything is redesigned.
- Servo holding current is zero by design: the servo is unpowered
  outside events (FET), and the arm rests clear of the rocker.
