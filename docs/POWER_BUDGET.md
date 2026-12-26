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

## Notes

- If a light press browns out the ESP32 on the bench supply, record
  the supply, the current peak if measurable, and the boot log on
  the U6 record sheet - that separates a power problem from a
  mechanics problem before anything is redesigned.
- Servo holding current is zero by design: the servo is unpowered
  outside events (FET), and the arm rests clear of the rocker.
