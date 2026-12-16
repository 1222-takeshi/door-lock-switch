// Run with python3 tools/test_firmware_safety.py. Each case starts a fresh process.
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <string>
#include <vector>

#define RTC_DATA_ATTR
enum { LOW, HIGH, OUTPUT, INPUT, INPUT_PULLDOWN, ADC_11db, WIFI_STA, WIFI_OFF,
       WL_CONNECTED, ESP_EXT1_WAKEUP_ANY_HIGH, ESP_SLEEP_WAKEUP_EXT1, ESP_SLEEP_WAKEUP_TIMER };
using gpio_num_t = int;
using esp_sleep_wakeup_cause_t = int;
void pinMode(int, int) {}
void analogReadResolution(int) {}
void analogSetPinAttenuation(int, int) {}
int analogReadMilliVolts(int) { return 2700; }
void rtc_gpio_pulldown_en(int) {}
void esp_sleep_enable_ext1_wakeup(uint64_t, int) {}
void esp_sleep_enable_timer_wakeup(uint64_t) {}
int esp_sleep_get_wakeup_cause() { return 0; }
uint64_t esp_sleep_get_ext1_wakeup_status() { return 0; }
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

static std::string scenario;
static const int stopAngle = LOCK_SERVO_PARK_ANGLE + 5;
static bool stalled, settled;
static uint32_t buttonReleaseMs;  // lock button reads HIGH until this time

void delay(uint32_t ms) {
  nowMs += ms;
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
  if (pin == PIN_SERVO_POWER_EN) {
    powered = (value == HIGH) == SERVO_POWER_ACTIVE_HIGH;
    everPowered |= powered;
    if (!powered) assert(!attached);
  }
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
