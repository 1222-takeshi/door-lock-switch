# サムターン錠＋照明スイッチ ファームウェア（door_lock.ino）

This sketch targets ESP32 with the Arduino core. Run the build check below and
verify operation on the bench before installing the hardware.

計画書は `../docs/PLAN.md` を参照。安全要件（遠隔は施錠のみ／手動が常に優先／故障・電池切れ時はフリー／施錠状態の検出）はコード構造にも反映されています。

優先順位（オーナー決定、2026-11-07）：照明スイッチ押し装置を先に作ります。サムターン錠側（MG946R）の実機作業は保留で、下の「パラメータ調整手順」1 の錠側の角度と、「実機で最初に確認すべきこと」の MG946R・回し切りスイッチ・サムターンの項目は再開後の作業です（`../ROADMAP.md`）。

## 前提環境

- ボード：ESP32開発ボード（HW-0054）
- ライブラリ：**ESP32Servo**（Arduino IDE のライブラリマネージャからインストール）
- サーボ：MG946R（サムターン駆動）、9G（照明スイッチ押し）
- 電源：単3形×4アルカリ（6V）またはニッケル水素×5。スケッチ先頭の `BATTERY_TYPE` で切り替える

## 動作の流れ

ESP32 は deep sleep が常態で、次の4要因で起床し、処理後に再び sleep します。

| 起床要因 | 動作 |
|---|---|
| 施錠ボタン（GPIO32） | 施錠シーケンス |
| 照明ボタン（GPIO33） | 照明スイッチ押し |
| ドアセンサ（GPIO35、ドアが閉まった） | 施錠シーケンス（施錠忘れ防止） |
| タイマー（6時間ごと） | 電池残量チェック＋施錠忘れ防止 |

電池交換時は、施錠ボタンを5秒以上長押しすると消費積算がリセットされます。

## 配線の考え方

### ピン割り当て（スケッチ先頭で変更可）

| GPIO | 接続先 | 備考 |
|---|---|---|
| 27 | サーボ電源FETのゲート | `SERVO_POWER_ACTIVE_HIGH` で極性を切替 |
| 13 | MG946R の信号線 | |
| 14 | 9G の信号線 | |
| 32 | 施錠ボタン | 押すと 3.3V に接続（内部プルダウン使用） |
| 33 | 照明ボタン | 同上 |
| 35 | リードスイッチ（ドア開閉） | **入力専用ピンのため外付けプルダウン（10kΩ）必須**。ドア閉で接点が閉じ HIGH |
| 36 | 回し切り検出マイクロスイッチ | **入力専用ピンのため外付けプルアップ（10kΩ）必須**。施錠完了で GND に落ち LOW |
| 34 | 電池電圧の分圧出力 | ADC1（WiFiと併用できるのはADC1側のみ） |
| 2 | 状態表示LED | 残量段階を点滅回数で表示（1回=十分、2回=低下、3回=要交換） |

### サーボ電源（FET遮断）

- 電池＋ → FET → サーボ用電源レール（MG946R と 9G の電源線）→ GND
- ロジックレベルで駆動できるMOSFETを使う。ハイサイド（P-ch）でもローサイド（N-ch）でもよいが、`SERVO_POWER_ACTIVE_HIGH` を回路に合わせる
- 待機中はFETをOFFにしてサーボへの通電を完全に止める。これにより待機電流ゼロと「無通電＝サーボフリー（手動優先）」を同時に満たす
- サーボレールには大きめの電解コンデンサ（例：1000µF級）を並列に入れ、MG946Rの突入・動作電流による電圧降下を抑える
- ESP32 自体は電池から（開発ボードのUSB／VIN経由ではなく）3.3V系で給電する構成を別途検討すること。開発ボードのレギュレータ経由だと待機電流が増える（下記「実機で最初に確認すべきこと」参照）

### 電池電圧の分圧

- 電池＋ → R_TOP（120kΩ）→ GPIO34 → R_BOT（100kΩ）→ GND を想定し、`DIVIDER_RATIO = 2.20`
- 満充電直後のアルカリ4本（6.6V）でも ADC 入力が約3.0Vに収まる組み合わせにすること
- 分圧抵抗は常時接続だと電池を少しずつ消費する（6V／220kΩ ≒ 27µA）。気になる場合は分圧の上側もFETで間欠駆動にする（現骨子では未実装）

### 機構側の前提

- サムターンの押し子には**一方向クラッチまたは退避機構**が必須。`runLockSequence()` 内の退避動作は、クラッチによりサムターンが解錠方向へ駆動されないことを前提に、押し子を待機位置へ戻すだけのもの
- 回し切り検出マイクロスイッチは「施錠し切った位置」でのみ押される場所に取り付ける
- 照明側の 9G は無通電でもギアを手で逆回ししにくいため、照明スイッチの手動優先は「待機位置で押しアームがロッカーに触れないすき間」で満たす（`../docs/LIGHT_SWITCH.md`）。上の「無通電＝サーボフリー」はサムターン側の一方向機構と組み合わせた場合の話

