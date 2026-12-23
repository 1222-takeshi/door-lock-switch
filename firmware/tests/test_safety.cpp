// Run with python3 tools/test_firmware_safety.py. Each case starts a fresh process.
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <string>
#include <vector>

static std::string scenario;
struct PowerCut {};
static bool cutMidTravel = false;
static int wakeCause = 0;               // ESP_SLEEP_WAKEUP_* set per scenario
static uint64_t wakeExt1Status = 0;
static int batteryAdcMilliVolts = 2700;
static int adcReadCount = 0;
static int ledHighCount = 0;

#define RTC_DATA_ATTR
enum { LOW, HIGH, OUTPUT, INPUT, INPUT_PULLDOWN, ADC_11db, WIFI_STA, WIFI_OFF,
       WL_CONNECTED, ESP_EXT1_WAKEUP_ANY_HIGH, ESP_SLEEP_WAKEUP_EXT1, ESP_SLEEP_WAKEUP_TIMER };
using gpio_num_t = int;
using esp_sleep_wakeup_cause_t = int;
void pinMode(int, int) {}
void analogReadResolution(int) {}
void analogSetPinAttenuation(int, int) {}
int analogReadMilliVolts(int) { adcReadCount++; return batteryAdcMilliVolts; }
void rtc_gpio_pulldown_en(int) {}
void esp_sleep_enable_ext1_wakeup(uint64_t, int) {}
void esp_sleep_enable_timer_wakeup(uint64_t) {}
int esp_sleep_get_wakeup_cause() { return wakeCause; }
uint64_t esp_sleep_get_ext1_wakeup_status() { return wakeExt1Status; }
void esp_deep_sleep_start() {}
struct {
  void begin(int) {}
  void print(...) {}
  void println(...) {}
  void flush() {}
} Serial;

// Only the outgoing notification API is available. Defaults must never connect.
struct String {
  String(const char*) {}
  String(int) {}
  String operator+(String) const { return *this; }
};
struct {
  void mode(int) { assert(false); }
  void begin(const char*, const char*) { assert(false); }
  int status() { return WL_CONNECTED; }
  void disconnect(bool) {}
} WiFi;
struct WiFiClientSecure { void setInsecure() {} };
struct HTTPClient {
  bool begin(WiFiClientSecure&, const char*) { return false; }
  void addHeader(const char*, const char*) {}
  int POST(String) { assert(false); return 0; }
  void end() {}
};

static uint32_t nowMs;
static bool powered, attached, everPowered;
static std::vector<int> angles;
uint32_t millis() { return nowMs; }
void delay(uint32_t ms);
int digitalRead(int pin);
void digitalWrite(int pin, int value);
struct Servo {
  void setPeriodHertz(int) {}
  void attach(int, int, int) { assert(powered && !attached); attached = true; }
  void write(int angle) { assert(powered && attached); angles.push_back(angle); }
  void detach() { assert(attached); attached = false; }
};

#include <cstring>
#ifdef CASE_PLACEHOLDER
#define NOTIFY_CFG_ENABLED true
#define NOTIFY_CFG_URL "https://example.invalid/hook"
#endif
#ifdef CASE_PLAINURL
#define NOTIFY_CFG_ENABLED true
#define NOTIFY_CFG_SSID "home"
#define NOTIFY_CFG_PASSWORD "secret"
#define NOTIFY_CFG_URL "http://example.invalid/hook"
#endif
#include "../door_lock.ino"

static const int stopAngle = LOCK_SERVO_PARK_ANGLE + 5;
static bool stalled, settled;
static uint32_t buttonReleaseMs;  // lock button reads HIGH until this time
static bool rockerUpperIn = false;  // simulated rocker: which half is pressed in
static unsigned toggleCount = 0;

