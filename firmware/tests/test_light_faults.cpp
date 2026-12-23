// test_light_faults.cpp — Host-side light-path fault-scenario tests for
// door_lock.ino and light_press.h (Issue #209).
//
// Build and run (wired into tools/build_check.sh):
//   mkdir -p /tmp/door_lock_stubs/driver
//   for h in Arduino.h ESP32Servo.h WiFi.h HTTPClient.h WiFiClientSecure.h esp_sleep.h driver/rtc_io.h; do : > "/tmp/door_lock_stubs/$h"; done
//   g++ -std=c++11 -Wall -Wextra -I /tmp/door_lock_stubs -I firmware firmware/tests/test_light_faults.cpp -o /tmp/test_light_faults
//   /tmp/test_light_faults
//
// Uses plain assert(); do not compile with -DNDEBUG.

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

namespace {

struct PowerCut {};

uint32_t nowMs = 0;
bool powered = false;
bool attached = false;
bool everPowered = false;
std::vector<int> angles;

bool cutMidTravel = false;
int wakeCause = 0;
uint64_t wakeExt1Status = 0;
int lightButtonPinLevel = 0;
int batteryAdcMilliVolts = 2700;
int adcReadCount = 0;
int ledHighCount = 0;
int wifiCallCount = 0;
int httpCallCount = 0;
unsigned sleepCount = 0;
uint64_t lastExt1Mask = 0;
int lastExt1Mode = -1;

bool rockerUpperIn = false;  // simulated rocker: true when upper half is pressed in
unsigned toggleCount = 0;

}  // namespace

#define RTC_DATA_ATTR
enum {
  LOW,
  HIGH,
  OUTPUT,
  INPUT,
  INPUT_PULLDOWN,
  ADC_11db,
  WIFI_STA,
  WIFI_OFF,
  WL_CONNECTED,
  ESP_EXT1_WAKEUP_ANY_HIGH,
  ESP_SLEEP_WAKEUP_EXT1,
  ESP_SLEEP_WAKEUP_TIMER
};
using gpio_num_t = int;
using esp_sleep_wakeup_cause_t = int;

void pinMode(int, int) {}
void analogReadResolution(int) {}
void analogSetPinAttenuation(int, int) {}
int analogReadMilliVolts(int) {
  adcReadCount++;
  return batteryAdcMilliVolts;
}
void rtc_gpio_pulldown_en(int) {}
void esp_sleep_enable_ext1_wakeup(uint64_t mask, int mode) {
  lastExt1Mask = mask;
  lastExt1Mode = mode;
}
void esp_sleep_enable_timer_wakeup(uint64_t) {}
int esp_sleep_get_wakeup_cause() { return wakeCause; }
uint64_t esp_sleep_get_ext1_wakeup_status() { return wakeExt1Status; }
void esp_deep_sleep_start() {
  assert(!powered && !attached);
  sleepCount++;
}

struct {
  void begin(int) {}
  void print(...) {}
  void println(...) {}
  void flush() {}
} Serial;

struct String {
  String(const char*) {}
  String(int) {}
  String operator+(String) const { return *this; }
};

struct {
  void mode(int) {
    wifiCallCount++;
    assert(false);
  }
  void begin(const char*, const char*) {
    wifiCallCount++;
    assert(false);
  }
  int status() { return WL_CONNECTED; }
  void disconnect(bool) {
    wifiCallCount++;
    assert(false);
  }
} WiFi;

struct WiFiClientSecure {
  void setInsecure() {}
};

struct HTTPClient {
  bool begin(WiFiClientSecure&, const char*) {
    httpCallCount++;
    assert(false);
    return false;
  }
  void addHeader(const char*, const char*) {}
  int POST(String) {
    httpCallCount++;
    assert(false);
    return 0;
  }
  void end() {}
};

uint32_t millis() { return nowMs; }
void delay(uint32_t ms);
int digitalRead(int pin);
void digitalWrite(int pin, int value);

struct Servo {
  void setPeriodHertz(int) {}
  void attach(int, int, int) {
    assert(powered && !attached);
    attached = true;
  }
  void write(int angle) {
    assert(powered && attached);
    angles.push_back(angle);
  }
  void detach() {
    assert(attached);
    attached = false;
  }
};