## パラメータ調整手順

すべて `door_lock.ino` 先頭のパラメータブロックで変更します。再コンパイルで反映されます。

1. **サーボ角度（最重要）**：機構に仮組みし、サーボテスター等でサムターンが「待機位置→施錠完了位置」まで回る角度を実測し、`LOCK_SERVO_PARK_ANGLE` / `LOCK_SERVO_LOCK_ANGLE` に設定する。あわせて MG946R 個体のパルス幅範囲（`LOCK_SERVO_MIN_US` / `MAX_US`）も実測する。照明側は `LIGHT_SERVO_REST_ANGLE`（中央90度）/ `LIGHT_PRESS_DELTA_DEG`（押し込みの振り角。ベンチで11〜15度に調整）/ `LIGHT_UPPER_PRESS_SIGN`（上側を押す回転方向。ホーンの取付向きで決まるためベンチで確認）
2. **電池電圧の換算**：テスターで電池電圧を測りながらシリアル出力の読み値と比べ、`DIVIDER_RATIO` と `ADC_CAL` を補正する（ESP32 の ADC は個体差が大きい）
3. **消費電荷の仮値**：施錠1回の消費を実測（電流計を直列に、または電源の積算機能で）し、`MAH_PER_LOCK_CYCLE` 等に反映する
4. **放電曲線テーブル**：初号機で「無負荷電圧のログ」と「実際に電池切れになるまでの日数・施錠回数」を取り、`CURVE_ALKALINE` / `CURVE_NIMH` と容量値を実態に寄せる
5. **通知の有効化**：通知先（Webhook等）を決め、`WIFI_SSID` / `WIFI_PASSWORD` / `NOTIFY_URL` を設定し、`WIFI_NOTIFY_ENABLED` を true にすると、`notifyBatteryIfNeeded()` が電池低下時に HTTP POST で通知する。**受信系（操作コマンドの受け付け）は実装しないこと**

## Static safety audit (#103)

- WiFi is disabled by default. Only `notifyBatteryIfNeeded()` uses it. The
  sketch logs the POST result code and accepts no commands or remote unlock
  requests. The separate serial bench sketch drives only the light servo.
- `runLockSequence()` skips drive on an open door or an already active lock
  switch. Only an active-low switch reading confirms completion. The sweep
  and final check share the same detection timeout.
- After a full or interrupted sweep, the sketch commands retreat from the
  last angle it sent. Both servo sequences detach and request rail power
  off before sleep. The lock sequence does this before battery notification.
- The timeout bounds detection for one attempt. The closed-door input
  stays HIGH and `enterDeepSleep()` enables ANY_HIGH wake. A sustained
  HIGH can wake the board again and retry if the switch still reads unlocked.
