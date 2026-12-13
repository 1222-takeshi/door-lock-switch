# First connection on the M1 Mac

**Yes, start the light-switch electronics bench with A only.** Leave the printed
rig, wall switch, lock hardware (including MG946R), battery, divider, FET,
reed switch and microswitch out. Keep the auto-cycling U6 sketch off this board.

- Confirmed on hand: ESP32 board and 9 g servo. Exact models unknown.
- Check for A: USB data cable that fits both ends and a jumper.
- Check for B: jumpers and breadboard, two 10 kΩ resistors, momentary button
  or a safe insulated tap jumper, separate regulated 5 V servo supply.
  Availability unconfirmed. Inventory only, no purchases.

Before power, verify the parts used in that stage. If models, pin labels,
lead functions or supply suitability (including current rating) are unclear,
stop and send photos of both board faces and markings, servo label and
connector, and supply label. Check for shorts and reversed polarity every time.

![A shows the USB-only check. B shows the servo supply off and common ground.](assets/bench-wiring.svg)

## A · Connect first (U2)

With USB unplugged, jumper GPIO35 directly to GND so the firmware sees an
open door. Leave everything else disconnected, including servo and external
supply. Connect USB to the M1 Mac and report the connection. No typing needed.

On 2026-12-13 the Mac checkout at `~/workspace/door-lock-switch` was updated
to `1a51de0`. `arduino-cli` was not found. The remote operator will check the
USB serial device and board photos, prepare and verify the build environment
and confirm the board target. Stop if identification or setup fails.

Reference from the repository root, in order, using [the bench script](../tools/bench.sh).
Replace PORT with the verified device. Close the monitor before each upload.
Both uploads require an explicit port and typing `UPLOAD`.

| Command | Purpose |
|---|---|
| `tools/bench.sh doctor` | Check files, CLI, core and servo library |
| `tools/bench.sh u1` | Compile both sketches |
| `tools/bench.sh ports` | Confirm the board's serial port |
| `tools/bench.sh u2 PORT` | Upload temporary 60 s timer build |
| `tools/bench.sh monitor PORT` | Record at 115200 baud |
| `tools/bench.sh flash-main PORT` | Restore production (6 h), then monitor again |

On request, hold BOOT at a stalled “Connecting...” until upload starts,
or press EN/reset once for a silent monitor. Expect `[boot]`, 1–3 LED blinks,
then `[sleep]`. Without touching buttons, observe two cycles of `[timer]`,
`[lock]` skipping because the door is open, then `[sleep]`, about 60 s apart.
Save the log and measured interval. Ignore battery percentages (GPIO34 floats).
Stop for silence, boot loops or any other lock message.

## B · Only after U2 passes and production boot and sleep are verified

1. Unplug USB and disconnect external power. Replace the A jumper with
   10 kΩ from GPIO35 to GND. Add 10 kΩ from GPIO36 to ESP32 3.3 V.
   Connect a normally open button between GPIO33 and ESP32 3.3 V.
2. Connect GPIO14 to servo signal. Join servo, supply and ESP32 grounds.
   Connect servo V+ only to the separate regulated 5 V output.
   **Never connect external 5 V to ESP32 5V/VIN/3V3 or feed the servo from 3.3 V.**
3. Fit only the plain horn. Clear its swing, including hands and cables.
   Inspect and photograph the wiring. Reconnect USB for board power.
   **Keep servo power OFF and wait for remote review and explicit instructions.**

When directed, follow [U3 in the quickstart](BENCH_QUICKSTART.md) for the
full test and pass criteria. Tap for under a second and wait for `[sleep]`
between taps. Holding HIGH can wake the board repeatedly. Check alternating
`[light]` directions and return to centre by eye or video. Logs alone cannot
confirm motion.

**Stop immediately** for heat, unusual smell, buzzing, binding, unexpected
motion, repeated activation or resets. Switch off servo power, unplug USB
and disconnect external power before changing wires. Report observations.