// Configure a valid-looking notification target so any accidental entry into
// notifyBatteryIfNeeded() on the light path hits the WiFi/HTTP assertions.
#define NOTIFY_CFG_ENABLED true
#define NOTIFY_CFG_SSID "test-ssid"
#define NOTIFY_CFG_PASSWORD "test-pass"
#define NOTIFY_CFG_URL "https://example.invalid/hook"

#include "../door_lock.ino"

void delay(uint32_t ms) {
  nowMs += ms;
  // Cut at half swing: docs/LIGHT_SWITCH.md puts the toggle near 11 degrees,
  // so the rocker has not moved over yet.
  if (cutMidTravel && attached && !angles.empty() &&
      ms == LIGHT_SWEEP_STEP_MS &&
      std::abs(angles.back() - LIGHT_SERVO_REST_ANGLE) ==
          LIGHT_PRESS_DELTA_DEG / 2) {
    cutMidTravel = false;
    throw PowerCut{};
  }
}

int digitalRead(int pin) {
  if (pin == PIN_LIGHT_BUTTON) return lightButtonPinLevel;
  if (pin == PIN_LOCK_BUTTON) return LOW;
  if (pin == PIN_DOOR_SENSOR) return LOW;
  assert(pin == PIN_LOCK_STATE);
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

namespace {

int lightPressAngle(bool upper, int deltaDeg) {
  const int sign = upper ? LIGHT_UPPER_PRESS_SIGN : -LIGHT_UPPER_PRESS_SIGN;
  return LIGHT_SERVO_REST_ANGLE + sign * deltaDeg;
}

uint32_t lightPressBoundMs(uint32_t setupDelayMs) {
  const uint32_t sweep = 2u * static_cast<uint32_t>(LIGHT_PRESS_DELTA_DEG) *
                         static_cast<uint32_t>(LIGHT_SWEEP_STEP_MS);
  return setupDelayMs + 30u + 200u + sweep + LIGHT_PUSH_HOLD_MS + 200u;
}

void assertBoundedLightPress(size_t start, bool upper, uint32_t elapsed,
                             uint32_t setupDelayMs) {
  assert(angles.size() - start ==
         2u * static_cast<size_t>(LIGHT_PRESS_DELTA_DEG) + 1u);
  const int pressAngle = lightPressAngle(upper, LIGHT_PRESS_DELTA_DEG);
  assert(angles[start] == LIGHT_SERVO_REST_ANGLE);
  assert(angles.back() == LIGHT_SERVO_REST_ANGLE);
  const auto begin =
      angles.begin() + static_cast<std::vector<int>::difference_type>(start);
  const int lo = *std::min_element(begin, angles.end());
  const int hi = *std::max_element(begin, angles.end());
  assert(lo == std::min(LIGHT_SERVO_REST_ANGLE, pressAngle));
  assert(hi == std::max(LIGHT_SERVO_REST_ANGLE, pressAngle));
  assert(elapsed <= lightPressBoundMs(setupDelayMs));
  assert(!powered && !attached);
}

void modelRockerPress(bool pressedUpper) {
  if (rockerUpperIn != pressedUpper) {
    rockerUpperIn = pressedUpper;
    toggleCount++;
  }
}

void resetState() {
  nowMs = 0;
  powered = false;
  attached = false;
  everPowered = false;
  angles.clear();
  cutMidTravel = false;
  wakeCause = 0;
  wakeExt1Status = 0;
  lightButtonPinLevel = LOW;
  batteryAdcMilliVolts = 2700;
  adcReadCount = 0;
  ledHighCount = 0;
  wifiCallCount = 0;
  httpCallCount = 0;
  sleepCount = 0;
  lastExt1Mask = 0;
  lastExt1Mode = -1;
  rockerUpperIn = false;
  toggleCount = 0;

  g_lockCycleCount = 0;
  g_consumedMah = 0.0f;
  g_lastBatteryPct = 100.0f;
  g_bootCount = 0;
  g_lightNextUpper = lightpress::kInitialNextUpper;
}

void runLightWakePress(bool expectedUpper) {
  assert(lightpress::sideToPress(g_lightNextUpper) == expectedUpper);
  const size_t start = angles.size();
  const float consumedBefore = g_consumedMah;
  const uint32_t wakeStart = nowMs;
  const unsigned sleepsBefore = sleepCount;
  const uint32_t setupDelayMs = DEBUG_SERIAL ? 50u : 0u;

  setup();

  assert(sleepCount == sleepsBefore + 1u);
  assertBoundedLightPress(start, expectedUpper, nowMs - wakeStart,
                          setupDelayMs);
  modelRockerPress(expectedUpper);
  assert(g_lightNextUpper ==
         lightpress::nextStateAfterPress(expectedUpper, true));
  assert(g_consumedMah == consumedBefore + MAH_PER_LIGHT_PUSH);
}

bool runDirectPress(bool interrupt) {
  const bool pressedUpper = lightpress::sideToPress(g_lightNextUpper);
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
    assert(angles.back() ==
           lightPressAngle(pressedUpper, LIGHT_PRESS_DELTA_DEG / 2));
    // A power cut resets RAM and drops the servo rail; RTC state is retained.
    attached = false;
    powered = false;
    assert(g_lightNextUpper ==
           lightpress::nextStateAfterPress(pressedUpper, false));
    assert(g_consumedMah == consumedBefore);
    return pressedUpper;
  }

  pushLightSwitch();
  assert(g_lightNextUpper ==
         lightpress::nextStateAfterPress(pressedUpper, true));
  assert(g_consumedMah == consumedBefore + MAH_PER_LIGHT_PUSH);
  assertBoundedLightPress(start, pressedUpper, nowMs - pressStart, 0u);
  modelRockerPress(pressedUpper);
  return pressedUpper;
}

// Scenario 1: held light button across wakes (documented limitation #117 in
// firmware/README.md — repeated wake/press behaviour, no wait-for-release fix).
void testHeldLightButtonAcrossWakes() {
  resetState();
  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = 1ULL << PIN_LIGHT_BUTTON;
  lightButtonPinLevel = HIGH;
  rockerUpperIn = false;  // lower half in: normal alternation toggles each wake

  bool expectedUpper = lightpress::kInitialNextUpper;
  assert(g_lightNextUpper == expectedUpper);

  for (unsigned wake = 0; wake < 3u; ++wake) {
    runLightWakePress(expectedUpper);
    assert(rockerUpperIn == expectedUpper);
    assert(toggleCount == wake + 1u);
    // enterDeepSleep() enables ANY_HIGH ext1 wake while PIN_LIGHT_BUTTON is
    // still HIGH, so the held pin immediately triggers the next wake.
    assert(lastExt1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
    assert((lastExt1Mask & (1ULL << PIN_LIGHT_BUTTON)) != 0);
    assert(digitalRead(PIN_LIGHT_BUTTON) == HIGH);
    expectedUpper = lightpress::nextStateAfterPress(expectedUpper, true);
  }

  assert(g_bootCount == 3u);
  assert(g_consumedMah == 3.0f * MAH_PER_LIGHT_PUSH);
  assert(adcReadCount == 0 && ledHighCount == 0);
  assert(wifiCallCount == 0 && httpCallCount == 0);
}

// Scenario 2: RTC state loss mid-sequence (docs/LIGHT_SWITCH.md — state returns
// to upper; at most one no-change press with no double toggle, then normal).
void testRtcStateLossMidSequence() {
  resetState();
  rockerUpperIn = false;  // lower half in

  // Completed upper press: toggles rocker to upper-in, tracked flips to lower.
  assert(runDirectPress(false) == true);
  assert(rockerUpperIn && toggleCount == 1u && !g_lightNextUpper);

  // Full power loss mid-sequence: RTC memory is lost and resets to upper.
  g_lightNextUpper = lightpress::kInitialNextUpper;
  g_consumedMah = 0.0f;
  g_bootCount = 0;
  everPowered = false;
  angles.clear();

  // Power-on reset boot measures battery and indicates status without driving
  // the servo or changing g_lightNextUpper.
  wakeCause = 0;
  wakeExt1Status = 0;
  setup();
  assert(!everPowered && angles.empty());
  assert(g_lightNextUpper == lightpress::kInitialNextUpper);

  // First light wake after power return presses upper. Because upper is
  // already in, nothing changes (no double toggle), and tracked flips to lower.
  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = 1ULL << PIN_LIGHT_BUTTON;
  const int adcAfterBoot = adcReadCount;
  runLightWakePress(true);
  assert(rockerUpperIn && toggleCount == 1u && !g_lightNextUpper);
  assert(adcReadCount == adcAfterBoot);

  // Next activation presses lower and toggles once: self-correction resumes.
  runLightWakePress(false);
  assert(!rockerUpperIn && toggleCount == 2u && g_lightNextUpper);
  assert(adcReadCount == adcAfterBoot);

  // Lose RTC state when lower half is in: first press after power return is
  // upper and toggles immediately.
  g_lightNextUpper = lightpress::kInitialNextUpper;
  runLightWakePress(true);
  assert(rockerUpperIn && toggleCount == 3u && !g_lightNextUpper);
  assert(adcReadCount == adcAfterBoot);
  assert(wifiCallCount == 0 && httpCallCount == 0);
}

// Scenario 3: low-battery level at press time (press behaviour unchanged;
// battery/LED/notification paths untouched on a light-only wake).
void testLowBatteryAtPressTime() {
  resetState();
  assert(notifyConfigured());

  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = 1ULL << PIN_LIGHT_BUTTON;
  batteryAdcMilliVolts = 2240;  // alkaline pack ~4.93 V -> cell ~1.23 V -> Low
  g_lastBatteryPct = 20.0f;     // low battery level before the press
  rockerUpperIn = true;         // upper half already in

  const float restVolts =
      (batteryAdcMilliVolts / 1000.0f) * DIVIDER_RATIO * ADC_CAL;
  const float pct = battery::estimatePercent(activeProfile(), restVolts, -1.0f,
                                             g_consumedMah, LOAD_CELL_MIN_V);
  assert(batteryLevel(pct) == battery::Level::Low);

  // Light-only wake runs the bounded press, flips tracked state and accounts
  // for charge without sampling ADC, blinking LED or invoking WiFi notify.
  runLightWakePress(true);
  assert(rockerUpperIn && toggleCount == 0u && !g_lightNextUpper);
  assert(g_lastBatteryPct == 20.0f && adcReadCount == 0 && ledHighCount == 0);
  assert(wifiCallCount == 0 && httpCallCount == 0);

  // Next activation presses lower and toggles once while battery remains Low.
  runLightWakePress(false);
  assert(!rockerUpperIn && toggleCount == 1u && g_lightNextUpper);
  assert(g_lastBatteryPct == 20.0f && adcReadCount == 0 && ledHighCount == 0);
  assert(wifiCallCount == 0 && httpCallCount == 0);
  assert(g_bootCount == 2u);
}

// Scenario 4: power cut mid-press (docs/LIGHT_SWITCH.md — state flips only on
// completion; an interrupted press leaves the same side pending and retries).
void testPowerCutMidPress() {
  resetState();
  rockerUpperIn = false;  // lower half in

  // Power cut mid-travel on an upper press: state stays upper, no toggle.
  assert(runDirectPress(true) == true);
  assert(!rockerUpperIn && toggleCount == 0u && g_lightNextUpper == true);
  assert(g_consumedMah == 0.0f);

  // Next activation retries upper, completes, toggles and flips to lower.
  assert(runDirectPress(false) == true);
  assert(rockerUpperIn && toggleCount == 1u && g_lightNextUpper == false);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH);

  // Power cut mid-travel on a lower press: state stays lower (does not flip
  // and does not reset to upper), no toggle.
  assert(runDirectPress(true) == false);
  assert(rockerUpperIn && toggleCount == 1u && g_lightNextUpper == false);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH);

  // Next activation retries lower, completes, toggles and flips to upper.
  assert(runDirectPress(false) == false);
  assert(!rockerUpperIn && toggleCount == 2u && g_lightNextUpper == true);
  assert(g_consumedMah == 2.0f * MAH_PER_LIGHT_PUSH);
  assert(adcReadCount == 0 && ledHighCount == 0);
  assert(wifiCallCount == 0 && httpCallCount == 0);
}

}  // namespace

int main() {
  // Check the sketch's static RTC default before any test resets globals.
  assert(g_lightNextUpper == lightpress::kInitialNextUpper);

  testHeldLightButtonAcrossWakes();
  testRtcStateLossMidSequence();
  testLowBatteryAtPressTime();
  testPowerCutMidPress();

  std::printf("PASS: light fault scenario tests\n");
  return 0;
}