- Known limitation (#117): the light button (GPIO33) is not debounced or
  waited on for release. `enterDeepSleep()` enables ANY_HIGH wake, so a button
  held HIGH (stuck, shorted or leaning on it) wakes the board again right after
  each sleep. Every wake runs `pushLightSwitch()`, which toggles
  `g_lightNextUpper` and adds to the consumed charge, so the light servo keeps
  alternating rocker sides and drains the battery until the input is released.
  The simulated tests do not model a held pin. This is documented, not fixed;
  a fix needs bench evidence of the real wake behaviour first.

Run `python3 tools/test_firmware_safety.py` with host `g++` to exercise the
sketch with simulated inputs. These checks cannot verify switch placement,
one-way travel or manual operation during power loss or a power stage fault.
See the [mechanical assumptions and fault cases](../docs/THUMB_TURN_STUDY.md).

## Firmware build check

Install [Arduino CLI](https://docs.arduino.cc/arduino-cli/installation) and a
host `g++` compiler. Set up the [Espressif board package](https://docs.espressif.com/projects/arduino-esp32/en/latest/installing.html)
and ESP32Servo. The build was verified with Arduino CLI 1.6.0 and the
versions shown below.

```sh
esp32_index=https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core update-index --additional-urls "$esp32_index"
arduino-cli core install esp32:esp32@4.0.0 --additional-urls "$esp32_index"
arduino-cli lib install ESP32Servo@3.2.1
```

From the repository root, run `./tools/build_check.sh`. It compiles the sketch
for ESP32 Dev Module (`esp32:esp32:esp32`), then builds and runs the host battery
tests. The script exits nonzero and names the failed stage if a check fails.

## CI

`.github/workflows/checks.yml` runs on GitHub-hosted `ubuntu-24.04` runners with
`contents: read` only, no secrets, and no uploads. It runs shell syntax checks,
`tools/test_u5_calc.sh`, `tools/check_cad.sh` (OpenSCAD), `tools/build_check.sh`
(production sketch compile plus host battery tests), and a compile of
`tools/light_servo_bench`. Arduino CLI 1.6.0 (SHA-256 checked), esp32 core 4.0.0
and ESP32Servo 3.2.1 are pinned. OpenSCAD comes from the unpinned Ubuntu package,
so a CAD failure after a runner image update may be an OpenSCAD version change.
`tools/test_bench_upload_guard.py` runs `tools/bench.sh` u2, flash-main, u5 and
u6 against a stub arduino-cli (no real CLI, serial port or board): an upload
needs an existing port and a typed `UPLOAD`, and `BENCH_DRY_RUN=1` only prints
the upload command.
CI cannot check hardware behaviour; the bench checklist below still applies.

### Synthetic tool tests outside hosted CI

The eighteen test files in the command below are outside the hosted checks in
[`checks.yml`](../.github/workflows/checks.yml). Run them from the repository
root with Python 3.

```sh
PATH=/usr/bin:/bin PYTHONPATH=tools python3 -m unittest \
  tools/test_bench_tools_index.py \
  tools/test_cad_manifest_check.py \
  tools/test_evidence_bundle.py \
  tools/test_evidence_hash.py \
  tools/test_firmware_safety.py \
  tools/test_restore_log.py \
  tools/test_stage_a_checklist.py \
  tools/test_stage_a_run.py \
  tools/test_stage_b_checklist.py \
  tools/test_stage_b_run.py \
  tools/test_serial_capture.py \
  tools/test_servo_packet.py \
  tools/test_synthetic_bundle_e2e.py \
  tools/test_u2_packet.py \
  tools/test_u3_packet.py \
  tools/test_u4_packet.py \
  tools/test_u5_crosscheck.py \
  tools/test_u6_packet.py
```

## Doc consistency

`python3 tools/doc_consistency.py` (tests: `python3 tools/test_doc_consistency.py`,
also run in CI) treats the firmware as the source of truth and compares explicit
claims in `README.md`, `docs/BENCH_WIRING.md`, `docs/BENCH_QUICKSTART.md` and this file:

- **GPIO roles**: the quickstart "Common facts" table rows, this file's pin table
  and fixed role phrases (for example "servo signal to GPIO14",
  "GPIO35 (door sensor)") against the `PIN_*` constants. Every firmware `PIN_*`
  (including `PIN_LOCK_SERVO`, whose lock work is on hold) must be registered in
  `PIN_CLAIMS` and claimed by at least one current doc line, else setup error.
  Other `GPIO<n>` mentions are listed as `unchecked` and only
  must be a real pin. The SVG's `GPIO<n>` labels must be pins BENCH_WIRING.md
  uses; its layout (which label sits on which wire) is not parsed.
- **Constants**: light rest angle, swing, hold time, upper-press sign, the 6 h
  timer, and the bench sketch's default swing and auto-cycle interval, from
  their stated phrases.
- **Declared bench differences**: the bench starts at 11 degrees of swing
  while production uses 12 degrees. The bench schedules a servo press every
  4 s (`CYCLE_MS`), while production deep-sleeps and wakes on external inputs
  or its 6 h timer (`TIMER_WAKEUP_US`) for periodic checks. The checker verifies
  the bench press guard and production timer registration and compares the
  intervals in milliseconds. For each declared difference, production must
  retain its declared value and the bench may use either declared value.
- **Not covered**: prose without a registered phrase, the temporary 60 s build
  (a `tools/bench.sh` override), and `LIGHT_SWITCH.md`, `THUMB_TURN_STUDY.md`,
  `PLAN.md`, `ASSEMBLY.md`, `POWER_BUDGET.md`, `README.ja.md` (design studies,
  provisional values, other scope). Excluded history lines are listed in
  `EXCLUDED`; an exclusion or required phrase that no longer matches is an
  error, so coverage cannot be lost silently. If a doc is reworded, update the
  phrase list in the checker, never the firmware to satisfy a doc.

Exit codes: 0 consistent, 1 mismatch (`file:line` printed), 2 setup error.

## Host test coverage

[`battery_estimator.h`](battery_estimator.h) contains the standalone C++11
logic. The `assert` cases in [`tests/test_battery.cpp`](tests/test_battery.cpp)
cover the following behavior.

| Pure logic | Host cases |
|---|---|
| `alkalineAaX4Profile`, `nimhAaX5Profile`, `percentFromCellVolts`, `percentFromPackVolts` | `testAlkalineEndpoints`, `testAlkalineInterpolation`, `testNimhCurve` and `testMonotonicDecreasing` cover curve points, interpolation, clamping and monotonicity. `testAdjacentBoundaries` checks both sides of each curve point. `testPackVolts` checks both cell counts through pack conversion. `testNonfiniteInputs` covers invalid voltage readings. |
| `percentFromConsumedMah` | `testConsumedMah` checks both capacities, depletion, clamping and invalid capacities. `testAdjacentBoundaries` checks negative consumption and values around capacity. `testNonfiniteInputs` covers invalid consumption and capacity. |
| `estimatePercent` | `testHybridTakesSmaller` checks both limiting estimates and a tie with the load check skipped. `testLoadCollapse` and `testAdjacentBoundaries` check the skip sentinel and collapse boundary. `testHybridWithActiveLoad` checks a caller-supplied threshold and both limiting estimates under healthy load. `testNonfiniteInputs` covers invalid estimator inputs, including a nonfinite threshold with the load check active and skipped. |
| `levelFromPercent` | `testLevels` and `testAdjacentLevelBoundaries` check all three levels with default and custom thresholds, including values at and immediately around each cutoff. `testNonfiniteInputs` checks invalid percentages and thresholds. |

The host suite covers the profile factories and classifier directly. The
sketch-local profile selection (`activeProfile`, `cellCount`), threshold
forwarding (`batteryLevel`) and display labels (`batteryLevelName`) have no
direct host cases. ADC sampling and scaling, RTC state and event accounting,
wake dispatch and reset, servo sequencing and angle arithmetic, sensor/LED
I/O, and WiFi notification run through the Arduino sketch. Use the ESP32
build check and the hardware checklist below for the sketch.

Run the host tests:

```sh
cd firmware
g++ -std=c++11 -Wall -Wextra -I . tests/test_battery.cpp -o /tmp/test_battery
/tmp/test_battery   # prints "test_battery: all tests passed"
```

`tools/build_check.sh` also runs host scenarios that inject timer wakes after
light presses drive the estimate into Low and Replace. The default build uses
the shipped notification defaults (disabled) and an open door. The configured
build stubs the send-only Wi-Fi/HTTP calls at Low: connect success with a POST
result, POST failure, HTTP begin failure, and connect timeout, checking the
notification event charge and the return to deep sleep after each. The harness
injects the wake cause directly and stubs the network API, so timer scheduling
on the ESP32, real Wi-Fi/TLS and HTTP delivery, and any behavior beyond the
outgoing calls remain outside this coverage.

The battery-reset host scenarios exercise the lock-button wake through
`setup()` with the door open. A hold over five seconds clears accumulated
charge, caches 100%, and flashes the LED five times before sleeping. The
reset wake leaves the lock-cycle count intact and skips servo power, ADC
sampling and notification. It waits for release for up to ten seconds after
the flashes. If the button stays high at the deadline, the sketch still
sleeps with the lock button armed as a wake source, so it can wake again
immediately. A subsequent timer wake with the door open refreshes the cached
percentage from rest voltage and the new timer charge.

The gesture preserves the pending light-press side in RTC memory. After
simulated RTC loss, the next press defaults to upper. If the upper half is
already in, that press can miss and the following lower press toggles the
rocker. The harness uses simulated button timing, wake latches, RTC loss and
an ideal rocker. Actual ESP32 wake timing and physical switch behavior still
require bench verification.

Calibration values (curve tables, capacity, per-event mAh costs, thresholds)
are provisional and must be fitted to measurements. Curves and capacities live
in `battery_estimator.h`. Per-event costs and thresholds are in the parameter
block at the top of `door_lock.ino`.

## 実機で最初に確認すべきこと

- [x] Sketch compiles for ESP32 Dev Module with the versions listed above.
- [ ] MG946R 単体：回転方向と角度の対応、必要トルクでサムターンが回り切るか
- [ ] 回し切りマイクロスイッチが施錠完了位置でのみ確実に入ること（チャタリング含む）
- [ ] サーボ無通電時にサムターンが手で軽く回ること（手動優先・フリーの確認）
- [ ] FET の極性：sleep 中にサーボレールへ電圧が出ていないこと
- [ ] deep sleep 電流の実測（開発ボードはLDOと電源LEDで数百µA〜数mA流れることがある。電池寿命の見積もりはこの値で決まる）
- [ ] ADC 読み値とテスター実測の誤差（→ `ADC_CAL` 補正）
- [ ] 施錠動作中の負荷時電圧：電池が新しいうちに基準値を記録（末期判定 `LOAD_CELL_MIN_V` の妥当性確認）
- [ ] ext1 起床（ボタン2種・ドアセンサ）とタイマー起床がそれぞれ正しく起きること
- [ ] ドアが開いているときに施錠シーケンスが走らないこと
- [ ] 既に施錠済みのときに無駄な駆動をしないこと
- [ ] ネットワーク経由の操作経路が存在しないこと（WiFi は通知送信のみ）の再確認
