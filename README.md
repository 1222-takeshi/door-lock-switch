# door-lock-switch

Japanese: [docs/README.ja.md](docs/README.ja.md)

A battery-powered device that turns a front-door thumb-turn lock to the
LOCKED position, plus a small pusher that operates a wall light switch.
Built around an ESP32 and 3D-printed mounts (FLASHFORGE Adventurer 3).

## Safety design (non-negotiable)

1. Remote operation is **lock-only**. Unlocking is never done remotely;
   the firmware contains no remote unlock path (WiFi is used only to send
   low-battery notifications).
2. Manual operation always wins: with the servo unpowered the mechanism
   is free, so the thumb turn can be operated by hand at any time.
3. On fault, communication loss, or battery depletion the mechanism goes
   free - it can never lock the resident out.
4. Lock completion is detected (end-of-travel switch), not assumed.

How the lock mechanism is meant to meet items 1-3 (a one-way adapter that
is not coupled to the knob at rest; an unpowered MG946R alone resists
being turned by hand) is in [docs/THUMB_TURN_STUDY.md](docs/THUMB_TURN_STUDY.md).
For the light-switch pusher, item 2 is met by clearance at the rest
position ([docs/LIGHT_SWITCH.md](docs/LIGHT_SWITCH.md)).

## Hardware

| Role | Part |
|---|---|
| Thumb-turn drive | MG946R servo (high torque) with a printed adapter |
| Light switch | 9 g servo with a printed pusher arm |
| Controller | ESP32 dev board (deep sleep, wakes on button / door sensor / timer) |
| Power | Battery: AA x4 (6 V) alkaline or NiMH x5; servo rail gated by a FET |

## Battery level estimation

The ESP32 samples pack voltage through a divider (unloaded and during the
locking motion). Remaining capacity is estimated by combining a
voltage-to-discharge-curve conversion with an actuation-count consumption
integral, taking the lower of the two. Three levels (OK / low / replace)
are shown on an LED and notified over WiFi when low. The estimation logic
lives in a dependency-free C++ header (`firmware/battery_estimator.h`)
with host-side tests.

## Repository layout

- `firmware/door_lock.ino` - ESP32 firmware (Arduino core).
- `firmware/battery_estimator.h` - battery estimation module (pure C++).
- `firmware/tests/` - host tests for the estimator.
- `docs/BENCH_QUICKSTART.md` - bench units U1-U6; `tools/bench.sh` - helper.
- `docs/EVIDENCE_INDEX.md` - validate an index of bench evidence (`tools/evidence_index.py`).
- `tools/u5_packet.py` - U5 calibration acceptance packet (`docs/BENCH_QUICKSTART.md`, U5).
- `docs/PLAN.md` - design plan. `ROADMAP.md` - development roadmap.
- `CONTRIBUTING.md` - development process (roadmap -> issues -> TDD ->
  small PRs -> review -> merge).

## Bench docs

The physical bench has not been run yet. Start here:

- [Bench quickstart](docs/BENCH_QUICKSTART.md) - units U1-U6, pass and stop criteria.
- [Staged wiring guide](docs/BENCH_WIRING.md) - first connection, stage by stage.
- [Bench tools index](docs/BENCH_TOOLS.md) - preflight, checklists and packet tools.

## Status

Firmware skeleton is written, including the lock sequence and battery
estimation; the estimator is host-tested. Bench verification on the real
board (deep-sleep current, servo angles, ADC calibration) is next.

Priority (owner decision, 2026-11-07): the light-switch pusher is built
first. The thumb-turn lock side is on hold until the owner asks to resume
(see `ROADMAP.md`).
