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

## Lifetime model (to update after U4 + U6)

Assumed usage for the estimate (state the assumption with the
result): light presses __ per day, timer wakes 4 per day,
notifications only on Low/Replace. Lifetime = usable capacity /
(sleep drain x 24 h + sum of event costs per day). The estimator's
level thresholds (OK 40% / Low 15%) are unchanged by this sheet.

## Notes

- If a light press browns out the ESP32 on the bench supply, record
  the supply, the current peak if measurable, and the boot log on
  the U6 record sheet - that separates a power problem from a
  mechanics problem before anything is redesigned.
- Servo holding current is zero by design: the servo is unpowered
  outside events (FET), and the arm rests clear of the rocker.