void delay(uint32_t ms) {
  nowMs += ms;
  // Cut at half swing: docs/LIGHT_SWITCH.md puts the toggle near 11 degrees,
  // so the rocker has not moved over yet.
  if (cutMidTravel && attached && ms == LIGHT_SWEEP_STEP_MS &&
      std::abs(angles.back() - LIGHT_SERVO_REST_ANGLE) ==
          LIGHT_PRESS_DELTA_DEG / 2) {
    cutMidTravel = false;
    throw PowerCut();
  }
  if (!attached || angles.empty()) return;
  if (angles.back() == LOCK_SERVO_LOCK_ANGLE && ms == 20) settled = true;
  if (!stalled && ((scenario == "timeout" && angles.back() == stopAngle) ||
                   (scenario == "late" && angles.back() == LOCK_SERVO_LOCK_ANGLE))) {
    nowMs += LOCK_TIMEOUT_MS;  // Stall before the next step or the final check.
    stalled = true;
  }
}

int digitalRead(int pin) {
  if (pin == PIN_LOCK_BUTTON) return nowMs < buttonReleaseMs ? HIGH : LOW;
  if (pin == PIN_DOOR_SENSOR) return scenario == "open" ? LOW : HIGH;
  assert(pin == PIN_LOCK_STATE);
  if (scenario == "already") return LOW;
  if (scenario == "early" && !angles.empty() && angles.back() >= stopAngle) return LOW;
  if (scenario == "settled" && settled) return LOW;
  if (stalled) return LOW;  // Switch closes only after the deadline.
  return HIGH;
}

void digitalWrite(int pin, int value) {
  if (pin == PIN_STATUS_LED && value == HIGH) ledHighCount++;
  if (pin == PIN_SERVO_POWER_EN) {
    powered = (value == HIGH) == SERVO_POWER_ACTIVE_HIGH;
    everPowered |= powered;
    if (!powered) assert(!attached);
  }
}

static uint32_t lightPressBoundMs(uint32_t setupDelayMs) {
  const uint32_t sweep = 2u * static_cast<uint32_t>(LIGHT_PRESS_DELTA_DEG) *
                         static_cast<uint32_t>(LIGHT_SWEEP_STEP_MS);
  return setupDelayMs + 30u + 200u + sweep + LIGHT_PUSH_HOLD_MS + 200u;
}

static void assertBoundedLightPress(size_t start, bool upper, uint32_t elapsed,
                                    uint32_t setupDelayMs) {
  assert(angles.size() - start ==
         2u * static_cast<size_t>(LIGHT_PRESS_DELTA_DEG) + 1u);
  const int pressAngle = light_press::pressAngle(
      upper, LIGHT_SERVO_REST_ANGLE, LIGHT_PRESS_DELTA_DEG,
      LIGHT_UPPER_PRESS_SIGN);
  assert(angles[start] == LIGHT_SERVO_REST_ANGLE);
  assert(angles.back() == LIGHT_SERVO_REST_ANGLE);
  const auto begin = angles.begin() + static_cast<std::vector<int>::difference_type>(start);
  const int lo = *std::min_element(begin, angles.end());
  const int hi = *std::max_element(begin, angles.end());
  assert(lo >= std::min(LIGHT_SERVO_REST_ANGLE, pressAngle));
  assert(hi <= std::max(LIGHT_SERVO_REST_ANGLE, pressAngle));
  if (upper) {
    assert(hi == pressAngle && lo == LIGHT_SERVO_REST_ANGLE);
  } else {
    assert(lo == pressAngle && hi == LIGHT_SERVO_REST_ANGLE);
  }
  assert(elapsed <= lightPressBoundMs(setupDelayMs));
  assert(!powered && !attached);
}

static void modelRockerPress(bool pressedUpper) {
  if (rockerUpperIn != pressedUpper) {
    rockerUpperIn = pressedUpper;
    toggleCount++;
  }
}

static void setupPress(bool pressedUpper) {
  const size_t start = angles.size();
  const float consumedBefore = g_consumedMah;
  const uint32_t wakeStart = nowMs;
  setup();
  assertBoundedLightPress(start, pressedUpper, nowMs - wakeStart, 50u);
  modelRockerPress(pressedUpper);
  assert(g_lightNextUpper == light_press::nextUpperAfterCompletedPress(pressedUpper));
  assert(g_consumedMah == consumedBefore + MAH_PER_LIGHT_PUSH);
}

// Runs one press through the sketch. An interrupted press throws a power cut
// mid-travel, before the completion flip, detach and power-off.
static bool pressViaFirmware(bool interrupt) {
  const bool pressedUpper = light_press::pressUpper(g_lightNextUpper);
  const float consumedBefore = g_consumedMah;
  const size_t start = angles.size();
  const uint32_t pressStart = nowMs;
  if (interrupt) {
    cutMidTravel = true;
    bool aborted = false;
    try {
      pushLightSwitch();
    } catch (const PowerCut&) {
      aborted = true;
    }
    assert(aborted && !cutMidTravel && powered && attached);
    assert(angles.back() == light_press::pressAngle(
                               pressedUpper, LIGHT_SERVO_REST_ANGLE,
                               LIGHT_PRESS_DELTA_DEG / 2,
                               LIGHT_UPPER_PRESS_SIGN));
    // A power cut resets RAM and cuts the servo rail; RTC state is retained.
    attached = false;
    powered = false;
    assert(g_lightNextUpper == pressedUpper);  // flips only on completion
    assert(g_consumedMah == consumedBefore);
    return pressedUpper;
  }
  pushLightSwitch();
  assert(g_lightNextUpper == light_press::nextUpperAfterCompletedPress(pressedUpper));
  assert(g_consumedMah == consumedBefore + MAH_PER_LIGHT_PUSH);
  assertBoundedLightPress(start, pressedUpper, nowMs - pressStart, 0u);
  modelRockerPress(pressedUpper);
  return pressedUpper;
}

int main(int argc, char** argv) {
  assert(argc == 2);
  scenario = argv[1];
  if (scenario == "notify") {
    notifyBatteryIfNeeded(battery::Level::Replace, 0);
    assert(!everPowered);
  } else if (scenario == "reset_short" || scenario == "reset_long") {
    g_consumedMah = 50.0f;
    g_lastBatteryPct = 10.0f;
    buttonReleaseMs = scenario == "reset_short" ? 5000 : 8000;
    bool reset = checkBatteryResetGesture();
    assert(reset == (scenario == "reset_long"));
    assert(g_consumedMah == (reset ? 0.0f : 50.0f));
    assert(g_lastBatteryPct == (reset ? 100.0f : 10.0f));
    // A still-held button would wake ext1 again as soon as we sleep.
    assert(!reset || digitalRead(PIN_LOCK_BUTTON) == LOW);
  } else if (scenario == "light") {
    pushLightSwitch();
    assert(!angles.empty() && angles.back() == LIGHT_SERVO_REST_ANGLE);
  } else if (scenario == "light_held") {
    wakeCause = ESP_SLEEP_WAKEUP_EXT1;
    wakeExt1Status = 1ULL << PIN_LIGHT_BUTTON;
    g_consumedMah = 0.0f;
    rockerUpperIn = false;  // lower half in: normal alternation toggles each wake
    toggleCount = 0;
    bool expectedUpper = light_press::initialNextUpper();
    assert(g_lightNextUpper == expectedUpper);
    // A button held HIGH wakes ext1 again after each sleep (documented #117).
    for (int wake = 0; wake < 3; wake++) {
      setupPress(expectedUpper);
      assert(rockerUpperIn == expectedUpper && toggleCount == static_cast<unsigned>(wake + 1));
      expectedUpper = !expectedUpper;
    }
    assert(g_bootCount == 3u && adcReadCount == 0);
  } else if (scenario == "light_rtc_loss") {
    rockerUpperIn = false;  // lower half in
    toggleCount = 0;
    g_consumedMah = 0.0f;
    g_lightNextUpper = light_press::initialNextUpper();  // upper after power loss

    // Completed upper press: toggles, state flips to lower.
    assert(pressViaFirmware(false));
    assert(rockerUpperIn && toggleCount == 1u && !g_lightNextUpper);

    // Press interrupted mid-travel by a power cut that retains RTC state:
    // state flips only on completion, so lower stays pending.
    pressViaFirmware(true);
    assert(!g_lightNextUpper);
    // Next activation presses the same side again and retries the toggle.
    assert(!pressViaFirmware(false));
    assert(!rockerUpperIn && toggleCount == 2u && g_lightNextUpper);

    // Complete one more press (upper), then lose RTC state mid-sequence:
    // tracked state initialises to upper.
    assert(pressViaFirmware(false));
    assert(rockerUpperIn && toggleCount == 3u && !g_lightNextUpper);
    g_lightNextUpper = light_press::initialNextUpper();
    assert(g_lightNextUpper);

    // Reality has upper half in, so tracked upper lands on the already-in
    // half: no double toggle; the tracked state flips to lower.
    assert(pressViaFirmware(false));
    assert(rockerUpperIn && toggleCount == 3u && !g_lightNextUpper);
    // Next activation presses lower and toggles once: self-correction resumes.
    assert(!pressViaFirmware(false));
    assert(!rockerUpperIn && toggleCount == 4u && g_lightNextUpper);
    assert(adcReadCount == 0);
  } else if (scenario == "light_low_battery") {
    wakeCause = ESP_SLEEP_WAKEUP_EXT1;
    wakeExt1Status = 1ULL << PIN_LIGHT_BUTTON;
    batteryAdcMilliVolts = 2240;  // alkaline pack ~4.93 V -> cell ~1.23 V -> Low
    g_lastBatteryPct = 20.0f;     // low battery level before the press
    g_consumedMah = 0.0f;
    g_lightNextUpper = light_press::initialNextUpper();
    rockerUpperIn = true;  // upper half already in: tracked upper would repeat it
    toggleCount = 0;
    ledHighCount = 0;

    const float restVolts = (batteryAdcMilliVolts / 1000.0f) * DIVIDER_RATIO * ADC_CAL;
    const float pct = battery::estimatePercent(activeProfile(), restVolts, -1.0f,
                                               g_consumedMah, LOAD_CELL_MIN_V);
    assert(batteryLevel(pct) == battery::Level::Low);

    // A light-only wake still runs the bounded press, flips the tracked side
    // and adds consumption without sampling battery level, LED indication or
    // notification. Here tracked upper lands on the already-in half: no toggle.
    setupPress(light_press::pressUpper(g_lightNextUpper));
    assert(rockerUpperIn && toggleCount == 0u && !g_lightNextUpper);
    assert(g_lastBatteryPct == 20.0f && adcReadCount == 0 && ledHighCount == 0);
    // Next activation presses the opposite (out) half and toggles once: the
    // tracked state self-corrects while the battery remains Low.
    setupPress(light_press::pressUpper(g_lightNextUpper));
    assert(!rockerUpperIn && toggleCount == 1u && g_lightNextUpper);
    assert(g_lastBatteryPct == 20.0f && adcReadCount == 0 && ledHighCount == 0);
    assert(g_bootCount == 2u);
  } else {
    bool detected = scenario == "early" || scenario == "settled";
    assert(runLockSequence() == (scenario == "already" || detected));
    assert(g_lockCycleCount == (detected ? 1u : 0u));
    if (scenario == "open" || scenario == "already") {
      assert(!everPowered && angles.empty());
    } else {
      assert(!angles.empty() && angles.back() == LOCK_SERVO_PARK_ANGLE);
      if (scenario == "timeout" || scenario == "late") assert(stalled);
      if (scenario == "early" || scenario == "timeout") {
        assert(*std::max_element(angles.begin(), angles.end()) == stopAngle);
      }
    }
  }
  assert(!powered && !attached);
}
