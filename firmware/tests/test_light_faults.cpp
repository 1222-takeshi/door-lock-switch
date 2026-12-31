// Host tests for light, battery timer and battery reset wakes in door_lock.ino.
// Build and run with tools/build_check.sh. Assertions must be enabled.
//
// Network behaviour uses the send-only WiFi/HTTPClient stubs below: only the
// production calls (WiFi mode/begin/status/disconnect, WiFiClientSecure
// setInsecure and HTTPClient begin/addHeader/POST/end) exist, with no receive
// or command API. The stubs model connect success/timeout, HTTP begin failure
// and POST return codes; they cannot model real Wi-Fi/TLS, timing or server
// delivery. Current firmware limitations are asserted as-is rather than fixed
// (for example, a connection timeout returns without charging MAH_PER_NOTIFY).

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace {

struct DeepSleep {};
struct PowerCut {};
enum class CutAt { None, Outbound, Returning };
enum class CloseDoorAt { None, Outbound, Hold, Returning };

struct ServoCommand {
  int angle;
  uint32_t atMs;
};

std::vector<ServoCommand> commands;
uint32_t nowMs = 0;
uint32_t wakeDeadlineMs = 0;
bool powered = false;
bool attached = false;
bool allowLockServo = false;
int attachedServoPin = -1;
bool lockSwitchCloses = false;
bool lockSwitchClosed = false;
bool railEnabledThisWake = false;
bool reachedPressAngle = false;
CutAt cutAt = CutAt::None;
CloseDoorAt closeDoorAt = CloseDoorAt::None;
bool reopenDoorOnReturn = false;

struct WakeTrace {
  std::vector<ServoCommand> lockCommands;
  int lockAttachCount = 0;
  float chargeAtLockAttach = 0.0f;
  float cachedPctAtLockAttach = 0.0f;
  int adcReadsAtLockAttach = 0;
  int ledBlinksAtLockAttach = 0;
  float chargeAtFirstAdc = -1.0f;
  float chargeAtLoadedAdc = -1.0f;
  float chargeAtRestAdc = -1.0f;
  float chargeAtFirstLedBlink = -1.0f;
  float cachedPctAtFirstLedBlink = -1.0f;
  int doorSensorReads = 0;
  float chargeAtDoorSensorRead = -1.0f;
  float cachedPctAtDoorSensorRead = -1.0f;
  int adcReadsAtDoorSensorRead = 0;
  int wifiOffCallsAtDoorSensorRead = 0;
  bool doorClosedMidStroke = false;
  bool doorReopenedMidStroke = false;
  float chargeAtDoorClose = -1.0f;
  int lightAttachCount = 0;
  float chargeAtLightAttach = -1.0f;
  int nextUpperAtLightAttach = -1;
  float chargeAtLightPeak = -1.0f;
  int nextUpperAtLightPeak = -1;
  float chargeAtLightDetach = -1.0f;
  int nextUpperAtLightDetach = -1;
  float chargeAtLightPowerOff = -1.0f;
  int nextUpperAtLightPowerOff = -1;
  int lightButtonReads = 0;
  int lockButtonReads = 0;
};
WakeTrace wakeTrace;
bool inSetup = false;

int wakeCause = 0;
uint64_t wakeExt1Status = 0;
uint64_t rtcPulldownMask = 0;
uint64_t ext1Mask = 0;
int ext1Mode = -1;
uint64_t timerWakeUs = 0;
bool lightButtonHeld = false;
uint32_t lightButtonReleaseMs = 0;
uint32_t lockButtonReleaseMs = 0;
bool modelDoorExt1Wake = false;
int batteryAdcMilliVolts = 2700;
int loadedBatteryAdcMilliVolts = -1;
int adcReads = 0;
int ledBlinks = 0;

// Ideal rocker fixture from docs/LIGHT_SWITCH.md. Servo commands drive the
// model, with a full stroke pressing the corresponding half in.
bool rockerUpperIn = false;
unsigned rockerChanges = 0;
bool toggleRockerMidOutbound = false;

void toggleRockerByHand() {
  rockerUpperIn = !rockerUpperIn;
  ++rockerChanges;
}

// Test-side switches for the existing outgoing-only Wi-Fi/HTTP stubs. Unless a
// notification scenario opts in, any network call fails the assertions.
struct StubNetwork {
  bool expectCalls = false;
  bool connects = false;
  bool httpBeginOk = false;
  int postCode = 0;
  std::string expectedSsid;
  std::string expectedPassword;
  std::string expectedUrl;
  std::string expectedPayload;
  // Opt-in for a wake that legitimately attempts a notification twice (a
  // timer wake that then runs the lock sequence). Attempt 2 expects its own
  // payload; attempt 1's observation points are kept separately.
  bool expectSecondAttempt = false;
  std::string expectedPayload2;
  float firstChargeAtWifiStart = 0.0f;
  float firstCachedPctAtWifiStart = 0.0f;
  int firstLedBlinksAtWifiStart = 0;
  float firstChargeAtPost = 0.0f;
  float firstCachedPctAtPost = 0.0f;
  int modeStaCalls = 0;
  int modeOffCalls = 0;
  int beginCalls = 0;
  int statusCalls = 0;
  int disconnectCalls = 0;
  int insecureCalls = 0;
  int httpBeginCalls = 0;
  int headerCalls = 0;
  int postCalls = 0;
  int endCalls = 0;
  float chargeAtWifiStart = 0.0f;
  float cachedPctAtWifiStart = 0.0f;
  int ledBlinksAtWifiStart = 0;
  float chargeAtPost = 0.0f;
  float cachedPctAtPost = 0.0f;
  bool staMode = false;
  bool clientInsecure = false;
  bool httpStarted = false;
};

StubNetwork network;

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
  WL_DISCONNECTED,
  ESP_EXT1_WAKEUP_ANY_HIGH,
  ESP_SLEEP_WAKEUP_EXT1,
  ESP_SLEEP_WAKEUP_TIMER
};
using gpio_num_t = int;
using esp_sleep_wakeup_cause_t = int;

namespace {

int doorSensorLevel = LOW;
int doorSensorReads = 0;

}  // namespace

void pinMode(int, int) {}
void analogReadResolution(int) {}
void analogSetPinAttenuation(int, int) {}
int analogReadMilliVolts(int);
void rtc_gpio_pulldown_en(int pin) { rtcPulldownMask |= (1ULL << pin); }
void esp_sleep_enable_ext1_wakeup(uint64_t mask, int mode) {
  ext1Mask = mask;
  ext1Mode = mode;
}
void esp_sleep_enable_timer_wakeup(uint64_t timeUs) {
  timerWakeUs = timeUs;
}
int esp_sleep_get_wakeup_cause() { return wakeCause; }
uint64_t esp_sleep_get_ext1_wakeup_status() { return wakeExt1Status; }
void esp_deep_sleep_start();

struct {
  void begin(int) {}
  void print(...) {}
  void println(...) {}
  void flush() {}
} Serial;

struct String {
  String(const char* s = "") : value(s ? s : "") {}
  String(int v) : value(std::to_string(v)) {}
  String operator+(const String& other) const {
    String result(*this);
    result.value += other.value;
    return result;
  }
  const char* c_str() const { return value.c_str(); }

 private:
  std::string value;
};

struct StubWiFi {
  void mode(int mode);
  void begin(const char* ssid, const char* password) {
    assert(network.expectCalls && network.staMode);
    assert(std::string(ssid) == network.expectedSsid);
    assert(std::string(password) == network.expectedPassword);
    ++network.beginCalls;
  }
  int status() {
    assert(network.expectCalls && network.staMode &&
           network.beginCalls == network.modeStaCalls);
    ++network.statusCalls;
    return network.connects ? WL_CONNECTED : WL_DISCONNECTED;
  }
  void disconnect(bool force) {
    assert(network.expectCalls && network.connects && network.staMode);
    assert(force);
    ++network.disconnectCalls;
  }
} WiFi;

struct WiFiClientSecure {
  void setInsecure() {
    assert(network.expectCalls && network.connects && network.staMode);
    assert(!network.clientInsecure || network.expectSecondAttempt);
    network.clientInsecure = true;
    ++network.insecureCalls;
  }
};

struct HTTPClient {
  bool begin(WiFiClientSecure&, const char* url) {
    assert(network.expectCalls && network.clientInsecure);
    assert(std::string(url) == network.expectedUrl);
    ++network.httpBeginCalls;
    network.httpStarted = network.httpBeginOk;
    return network.httpBeginOk;
  }
  void addHeader(const char* name, const char* value) {
    assert(network.expectCalls && network.httpStarted);
    assert(std::strcmp(name, "Content-Type") == 0);
    assert(std::strcmp(value, "application/json") == 0);
    ++network.headerCalls;
  }
  int POST(String payload);
  void end() {
    assert(network.expectCalls && network.httpStarted);
    network.httpStarted = false;
    ++network.endCalls;
  }
};

uint32_t millis() { return nowMs; }
void delay(uint32_t ms);
int digitalRead(int pin);
void digitalWrite(int pin, int value);

struct Servo {
  void setPeriodHertz(int) {}
  void attach(int pin, int, int);
  void write(int angle);
  void detach();
};

#ifndef LIGHT_FAULTS_NOTIFY_CONFIGURED
#define LIGHT_FAULTS_NOTIFY_CONFIGURED 0
#endif

// A configured target exposes accidental low-battery notification on light wakes.
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
#define NOTIFY_CFG_ENABLED true
#define NOTIFY_CFG_SSID "test-ssid"
#define NOTIFY_CFG_PASSWORD "test-pass"
#define NOTIFY_CFG_URL "https://example.invalid/hook"
#endif

#include "../door_lock.ino"

void StubWiFi::mode(int mode) {
  assert(network.expectCalls);
  if (mode == WIFI_STA) {
    assert(!network.staMode);
    assert(network.modeStaCalls == 0 || network.expectSecondAttempt);
    network.staMode = true;
    ++network.modeStaCalls;
    network.chargeAtWifiStart = g_consumedMah;
    network.cachedPctAtWifiStart = g_lastBatteryPct;
    network.ledBlinksAtWifiStart = ledBlinks;
    if (network.modeStaCalls == 1) {
      network.firstChargeAtWifiStart = g_consumedMah;
      network.firstCachedPctAtWifiStart = g_lastBatteryPct;
      network.firstLedBlinksAtWifiStart = ledBlinks;
    }
  } else {
    assert(mode == WIFI_OFF && network.staMode);
    network.staMode = false;
    ++network.modeOffCalls;
  }
}

int HTTPClient::POST(String payload) {
  assert(network.expectCalls && network.httpStarted);
  assert(!powered && !attached);
  assert(std::string(payload.c_str()) ==
         (network.modeStaCalls == 1 ? network.expectedPayload
                                    : network.expectedPayload2));
  ++network.postCalls;
  network.chargeAtPost = g_consumedMah;
  network.cachedPctAtPost = g_lastBatteryPct;
  if (network.modeStaCalls == 1) {
    network.firstChargeAtPost = g_consumedMah;
    network.firstCachedPctAtPost = g_lastBatteryPct;
  }
  return network.postCode;
}

int analogReadMilliVolts(int) {
  ++adcReads;
  if (inSetup && wakeTrace.chargeAtFirstAdc < 0.0f) {
    wakeTrace.chargeAtFirstAdc = g_consumedMah;
  }
  if (attached && attachedServoPin == PIN_LOCK_SERVO) {
    if (wakeTrace.chargeAtLoadedAdc < 0.0f) wakeTrace.chargeAtLoadedAdc = g_consumedMah;
    assert(wakeTrace.chargeAtLoadedAdc == g_consumedMah);
    if (loadedBatteryAdcMilliVolts >= 0) return loadedBatteryAdcMilliVolts;
  } else if (wakeTrace.lockAttachCount > 0) {
    if (wakeTrace.chargeAtRestAdc < 0.0f) wakeTrace.chargeAtRestAdc = g_consumedMah;
    assert(wakeTrace.chargeAtRestAdc == g_consumedMah);
  }
  return batteryAdcMilliVolts;
}

namespace {

const uint64_t lightWakeBit = 1ULL << PIN_LIGHT_BUTTON;
const uint64_t lockWakeBit = 1ULL << PIN_LOCK_BUTTON;
const uint64_t doorWakeBit = 1ULL << PIN_DOOR_SENSOR;
const bool powerOnNextUpper = g_lightNextUpper;

int pressAngle(bool upper) {
  const int swing = LIGHT_UPPER_PRESS_SIGN * LIGHT_PRESS_DELTA_DEG;
  return LIGHT_SERVO_REST_ANGLE + (upper ? swing : -swing);
}

}  // namespace

void Servo::attach(int pin, int, int) {
  assert(pin == PIN_LIGHT_SERVO || (allowLockServo && pin == PIN_LOCK_SERVO));
  assert(powered && !attached);
  attached = true;
  attachedServoPin = pin;
  if (pin == PIN_LIGHT_SERVO && inSetup) {
    ++wakeTrace.lightAttachCount;
    wakeTrace.chargeAtLightAttach = g_consumedMah;
    wakeTrace.nextUpperAtLightAttach = g_lightNextUpper ? 1 : 0;
  }
  if (pin == PIN_LOCK_SERVO) {
    ++wakeTrace.lockAttachCount;
    wakeTrace.chargeAtLockAttach = g_consumedMah;
    wakeTrace.cachedPctAtLockAttach = g_lastBatteryPct;
    wakeTrace.adcReadsAtLockAttach = adcReads;
    wakeTrace.ledBlinksAtLockAttach = ledBlinks;
  }
}

void Servo::write(int angle) {
  assert(powered && attached);
  if (attachedServoPin == PIN_LOCK_SERVO) {
    wakeTrace.lockCommands.push_back({angle, nowMs});
    if (lockSwitchCloses && angle == LOCK_SERVO_LOCK_ANGLE) {
      lockSwitchClosed = true;
    }
    return;
  }
  commands.push_back({angle, nowMs});
  if (angle == pressAngle(true) || angle == pressAngle(false)) {
    reachedPressAngle = true;
    if (inSetup) {
      wakeTrace.chargeAtLightPeak = g_consumedMah;
      wakeTrace.nextUpperAtLightPeak = g_lightNextUpper ? 1 : 0;
    }
    const bool pressedUpper = angle == pressAngle(true);
    if (rockerUpperIn != pressedUpper) {
      rockerUpperIn = pressedUpper;
      ++rockerChanges;
    }
  }
}

void Servo::detach() {
  assert(attached);
  if (inSetup && attachedServoPin == PIN_LIGHT_SERVO) {
    wakeTrace.chargeAtLightDetach = g_consumedMah;
    wakeTrace.nextUpperAtLightDetach = g_lightNextUpper ? 1 : 0;
  }
  attached = false;
  attachedServoPin = -1;
}

void delay(uint32_t ms) {
  nowMs += ms;
  if (wakeDeadlineMs != 0) assert(nowMs <= wakeDeadlineMs);
  if (attached && attachedServoPin == PIN_LIGHT_SERVO && !commands.empty()) {
    const int offsetFromRest =
        std::abs(commands.back().angle - LIGHT_SERVO_REST_ANGLE);
    if (closeDoorAt != CloseDoorAt::None) {
      const bool atOutboundMid =
          closeDoorAt == CloseDoorAt::Outbound && !reachedPressAngle &&
          offsetFromRest == LIGHT_PRESS_DELTA_DEG / 2;
      const bool atHold =
          closeDoorAt == CloseDoorAt::Hold && reachedPressAngle &&
          ms == LIGHT_PUSH_HOLD_MS &&
          (commands.back().angle == pressAngle(true) ||
           commands.back().angle == pressAngle(false));
      const bool atReturnMid =
          closeDoorAt == CloseDoorAt::Returning && reachedPressAngle &&
          offsetFromRest == LIGHT_PRESS_DELTA_DEG / 2;
      if (atOutboundMid || atHold || atReturnMid) {
        assert(doorSensorLevel == LOW);
        doorSensorLevel = HIGH;
        closeDoorAt = CloseDoorAt::None;
        if (inSetup) {
          wakeTrace.doorClosedMidStroke = true;
          wakeTrace.chargeAtDoorClose = g_consumedMah;
        }
      }
    }
    if (reopenDoorOnReturn && reachedPressAngle &&
        offsetFromRest == LIGHT_PRESS_DELTA_DEG / 2) {
      assert(doorSensorLevel == HIGH);
      doorSensorLevel = LOW;
      reopenDoorOnReturn = false;
      if (inSetup) wakeTrace.doorReopenedMidStroke = true;
    }
    if (offsetFromRest == LIGHT_PRESS_DELTA_DEG / 2) {
      if (toggleRockerMidOutbound && !reachedPressAngle) {
        toggleRockerMidOutbound = false;
        toggleRockerByHand();
      }
      if (cutAt != CutAt::None && reachedPressAngle == (cutAt == CutAt::Returning)) {
        throw PowerCut{};
      }
    }
  }
}

bool isLightButtonHigh() {
  return lightButtonHeld || nowMs < lightButtonReleaseMs;
}

int digitalRead(int pin) {
  if (pin == PIN_LIGHT_BUTTON) {
    if (inSetup) ++wakeTrace.lightButtonReads;
    return isLightButtonHigh() ? HIGH : LOW;
  }
  if (pin == PIN_LOCK_BUTTON) {
    if (inSetup) ++wakeTrace.lockButtonReads;
    return nowMs < lockButtonReleaseMs ? HIGH : LOW;
  }
  if (pin == PIN_DOOR_SENSOR) {
    ++doorSensorReads;
    if (inSetup) {
      if (wakeTrace.doorSensorReads == 0) {
        wakeTrace.chargeAtDoorSensorRead = g_consumedMah;
        wakeTrace.cachedPctAtDoorSensorRead = g_lastBatteryPct;
        wakeTrace.adcReadsAtDoorSensorRead = adcReads;
        wakeTrace.wifiOffCallsAtDoorSensorRead = network.modeOffCalls;
      }
      ++wakeTrace.doorSensorReads;
    }
    return doorSensorLevel;
  }
  assert(pin == PIN_LOCK_STATE);
  return lockSwitchClosed ? LOW : HIGH;
}

void digitalWrite(int pin, int value) {
  if (pin == PIN_STATUS_LED && value == HIGH) {
    if (wakeTrace.chargeAtFirstLedBlink < 0.0f) {
      wakeTrace.chargeAtFirstLedBlink = g_consumedMah;
      wakeTrace.cachedPctAtFirstLedBlink = g_lastBatteryPct;
    }
    ++ledBlinks;
  }
  if (pin == PIN_SERVO_POWER_EN) {
    powered = (value == HIGH) == SERVO_POWER_ACTIVE_HIGH;
    railEnabledThisWake |= powered;
    if (!powered) {
      assert(!attached);
      if (inSetup && wakeTrace.lightAttachCount > 0 &&
          wakeTrace.chargeAtLightPowerOff < 0.0f) {
        wakeTrace.chargeAtLightPowerOff = g_consumedMah;
        wakeTrace.nextUpperAtLightPowerOff = g_lightNextUpper ? 1 : 0;
      }
    }
  }
}

namespace {

void latchExt1WakeFromInputs() {
  // Evaluate the armed wake inputs without counting sketch digitalRead() calls.
  uint64_t highInputs = 0;
  if (isLightButtonHigh()) highInputs |= lightWakeBit;
  if (nowMs < lockButtonReleaseMs) highInputs |= lockWakeBit;
  if (modelDoorExt1Wake && doorSensorLevel == HIGH) highInputs |= doorWakeBit;
  wakeExt1Status = ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH ? ext1Mask & highInputs : 0;
  wakeCause = wakeExt1Status ? ESP_SLEEP_WAKEUP_EXT1 : 0;
}

}  // namespace

void esp_deep_sleep_start() {
  assert(!powered && !attached);
  latchExt1WakeFromInputs();
  throw DeepSleep{};
}

namespace {

void simulateColdBoot() {
  // Restore the RTC globals to their power-on values. The rocker stays put.
  g_lockCycleCount = 0;
  g_consumedMah = 0.0f;
  g_lastBatteryPct = 100.0f;
  g_bootCount = 0;
  g_lightNextUpper = powerOnNextUpper;
  wakeCause = 0;
  wakeExt1Status = 0;
}

void resetFixture() {
  nowMs = 0;
  wakeDeadlineMs = 0;
  allowLockServo = false;
  attachedServoPin = -1;
  lockSwitchCloses = false;
  lockSwitchClosed = false;
  wakeTrace = WakeTrace();
  cutAt = CutAt::None;
  closeDoorAt = CloseDoorAt::None;
  reopenDoorOnReturn = false;
  lightButtonHeld = false;
  lightButtonReleaseMs = 0;
  lockButtonReleaseMs = 0;
  modelDoorExt1Wake = false;
  doorSensorLevel = LOW;
  doorSensorReads = 0;
  batteryAdcMilliVolts = 2700;
  loadedBatteryAdcMilliVolts = -1;
  adcReads = 0;
  ledBlinks = 0;
  rockerUpperIn = false;
  rockerChanges = 0;
  toggleRockerMidOutbound = false;
  network = StubNetwork();
  simulateColdBoot();
}

void startLightWake() {
  // Inject the wake latch for a new press. A momentary press may already
  // be released by the time setup reads the pin.
  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = lightWakeBit;
}

void holdLightButtonAfterSleep() {
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(!isLightButtonHigh());
  lightButtonHeld = true;
  latchExt1WakeFromInputs();
}

struct SetupScope {
  SetupScope() { inSetup = true; }
  ~SetupScope() { inSetup = false; }
};

void runWake() {
  commands.clear();
  wakeTrace = WakeTrace();
  reachedPressAngle = false;
  railEnabledThisWake = false;
  rtcPulldownMask = 0;
  ext1Mask = 0;
  ext1Mode = -1;
  timerWakeUs = 0;
  try {
    SetupScope scope;
    setup();
  } catch (const DeepSleep&) {
    return;
  }
  assert(false);  // setup must finish by entering deep sleep.
}

void assertCompletedMotion(bool upper) {
  const auto peak = std::find_if(commands.begin(), commands.end(),
                                 [upper](const ServoCommand& command) {
                                   return command.angle == pressAngle(upper);
                                 });
  assert(peak != commands.end() && peak + 1 != commands.end());
  assert(commands.front().angle == LIGHT_SERVO_REST_ANGLE);
  assert(commands.back().angle == LIGHT_SERVO_REST_ANGLE);
  const int outwardStep = upper ? LIGHT_UPPER_PRESS_SIGN : -LIGHT_UPPER_PRESS_SIGN;
  for (auto command = commands.begin() + 1; command != commands.end(); ++command) {
    const int step = command <= peak ? outwardStep : -outwardStep;
    assert(command->angle - (command - 1)->angle == step);
  }
  assert((peak + 1)->atMs - peak->atMs >= LIGHT_SWEEP_STEP_MS + LIGHT_PUSH_HOLD_MS);
}

void runLightWake(bool upper, CutAt interruption = CutAt::None) {
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assert(g_lightNextUpper == upper);
  const float consumedBefore = g_consumedMah;
  const float batteryBefore = g_lastBatteryPct;
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const uint32_t bootBefore = g_bootCount;
  const uint32_t lockCyclesBefore = g_lockCycleCount;

  // Bound simulated time by the sketch's debug startup, rail settling,
  // rest delays, two sweeps and press hold (setup and pushLightSwitch).
  wakeDeadlineMs = nowMs + (DEBUG_SERIAL ? 50u : 0u) + 30u + 2u * 200u +
                   2u * LIGHT_PRESS_DELTA_DEG * LIGHT_SWEEP_STEP_MS +
                   LIGHT_PUSH_HOLD_MS;
  cutAt = interruption;
  bool interrupted = false;
  try {
    runWake();
  } catch (const PowerCut&) {
    interrupted = true;
  }
  cutAt = CutAt::None;
  wakeDeadlineMs = 0;

  assert(interrupted == (interruption != CutAt::None));
  assert(railEnabledThisWake);
  assert(adcReads == adcBefore && ledBlinks == blinksBefore);
  assert(g_lastBatteryPct == batteryBefore);
  const int expectedBeforeFlip = upper ? 1 : 0;
  if (interrupted) {
    assert(powered && attached);
    // Half an odd swing is rounded toward rest by the fault injector.
    assert(commands.back().angle ==
           LIGHT_SERVO_REST_ANGLE + (pressAngle(upper) - LIGHT_SERVO_REST_ANGLE) / 2);
    assert(wakeTrace.lightAttachCount == 1);
    assert(wakeTrace.chargeAtLightAttach == consumedBefore);
    assert(wakeTrace.nextUpperAtLightAttach == expectedBeforeFlip);
    if (interruption == CutAt::Outbound) {
      assert(wakeTrace.chargeAtLightPeak < 0.0f && wakeTrace.nextUpperAtLightPeak == -1);
    } else {
      assert(wakeTrace.chargeAtLightPeak == consumedBefore);
      assert(wakeTrace.nextUpperAtLightPeak == expectedBeforeFlip);
    }
    assert(wakeTrace.chargeAtLightDetach < 0.0f && wakeTrace.nextUpperAtLightDetach == -1);
    assert(wakeTrace.chargeAtLightPowerOff < 0.0f && wakeTrace.nextUpperAtLightPowerOff == -1);
    assert(g_lightNextUpper == upper && g_consumedMah == consumedBefore);
    // Inject a reboot with RTC memory retained and the servo unpowered.
    powered = false;
    attached = false;
    return;
  }

  assertCompletedMotion(upper);
  assert(wakeTrace.lightAttachCount == 1);
  assert(wakeTrace.chargeAtLightAttach == consumedBefore);
  assert(wakeTrace.nextUpperAtLightAttach == expectedBeforeFlip);
  assert(wakeTrace.chargeAtLightPeak == consumedBefore);
  assert(wakeTrace.nextUpperAtLightPeak == expectedBeforeFlip);
  assert(wakeTrace.chargeAtLightDetach == consumedBefore);
  assert(wakeTrace.nextUpperAtLightDetach == expectedBeforeFlip);
  assert(wakeTrace.chargeAtLightPowerOff == consumedBefore);
  assert(wakeTrace.nextUpperAtLightPowerOff == expectedBeforeFlip);
  assert(g_bootCount == bootBefore + 1);
  assert(g_lockCycleCount == lockCyclesBefore);
  assert(wakeTrace.doorSensorReads == 0);
  assert(wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.lockButtonReads == 0);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty());
  assert(wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(g_lightNextUpper == !upper);
  assert(g_consumedMah == consumedBefore + MAH_PER_LIGHT_PUSH);
  assert(!powered && !attached);
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
}

void runLightWakeReleasingMidStroke(bool upper) {
  assert(lightButtonHeld);
  lightButtonHeld = false;
  // Allow startup, rail settling and the initial rest before the outbound sweep.
  lightButtonReleaseMs = nowMs + (DEBUG_SERIAL ? 50u : 0u) + 30u + 200u +
                         (LIGHT_PRESS_DELTA_DEG / 2) * LIGHT_SWEEP_STEP_MS;
  assert(isLightButtonHigh());
  runLightWake(upper);
  assert(!isLightButtonHigh());
  assert(commands[1].atMs < lightButtonReleaseMs);
  assert(lightButtonReleaseMs < commands[LIGHT_PRESS_DELTA_DEG].atMs);
}

void testFirstBootLightWake(int doorLevel) {
  for (const bool upperAlreadyIn : {false, true}) {
    resetFixture();
    doorSensorLevel = doorLevel;
    rockerUpperIn = upperAlreadyIn;
    assert(PIN_DOOR_SENSOR == 35);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);  // Unlocked.

    // Inject only the light-button wake latch before the first setup().
    startLightWake();
    assert(wakeExt1Status == (1ULL << 33));
    runLightWake(true);

    // The lock guard is never reached on this wake, even with the door
    // closed and unlocked. The servo stub rejects any lock-servo attach.
    assert(doorSensorReads == 0);
    assert(g_lockCycleCount == 0);
    assert(g_bootCount == 1 && g_lastBatteryPct == 100.0f);
    // The RTC default gives an upper stroke and advances to lower even
    // when upper was already in and the rocker did not move.
    assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
    assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
    assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
    assert(wakeExt1Status == 0);  // The sleep stub only latches held buttons.
  }
}

void testHeldLightButtonAcrossWakes() {
  // firmware/README.md, known limitation #117.
  resetFixture();
  lightButtonHeld = true;
  startLightWake();
  runLightWake(true);
  runLightWake(false);
  runLightWake(true);
  assert(wakeExt1Status == lightWakeBit);
  assert(rockerUpperIn && rockerChanges == 3);
}

void testRtcStateLossMidSequence() {
  // docs/LIGHT_SWITCH.md, power restored after a battery change.
  resetFixture();
  startLightWake();
  runLightWake(true);

  simulateColdBoot();
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  runWake();
  assert(adcReads > adcBefore && ledBlinks > blinksBefore);
  assert(!railEnabledThisWake && commands.empty());
  assert(g_lightNextUpper);

  startLightWake();
  runLightWake(true);
  assert(rockerUpperIn && rockerChanges == 1);  // Upper was already in.
  startLightWake();
  runLightWake(false);
  assert(!rockerUpperIn && rockerChanges == 2);

  simulateColdBoot();
  runWake();
  startLightWake();
  runLightWake(true);
  assert(rockerUpperIn && rockerChanges == 3);  // Lower was in at reset.
}

void tapLightButton(bool expectToggle) {
  // UC1 (docs/LIGHT_SWITCH.md): the open-loop pusher can miss once when
  // it presses the half already in. The next tap must toggle. Use released
  // taps here because holding the button can retrigger deep-sleep wakes (#117).
  const bool upperInBefore = rockerUpperIn;
  const unsigned changesBefore = rockerChanges;
  startLightWake();
  // runLightWake requires exactly one completed outward and return stroke.
  runLightWake(expectToggle ? !upperInBefore : upperInBefore);
  assert(rockerChanges == changesBefore + (expectToggle ? 1u : 0u));
  assert(rockerUpperIn == (expectToggle ? !upperInBefore : upperInBefore));
  assert(g_lightNextUpper == !rockerUpperIn);
  assert(wakeExt1Status == 0);
}

void testManualToggleDuringPowerLossBetweenTaps() {
  // Cut power between completed taps in each phase of the alternation.
  // The open-loop firmware cannot read the rocker at boot. In this ideal
  // model a stroke against the half already in leaves the rocker unchanged.
  // Contact force and physical clearance during the outage are bench checks.
  for (const bool lastPressUpper : {true, false}) {
    resetFixture();
    runWake();
    tapLightButton(true);  // Upper.
    if (!lastPressUpper) tapLightButton(true);  // Lower.
    assert(rockerUpperIn == lastPressUpper);
    assert(g_lightNextUpper == !lastPressUpper);

    simulateColdBoot();  // Lose RTC state now, then defer setup until power returns.
    toggleRockerByHand();
    const unsigned changesAfterManualToggle = rockerChanges;
    runWake();
    assert(g_lightNextUpper);
    assert(rockerUpperIn == !lastPressUpper && rockerChanges == changesAfterManualToggle);
    assert(!railEnabledThisWake && commands.empty());

    // Press upper first. If the hand put upper in, the single stroke misses
    // but advances the pending side to lower. The next tap always toggles.
    tapLightButton(lastPressUpper);
    tapLightButton(true);
  }
}

void testMixedManualAndButtonSequence() {
  resetFixture();
  runWake();

  tapLightButton(true);
  const int cycles = 32;
  for (int cycle = 0; cycle < cycles; ++cycle) {
    if (cycle == cycles / 2) {
      // With the upper half in, dropping RTC state to the default makes
      // the first tap after battery replacement a guaranteed miss.
      assert(rockerUpperIn && !g_lightNextUpper);
      const unsigned changesBefore = rockerChanges;
      simulateColdBoot();
      runWake();
      assert(g_lightNextUpper && rockerUpperIn);
      assert(rockerChanges == changesBefore);
      assert(!railEnabledThisWake && commands.empty());
      tapLightButton(false);
      tapLightButton(true);
    }

    assert(g_lightNextUpper == !rockerUpperIn);
    toggleRockerByHand();
    assert(g_lightNextUpper == rockerUpperIn);
    tapLightButton(false);
    tapLightButton(true);
    tapLightButton(true);  // Two effective taps make successive manual misses alternate sides.
  }
}

void testManualBurstsBetweenTaps() {
  resetFixture();
  runWake();
  tapLightButton(true);

  // Use one tap per burst. Both parities run with each half initially in.
  for (const unsigned toggles : {3u, 5u, 4u, 6u}) {
    const bool nextUpper = g_lightNextUpper;
    for (unsigned i = 0; i < toggles; ++i) toggleRockerByHand();
    const bool desynced = toggles % 2 != 0;
    assert(g_lightNextUpper == nextUpper);
    assert((nextUpper == rockerUpperIn) == desynced);
    tapLightButton(!desynced);
  }
}

void testManualToggleDuringOutboundStroke() {
  resetFixture();
  runWake();

  for (const bool upper : {true, false}) {
    assert(rockerUpperIn == !upper);
    const unsigned changesBefore = rockerChanges;
    // The delay stub flips the ideal rocker halfway through the outbound
    // sweep. The model applies servo contact at the peak angle and has no
    // force or interference model for simultaneous physical contact.
    toggleRockerMidOutbound = true;
    startLightWake();
    runLightWake(upper);
    assert(!toggleRockerMidOutbound);
    assert(rockerChanges == changesBefore + 1u);  // Only the hand toggle moved it.
    assert(rockerUpperIn == upper && g_lightNextUpper == !rockerUpperIn);
    assert(wakeExt1Status == 0);
    tapLightButton(true);
    if (upper) tapLightButton(true);  // Line up the lower side for the next pass.
  }
}

void testLightPressesWithStoredBatteryLevel(int adcMilliVolts,
                                           battery::Level level, int blinks) {
  // Cold boot measures and displays the battery level without notifying.
  resetFixture();
  batteryAdcMilliVolts = adcMilliVolts;
  runWake();
  assert(adcReads > 0 && ledBlinks == blinks);
  assert(batteryLevel(g_lastBatteryPct) == level);
  startLightWake();
  runLightWake(true);
  startLightWake();
  runLightWake(false);
  assert(!rockerUpperIn && rockerChanges == 2);
}

void runBatteryTimerWake(float restVolts, battery::Level expectedLevel,
                         uint64_t expectedWakeStatus = 0) {
  const float expectedCharge = g_consumedMah + MAH_PER_TIMER_WAKE;
  const float expectedPct = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedCharge, LOAD_CELL_MIN_V);
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const bool nextUpper = g_lightNextUpper;
  const bool rockerUpperBefore = rockerUpperIn;
  const unsigned rockerChangesBefore = rockerChanges;
  const uint32_t lockCyclesBefore = g_lockCycleCount;
  const uint32_t bootBefore = g_bootCount;

  // Inject the wake cause. The host does not model elapsed deep-sleep time.
  wakeCause = ESP_SLEEP_WAKEUP_TIMER;
  wakeExt1Status = 0;
  // Bound startup and ADC sampling even if setup starts waiting for release.
  wakeDeadlineMs = nowMs + (DEBUG_SERIAL ? 50u : 0u) + 32u;
  runWake();
  wakeDeadlineMs = 0;

  assert(g_bootCount == bootBefore + 1);
  assert(adcReads == adcBefore + 16 && ledBlinks == blinksBefore);
  assert(wakeTrace.chargeAtFirstAdc == expectedCharge);
  assert(wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.lockButtonReads == 0);
  assert(wakeTrace.doorSensorReads == 1);
  assert(wakeTrace.chargeAtDoorSensorRead == expectedCharge);
  assert(wakeTrace.cachedPctAtDoorSensorRead == expectedPct);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBefore + 16);
  assert(wakeTrace.wifiOffCallsAtDoorSensorRead == 0);
  assert(wakeTrace.lightAttachCount == 0);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty());
  assert(g_consumedMah == expectedCharge);
  assert(g_lastBatteryPct == expectedPct);
  assert(batteryLevel(g_lastBatteryPct) == expectedLevel);
  assert(g_lightNextUpper == nextUpper && g_lockCycleCount == lockCyclesBefore);
  assert(rockerUpperIn == rockerUpperBefore &&
         rockerChanges == rockerChangesBefore);
  assert(!railEnabledThisWake && commands.empty());
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeExt1Status == expectedWakeStatus);
  assert(wakeCause == (expectedWakeStatus ? ESP_SLEEP_WAKEUP_EXT1 : 0));
}

void testLightPressesAcrossBatteryThresholds() {
  resetFixture();
  runWake();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Ok);
  // Hold the ADC input steady so completed presses drive both crossings
  // through accumulated charge. runLightWake checks that each wake skips
  // ADC reads and LED indications and leaves the previous estimate cached.
  // Only the default-config build injects timer wakes. The configured
  // build's WiFi stub asserts at the first network call.
  const float restVolts = batteryAdcMilliVolts / 1000.0f * DIVIDER_RATIO * ADC_CAL;
  const struct {
    unsigned presses;
    battery::Level level;
    bool refreshOnTimer;
  } checkpoints[] = {
      // At 0.4 mAh per press, the 2000 mAh pack reaches 40% at 3000
      // presses and 15% at 4250. Check on both sides of each boundary.
      {2998, battery::Level::Ok, false},
      {3002, battery::Level::Low, true},
      {4248, battery::Level::Low, false},
      {4252, battery::Level::Replace, true},
      {4254, battery::Level::Replace, false},
  };

  unsigned presses = 0;
  for (const auto& checkpoint : checkpoints) {
    for (; presses < checkpoint.presses; ++presses) {
      startLightWake();
      runLightWake(presses % 2 == 0);
    }
    const float estimate = battery::estimatePercent(
        activeProfile(), restVolts, -1.0f, g_consumedMah, LOAD_CELL_MIN_V);
    assert(batteryLevel(estimate) == checkpoint.level);
    if (!LIGHT_FAULTS_NOTIFY_CONFIGURED && checkpoint.refreshOnTimer) {
      assert(batteryLevel(g_lastBatteryPct) != checkpoint.level);
      runBatteryTimerWake(restVolts, checkpoint.level);
    }
    assert(rockerChanges == presses);
  }
}

float fixtureRestVolts() {
  return batteryAdcMilliVolts / 1000.0f * DIVIDER_RATIO * ADC_CAL;
}

void assertNoNetworkCalls() {
  assert(!network.expectCalls);
  assert(network.modeStaCalls == 0 && network.modeOffCalls == 0);
  assert(network.beginCalls == 0 && network.statusCalls == 0);
  assert(network.disconnectCalls == 0 && network.insecureCalls == 0);
  assert(network.httpBeginCalls == 0 && network.headerCalls == 0 &&
         network.postCalls == 0 && network.endCalls == 0);
}

void testTimerWakeWithDoorOpenThenLightPress() {
  resetFixture();
  assert(digitalRead(35) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  // Seed prior use so the estimate is charge-limited at the fixture voltage.
  g_lockCycleCount = 7;
  g_consumedMah = activeProfile().capacityMah / 4.0f;
  runWake();
  tapLightButton(true);  // Leave a lower press pending across the timer wake.
  const float pctBeforeTimer = g_lastBatteryPct;

  runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
  assert(g_lastBatteryPct < pctBeforeTimer);
  assert(rockerUpperIn && rockerChanges == 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));

  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 2 && g_lightNextUpper);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();
}

void testTimerWakeThenImmediateLightPress() {
  // Pins a light press immediately after a timer wake in the same session
  // (#433, following #339/#401):
  //   - Wake 1 (timer wake, open door): adds MAH_PER_TIMER_WAKE before ADC
  //     sampling and estimation, updates g_lastBatteryPct from the timer total
  //     alone, skips lock and light actuation, preserves g_lightNextUpper and
  //     rocker state, and returns to deep sleep.
  //   - Wake 2 (immediate light-button EXT1 wake): runs pushLightSwitch()
  //     without reading ADC/door/buttons, keeps both g_consumedMah and
  //     g_lightNextUpper unchanged through attach, peak press angle, detach,
  //     and rail power-off, then flips g_lightNextUpper and adds
  //     MAH_PER_LIGHT_PUSH only after the press completes, preserves
  //     g_lastBatteryPct, skips Wi-Fi, and returns to deep sleep.
  //   - Wake 3 (follow-up open-door timer wake): confirms firmware's own
  //     estimator integrates timer charge, then press charge, then the second
  //     timer charge in order.

  // Part 1: fresh cold boot with no prior presses (g_lightNextUpper == true),
  // covering both initial physical rocker positions.
  for (const bool upperAlreadyIn : {false, true}) {
    resetFixture();
    assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    rockerUpperIn = upperAlreadyIn;
    // Fresh 4x AA alkaline pack (1.65 V/cell -> 100% by voltage) so the hybrid
    // estimator is strictly charge-limited throughout the session.
    batteryAdcMilliVolts = 3000;
    g_lockCycleCount = 7;
    const float chargeBefore = activeProfile().capacityMah / 4.0f;
    g_consumedMah = chargeBefore;
    runWake();
    const float bootPct = g_lastBatteryPct;
    const uint32_t bootAfterCold = g_bootCount;
    assert(g_consumedMah == chargeBefore);
    assert(bootPct ==
           battery::percentFromConsumedMah(activeProfile(), chargeBefore));
    assert(batteryLevel(bootPct) == battery::Level::Ok);
    assert(ledBlinks == 1);
    assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
    assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
    assertNoNetworkCalls();

    // Wake 1: timer wake charges MAH_PER_TIMER_WAKE before ADC and sleeps.
    const float expectedChargeAfterTimer = chargeBefore + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer);
    assert(expectedPctAfterTimer < bootPct);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootAfterCold + 1);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer);
    assert(wakeTrace.chargeAtDoorSensorRead == expectedChargeAfterTimer);
    assert(wakeTrace.lightAttachCount == 0 && wakeTrace.lockAttachCount == 0);
    assert(g_consumedMah == expectedChargeAfterTimer);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lightNextUpper);
    assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 2: immediate light press in the same session. Charge and light state
    // must remain untouched until the stroke completes (detach + rail off).
    const float expectedChargeAfterPress =
        expectedChargeAfterTimer + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(true);
    assert(g_bootCount == bootAfterCold + 2);
    assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterTimer &&
           wakeTrace.nextUpperAtLightAttach == 1);
    assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterTimer &&
           wakeTrace.nextUpperAtLightPeak == 1);
    assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterTimer &&
           wakeTrace.nextUpperAtLightDetach == 1);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterTimer &&
           wakeTrace.nextUpperAtLightPowerOff == 1);
    assert(!g_lightNextUpper);
    assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
    assert(g_consumedMah == expectedChargeAfterPress);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 3: follow-up timer wake integrates timer + press + timer in order.
    const float expectedChargeAfterTimer2 =
        expectedChargeAfterPress + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer2 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer2);
    assert(expectedPctAfterTimer2 < expectedPctAfterTimer);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootAfterCold + 3);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer2);
    assert(g_consumedMah == expectedChargeAfterTimer2);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);
    assert(!g_lightNextUpper);
    assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 4: second light press runs lower and always toggles, completing
    // UC1 self-correction if upper was already in at boot.
    startLightWake();
    runLightWake(false);
    assert(g_bootCount == bootAfterCold + 4);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterTimer2 &&
           wakeTrace.nextUpperAtLightPowerOff == 0);
    assert(g_lightNextUpper);
    assert(!rockerUpperIn && rockerChanges == (upperAlreadyIn ? 1u : 2u));
    assert(g_consumedMah == expectedChargeAfterTimer2 + MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();
  }

  // Part 2: both synced pending light phases (lower pending and upper pending)
  // before the timer-wake -> immediate-light-press pair.
  for (const bool pendingUpper : {false, true}) {
    resetFixture();
    assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    batteryAdcMilliVolts = 3000;
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah / 4.0f;
    runWake();
    tapLightButton(true);  // Upper -> lower pending.
    if (pendingUpper) tapLightButton(true);  // Lower -> upper pending.

    const float chargeBeforeTimer = g_consumedMah;
    const float pctBeforeTimer = g_lastBatteryPct;
    const unsigned changesBeforeTimer = rockerChanges;
    const uint32_t bootBeforeTimer = g_bootCount;
    assert(g_lightNextUpper == pendingUpper && rockerUpperIn == !pendingUpper);

    // Wake 1: timer wake charges MAH_PER_TIMER_WAKE first, leaving pending side.
    const float expectedChargeAfterTimer =
        chargeBeforeTimer + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer);
    assert(expectedPctAfterTimer < pctBeforeTimer);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootBeforeTimer + 1);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer);
    assert(g_consumedMah == expectedChargeAfterTimer);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lightNextUpper == pendingUpper && rockerUpperIn == !pendingUpper &&
           rockerChanges == changesBeforeTimer);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 2: immediate light press completes pending side, flips state only
    // after completion, adds MAH_PER_LIGHT_PUSH after timer charge, and sleeps.
    const float expectedChargeAfterPress =
        expectedChargeAfterTimer + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(pendingUpper);
    assert(g_bootCount == bootBeforeTimer + 2);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterTimer);
    assert(wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 1 : 0));
    assert(g_lightNextUpper == !pendingUpper);
    assert(rockerUpperIn == pendingUpper &&
           rockerChanges == changesBeforeTimer + 1u);
    assert(g_consumedMah == expectedChargeAfterPress);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 3: follow-up timer wake confirms cumulative charge order.
    const float expectedChargeAfterTimer2 =
        expectedChargeAfterPress + MAH_PER_TIMER_WAKE;
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootBeforeTimer + 3);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer2);
    assert(g_consumedMah == expectedChargeAfterTimer2);
    assert(g_lastBatteryPct < expectedPctAfterTimer);
    assert(g_lightNextUpper == !pendingUpper && g_lockCycleCount == 7);
    assertNoNetworkCalls();
  }
}

void testTimerWakeThenInterruptedLightPress() {
  // Companion to testTimerWakeThenImmediateLightPress() (#433): if the light
  // press immediately after a timer wake is interrupted mid-stroke (outbound
  // or returning after reaching peak angle), the timer charge stays recorded
  // while neither the press charge nor the light-state flip takes effect.
  // The next completed light press retries the same pending side, flips state
  // and charges MAH_PER_LIGHT_PUSH only upon completion, and returns to sleep.
  for (const CutAt interruption : {CutAt::Outbound, CutAt::Returning}) {
    for (const bool pendingUpper : {true, false}) {
      resetFixture();
      assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
      assert(digitalRead(PIN_LOCK_STATE) == HIGH);
      batteryAdcMilliVolts = 3000;
      g_lockCycleCount = 7;
      g_consumedMah = activeProfile().capacityMah / 4.0f;
      runWake();
      if (!pendingUpper) tapLightButton(true);  // Leave lower pending.

      const float chargeBeforeTimer = g_consumedMah;
      const uint32_t bootBeforeTimer = g_bootCount;
      assert(g_lightNextUpper == pendingUpper);

      // Wake 1: timer wake charges MAH_PER_TIMER_WAKE and sleeps cleanly.
      const float chargeAfterTimer = chargeBeforeTimer + MAH_PER_TIMER_WAKE;
      runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
      const float pctAfterTimer = g_lastBatteryPct;
      assert(g_bootCount == bootBeforeTimer + 1);
      assert(g_consumedMah == chargeAfterTimer);
      assert(g_lightNextUpper == pendingUpper);
      assertNoNetworkCalls();

      // Wake 2: immediate light press cut mid-stroke leaves pending side and
      // charge unchanged (even after peak angle on CutAt::Returning).
      startLightWake();
      runLightWake(pendingUpper, interruption);
      assert(g_lightNextUpper == pendingUpper);
      assert(g_consumedMah == chargeAfterTimer);
      assert(g_lastBatteryPct == pctAfterTimer);
      assertNoNetworkCalls();

      // Wake 3: subsequent completed light press retries the same side, flips
      // state and adds MAH_PER_LIGHT_PUSH only after completion, and sleeps.
      startLightWake();
      runLightWake(pendingUpper);
      assert(wakeTrace.chargeAtLightPowerOff == chargeAfterTimer);
      assert(wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 1 : 0));
      assert(g_lightNextUpper == !pendingUpper);
      assert(g_consumedMah == chargeAfterTimer + MAH_PER_LIGHT_PUSH);
      assert(g_lastBatteryPct == pctAfterTimer);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == 0 && wakeExt1Status == 0);
      assertNoNetworkCalls();

      // Wake 4: follow-up timer wake sees exactly one press charge after the
      // initial timer wake.
      runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
      assert(wakeTrace.chargeAtFirstAdc ==
             chargeAfterTimer + MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE);
      assert(g_consumedMah ==
             chargeAfterTimer + MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE);
      assert(g_lastBatteryPct < pctAfterTimer);
      assert(g_lightNextUpper == !pendingUpper && g_lockCycleCount == 7);
      assertNoNetworkCalls();
    }
  }
}

void testTimerWakeWithHeldLightButton() {
  // Builds on the open-door timer-wake scenario (#289) for the case where the
  // light button (GPIO33) is held HIGH at the moment of a timer wake:
  //   - During the timer wake itself, setup() never reads GPIO33, does not wait
  //     for release, does not actuate the light servo, preserves g_lightNextUpper
  //     and rocker state, and charges only MAH_PER_TIMER_WAKE.
  //   - enterDeepSleep() still enables RTC pulldowns and EXT1 ANY_HIGH on
  //     GPIO32 | GPIO33 | GPIO35 plus the 6 h timer wakeup, so a still-HIGH
  //     GPIO33 immediately latches an EXT1 light-button re-wake.
  //   - That immediate re-wake (without injecting a new tap) runs
  //     pushLightSwitch(), charges MAH_PER_LIGHT_PUSH on top of the timer-wake
  //     charge, preserves g_lastBatteryPct, and re-wakes again while held (#117)
  //     until GPIO33 drops LOW before sleep.
  for (const bool lastPressUpper : {false, true}) {
    resetFixture();
    assert(PIN_LIGHT_BUTTON == 33 && PIN_DOOR_SENSOR == 35);
    assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah / 4.0f;
    runWake();
    if (lastPressUpper) tapLightButton(true);

    const float chargeBeforeTimer = g_consumedMah;
    const float pctBeforeTimer = g_lastBatteryPct;
    const bool nextUpperBefore = g_lightNextUpper;
    const bool rockerUpperBefore = rockerUpperIn;
    const unsigned rockerChangesBefore = rockerChanges;
    const uint32_t bootBeforeTimer = g_bootCount;
    const uint32_t timeBeforeTimer = nowMs;

    // Wake 1: timer wake with GPIO33 held HIGH through enterDeepSleep().
    lightButtonHeld = true;
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok, lightWakeBit);
    const float chargeAfterWake1 = chargeBeforeTimer + MAH_PER_TIMER_WAKE;
    const float pctAfterTimer = g_lastBatteryPct;
    assert(g_bootCount == bootBeforeTimer + 1);
    // No release-wait loop on GPIO33: only startup delay + 16 x 2 ms ADC samples.
    assert(nowMs == timeBeforeTimer + (DEBUG_SERIAL ? 50u : 0u) + 32u);
    assert(g_consumedMah == chargeAfterWake1);
    assert(pctAfterTimer < pctBeforeTimer);
    assert(g_lightNextUpper == nextUpperBefore);
    assert(rockerUpperIn == rockerUpperBefore &&
           rockerChanges == rockerChangesBefore);
    assertNoNetworkCalls();

    // Wake 2: immediate re-wake latched by Wake 1's sleep entry (no startLightWake).
    // GPIO33 stays held HIGH, so Wake 2 presses the pending side and latches Wake 3.
    runLightWake(nextUpperBefore);
    const float chargeAfterWake2 = chargeAfterWake1 + MAH_PER_LIGHT_PUSH;
    assert(g_bootCount == bootBeforeTimer + 2);
    assert(rockerUpperIn == nextUpperBefore &&
           rockerChanges == rockerChangesBefore + 1u);
    assert(g_lightNextUpper == !nextUpperBefore);
    assert(g_consumedMah == chargeAfterWake2);
    assert(g_lastBatteryPct == pctAfterTimer);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);

    // Wake 3: GPIO33 releases before sleep, so the opposite press finishes and
    // enterDeepSleep() leaves no immediate re-wake latched.
    lightButtonHeld = false;
    runLightWake(!nextUpperBefore);
    const float chargeAfterWake3 = chargeAfterWake2 + MAH_PER_LIGHT_PUSH;
    assert(g_bootCount == bootBeforeTimer + 3);
    assert(rockerUpperIn == !nextUpperBefore &&
           rockerChanges == rockerChangesBefore + 2u);
    assert(g_lightNextUpper == nextUpperBefore);
    assert(g_consumedMah == chargeAfterWake3);
    assert(g_lastBatteryPct == pctAfterTimer);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assert(g_lockCycleCount == 7);
    assertNoNetworkCalls();
  }
}

void testTimerWakeWithLightButtonReleasedBeforeSleep() {
  // Contrast with testTimerWakeWithHeldLightButton(): GPIO33 is HIGH when the
  // timer wake starts, then drops LOW before enterDeepSleep(). Because setup()
  // never reads GPIO33 on a timer wake, neither a press nor an immediate
  // re-wake happens.
  resetFixture();
  assert(PIN_LIGHT_BUTTON == 33 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  g_lockCycleCount = 7;
  g_consumedMah = activeProfile().capacityMah / 4.0f;
  runWake();
  const float chargeBeforeTimer = g_consumedMah;
  const float pctBeforeTimer = g_lastBatteryPct;
  const uint32_t timeBeforeTimer = nowMs;

  lightButtonReleaseMs = timeBeforeTimer + (DEBUG_SERIAL ? 50u : 0u) + 10u;
  assert(isLightButtonHigh());
  runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
  assert(!isLightButtonHigh());
  assert(nowMs == timeBeforeTimer + (DEBUG_SERIAL ? 50u : 0u) + 32u);
  assert(g_consumedMah == chargeBeforeTimer + MAH_PER_TIMER_WAKE);
  assert(g_lastBatteryPct < pctBeforeTimer);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();
}

void testTimerWakeThenHeldLightButton() {
  // Pins a timer wake immediately followed by a held light button (#457,
  // extending #389 held-button and #433 press-after-timer, with documented
  // limitation #117 asserted as-is):
  //   - Wake 1 (open-door timer wake, GPIO33 LOW): applies MAH_PER_TIMER_WAKE
  //     before ADC sampling and estimation, never reads GPIO33/GPIO32, skips
  //     light and lock actuation, preserves g_lightNextUpper and rocker state,
  //     arms RTC pulldowns + EXT1 ANY_HIGH (GPIO32|GPIO33|GPIO35) + 6 h timer,
  //     and enters sleep cleanly with no latched EXT1 wake.
  //   - Immediately after Wake 1 sleeps, GPIO33 is pressed and held HIGH.
  //   - Wake 2 (first held light wake): runs pushLightSwitch() without reading
  //     GPIO33/GPIO32/GPIO35/ADC or waiting for release, keeps g_consumedMah
  //     and g_lightNextUpper unchanged through attach, peak, detach, and rail
  //     power-off, then flips g_lightNextUpper and adds MAH_PER_LIGHT_PUSH on
  //     top of Wake 1's charge, preserves g_lastBatteryPct, re-arms all wake
  //     sources, and immediately latches Wake 3 because GPIO33 stays HIGH
  //     (#117).
  //   - Wake 3 (immediate latched re-wake while still held, no synthetic tap):
  //     alternates to the opposite side, adds another MAH_PER_LIGHT_PUSH after
  //     completion, preserves g_lastBatteryPct, and latches Wake 4 while held.
  //   - Wake 4 (second latched re-wake; GPIO33 stays HIGH at wake start and
  //     drops LOW mid-stroke before enterDeepSleep()): finishes its stroke,
  //     adds MAH_PER_LIGHT_PUSH, re-arms all wake sources, and leaves no
  //     further re-wake latched.
  //   - Wake 5 (follow-up open-door timer wake): confirms firmware's own
  //     estimator integrates Wake 1 timer + all held presses + Wake 5 timer in
  //     order, and Wake 6 (momentary tap) continues clean alternation.
  const uint32_t expectedTimerWakeMs = (DEBUG_SERIAL ? 50u : 0u) + 32u;
  const uint32_t expectedLightWakeMs =
      (DEBUG_SERIAL ? 50u : 0u) + 30u + 2u * 200u +
      2u * LIGHT_PRESS_DELTA_DEG * LIGHT_SWEEP_STEP_MS + LIGHT_PUSH_HOLD_MS;

  // Part 1: fresh cold boot with no prior presses (g_lightNextUpper == true),
  // covering both initial physical rocker positions (including UC1 miss on
  // Wake 2 and self-correction on latched Wake 3).
  for (const bool upperAlreadyIn : {false, true}) {
    resetFixture();
    modelDoorExt1Wake = true;
    assert(PIN_LOCK_BUTTON == 32 && PIN_LIGHT_BUTTON == 33 &&
           PIN_DOOR_SENSOR == 35);
    assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    rockerUpperIn = upperAlreadyIn;
    // Fresh 4x AA alkaline pack (1.65 V/cell -> 100% by voltage) so the hybrid
    // estimator is strictly charge-limited throughout the session.
    batteryAdcMilliVolts = 3000;
    g_lockCycleCount = 7;
    const float chargeBefore = activeProfile().capacityMah / 4.0f;
    g_consumedMah = chargeBefore;
    runWake();
    const float bootPct = g_lastBatteryPct;
    const uint32_t bootAfterCold = g_bootCount;
    assert(g_consumedMah == chargeBefore);
    assert(bootPct ==
           battery::percentFromConsumedMah(activeProfile(), chargeBefore));
    assert(batteryLevel(bootPct) == battery::Level::Ok);
    assert(ledBlinks == 1);
    assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
    assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
    assertNoNetworkCalls();

    // Wake 1: open-door timer wake with GPIO33 LOW through sleep entry.
    const uint32_t timeBeforeWake1 = nowMs;
    const float expectedChargeAfterTimer = chargeBefore + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer);
    assert(expectedPctAfterTimer < bootPct);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootAfterCold + 1);
    assert(nowMs == timeBeforeWake1 + expectedTimerWakeMs);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer);
    assert(wakeTrace.chargeAtDoorSensorRead == expectedChargeAfterTimer);
    assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
    assert(wakeTrace.lightAttachCount == 0 && wakeTrace.lockAttachCount == 0);
    assert(g_consumedMah == expectedChargeAfterTimer);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lightNextUpper);
    assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
    assert(g_lockCycleCount == 7);
    assert(rtcPulldownMask == (lockWakeBit | lightWakeBit | doorWakeBit));
    assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
    assert(ext1Mask == (lockWakeBit | lightWakeBit | doorWakeBit));
    assert(timerWakeUs == 6ULL * 60 * 60 * 1000000);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Immediately after Wake 1 sleeps, hold the light button HIGH.
    holdLightButtonAfterSleep();

    // Wake 2: first held light wake (upper). Latches Wake 3 while still held.
    const uint32_t timeBeforeWake2 = nowMs;
    const float expectedChargeAfterPress1 =
        expectedChargeAfterTimer + MAH_PER_LIGHT_PUSH;
    runLightWake(true);
    assert(g_bootCount == bootAfterCold + 2);
    assert(nowMs == timeBeforeWake2 + expectedLightWakeMs);
    assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterTimer &&
           wakeTrace.nextUpperAtLightAttach == 1);
    assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterTimer &&
           wakeTrace.nextUpperAtLightPeak == 1);
    assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterTimer &&
           wakeTrace.nextUpperAtLightDetach == 1);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterTimer &&
           wakeTrace.nextUpperAtLightPowerOff == 1);
    assert(!g_lightNextUpper);
    assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
    assert(g_consumedMah == expectedChargeAfterPress1);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 &&
           wakeExt1Status == lightWakeBit);
    assertNoNetworkCalls();

    // Wake 3: immediate latched EXT1 re-wake while held (no startLightWake).
    // Presses lower (self-correcting if upper was already in) and latches Wake 4.
    const uint32_t timeBeforeWake3 = nowMs;
    const float expectedChargeAfterPress2 =
        expectedChargeAfterPress1 + MAH_PER_LIGHT_PUSH;
    runLightWake(false);
    assert(g_bootCount == bootAfterCold + 3);
    assert(nowMs == timeBeforeWake3 + expectedLightWakeMs);
    assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightAttach == 0);
    assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightPeak == 0);
    assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightDetach == 0);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightPowerOff == 0);
    assert(g_lightNextUpper);
    assert(!rockerUpperIn && rockerChanges == (upperAlreadyIn ? 1u : 2u));
    assert(g_consumedMah == expectedChargeAfterPress2);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 &&
           wakeExt1Status == lightWakeBit);
    assertNoNetworkCalls();

    // Wake 4: second latched EXT1 re-wake (upper). GPIO33 is still HIGH when
    // setup() starts and drops LOW mid-stroke before enterDeepSleep(), so no
    // further re-wake is latched.
    const uint32_t timeBeforeWake4 = nowMs;
    const float expectedChargeAfterPress3 =
        expectedChargeAfterPress2 + MAH_PER_LIGHT_PUSH;
    runLightWakeReleasingMidStroke(true);
    assert(g_bootCount == bootAfterCold + 4);
    assert(nowMs == timeBeforeWake4 + expectedLightWakeMs);
    assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterPress2 &&
           wakeTrace.nextUpperAtLightAttach == 1);
    assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterPress2 &&
           wakeTrace.nextUpperAtLightPeak == 1);
    assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterPress2 &&
           wakeTrace.nextUpperAtLightDetach == 1);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress2 &&
           wakeTrace.nextUpperAtLightPowerOff == 1);
    assert(!g_lightNextUpper);
    assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 2u : 3u));
    assert(g_consumedMah == expectedChargeAfterPress3);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 5: follow-up open-door timer wake integrates timer + 3 held presses
    // + second timer in exact order.
    const float expectedChargeAfterTimer2 =
        expectedChargeAfterPress3 + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer2 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer2);
    assert(expectedPctAfterTimer2 < expectedPctAfterTimer);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootAfterCold + 5);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer2);
    assert(g_consumedMah == expectedChargeAfterTimer2);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);
    assert(!g_lightNextUpper);
    assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 2u : 3u));
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 6: normal momentary light press after release continues alternation.
    startLightWake();
    runLightWake(false);
    assert(g_bootCount == bootAfterCold + 6);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterTimer2 &&
           wakeTrace.nextUpperAtLightPowerOff == 0);
    assert(g_lightNextUpper);
    assert(!rockerUpperIn && rockerChanges == (upperAlreadyIn ? 3u : 4u));
    assert(g_consumedMah == expectedChargeAfterTimer2 + MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();
  }

  // Part 2: both synced pending light phases (lower pending and upper pending)
  // before the timer wake -> held light button pair (two held wakes then
  // mid-stroke release).
  for (const bool pendingUpper : {false, true}) {
    resetFixture();
    modelDoorExt1Wake = true;
    assert(PIN_LOCK_BUTTON == 32 && PIN_LIGHT_BUTTON == 33 &&
           PIN_DOOR_SENSOR == 35);
    assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    batteryAdcMilliVolts = 3000;
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah / 4.0f;
    runWake();
    tapLightButton(true);  // Upper -> lower pending.
    if (pendingUpper) tapLightButton(true);  // Lower -> upper pending.

    const float chargeBeforeTimer = g_consumedMah;
    const float pctBeforeTimer = g_lastBatteryPct;
    const unsigned changesBeforeTimer = rockerChanges;
    const uint32_t bootBeforeTimer = g_bootCount;
    assert(g_lightNextUpper == pendingUpper && rockerUpperIn == !pendingUpper);

    // Wake 1: timer wake with GPIO33 LOW charges MAH_PER_TIMER_WAKE first.
    const float expectedChargeAfterTimer =
        chargeBeforeTimer + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer);
    assert(expectedPctAfterTimer < pctBeforeTimer);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootBeforeTimer + 1);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer);
    assert(g_consumedMah == expectedChargeAfterTimer);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lightNextUpper == pendingUpper && rockerUpperIn == !pendingUpper &&
           rockerChanges == changesBeforeTimer);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 2: immediately hold GPIO33 HIGH -> presses pendingUpper and latches.
    const float expectedChargeAfterHeld1 =
        expectedChargeAfterTimer + MAH_PER_LIGHT_PUSH;
    holdLightButtonAfterSleep();
    runLightWake(pendingUpper);
    assert(g_bootCount == bootBeforeTimer + 2);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterTimer);
    assert(wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 1 : 0));
    assert(g_lightNextUpper == !pendingUpper);
    assert(rockerUpperIn == pendingUpper &&
           rockerChanges == changesBeforeTimer + 1u);
    assert(g_consumedMah == expectedChargeAfterHeld1);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 &&
           wakeExt1Status == lightWakeBit);
    assertNoNetworkCalls();

    // Wake 3: latched re-wake presses !pendingUpper; release mid-stroke.
    const float expectedChargeAfterHeld2 =
        expectedChargeAfterHeld1 + MAH_PER_LIGHT_PUSH;
    runLightWakeReleasingMidStroke(!pendingUpper);
    assert(g_bootCount == bootBeforeTimer + 3);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterHeld1);
    assert(wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 0 : 1));
    assert(g_lightNextUpper == pendingUpper);
    assert(rockerUpperIn == !pendingUpper &&
           rockerChanges == changesBeforeTimer + 2u);
    assert(g_consumedMah == expectedChargeAfterHeld2);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 4: follow-up timer wake confirms cumulative charge order.
    const float expectedChargeAfterTimer2 =
        expectedChargeAfterHeld2 + MAH_PER_TIMER_WAKE;
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootBeforeTimer + 4);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer2);
    assert(g_consumedMah == expectedChargeAfterTimer2);
    assert(g_lastBatteryPct < expectedPctAfterTimer);
    assert(g_lightNextUpper == pendingUpper && rockerUpperIn == !pendingUpper &&
           rockerChanges == changesBeforeTimer + 2u);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();
  }
}

void testTimerWakeThenHeldLightButtonInterrupted() {
  // Companion to testTimerWakeThenHeldLightButton() (#457): if power is cut
  // mid-stroke (outbound or returning after peak angle) on a latched held-button
  // re-wake following a timer wake and one completed held press, the timer
  // charge and completed press charge stay recorded while neither the
  // interrupted press charge nor its state flip takes effect.
  for (const CutAt interruption : {CutAt::Outbound, CutAt::Returning}) {
    for (const bool pendingUpper : {true, false}) {
      resetFixture();
      modelDoorExt1Wake = true;
      assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
      assert(digitalRead(PIN_LOCK_STATE) == HIGH);
      batteryAdcMilliVolts = 3000;
      g_lockCycleCount = 7;
      g_consumedMah = activeProfile().capacityMah / 4.0f;
      runWake();
      if (!pendingUpper) tapLightButton(true);  // Leave lower pending.

      const float chargeBeforeTimer = g_consumedMah;
      const unsigned changesBeforeTimer = rockerChanges;
      const uint32_t bootBeforeTimer = g_bootCount;
      assert(g_lightNextUpper == pendingUpper && rockerUpperIn == !pendingUpper);

      // Wake 1: timer wake with GPIO33 LOW charges MAH_PER_TIMER_WAKE cleanly.
      const float chargeAfterTimer = chargeBeforeTimer + MAH_PER_TIMER_WAKE;
      runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
      const float pctAfterTimer = g_lastBatteryPct;
      assert(g_bootCount == bootBeforeTimer + 1);
      assert(g_consumedMah == chargeAfterTimer);
      assert(g_lightNextUpper == pendingUpper);
      assert(wakeCause == 0 && wakeExt1Status == 0);
      assertNoNetworkCalls();

      // Wake 2: immediately hold GPIO33 HIGH -> first held press completes and
      // latches Wake 3.
      const float chargeAfterHeld1 = chargeAfterTimer + MAH_PER_LIGHT_PUSH;
      holdLightButtonAfterSleep();
      runLightWake(pendingUpper);
      assert(g_bootCount == bootBeforeTimer + 2);
      assert(g_lightNextUpper == !pendingUpper);
      assert(rockerUpperIn == pendingUpper &&
             rockerChanges == changesBeforeTimer + 1u);
      assert(g_consumedMah == chargeAfterHeld1);
      assert(g_lastBatteryPct == pctAfterTimer);
      assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 &&
             wakeExt1Status == lightWakeBit);
      assertNoNetworkCalls();

      // Wake 3: latched re-wake interrupted mid-stroke leaves pending side
      // (!pendingUpper) and accumulated charge (chargeAfterHeld1) unchanged.
      runLightWake(!pendingUpper, interruption);
      assert(g_lightNextUpper == !pendingUpper);
      assert(g_consumedMah == chargeAfterHeld1);
      assert(g_lastBatteryPct == pctAfterTimer);
      if (interruption == CutAt::Outbound) {
        assert(rockerUpperIn == pendingUpper &&
               rockerChanges == changesBeforeTimer + 1u);
      } else {
        // Returning cut happened after peak angle had already moved the rocker.
        assert(rockerUpperIn == !pendingUpper &&
               rockerChanges == changesBeforeTimer + 2u);
      }
      assertNoNetworkCalls();

      // Wake 4: retry after reboot while GPIO33 is held at wake start and
      // released mid-stroke completes !pendingUpper, flips state, charges
      // MAH_PER_LIGHT_PUSH, and sleeps cleanly.
      startLightWake();
      runLightWakeReleasingMidStroke(!pendingUpper);
      assert(wakeTrace.chargeAtLightPowerOff == chargeAfterHeld1);
      assert(wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 0 : 1));
      assert(g_lightNextUpper == pendingUpper);
      assert(rockerUpperIn == !pendingUpper &&
             rockerChanges == changesBeforeTimer + 2u);
      assert(g_consumedMah == chargeAfterHeld1 + MAH_PER_LIGHT_PUSH);
      assert(g_lastBatteryPct == pctAfterTimer);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == 0 && wakeExt1Status == 0);
      assertNoNetworkCalls();

      // Wake 5: follow-up timer wake sees timer + 2 completed held presses +
      // second timer in order (never charging the interrupted attempt).
      const float expectedFinalCharge =
          chargeAfterHeld1 + MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE;
      runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
      assert(wakeTrace.chargeAtFirstAdc == expectedFinalCharge);
      assert(g_consumedMah == expectedFinalCharge);
      assert(g_lastBatteryPct < pctAfterTimer);
      assert(g_lightNextUpper == pendingUpper && g_lockCycleCount == 7);
      assert(wakeCause == 0 && wakeExt1Status == 0);
      assertNoNetworkCalls();
    }
  }
}

void testTimerWakeThenManualToggleThenLightPress() {
  for (const bool lastPressUpper : {true, false}) {
    resetFixture();
    // Keep the open-door fixture on the charge-limited part of the estimate.
    g_consumedMah = activeProfile().capacityMah / 4.0f;
    runWake();
    tapLightButton(true);  // Upper.
    if (!lastPressUpper) tapLightButton(true);  // Lower.
    const unsigned changesBeforeTimer = rockerChanges;
    const float pctBeforeTimer = g_lastBatteryPct;

    // The timer adds its charge before estimating and leaves the rocker and
    // pending press side in sync.
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    const float chargeAfterTimer = g_consumedMah;
    const float pctAfterTimer = g_lastBatteryPct;
    assert(pctAfterTimer < pctBeforeTimer);
    assert(rockerChanges == changesBeforeTimer && rockerUpperIn == lastPressUpper);
    assert(g_lightNextUpper == !rockerUpperIn);

    // The hand toggle happens during the same sleep interval.
    const uint32_t bootAfterTimer = g_bootCount;
    toggleRockerByHand();
    assert(rockerChanges == changesBeforeTimer + 1u && rockerUpperIn == !lastPressUpper);
    assert(wakeCause == 0 && wakeExt1Status == 0 && g_bootCount == bootAfterTimer);
    assert(g_consumedMah == chargeAfterTimer && g_lastBatteryPct == pctAfterTimer);
    assert(g_lightNextUpper == rockerUpperIn);

    // UC1: the first stroke misses and still costs a push. It advances the
    // pending side, so the next released tap must toggle the rocker.
    tapLightButton(false);
    const float chargeAfterMiss = chargeAfterTimer + MAH_PER_LIGHT_PUSH;
    assert(g_consumedMah == chargeAfterMiss && g_lastBatteryPct == pctAfterTimer);
    tapLightButton(true);
    assert(rockerUpperIn == lastPressUpper && g_lightNextUpper == !rockerUpperIn);
    assert(g_consumedMah == chargeAfterMiss + MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == pctAfterTimer);

    // The next timer estimate includes both completed pushes.
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_lastBatteryPct < pctAfterTimer);
    assert(g_lockCycleCount == 0);
    assertNoNetworkCalls();
  }
}

void testTwoTimerWakesWithManualToggleBetween() {
  // Builds on #236/#339 for two consecutive timer wakes with a manual toggle
  // between them and no button presses:
  //   - Each timer wake charges MAH_PER_TIMER_WAKE before ADC sampling and
  //     estimation, then skips lock actuation on the open door without
  //     touching the light servo or g_lightNextUpper.
  //   - The manual toggle between the two timer wakes moves only the physical
  //     rocker (no wake, no charge, g_lightNextUpper untouched).
  //   - The second timer wake adds the second MAH_PER_TIMER_WAKE in order and
  //     still leaves g_lightNextUpper untouched.
  //   - The next light press after the sequence re-converges per UC1
  //     (docs/LIGHT_SWITCH.md): if desynced, the first press misses without
  //     moving the rocker while advancing g_lightNextUpper and charging
  //     MAH_PER_LIGHT_PUSH, and the second press toggles; if the manual toggle
  //     aligned the rocker with the pending side, the first press toggles.

  // Part 1: zero button presses before or between the two timer wakes (fresh
  // cold boot, g_lightNextUpper == powerOnNextUpper == true), covering both
  // initial physical rocker positions.
  for (const bool upperAlreadyIn : {false, true}) {
    resetFixture();
    assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    rockerUpperIn = upperAlreadyIn;
    g_lockCycleCount = 7;
    // Seed prior use so the hybrid estimate is strictly charge-limited at the
    // fixture rest voltage.
    const float chargeBefore = activeProfile().capacityMah / 4.0f;
    g_consumedMah = chargeBefore;
    runWake();
    const float bootPct = g_lastBatteryPct;
    const uint32_t bootAfterCold = g_bootCount;
    assert(g_consumedMah == chargeBefore);
    assert(bootPct ==
           battery::percentFromConsumedMah(activeProfile(), chargeBefore));
    assert(batteryLevel(bootPct) == battery::Level::Ok);
    assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
    assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
    assertNoNetworkCalls();

    // Wake 1: first timer wake (no prior button presses).
    const float expectedChargeAfterTimer1 = chargeBefore + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer1 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer1);
    assert(expectedPctAfterTimer1 < bootPct);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootAfterCold + 1);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer1);
    assert(wakeTrace.chargeAtDoorSensorRead == expectedChargeAfterTimer1);
    assert(g_consumedMah == expectedChargeAfterTimer1);
    assert(g_lastBatteryPct == expectedPctAfterTimer1);
    assert(g_lightNextUpper);
    assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
    assert(g_lockCycleCount == 7);
    assertNoNetworkCalls();

    // Manual toggle between the two timer wakes: no wake, no charge, and
    // g_lightNextUpper stays untouched.
    const int adcAfterTimer1 = adcReads;
    toggleRockerByHand();
    assert(rockerUpperIn == !upperAlreadyIn && rockerChanges == 1u);
    assert(g_bootCount == bootAfterCold + 1);
    assert(adcReads == adcAfterTimer1);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assert(g_consumedMah == expectedChargeAfterTimer1);
    assert(g_lastBatteryPct == expectedPctAfterTimer1);
    assert(g_lightNextUpper);
    assert((g_lightNextUpper == rockerUpperIn) == !upperAlreadyIn);

    // Wake 2: second consecutive timer wake (still no button presses).
    const float expectedChargeAfterTimer2 =
        expectedChargeAfterTimer1 + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer2 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer2);
    assert(expectedPctAfterTimer2 < expectedPctAfterTimer1);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootAfterCold + 2);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer2);
    assert(wakeTrace.chargeAtDoorSensorRead == expectedChargeAfterTimer2);
    assert(g_consumedMah == expectedChargeAfterTimer2);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);
    assert(g_lightNextUpper);
    assert(rockerUpperIn == !upperAlreadyIn && rockerChanges == 1u);
    assert(g_lockCycleCount == 7);
    assertNoNetworkCalls();

    // Next press after the sequence: if upperAlreadyIn was false, the manual
    // toggle put upper in, so this first press misses and flips pending to
    // lower; if upperAlreadyIn was true, the manual toggle put lower in, so
    // this first press toggles immediately.
    tapLightButton(upperAlreadyIn);
    const float expectedChargeAfterPress1 =
        expectedChargeAfterTimer2 + MAH_PER_LIGHT_PUSH;
    assert(g_bootCount == bootAfterCold + 3);
    assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 2u : 1u));
    assert(!g_lightNextUpper && g_lightNextUpper == !rockerUpperIn);
    assert(g_consumedMah == expectedChargeAfterPress1);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);
    assertNoNetworkCalls();

    // Following press always toggles on the lower side, confirming convergence.
    tapLightButton(true);
    const float expectedChargeAfterPress2 =
        expectedChargeAfterPress1 + MAH_PER_LIGHT_PUSH;
    assert(g_bootCount == bootAfterCold + 4);
    assert(!rockerUpperIn && rockerChanges == (upperAlreadyIn ? 3u : 2u));
    assert(g_lightNextUpper && g_lightNextUpper == !rockerUpperIn);
    assert(g_consumedMah == expectedChargeAfterPress2);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);
    assertNoNetworkCalls();

    // Follow-up timer wake integrates both timer wakes and both light pushes.
    const float expectedChargeAfterTimer3 =
        expectedChargeAfterPress2 + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer3 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer3);
    assert(expectedPctAfterTimer3 < expectedPctAfterTimer2);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootAfterCold + 5);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer3);
    assert(g_consumedMah == expectedChargeAfterTimer3);
    assert(g_lastBatteryPct == expectedPctAfterTimer3);
    assert(g_lightNextUpper && !rockerUpperIn);
    assert(g_lockCycleCount == 7);
    assertNoNetworkCalls();
  }

  // Part 2: both synced RTC phases (lower pending and upper pending) before
  // the two-timer-wake + manual-toggle window, mirroring #339. No button
  // presses happen during the window itself.
  for (const bool lastPressUpper : {true, false}) {
    resetFixture();
    assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah / 4.0f;
    runWake();
    tapLightButton(true);  // Upper -> lower pending.
    if (!lastPressUpper) tapLightButton(true);  // Lower -> upper pending.

    const float chargeBeforeWindow = g_consumedMah;
    const float pctBeforeWindow = g_lastBatteryPct;
    const bool pendingBeforeWindow = g_lightNextUpper;
    const unsigned changesBeforeWindow = rockerChanges;
    const uint32_t bootBeforeWindow = g_bootCount;
    assert(rockerUpperIn == lastPressUpper && pendingBeforeWindow == !lastPressUpper);

    // Wake 1: first timer wake.
    const float expectedChargeAfterTimer1 =
        chargeBeforeWindow + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer1 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer1);
    assert(expectedPctAfterTimer1 < pctBeforeWindow);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootBeforeWindow + 1);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer1);
    assert(g_consumedMah == expectedChargeAfterTimer1);
    assert(g_lastBatteryPct == expectedPctAfterTimer1);
    assert(g_lightNextUpper == pendingBeforeWindow);
    assert(rockerUpperIn == lastPressUpper &&
           rockerChanges == changesBeforeWindow);

    // Manual toggle between the two consecutive timer wakes desyncs the rocker
    // while leaving g_lightNextUpper untouched.
    toggleRockerByHand();
    assert(rockerUpperIn == !lastPressUpper &&
           rockerChanges == changesBeforeWindow + 1u);
    assert(g_bootCount == bootBeforeWindow + 1);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assert(g_consumedMah == expectedChargeAfterTimer1);
    assert(g_lastBatteryPct == expectedPctAfterTimer1);
    assert(g_lightNextUpper == pendingBeforeWindow &&
           g_lightNextUpper == rockerUpperIn);

    // Wake 2: second consecutive timer wake, still no button presses.
    const float expectedChargeAfterTimer2 =
        expectedChargeAfterTimer1 + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterTimer2 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterTimer2);
    assert(expectedPctAfterTimer2 < expectedPctAfterTimer1);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootBeforeWindow + 2);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer2);
    assert(g_consumedMah == expectedChargeAfterTimer2);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);
    assert(g_lightNextUpper == pendingBeforeWindow);
    assert(rockerUpperIn == !lastPressUpper &&
           rockerChanges == changesBeforeWindow + 1u);

    // Next press misses on the already-in half and flips pending; following
    // press toggles the rocker back in sync.
    tapLightButton(false);
    const float expectedChargeAfterMiss =
        expectedChargeAfterTimer2 + MAH_PER_LIGHT_PUSH;
    assert(rockerUpperIn == !lastPressUpper &&
           rockerChanges == changesBeforeWindow + 1u);
    assert(g_lightNextUpper == !pendingBeforeWindow &&
           g_lightNextUpper == !rockerUpperIn);
    assert(g_consumedMah == expectedChargeAfterMiss);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);

    tapLightButton(true);
    const float expectedChargeAfterToggle =
        expectedChargeAfterMiss + MAH_PER_LIGHT_PUSH;
    assert(rockerUpperIn == lastPressUpper &&
           rockerChanges == changesBeforeWindow + 2u);
    assert(g_lightNextUpper == pendingBeforeWindow &&
           g_lightNextUpper == !rockerUpperIn);
    assert(g_consumedMah == expectedChargeAfterToggle);
    assert(g_lastBatteryPct == expectedPctAfterTimer2);

    // Follow-up timer wake reflects all accumulated charges.
    const float expectedChargeAfterTimer3 =
        expectedChargeAfterToggle + MAH_PER_TIMER_WAKE;
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_consumedMah == expectedChargeAfterTimer3);
    assert(g_lastBatteryPct < expectedPctAfterTimer2);
    assert(g_lockCycleCount == 7);
    assertNoNetworkCalls();
  }
}

void testTwoLightPressesWithManualToggleBetween() {
  // Pins two light presses in a row with a manual toggle between them and no
  // other wake source (#441, following #236/#417):
  //   - Wake 1 (first light press): runs pushLightSwitch() without reading
  //     ADC/door/buttons or touching Wi-Fi, keeps g_consumedMah and
  //     g_lightNextUpper unchanged through attach, peak angle, detach and rail
  //     power-off, then flips g_lightNextUpper and adds MAH_PER_LIGHT_PUSH only
  //     after completion, leaving g_lastBatteryPct cached and returning to sleep.
  //   - Manual toggle between the two light presses: moves only the physical
  //     rocker (no wake, no charge, g_lightNextUpper untouched), leaving the
  //     pending press side pointing at the half now already in (desynced).
  //   - Wake 2 (second light press, no other wake source): runs on the pending
  //     already-in half without moving the rocker (UC1 miss per
  //     docs/LIGHT_SWITCH.md), flips g_lightNextUpper and adds the second
  //     MAH_PER_LIGHT_PUSH in order only after completion (re-converging the
  //     tracked state), preserves g_lastBatteryPct, skips Wi-Fi, and sleeps.
  //   - Wake 3 (third light press, still no other wake source): toggles the
  //     rocker, confirming re-convergence, and Wake 4 confirms normal
  //     alternation resumes.

  // Part 1: fresh cold boot with no prior presses (g_lightNextUpper == true),
  // covering both initial physical rocker positions.
  for (const bool upperAlreadyIn : {false, true}) {
    resetFixture();
    assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    rockerUpperIn = upperAlreadyIn;
    batteryAdcMilliVolts = 3000;
    g_lockCycleCount = 7;
    const float chargeBefore = activeProfile().capacityMah / 4.0f;
    g_consumedMah = chargeBefore;
    runWake();
    const float bootPct = g_lastBatteryPct;
    const uint32_t bootAfterCold = g_bootCount;
    const int adcAfterCold = adcReads;
    const int blinksAfterCold = ledBlinks;
    assert(g_consumedMah == chargeBefore);
    assert(bootPct ==
           battery::percentFromConsumedMah(activeProfile(), chargeBefore));
    assert(batteryLevel(bootPct) == battery::Level::Ok);
    assert(blinksAfterCold == 1);
    assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
    assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
    assertNoNetworkCalls();

    // Wake 1: first light press (upper). Charge and light state stay unchanged
    // until completion (detach + rail power-off).
    const float expectedChargeAfterPress1 = chargeBefore + MAH_PER_LIGHT_PUSH;
    const float expectedPctAfterPress1 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterPress1);
    assert(expectedPctAfterPress1 < bootPct);
    startLightWake();
    runLightWake(true);
    const unsigned changesAfterPress1 = upperAlreadyIn ? 0u : 1u;
    assert(g_bootCount == bootAfterCold + 1);
    assert(wakeTrace.chargeAtLightAttach == chargeBefore &&
           wakeTrace.nextUpperAtLightAttach == 1);
    assert(wakeTrace.chargeAtLightPeak == chargeBefore &&
           wakeTrace.nextUpperAtLightPeak == 1);
    assert(wakeTrace.chargeAtLightDetach == chargeBefore &&
           wakeTrace.nextUpperAtLightDetach == 1);
    assert(wakeTrace.chargeAtLightPowerOff == chargeBefore &&
           wakeTrace.nextUpperAtLightPowerOff == 1);
    assert(!g_lightNextUpper);
    assert(rockerUpperIn && rockerChanges == changesAfterPress1);
    assert(g_consumedMah == expectedChargeAfterPress1);
    assert(g_lastBatteryPct == bootPct);
    assert(adcReads == adcAfterCold && ledBlinks == blinksAfterCold);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Manual toggle between the two light presses: no wake, no charge, and
    // g_lightNextUpper stays untouched (lower pending while lower is now in).
    toggleRockerByHand();
    assert(!rockerUpperIn && rockerChanges == changesAfterPress1 + 1u);
    assert(g_bootCount == bootAfterCold + 1);
    assert(adcReads == adcAfterCold && ledBlinks == blinksAfterCold);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assert(g_consumedMah == expectedChargeAfterPress1);
    assert(g_lastBatteryPct == bootPct);
    assert(!g_lightNextUpper && g_lightNextUpper == rockerUpperIn);
    assertNoNetworkCalls();

    // Wake 2: second light press in a row (lower), no other wake source.
    // Lower is already in, so UC1 misses without moving the rocker while
    // flipping g_lightNextUpper to upper and charging MAH_PER_LIGHT_PUSH only
    // after completion.
    const float expectedChargeAfterPress2 =
        expectedChargeAfterPress1 + MAH_PER_LIGHT_PUSH;
    const float expectedPctAfterPress2 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterPress2);
    assert(expectedPctAfterPress2 < expectedPctAfterPress1);
    startLightWake();
    runLightWake(false);
    assert(g_bootCount == bootAfterCold + 2);
    assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightAttach == 0);
    assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightPeak == 0);
    assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightDetach == 0);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightPowerOff == 0);
    assert(g_lightNextUpper && g_lightNextUpper == !rockerUpperIn);
    assert(!rockerUpperIn && rockerChanges == changesAfterPress1 + 1u);
    assert(g_consumedMah == expectedChargeAfterPress2);
    assert(g_lastBatteryPct == bootPct);
    assert(adcReads == adcAfterCold && ledBlinks == blinksAfterCold);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 3: third light press (upper) toggles the rocker, confirming
    // re-convergence with no other wake source.
    const float expectedChargeAfterPress3 =
        expectedChargeAfterPress2 + MAH_PER_LIGHT_PUSH;
    const float expectedPctAfterPress3 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterPress3);
    assert(expectedPctAfterPress3 < expectedPctAfterPress2);
    startLightWake();
    runLightWake(true);
    assert(g_bootCount == bootAfterCold + 3);
    assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterPress2 &&
           wakeTrace.nextUpperAtLightAttach == 1);
    assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterPress2 &&
           wakeTrace.nextUpperAtLightPeak == 1);
    assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterPress2 &&
           wakeTrace.nextUpperAtLightDetach == 1);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress2 &&
           wakeTrace.nextUpperAtLightPowerOff == 1);
    assert(!g_lightNextUpper && g_lightNextUpper == !rockerUpperIn);
    assert(rockerUpperIn && rockerChanges == changesAfterPress1 + 2u);
    assert(g_consumedMah == expectedChargeAfterPress3);
    assert(g_lastBatteryPct == bootPct);
    assert(adcReads == adcAfterCold && ledBlinks == blinksAfterCold);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 4: fourth light press (lower) confirms normal alternation resumes.
    const float expectedChargeAfterPress4 =
        expectedChargeAfterPress3 + MAH_PER_LIGHT_PUSH;
    const float expectedPctAfterPress4 = battery::percentFromConsumedMah(
        activeProfile(), expectedChargeAfterPress4);
    assert(expectedPctAfterPress4 < expectedPctAfterPress3);
    startLightWake();
    runLightWake(false);
    assert(g_bootCount == bootAfterCold + 4);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress3 &&
           wakeTrace.nextUpperAtLightPowerOff == 0);
    assert(g_lightNextUpper && g_lightNextUpper == !rockerUpperIn);
    assert(!rockerUpperIn && rockerChanges == changesAfterPress1 + 3u);
    assert(g_consumedMah == expectedChargeAfterPress4);
    assert(g_lastBatteryPct == bootPct);
    assert(adcReads == adcAfterCold && ledBlinks == blinksAfterCold);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();
  }

  // Part 2: both synced pending light phases (lower pending and upper pending)
  // before the Press 1 -> manual toggle -> Press 2 -> Press 3 window, still
  // with zero other wake sources, so both sides of the manual desync are
  // covered symmetrically.
  for (const bool pendingUpper : {false, true}) {
    resetFixture();
    assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    batteryAdcMilliVolts = 3000;
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah / 4.0f;
    runWake();
    tapLightButton(true);  // Upper -> lower pending.
    if (pendingUpper) tapLightButton(true);  // Lower -> upper pending.

    const float chargeBeforeWindow = g_consumedMah;
    const float pctBeforeWindow = g_lastBatteryPct;
    const unsigned changesBeforeWindow = rockerChanges;
    const uint32_t bootBeforeWindow = g_bootCount;
    const int adcBeforeWindow = adcReads;
    const int blinksBeforeWindow = ledBlinks;
    assert(g_lightNextUpper == pendingUpper && rockerUpperIn == !pendingUpper);

    // Wake 1: first light press of the pair toggles and flips pending.
    const float expectedChargeAfterPress1 =
        chargeBeforeWindow + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(pendingUpper);
    assert(g_bootCount == bootBeforeWindow + 1);
    assert(wakeTrace.chargeAtLightAttach == chargeBeforeWindow &&
           wakeTrace.nextUpperAtLightAttach == (pendingUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightPeak == chargeBeforeWindow &&
           wakeTrace.nextUpperAtLightPeak == (pendingUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightDetach == chargeBeforeWindow &&
           wakeTrace.nextUpperAtLightDetach == (pendingUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightPowerOff == chargeBeforeWindow &&
           wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 1 : 0));
    assert(g_lightNextUpper == !pendingUpper);
    assert(rockerUpperIn == pendingUpper &&
           rockerChanges == changesBeforeWindow + 1u);
    assert(g_consumedMah == expectedChargeAfterPress1);
    assert(g_lastBatteryPct == pctBeforeWindow);
    assert(adcReads == adcBeforeWindow && ledBlinks == blinksBeforeWindow);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Manual toggle reverses the rocker back to !pendingUpper without waking,
    // charging or flipping g_lightNextUpper.
    toggleRockerByHand();
    assert(rockerUpperIn == !pendingUpper &&
           rockerChanges == changesBeforeWindow + 2u);
    assert(g_bootCount == bootBeforeWindow + 1);
    assert(adcReads == adcBeforeWindow && ledBlinks == blinksBeforeWindow);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assert(g_consumedMah == expectedChargeAfterPress1);
    assert(g_lastBatteryPct == pctBeforeWindow);
    assert(g_lightNextUpper == !pendingUpper &&
           g_lightNextUpper == rockerUpperIn);
    assertNoNetworkCalls();

    // Wake 2: second light press hits the already-in half (UC1 miss), flips
    // g_lightNextUpper back to pendingUpper (re-converged) and adds its charge
    // only after completion.
    const float expectedChargeAfterPress2 =
        expectedChargeAfterPress1 + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(!pendingUpper);
    assert(g_bootCount == bootBeforeWindow + 2);
    assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightAttach == (!pendingUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightPeak == (!pendingUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightDetach == (!pendingUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress1 &&
           wakeTrace.nextUpperAtLightPowerOff == (!pendingUpper ? 1 : 0));
    assert(g_lightNextUpper == pendingUpper &&
           g_lightNextUpper == !rockerUpperIn);
    assert(rockerUpperIn == !pendingUpper &&
           rockerChanges == changesBeforeWindow + 2u);
    assert(g_consumedMah == expectedChargeAfterPress2);
    assert(g_lastBatteryPct == pctBeforeWindow);
    assert(adcReads == adcBeforeWindow && ledBlinks == blinksBeforeWindow);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 3: third light press toggles, confirming re-convergence.
    const float expectedChargeAfterPress3 =
        expectedChargeAfterPress2 + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(pendingUpper);
    assert(g_bootCount == bootBeforeWindow + 3);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress2 &&
           wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 1 : 0));
    assert(g_lightNextUpper == !pendingUpper &&
           g_lightNextUpper == !rockerUpperIn);
    assert(rockerUpperIn == pendingUpper &&
           rockerChanges == changesBeforeWindow + 3u);
    assert(g_consumedMah == expectedChargeAfterPress3);
    assert(g_lastBatteryPct == pctBeforeWindow);
    assert(adcReads == adcBeforeWindow && ledBlinks == blinksBeforeWindow);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 4: fourth light press confirms normal alternation continues.
    const float expectedChargeAfterPress4 =
        expectedChargeAfterPress3 + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(!pendingUpper);
    assert(g_bootCount == bootBeforeWindow + 4);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress3 &&
           wakeTrace.nextUpperAtLightPowerOff == (!pendingUpper ? 1 : 0));
    assert(g_lightNextUpper == pendingUpper &&
           g_lightNextUpper == !rockerUpperIn);
    assert(rockerUpperIn == !pendingUpper &&
           rockerChanges == changesBeforeWindow + 4u);
    assert(g_consumedMah == expectedChargeAfterPress4);
    assert(g_lastBatteryPct == pctBeforeWindow);
    assert(adcReads == adcBeforeWindow && ledBlinks == blinksBeforeWindow);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();
  }

  // Part 3: already-Low and already-Replace rest voltages (both notification
  // configurations). Two light presses with a manual toggle between them and a
  // re-converging third press never read ADC, blink, or start Wi-Fi.
  const struct {
    int adcMilliVolts;
    battery::Level level;
    int bootBlinks;
  } lowBatteryCases[] = {
      {2240, battery::Level::Low, 2},
      {2100, battery::Level::Replace, 3},
  };
  for (const auto& lowCase : lowBatteryCases) {
    resetFixture();
    batteryAdcMilliVolts = lowCase.adcMilliVolts;
    g_lockCycleCount = 7;
    runWake();
    const float bootPct = g_lastBatteryPct;
    const uint32_t bootAfterCold = g_bootCount;
    const int adcAfterCold = adcReads;
    assert(batteryLevel(bootPct) == lowCase.level);
    assert(ledBlinks == lowCase.bootBlinks);
    assert(g_consumedMah == 0.0f && g_lightNextUpper && !rockerUpperIn);
    assertNoNetworkCalls();

    // Press 1 (upper) -> manual toggle -> Press 2 (lower, UC1 miss) ->
    // Press 3 (upper, re-converged toggle).
    startLightWake();
    runLightWake(true);
    assert(g_bootCount == bootAfterCold + 1);
    assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
    assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == bootPct);
    assertNoNetworkCalls();

    toggleRockerByHand();
    assert(!rockerUpperIn && rockerChanges == 2u && !g_lightNextUpper);
    assert(g_bootCount == bootAfterCold + 1);
    assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == bootPct);

    const float expectedChargeAfterPress2 =
        MAH_PER_LIGHT_PUSH + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(false);
    assert(g_bootCount == bootAfterCold + 2);
    assert(!rockerUpperIn && rockerChanges == 2u && g_lightNextUpper);
    assert(g_consumedMah == expectedChargeAfterPress2);
    assert(g_lastBatteryPct == bootPct);
    assertNoNetworkCalls();

    const float expectedChargeAfterPress3 =
        expectedChargeAfterPress2 + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(true);
    assert(g_bootCount == bootAfterCold + 3);
    assert(rockerUpperIn && rockerChanges == 3u && !g_lightNextUpper);
    assert(g_consumedMah == expectedChargeAfterPress3);
    assert(g_lastBatteryPct == bootPct);
    assert(adcReads == adcAfterCold && ledBlinks == lowCase.bootBlinks);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();
  }
}

void testTwoLightPressesWithManualToggleInterrupted() {
  // Companion to testTwoLightPressesWithManualToggleBetween() (#441): pins
  // that g_lightNextUpper flips and MAH_PER_LIGHT_PUSH is charged only per
  // completed press. If the second light press (after the manual toggle) is
  // interrupted mid-stroke (outbound or returning after peak angle), neither
  // the press charge nor the state flip takes effect; the retry completes the
  // UC1 miss, flips state, charges MAH_PER_LIGHT_PUSH, and the next press
  // toggles cleanly, with no other wake source in either notification config.
  for (const CutAt interruption : {CutAt::Outbound, CutAt::Returning}) {
    for (const bool pendingUpper : {true, false}) {
      resetFixture();
      assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
      assert(digitalRead(PIN_LOCK_STATE) == HIGH);
      batteryAdcMilliVolts = 3000;
      g_lockCycleCount = 7;
      g_consumedMah = activeProfile().capacityMah / 4.0f;
      runWake();
      if (!pendingUpper) tapLightButton(true);  // Leave lower pending.

      const float chargeBeforeWindow = g_consumedMah;
      const float pctBeforeWindow = g_lastBatteryPct;
      const unsigned changesBeforeWindow = rockerChanges;
      const uint32_t bootBeforeWindow = g_bootCount;
      assert(g_lightNextUpper == pendingUpper && rockerUpperIn == !pendingUpper);

      // Wake 1: first press completes, toggling the rocker and flipping state.
      const float expectedChargeAfterPress1 =
          chargeBeforeWindow + MAH_PER_LIGHT_PUSH;
      startLightWake();
      runLightWake(pendingUpper);
      assert(g_bootCount == bootBeforeWindow + 1);
      assert(g_lightNextUpper == !pendingUpper);
      assert(rockerUpperIn == pendingUpper &&
             rockerChanges == changesBeforeWindow + 1u);
      assert(g_consumedMah == expectedChargeAfterPress1);
      assert(g_lastBatteryPct == pctBeforeWindow);
      assertNoNetworkCalls();

      // Manual toggle desyncs the rocker without waking, charging or flipping.
      toggleRockerByHand();
      assert(rockerUpperIn == !pendingUpper &&
             rockerChanges == changesBeforeWindow + 2u);
      assert(g_lightNextUpper == !pendingUpper &&
             g_lightNextUpper == rockerUpperIn);
      assert(g_consumedMah == expectedChargeAfterPress1);

      // Wake 2: second press is cut mid-stroke; state and charge stay unchanged
      // (even after peak angle on CutAt::Returning).
      startLightWake();
      runLightWake(!pendingUpper, interruption);
      assert(g_lightNextUpper == !pendingUpper);
      assert(rockerUpperIn == !pendingUpper &&
             rockerChanges == changesBeforeWindow + 2u);
      assert(g_consumedMah == expectedChargeAfterPress1);
      assert(g_lastBatteryPct == pctBeforeWindow);
      assertNoNetworkCalls();

      // Wake 3: retry of the second press completes the UC1 miss, flips state
      // to pendingUpper (re-converged) and adds the second press charge.
      const float expectedChargeAfterPress2 =
          expectedChargeAfterPress1 + MAH_PER_LIGHT_PUSH;
      startLightWake();
      runLightWake(!pendingUpper);
      assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress1 &&
             wakeTrace.nextUpperAtLightPowerOff == (!pendingUpper ? 1 : 0));
      assert(g_lightNextUpper == pendingUpper &&
             g_lightNextUpper == !rockerUpperIn);
      assert(rockerUpperIn == !pendingUpper &&
             rockerChanges == changesBeforeWindow + 2u);
      assert(g_consumedMah == expectedChargeAfterPress2);
      assert(g_lastBatteryPct == pctBeforeWindow);
      assertNoNetworkCalls();

      // Wake 4: third completed press toggles, confirming re-convergence.
      const float expectedChargeAfterPress3 =
          expectedChargeAfterPress2 + MAH_PER_LIGHT_PUSH;
      startLightWake();
      runLightWake(pendingUpper);
      assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress2 &&
             wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 1 : 0));
      assert(g_lightNextUpper == !pendingUpper &&
             g_lightNextUpper == !rockerUpperIn);
      assert(rockerUpperIn == pendingUpper &&
             rockerChanges == changesBeforeWindow + 3u);
      assert(g_consumedMah == expectedChargeAfterPress3);
      assert(g_lastBatteryPct == pctBeforeWindow);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == 0 && wakeExt1Status == 0);
      assertNoNetworkCalls();
    }
  }
}

void runLockShortPressWake(uint32_t releaseAfterMs) {
  assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(g_consumedMah > 0.0f && g_lastBatteryPct < 100.0f);

  // Measure from the start of button polling, after the debug startup delay.
  const uint32_t gestureStartMs = nowMs + (DEBUG_SERIAL ? 50u : 0u);
  const uint32_t pollMs = ((releaseAfterMs + 19u) / 20u) * 20u;
  lockButtonReleaseMs = gestureStartMs + releaseAfterMs;
  wakeDeadlineMs = gestureStartMs + pollMs;

  const float consumedBefore = g_consumedMah;
  const float batteryBefore = g_lastBatteryPct;
  const uint32_t lockCyclesBefore = g_lockCycleCount;
  const bool nextUpperBefore = g_lightNextUpper;
  const bool rockerUpperBefore = rockerUpperIn;
  const unsigned rockerChangesBefore = rockerChanges;
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const uint32_t bootBefore = g_bootCount;

  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = lockWakeBit;
  runWake();

  assert(nowMs == wakeDeadlineMs);
  wakeDeadlineMs = 0;
  assert(g_bootCount == bootBefore + 1);
  // Door-open guard skips lock actuation; no battery reset or estimator update.
  assert(!railEnabledThisWake && commands.empty());
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty());
  assert(wakeTrace.doorSensorReads == 1);
  assert(wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(wakeTrace.chargeAtDoorSensorRead == consumedBefore);
  assert(wakeTrace.cachedPctAtDoorSensorRead == batteryBefore);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBefore);
  assert(g_lockCycleCount == lockCyclesBefore);
  assert(g_consumedMah == consumedBefore);
  assert(g_lastBatteryPct == batteryBefore);
  assert(adcReads == adcBefore && ledBlinks == blinksBefore);
  assert(g_lightNextUpper == nextUpperBefore);
  assert(rockerUpperIn == rockerUpperBefore && rockerChanges == rockerChangesBefore);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assertNoNetworkCalls();
}

void testLockShortPressWithDoorOpenThenTimerWake() {
  // Pair: lock-button short press while GPIO35 reads open (LOW), followed
  // directly by a timer wake with the door still open. Both wakes skip lock
  // actuation and return to deep sleep; Wake 1 adds no charge and Wake 2 adds
  // MAH_PER_TIMER_WAKE before reading ADC / estimating.
  for (const uint32_t releaseAfterMs : {0u, 200u, 5000u, 5001u}) {
    resetFixture();
    assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    // Seed prior use so the estimate is charge-limited at the fixture voltage.
    g_lockCycleCount = 7;
    const float chargeBefore = activeProfile().capacityMah / 4.0f;
    g_consumedMah = chargeBefore;
    runWake();
    const float bootPct = g_lastBatteryPct;
    assert(batteryLevel(bootPct) == battery::Level::Ok);
    assert(g_consumedMah == chargeBefore);
    const uint32_t bootAfterCold = g_bootCount;

    // Wake 1: lock-button short press with GPIO35 low.
    // Open-door guard skips lock actuation; no reset, charge, ADC, LED, or Wi-Fi.
    runLockShortPressWake(releaseAfterMs);
    assert(g_bootCount == bootAfterCold + 1);
    assert(g_consumedMah == chargeBefore);
    assert(g_lastBatteryPct == bootPct);

    // Wake 2: later timer wake with GPIO35 still low.
    // Timer wake cost lands before ADC/estimate; open-door guard skips lock again.
    assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_bootCount == bootAfterCold + 2);
    assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE);
    assert(g_lastBatteryPct < bootPct);
    assert(g_lockCycleCount == 7);
    assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
    assertNoNetworkCalls();
  }
}

void testLockShortPressWithDoorOpenThenLightPress() {
  // At 5001 ms the button is still high at the 5000 ms poll and already
  // low at the 5020 ms poll. This exercises the strict > 5000 comparison.
  for (const uint32_t releaseAfterMs : {0u, 200u, 5000u, 5001u}) {
    resetFixture();
    assert(digitalRead(35) == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    // Seed prior use so the estimate is charge-limited at the fixture voltage.
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah / 4.0f;
    runWake();
    const float bootPct = g_lastBatteryPct;
    assert(batteryLevel(bootPct) == battery::Level::Ok);

    tapLightButton(true);  // Leave a lower press pending across the lock wake.
    const float chargeBeforeLock = g_consumedMah;
    runLockShortPressWake(releaseAfterMs);

    tapLightButton(true);
    assert(!rockerUpperIn && rockerChanges == 2 && g_lightNextUpper);
    assert(g_consumedMah == chargeBeforeLock + MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == bootPct);
    assert(g_lockCycleCount == 7);
    assertNoNetworkCalls();

    // A later timer wake confirms the preserved charge still feeds the estimator.
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assert(g_lastBatteryPct < bootPct);
    assert(!rockerUpperIn && rockerChanges == 2 && g_lightNextUpper);
    assert(g_lockCycleCount == 7);
    assertNoNetworkCalls();
  }
}

void testLockShortPressAtLowBatteryThenLightPress() {
  resetFixture();
  assert(digitalRead(35) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  // Seed Low-level charge; door-open lock short press must neither reset nor notify.
  g_lockCycleCount = 12;
  g_consumedMah = activeProfile().capacityMah * 0.65f;  // 35% -> Level::Low
  runWake();
  const float bootPct = g_lastBatteryPct;
  assert(batteryLevel(bootPct) == battery::Level::Low);
  assertNoNetworkCalls();

  const float chargeBeforeLock = g_consumedMah;
  runLockShortPressWake(200);

  tapLightButton(true);  // Initial upper press still works normally.
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah == chargeBeforeLock + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == bootPct);
  const float pctAfterLight = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, g_consumedMah, LOAD_CELL_MIN_V);
  assert(pctAfterLight < bootPct &&
         batteryLevel(pctAfterLight) == battery::Level::Low);
  assert(g_lockCycleCount == 12);
  assertNoNetworkCalls();
}

void runBatteryResetWake(uint32_t releaseAfterMs, uint32_t sleepAfterMs,
                         uint64_t initialWakeStatus = lockWakeBit) {
  assert((initialWakeStatus & lockWakeBit) != 0);
  // Measure from the start of button polling, after the debug startup delay.
  const uint32_t gestureStartMs = nowMs + (DEBUG_SERIAL ? 50u : 0u);
  lockButtonReleaseMs = gestureStartMs + releaseAfterMs;
  wakeDeadlineMs = gestureStartMs + sleepAfterMs;
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const uint32_t lockCyclesBefore = g_lockCycleCount;
  const uint32_t bootBefore = g_bootCount;
  const bool nextUpperBefore = g_lightNextUpper;
  const bool rockerUpperBefore = rockerUpperIn;
  const unsigned rockerChangesBefore = rockerChanges;
  assert(g_consumedMah > 0.0f && g_lastBatteryPct < 100.0f);

  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = initialWakeStatus;
  runWake();

  assert(nowMs == wakeDeadlineMs);
  wakeDeadlineMs = 0;
  assert(g_bootCount == bootBefore + 1);
  assert(wakeTrace.chargeAtFirstLedBlink == 0.0f);
  assert(wakeTrace.cachedPctAtFirstLedBlink == 100.0f);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(g_lockCycleCount == lockCyclesBefore);
  assert(g_lightNextUpper == nextUpperBefore);
  assert(rockerUpperIn == rockerUpperBefore && rockerChanges == rockerChangesBefore);
  assert(!railEnabledThisWake && commands.empty());
  assert(wakeTrace.doorSensorReads == 0);
  assert(wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.lockButtonReads > 0);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty());
  assert(wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(adcReads == adcBefore && ledBlinks == blinksBefore + 5);
  assert(!powered && !attached);
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assertNoNetworkCalls();
}

void testBatteryResetWithDoorOpen() {
  resetFixture();
  assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
  g_consumedMah = 50.0f;
  g_lastBatteryPct = 10.0f;
  runBatteryResetWake(8000, 8000);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW && wakeExt1Status == 0);

  g_consumedMah = 50.0f;
  g_lastBatteryPct = 10.0f;
  // First poll past 5 s, five confirmation flashes, then a 10 s wait cap.
  runBatteryResetWake(16000, 5020 + 5 * 120 + 10000);
  assert(digitalRead(PIN_LOCK_BUTTON) == HIGH);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lockWakeBit);
}

void testBatteryResetDuringLightSequence() {
  resetFixture();
  runWake();
  startLightWake();
  runLightWake(true);
  assert(rockerUpperIn && rockerChanges == 1);

  runBatteryResetWake(8000, 8000);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  startLightWake();
  runLightWake(false);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
  assert(!rockerUpperIn && rockerChanges == 2);

  startLightWake();
  runLightWake(true);
  simulateColdBoot();
  runWake();
  assert(g_lightNextUpper && rockerUpperIn && rockerChanges == 3);
  assert(!railEnabledThisWake && commands.empty());
  startLightWake();
  runLightWake(true);
  assert(rockerUpperIn && rockerChanges == 3);  // Upper was already in.
  startLightWake();
  runLightWake(false);
  assert(!rockerUpperIn && rockerChanges == 4);
}

void testBatteryEstimateAfterReset() {
  resetFixture();
  g_lockCycleCount = 7;
  g_consumedMah = activeProfile().capacityMah * 0.9f;
  g_lastBatteryPct = 10.0f;
  runBatteryResetWake(8000, 8000);

  // With the door still open, only the timer charge and rest voltage feed
  // the first real estimate. The ADC input yields less than the cached 100%.
  runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
  assert(g_consumedMah == MAH_PER_TIMER_WAKE && g_lastBatteryPct < 100.0f);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();
}

// Timing constants for a lock-button battery-reset wake in door_lock.ino:
// - startup delay: 50 ms when DEBUG_SERIAL is enabled
// - reset hold poll: 20 ms steps until strict millis() - start > 5000 -> 5020 ms
// - confirmation flashes: 5 x (60 ms HIGH + 60 ms LOW) = 600 ms
// - release wait cap (#127): 20 ms steps while HIGH and elapsed < 10000 -> 10000 ms
// Total active time when GPIO32 stays HIGH past the release-wait cap:
// 50 + 5020 + 600 + 10000 = 15670 ms (15620 ms inside checkBatteryResetGesture()).
const uint32_t kWakeStartupMs = DEBUG_SERIAL ? 50u : 0u;
const uint32_t kResetHoldPollMs = 5020u;
const uint32_t kResetBlinkMs = 5u * 120u;
const uint32_t kResetReleaseWaitCapMs = 10000u;
const uint32_t kHeldResetGestureMs =
    kResetHoldPollMs + kResetBlinkMs + kResetReleaseWaitCapMs;
const uint32_t kHeldLockWakeMs = kWakeStartupMs + kHeldResetGestureMs;

// Execute one wake where GPIO32 is held HIGH into checkBatteryResetGesture()
// with the door closed (GPIO35 HIGH). Unlike runBatteryResetWake(), this helper
// does not inject wakeCause/wakeExt1Status or require pre-wake charge > 0, so
// it can be called back-to-back across multiple wakes driven by the sleep stub.
void runHeldLockButtonResetWake(bool expectStillHeldAtSleep,
                                uint32_t expectedGestureMs) {
  assert(PIN_LOCK_BUTTON == 32 && PIN_DOOR_SENSOR == 35);
  assert(doorSensorLevel == HIGH);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1);
  assert((wakeExt1Status & lockWakeBit) != 0);
  assert(digitalRead(PIN_LOCK_BUTTON) == HIGH);

  const uint32_t wakeStartMs = nowMs;
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const int doorReadsBefore = doorSensorReads;
  const uint32_t lockCyclesBefore = g_lockCycleCount;
  const uint32_t bootBefore = g_bootCount;
  const bool nextUpperBefore = g_lightNextUpper;
  const bool rockerUpperBefore = rockerUpperIn;
  const unsigned rockerChangesBefore = rockerChanges;
  const bool lockSwitchBefore = lockSwitchClosed;

  wakeDeadlineMs = wakeStartMs + kWakeStartupMs + expectedGestureMs;
  runWake();

  assert(nowMs == wakeDeadlineMs);
  wakeDeadlineMs = 0;
  assert(g_bootCount == bootBefore + 1);
  // Reset zeros g_consumedMah and caches 100% before the 5 confirmation blinks.
  assert(wakeTrace.chargeAtFirstLedBlink == 0.0f);
  assert(wakeTrace.cachedPctAtFirstLedBlink == 100.0f);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(ledBlinks == blinksBefore + 5);
  // Early enterDeepSleep() skips ADC reads, door-sensor checks, lock servo
  // actuation, and Wi-Fi notifications even with GPIO35 HIGH (door closed).
  assert(wakeTrace.chargeAtFirstAdc < 0.0f && adcReads == adcBefore);
  assert(wakeTrace.doorSensorReads == 0 && doorSensorReads == doorReadsBefore);
  assert(!railEnabledThisWake && commands.empty());
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty());
  assert(lockSwitchClosed == lockSwitchBefore);
  assert(g_lockCycleCount == lockCyclesBefore);
  assert(g_lightNextUpper == nextUpperBefore);
  assert(rockerUpperIn == rockerUpperBefore &&
         rockerChanges == rockerChangesBefore);
  assert(!powered && !attached);
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assertNoNetworkCalls();

  assert(digitalRead(PIN_LOCK_BUTTON) == (expectStillHeldAtSleep ? HIGH : LOW));
  const uint64_t expectedWakeStatus =
      (expectStillHeldAtSleep ? lockWakeBit : 0) |
      (modelDoorExt1Wake ? doorWakeBit : 0);
  assert(wakeExt1Status == expectedWakeStatus);
  assert(wakeCause == (expectedWakeStatus ? ESP_SLEEP_WAKEUP_EXT1 : 0));
}

void testHeldLockButtonAcrossWakesDoorClosed() {
  // Lock-side counterpart of the held light-button wake loop (#117,
  // testHeldLightButtonAcrossWakes()). Asserts current firmware behaviour as-is
  // when GPIO32 (lock button) is held HIGH across multiple wakes with GPIO35
  // (door sensor) HIGH (door closed):
  //
  // Wake pattern (each wake while GPIO32 stays HIGH past the release-wait cap):
  //   1. setup() runs the 50 ms DEBUG_SERIAL startup delay and increments g_bootCount.
  //   2. Before EXT1 dispatch, setup() enters checkBatteryResetGesture() because
  //      wakeCause == EXT1 and lockWakeBit is set (even if doorWakeBit is also set).
  //   3. Polls GPIO32 every 20 ms until strict millis() - start > 5000 (5020 ms).
  //   4. Sets g_consumedMah = 0.0f and g_lastBatteryPct = 100.0f, then blinks the
  //      status LED 5 times (5 x 120 ms = 600 ms).
  //   5. Runs the #127 release wait up to its 10000 ms cap (500 x 20 ms polls).
  //   6. Returns true and calls enterDeepSleep() directly, never reaching
  //      runLockSequence(), never reading GPIO35 or ADC, never powering the servo
  //      rail, and never notifying (even at Low voltage with notify configured).
  //   7. enterDeepSleep() re-arms EXT1 ANY_HIGH on GPIO32 | GPIO33 | GPIO35, so
  //      a still-HIGH GPIO32 immediately re-wakes and repeats the 15670 ms cycle.
  //
  // Estimator charge pattern (contrast with held light button #117):
  //   - Held GPIO33 (#117) alternates the light servo and adds MAH_PER_LIGHT_PUSH
  //     (0.4 mAh) to g_consumedMah on every wake.
  //   - Held GPIO32 clears any pre-existing consumption to 0.0 mAh on Wake 1 and
  //     adds 0.0 mAh per wake on Wakes 2..N (re-writing 0.0 mAh and 100% each
  //     time). Real battery drain from the repeated ~15.67 s active wakes goes
  //     unrecorded, and any Low/Replace pack voltage stays hidden behind the
  //     cached 100% until the button is released and a later wake runs ADC.
  for (const bool alreadyLocked : {false, true}) {
    for (const bool includeDoorWakeBit : {false, true}) {
      resetFixture();
      doorSensorLevel = HIGH;
      allowLockServo = true;
      lockSwitchCloses = true;
      lockSwitchClosed = alreadyLocked;
      // Low rest voltage plus Replace-level prior consumption: confirms that
      // even in the configured-notify build, held wakes wipe prior charge and
      // never sample ADC or attempt Wi-Fi notification.
      batteryAdcMilliVolts = 2240;
      g_lockCycleCount = 7;
      g_consumedMah = activeProfile().capacityMah * 0.9f;
      runWake();
      assert(g_consumedMah == activeProfile().capacityMah * 0.9f);
      assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
      assert(ledBlinks == 3);
      assertNoNetworkCalls();

      // Advance light alternation once so the held lock-button loop must also
      // preserve non-default g_lightNextUpper and rocker state.
      tapLightButton(true);
      assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
      assert(g_consumedMah ==
             activeProfile().capacityMah * 0.9f + MAH_PER_LIGHT_PUSH);

      const uint32_t holdStartMs = nowMs;
      const uint32_t bootBeforeHeld = g_bootCount;
      const int adcBeforeHeld = adcReads;
      const int blinksBeforeHeld = ledBlinks;
      const unsigned heldWakes = 4;
      // Single continuous hold spanning all 4 wakes past each 10 s release cap.
      lockButtonReleaseMs = holdStartMs + heldWakes * kHeldLockWakeMs + 1000u;

      modelDoorExt1Wake = includeDoorWakeBit;
      wakeCause = ESP_SLEEP_WAKEUP_EXT1;
      wakeExt1Status =
          includeDoorWakeBit ? (lockWakeBit | doorWakeBit) : lockWakeBit;

      for (unsigned wake = 1; wake <= heldWakes; ++wake) {
        runHeldLockButtonResetWake(true, kHeldResetGestureMs);
        assert(g_bootCount == bootBeforeHeld + wake);
        assert(ledBlinks == blinksBeforeHeld + static_cast<int>(5u * wake));
        assert(nowMs == holdStartMs + wake * kHeldLockWakeMs);
        assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
        assert(g_lockCycleCount == 7 && lockSwitchClosed == alreadyLocked);
        assert(doorSensorReads == 0 && adcReads == adcBeforeHeld);
        assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
      }
    }
  }
}

void testHeldLockButtonReleasedDuringWaitDoorClosed() {
  // Multi-wake held GPIO32 with door closed (GPIO35 HIGH) and unlocked
  // (GPIO36 HIGH), ending when the button is finally released on Wake 3 either
  // during the confirmation flashes (5021 ms) or between #127 release-wait
  // polls (7621 ms, detected at 7640 ms). All 3 wakes stay on the reset path
  // (0 mAh added, no lock attempt). The next wake is driven by GPIO35 alone.
  const struct {
    uint32_t wake3ReleaseOffsetMs;
    uint32_t wake3ExpectedGestureMs;
  } releases[] = {
      {5021u, kResetHoldPollMs + kResetBlinkMs},
      {kResetHoldPollMs + kResetBlinkMs + 2001u,
       kResetHoldPollMs + kResetBlinkMs + 2020u},
  };
  for (const auto& release : releases) {
    resetFixture();
    doorSensorLevel = HIGH;
    allowLockServo = true;
    lockSwitchCloses = true;
    lockSwitchClosed = false;
    batteryAdcMilliVolts = 2700;
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah * 0.9f;
    runWake();
    assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
    assertNoNetworkCalls();

    const uint32_t holdStartMs = nowMs;
    const uint32_t bootBeforeHeld = g_bootCount;
    const int adcBeforeHeld = adcReads;
    const int blinksBeforeHeld = ledBlinks;
    lockButtonReleaseMs = holdStartMs + 2u * kHeldLockWakeMs + kWakeStartupMs +
                          release.wake3ReleaseOffsetMs;

    modelDoorExt1Wake = true;
    wakeCause = ESP_SLEEP_WAKEUP_EXT1;
    wakeExt1Status = lockWakeBit | doorWakeBit;
    // Wakes 1 and 2 hit the full 10 s release-wait cap and re-wake immediately.
    runHeldLockButtonResetWake(true, kHeldResetGestureMs);
    runHeldLockButtonResetWake(true, kHeldResetGestureMs);
    // Wake 3 completes the reset + 5 flashes, exits the release wait early when
    // GPIO32 drops LOW. GPIO35 stays HIGH and supplies the next EXT1 wake.
    runHeldLockButtonResetWake(false, release.wake3ExpectedGestureMs);

    assert(g_bootCount == bootBeforeHeld + 3);
    assert(ledBlinks == blinksBeforeHeld + 15);
    assert(adcReads == adcBeforeHeld && doorSensorReads == 0);
    assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
    assert(g_lockCycleCount == 7 && !lockSwitchClosed);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);

    // Wake 4: the door-only EXT1 wake locks from the zeroed baseline and
    // charges a single lock cycle.
    const float restVolts = fixtureRestVolts();
    const float loadedCellVolts = restVolts / cellCount();
    const float expectedPct = battery::estimatePercent(
        activeProfile(), restVolts, loadedCellVolts, MAH_PER_LOCK_CYCLE,
        LOAD_CELL_MIN_V);
    assert(batteryLevel(expectedPct) == battery::Level::Ok);

    runWake();

    assert(g_bootCount == bootBeforeHeld + 4);
    assert(wakeTrace.chargeAtFirstAdc == 0.0f);
    assert(wakeTrace.chargeAtLoadedAdc == 0.0f);
    assert(wakeTrace.chargeAtRestAdc == MAH_PER_LOCK_CYCLE);
    assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 1);
    assert(lockSwitchClosed && g_lockCycleCount == 8);
    assert(g_consumedMah == MAH_PER_LOCK_CYCLE);
    assert(g_lastBatteryPct == expectedPct);
    assert(adcReads == adcBeforeHeld + 32);
    assert(ledBlinks == blinksBeforeHeld + 16);  // 15 reset blinks + 1 Ok blink.
    assert(!powered && !attached);
    assertNoNetworkCalls();

    // Wake 5: GPIO35 is still HIGH. The already-locked guard skips the servo
    // and leaves the charge and battery estimate at their values from Wake 4.
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
    runWake();
    assert(g_bootCount == bootBeforeHeld + 5);
    assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 0);
    assert(!railEnabledThisWake && wakeTrace.lockCommands.empty());
    assert(lockSwitchClosed && g_lockCycleCount == 8);
    assert(g_consumedMah == MAH_PER_LOCK_CYCLE && g_lastBatteryPct == expectedPct);
    assert(adcReads == adcBeforeHeld + 32 && ledBlinks == blinksBeforeHeld + 16);
    assertNoNetworkCalls();
  }
}

void testHeldLockButtonReleasedBeforeResetOnLaterWakeDoorClosed() {
  // Multi-wake held GPIO32 with door closed (GPIO35 HIGH) and unlocked
  // (GPIO36 HIGH): Wakes 1 and 2 hit the 10 s release-wait cap (reset, 0 mAh,
  // no lock attempt). On Wake 3, GPIO32 is released at 200 ms or 5001 ms,
  // before the first poll past 5000 ms. checkBatteryResetGesture() returns false
  // and setup() falls through to runLockSequence(), locking the door once and
  // charging MAH_PER_LOCK_CYCLE on the zeroed baseline.
  for (const uint32_t wake3ReleaseAfterMs : {200u, 5001u}) {
    for (const bool includeDoorWakeBit : {false, true}) {
      resetFixture();
      doorSensorLevel = HIGH;
      allowLockServo = true;
      lockSwitchCloses = true;
      lockSwitchClosed = false;
      batteryAdcMilliVolts = 2700;
      g_lockCycleCount = 7;
      g_consumedMah = activeProfile().capacityMah * 0.9f;
      runWake();
      assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
      assertNoNetworkCalls();

      const uint32_t holdStartMs = nowMs;
      const uint32_t bootBeforeHeld = g_bootCount;
      const int adcBeforeHeld = adcReads;
      const int blinksBeforeHeld = ledBlinks;
      lockButtonReleaseMs = holdStartMs + 2u * kHeldLockWakeMs +
                            kWakeStartupMs + wake3ReleaseAfterMs;

      modelDoorExt1Wake = includeDoorWakeBit;
      wakeCause = ESP_SLEEP_WAKEUP_EXT1;
      wakeExt1Status =
          includeDoorWakeBit ? (lockWakeBit | doorWakeBit) : lockWakeBit;
      runHeldLockButtonResetWake(true, kHeldResetGestureMs);
      runHeldLockButtonResetWake(true, kHeldResetGestureMs);
      assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
      assert(!lockSwitchClosed && g_lockCycleCount == 7);

      // Wake 3: still wakes via EXT1 from Wake 2's sleep, but GPIO32 releases
      // before the qualifying poll. checkBatteryResetGesture() returns false
      // and runLockSequence() executes with the door closed.
      assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 &&
             (wakeExt1Status & lockWakeBit) != 0);
      const float restVolts = fixtureRestVolts();
      const float loadedCellVolts = restVolts / cellCount();
      const float expectedPct = battery::estimatePercent(
          activeProfile(), restVolts, loadedCellVolts, MAH_PER_LOCK_CYCLE,
          LOAD_CELL_MIN_V);
      assert(batteryLevel(expectedPct) == battery::Level::Ok);

      runWake();

      assert(g_bootCount == bootBeforeHeld + 3);
      assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
      assert(wakeCause == (includeDoorWakeBit ? ESP_SLEEP_WAKEUP_EXT1 : 0));
      assert(wakeExt1Status == (includeDoorWakeBit ? doorWakeBit : 0));
      assert(lockSwitchClosed && g_lockCycleCount == 8);
      // If doorWakeBit was also latched, the PIN_DOOR_SENSOR branch runs a
      // second runLockSequence() that sees isLocked() == true and returns
      // immediately without re-attaching the servo or double-charging.
      assert(wakeTrace.doorSensorReads == (includeDoorWakeBit ? 2 : 1));
      assert(wakeTrace.lockAttachCount == 1);
      assert(!wakeTrace.lockCommands.empty() &&
             wakeTrace.lockCommands.front().angle == LOCK_SERVO_PARK_ANGLE &&
             wakeTrace.lockCommands.back().angle == LOCK_SERVO_PARK_ANGLE);
      assert(wakeTrace.chargeAtLoadedAdc == 0.0f);
      assert(wakeTrace.chargeAtRestAdc == MAH_PER_LOCK_CYCLE);
      assert(wakeTrace.chargeAtFirstLedBlink == MAH_PER_LOCK_CYCLE);
      assert(wakeTrace.cachedPctAtFirstLedBlink == expectedPct);
      assert(g_consumedMah == MAH_PER_LOCK_CYCLE);
      assert(g_lastBatteryPct == expectedPct);
      assert(adcReads == adcBeforeHeld + 32);
      assert(ledBlinks == blinksBeforeHeld + 11);  // 10 reset blinks + 1 Ok blink.
      assert(!powered && !attached);
      assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
      assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
      assert(timerWakeUs == TIMER_WAKEUP_US);
      assertNoNetworkCalls();
    }
  }
}

void testBatteryResetThenLightPress() {
  // Complements testBatteryResetDuringLightSequence(): when no prior light
  // press has flipped RTC state (g_lightNextUpper stays at its default upper),
  // a completed >5 s lock-button reset clears consumption to zero, and a later
  // light-button wake presses upper, lands MAH_PER_LIGHT_PUSH on the fresh
  // estimator, and returns to deep sleep.
  const struct {
    uint32_t releaseAfterMs;
    uint32_t sleepAfterMs;
  } holds[] = {
      {5021u, 5020u + 5u * 120u},  // Tightest poll past 5 s; released before flashes finish.
      {8000u, 8000u},              // Held past flashes into the release-wait loop.
  };
  for (const auto& hold : holds) {
    for (const int doorLevel : {LOW, HIGH}) {
      for (const bool upperAlreadyIn : {false, true}) {
        resetFixture();
        doorSensorLevel = doorLevel;
        rockerUpperIn = upperAlreadyIn;
        // Fresh 4x AA alkaline pack (1.65 V/cell -> 100% by voltage) so the
        // hybrid estimator is strictly charge-limited after the reset.
        batteryAdcMilliVolts = 3000;
        g_lockCycleCount = 7;
        g_consumedMah = activeProfile().capacityMah * 0.9f;
        runWake();
        assert(g_consumedMah == activeProfile().capacityMah * 0.9f);
        assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
        assert(ledBlinks == 3);
        assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
        assertNoNetworkCalls();

        // Wake 1: battery-reset gesture completes and restarts consumption at 0.
        const uint32_t bootAfterCold = g_bootCount;
        runBatteryResetWake(hold.releaseAfterMs, hold.sleepAfterMs);
        assert(g_bootCount == bootAfterCold + 1);
        assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assert(g_lightNextUpper);
        assert(battery::estimatePercent(activeProfile(), fixtureRestVolts(),
                                        -1.0f, g_consumedMah,
                                        LOAD_CELL_MIN_V) == 100.0f);

        // Wake 2: later light-button press defaults to upper, charges the
        // fresh estimator, skips ADC/LED/lock/Wi-Fi, and returns to deep sleep.
        startLightWake();
        runLightWake(true);
        assert(g_bootCount == bootAfterCold + 2);
        assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
        assert(g_lastBatteryPct == 100.0f);
        assert(!g_lightNextUpper);
        assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        const float pctAfterLight = battery::estimatePercent(
            activeProfile(), fixtureRestVolts(), -1.0f, g_consumedMah,
            LOAD_CELL_MIN_V);
        assert(pctAfterLight ==
               battery::percentFromConsumedMah(activeProfile(),
                                               MAH_PER_LIGHT_PUSH));
        assert(pctAfterLight < 100.0f &&
               batteryLevel(pctAfterLight) == battery::Level::Ok);
        assertNoNetworkCalls();

        // Wake 3: a subsequent open-door timer wake confirms the firmware's
        // own estimator integrates MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE
        // from the zeroed baseline (no stale pre-reset charge, no notify).
        doorSensorLevel = LOW;
        const float timerOnlyPct = battery::estimatePercent(
            activeProfile(), fixtureRestVolts(), -1.0f, MAH_PER_TIMER_WAKE,
            LOAD_CELL_MIN_V);
        runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
        assert(g_bootCount == bootAfterCold + 3);
        assert(g_consumedMah == MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE);
        assert(g_lastBatteryPct < timerOnlyPct && g_lastBatteryPct > 99.0f);
        assert(!g_lightNextUpper && g_lockCycleCount == 7);
        assertNoNetworkCalls();

        // Wake 4: second light press after reset presses lower and always
        // toggles the rocker, completing self-correction if upper was already in.
        startLightWake();
        runLightWake(false);
        assert(g_bootCount == bootAfterCold + 4);
        assert(!rockerUpperIn && rockerChanges == (upperAlreadyIn ? 1u : 2u));
        assert(g_lightNextUpper);
        assert(g_consumedMah ==
               MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assertNoNetworkCalls();
      }
    }
  }
}

void testTwoBatteryResetsThenLightPress() {
  // Two battery resets in a row, then a light press (#481, extending #371
  // reset -> light press and #465 reset -> timer wake -> light press). Runs in
  // both notification configurations (the compile-time define picks which):
  //   - Wake 1 (first reset) clears the Replace-level pre-reset charge to 0.0.
  //   - Wake 2 (open-door timer wake) accumulates MAH_PER_TIMER_WAKE so the
  //     second reset has real consumption to wipe.
  //   - Wake 3 (second reset) re-zeroes the estimator again, re-caches 100%,
  //     and leaves g_lightNextUpper at its upper default (no flip on reset).
  //   - Wake 4 (first press after the second reset) behaves as a first press:
  //     presses upper, lands only MAH_PER_LIGHT_PUSH on the zeroed
  //     accumulator (no timer or pre-reset charge), keeps the 100% cache.
  //   - Wake 5 (second press) alternates to lower, completing UC1
  //     self-correction if upper was already in.
  const struct {
    uint32_t releaseAfterMs;
    uint32_t sleepAfterMs;
  } holds[] = {
      {5021u, 5020u + 5u * 120u},  // Tightest poll past 5 s; released before flashes finish.
      {8000u, 8000u},              // Held past flashes into the release-wait loop.
  };
  for (const auto& hold : holds) {
    for (const int resetDoorLevel : {LOW, HIGH}) {
      for (const bool upperAlreadyIn : {false, true}) {
        resetFixture();
        doorSensorLevel = resetDoorLevel;
        rockerUpperIn = upperAlreadyIn;
        batteryAdcMilliVolts = 3000;  // Fresh pack: charge-limited estimate.
        g_lockCycleCount = 7;
        g_consumedMah = activeProfile().capacityMah * 0.9f;
        runWake();
        assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
        assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
        assertNoNetworkCalls();

        // Wake 1: first reset.
        const uint32_t bootAfterCold = g_bootCount;
        runBatteryResetWake(hold.releaseAfterMs, hold.sleepAfterMs);
        assert(g_bootCount == bootAfterCold + 1);
        assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
        assert(g_lightNextUpper && rockerUpperIn == upperAlreadyIn &&
               rockerChanges == 0);

        // Wake 2: timer wake puts fresh charge on the zeroed accumulator.
        doorSensorLevel = LOW;
        runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
        assert(g_bootCount == bootAfterCold + 2);
        assert(g_consumedMah == MAH_PER_TIMER_WAKE);
        assert(g_lastBatteryPct < 100.0f);
        assertNoNetworkCalls();

        // Wake 3: second reset re-zeroes the estimator and caches 100% again.
        doorSensorLevel = resetDoorLevel;
        runBatteryResetWake(hold.releaseAfterMs, hold.sleepAfterMs);
        assert(g_bootCount == bootAfterCold + 3);
        assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assert(g_consumedMah == 0.0f);  // Timer charge not kept.
        assert(g_lastBatteryPct == 100.0f);
        assert(g_lightNextUpper && rockerUpperIn == upperAlreadyIn &&
               rockerChanges == 0);
        assert(g_lockCycleCount == 7);
        assert(battery::estimatePercent(activeProfile(), fixtureRestVolts(),
                                        -1.0f, g_consumedMah,
                                        LOAD_CELL_MIN_V) == 100.0f);
        assertNoNetworkCalls();

        // Wake 4: first press after the second reset acts as a first press.
        startLightWake();
        runLightWake(true);
        assert(g_bootCount == bootAfterCold + 4);
        assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
        assert(g_lastBatteryPct == 100.0f);
        assert(!g_lightNextUpper);
        assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assertNoNetworkCalls();

        // Wake 5: second press alternates to lower.
        startLightWake();
        runLightWake(false);
        assert(g_bootCount == bootAfterCold + 5);
        assert(!rockerUpperIn && rockerChanges == (upperAlreadyIn ? 1u : 2u));
        assert(g_lightNextUpper);
        assert(g_consumedMah == 2.0f * MAH_PER_LIGHT_PUSH);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assertNoNetworkCalls();
      }
    }
  }
}

void testTimerWakeThenBatteryReset() {
  // Reverse-order counterpart of testBatteryResetThenLightPress() (#371):
  // a timer wake immediately followed by a battery-reset gesture in the same
  // session, with no light presses before or between:
  //   - Wake 1 (timer wake, open door) charges MAH_PER_TIMER_WAKE before ADC
  //     estimation, updates g_lastBatteryPct from the pre-reset + timer total,
  //     skips lock and light actuation, and preserves g_lightNextUpper (upper).
  //   - Wake 2 (battery-reset gesture, door open or closed) clears the entire
  //     pre-reset + timer total to 0.0 mAh and caches 100% before the 5 LED
  //     flashes, skips ADC/door/lock/Wi-Fi, and keeps g_lightNextUpper true.
  //   - Wake 3 (post-reset timer wake) integrates only MAH_PER_TIMER_WAKE from
  //     the zeroed accumulator (proving reset applied after Wake 1).
  //   - Wakes 4-5 (post-reset light presses) start on upper and self-correct
  //     on the lower stroke if upper was already pressed in.
  const struct {
    uint32_t releaseAfterMs;
    uint32_t sleepAfterMs;
  } holds[] = {
      {5021u, 5020u + 5u * 120u},  // Tightest poll past 5 s; released before flashes finish.
      {8000u, 8000u},              // Held past flashes into the release-wait loop.
  };
  for (const auto& hold : holds) {
    for (const int resetDoorLevel : {LOW, HIGH}) {
      for (const bool upperAlreadyIn : {false, true}) {
        resetFixture();
        doorSensorLevel = LOW;
        rockerUpperIn = upperAlreadyIn;
        // Fresh 4x AA alkaline pack (1.65 V/cell -> 100% by voltage) so the
        // hybrid estimator is strictly charge-limited before and after reset.
        batteryAdcMilliVolts = 3000;
        g_lockCycleCount = 7;
        const float chargeBefore = activeProfile().capacityMah / 4.0f;
        g_consumedMah = chargeBefore;
        runWake();
        const float bootPct = g_lastBatteryPct;
        assert(g_consumedMah == chargeBefore);
        assert(bootPct ==
               battery::percentFromConsumedMah(activeProfile(), chargeBefore));
        assert(batteryLevel(bootPct) == battery::Level::Ok);
        assert(ledBlinks == 1);
        assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
        assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
        assertNoNetworkCalls();

        // Wake 1: timer wake with door open and no prior presses.
        // MAH_PER_TIMER_WAKE lands before ADC estimation and before door check.
        const uint32_t bootAfterCold = g_bootCount;
        const float expectedChargeAfterTimer = chargeBefore + MAH_PER_TIMER_WAKE;
        const float expectedPctAfterTimer = battery::percentFromConsumedMah(
            activeProfile(), expectedChargeAfterTimer);
        assert(expectedPctAfterTimer < bootPct);
        runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
        assert(g_bootCount == bootAfterCold + 1);
        assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer);
        assert(wakeTrace.chargeAtDoorSensorRead == expectedChargeAfterTimer);
        assert(g_consumedMah == expectedChargeAfterTimer);
        assert(g_lastBatteryPct == expectedPctAfterTimer);
        assert(g_lightNextUpper && rockerUpperIn == upperAlreadyIn &&
               rockerChanges == 0);
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assertNoNetworkCalls();

        // Wake 2: immediate battery-reset gesture in the same session, with no
        // presses between. Clears both prior charge and Wake 1's timer charge.
        doorSensorLevel = resetDoorLevel;
        runBatteryResetWake(hold.releaseAfterMs, hold.sleepAfterMs);
        assert(g_bootCount == bootAfterCold + 2);
        assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
        assert(g_lightNextUpper && rockerUpperIn == upperAlreadyIn &&
               rockerChanges == 0);
        assert(g_lockCycleCount == 7);
        assert(battery::estimatePercent(activeProfile(), fixtureRestVolts(),
                                        -1.0f, g_consumedMah,
                                        LOAD_CELL_MIN_V) == 100.0f);

        // Wake 3: post-reset open-door timer wake confirms the estimator runs
        // from the zeroed baseline (no pre-reset charge, no Wake 1 charge).
        doorSensorLevel = LOW;
        const float expectedPostResetTimerPct = battery::percentFromConsumedMah(
            activeProfile(), MAH_PER_TIMER_WAKE);
        runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
        assert(g_bootCount == bootAfterCold + 3);
        assert(wakeTrace.chargeAtFirstAdc == MAH_PER_TIMER_WAKE);
        assert(g_consumedMah == MAH_PER_TIMER_WAKE);
        assert(g_lastBatteryPct == expectedPostResetTimerPct);
        assert(g_lastBatteryPct > expectedPctAfterTimer &&
               g_lastBatteryPct < 100.0f && g_lastBatteryPct > 99.0f);
        assert(g_lightNextUpper && rockerUpperIn == upperAlreadyIn &&
               rockerChanges == 0);
        assert(g_lockCycleCount == 7);
        assertNoNetworkCalls();

        // Wake 4: first post-reset light press defaults to upper, lands on top
        // of the post-reset accumulator, and skips ADC/LED/lock/Wi-Fi.
        startLightWake();
        runLightWake(true);
        assert(g_bootCount == bootAfterCold + 4);
        assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
        assert(!g_lightNextUpper);
        assert(g_consumedMah == MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH);
        assert(g_lastBatteryPct == expectedPostResetTimerPct);
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assertNoNetworkCalls();

        // Wake 5: second post-reset light press presses lower and always
        // toggles the rocker, completing self-correction if upper was already in.
        startLightWake();
        runLightWake(false);
        assert(g_bootCount == bootAfterCold + 5);
        assert(!rockerUpperIn && rockerChanges == (upperAlreadyIn ? 1u : 2u));
        assert(g_lightNextUpper);
        assert(g_consumedMah ==
               MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH + MAH_PER_LIGHT_PUSH);
        assert(g_lastBatteryPct == expectedPostResetTimerPct);
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assertNoNetworkCalls();
      }
    }
  }
}

void testTimerWakeWithHeldLockButtonLatchesBatteryReset() {
  // Lock-button counterpart to testTimerWakeWithHeldLightButton() (#389):
  // when GPIO32 (lock button) is already HIGH during a timer wake, setup()
  // does not check for a battery reset or read GPIO32 on Wake 1; it applies
  // MAH_PER_TIMER_WAKE before ADC estimation and sleeps with EXT1 armed on
  // GPIO32 | GPIO33 | GPIO35, immediately latching Wake 2 as a lock-button
  // EXT1 wake that performs the reset and wipes the timer charge to 0.0 mAh.
  resetFixture();
  assert(PIN_LOCK_BUTTON == 32 && PIN_DOOR_SENSOR == 35);
  assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
  batteryAdcMilliVolts = 3000;
  g_lockCycleCount = 7;
  const float chargeBefore = activeProfile().capacityMah / 4.0f;
  g_consumedMah = chargeBefore;
  runWake();
  const float bootPct = g_lastBatteryPct;
  const uint32_t bootAfterCold = g_bootCount;
  const uint32_t timeBeforeTimer = nowMs;
  const int adcAfterCold = adcReads;
  const int blinksAfterCold = ledBlinks;
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Hold GPIO32 continuously from before Wake 1 until 8000 ms into Wake 2's
  // button polling (after Wake 1's startup + 32 ms ADC and Wake 2's startup).
  const uint32_t wake1DurationMs = kWakeStartupMs + 32u;
  const uint32_t wake2GestureStartMs =
      timeBeforeTimer + wake1DurationMs + kWakeStartupMs;
  lockButtonReleaseMs = wake2GestureStartMs + 8000u;

  // Wake 1: timer wake runs completely without reading GPIO32, charges
  // MAH_PER_TIMER_WAKE before ADC, and latches lockWakeBit at sleep entry.
  runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok, lockWakeBit);
  assert(g_bootCount == bootAfterCold + 1);
  assert(nowMs == timeBeforeTimer + wake1DurationMs);
  assert(wakeTrace.chargeAtFirstAdc == chargeBefore + MAH_PER_TIMER_WAKE);
  assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE);
  assert(g_lastBatteryPct < bootPct);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lockWakeBit);
  assertNoNetworkCalls();

  // Wake 2: immediate EXT1 re-wake latched by Wake 1's enterDeepSleep() (no
  // synthetic wake injection). Runs checkBatteryResetGesture(), clears the
  // pre-reset + timer charge to 0.0 mAh, caches 100%, flashes 5 times, waits
  // for release, and sleeps cleanly without touching ADC, door, servo, or light.
  wakeDeadlineMs = wake2GestureStartMs + 8000u;
  runWake();
  assert(nowMs == wakeDeadlineMs);
  wakeDeadlineMs = 0;
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.lockButtonReads > 0 && wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.chargeAtFirstLedBlink == 0.0f);
  assert(wakeTrace.cachedPctAtFirstLedBlink == 100.0f);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(wakeTrace.chargeAtFirstAdc < 0.0f && adcReads == adcAfterCold + 16);
  assert(ledBlinks == blinksAfterCold + 5);
  assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0);
  assert(!railEnabledThisWake && commands.empty());
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 3: first post-reset light press defaults to upper and charges from 0.
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 3);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == 100.0f);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testBatteryResetThenTimerWakeThenLightPress() {
  // Three-wake sequence extending #371 (reset -> light press) and #401
  // (timer wake -> reset): a battery reset, then a timer wake, then a light
  // press in the same session (#465).
  //   - Wake 1 (battery-reset gesture, door open or closed): clears prior
  //     consumption to 0.0 mAh and caches 100% before the 5 LED flashes,
  //     skips ADC/door/lock/light/Wi-Fi, and preserves g_lightNextUpper,
  //     rocker state, and g_lockCycleCount.
  //   - Wake 2 (open-door timer wake): applies MAH_PER_TIMER_WAKE (0.3 mAh)
  //     before ADC sampling and estimation on the zeroed baseline, refreshes
  //     g_lastBatteryPct below 100% (Ok at fresh voltage, no Wi-Fi), checks
  //     the open door without actuating the lock servo, preserves light state,
  //     and returns to deep sleep.
  //   - Wake 3 (first light press after reset): presses the preserved pending
  //     side, keeps both g_consumedMah (MAH_PER_TIMER_WAKE) and
  //     g_lightNextUpper unchanged through attach, peak angle, detach, and
  //     rail power-off, then flips g_lightNextUpper and adds
  //     MAH_PER_LIGHT_PUSH (0.4 mAh) only after completion, keeps Wake 2's
  //     cached g_lastBatteryPct, skips ADC/door/lock/Wi-Fi, and sleeps.
  //   - Wake 4 (follow-up open-door timer wake): confirms firmware's own
  //     estimator integrates MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH +
  //     MAH_PER_TIMER_WAKE from the zeroed baseline.
  //   - Wake 5 (second post-reset light press): alternates cleanly to the
  //     opposite side (completing UC1 self-correction if upper was already in).

  // Part 1: no prior light presses (g_lightNextUpper stays at default upper),
  // across both reset hold durations, both door levels during reset, and both
  // initial physical rocker positions.
  const struct {
    uint32_t releaseAfterMs;
    uint32_t sleepAfterMs;
  } holds[] = {
      {5021u, 5020u + 5u * 120u},  // Tightest poll past 5 s; released before flashes finish.
      {8000u, 8000u},              // Held past flashes into the release-wait loop.
  };
  for (const auto& hold : holds) {
    for (const int resetDoorLevel : {LOW, HIGH}) {
      for (const bool upperAlreadyIn : {false, true}) {
        resetFixture();
        doorSensorLevel = resetDoorLevel;
        rockerUpperIn = upperAlreadyIn;
        // Fresh 4x AA alkaline pack (1.65 V/cell -> 100% by voltage) so the
        // hybrid estimator is strictly charge-limited before and after reset.
        batteryAdcMilliVolts = 3000;
        g_lockCycleCount = 7;
        const float preResetCharge = activeProfile().capacityMah * 0.9f;
        g_consumedMah = preResetCharge;
        runWake();
        assert(g_consumedMah == preResetCharge);
        assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
        assert(ledBlinks == 3);
        assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
        assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
        assertNoNetworkCalls();

        // Wake 1: battery-reset gesture clears pre-reset consumption to 0.0 mAh.
        const uint32_t bootAfterCold = g_bootCount;
        runBatteryResetWake(hold.releaseAfterMs, hold.sleepAfterMs);
        assert(g_bootCount == bootAfterCold + 1);
        assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
        assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
        assert(g_lightNextUpper && rockerUpperIn == upperAlreadyIn &&
               rockerChanges == 0);
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assert(battery::estimatePercent(activeProfile(), fixtureRestVolts(),
                                        -1.0f, g_consumedMah,
                                        LOAD_CELL_MIN_V) == 100.0f);

        // Wake 2: open-door timer wake applies MAH_PER_TIMER_WAKE before ADC
        // and updates g_lastBatteryPct from the zeroed baseline.
        doorSensorLevel = LOW;
        const float expectedPctAfterTimer = battery::percentFromConsumedMah(
            activeProfile(), MAH_PER_TIMER_WAKE);
        assert(expectedPctAfterTimer < 100.0f && expectedPctAfterTimer > 99.0f);
        runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
        assert(g_bootCount == bootAfterCold + 2);
        assert(wakeTrace.chargeAtFirstAdc == MAH_PER_TIMER_WAKE);
        assert(wakeTrace.chargeAtDoorSensorRead == MAH_PER_TIMER_WAKE);
        assert(wakeTrace.lightAttachCount == 0 && wakeTrace.lockAttachCount == 0);
        assert(g_consumedMah == MAH_PER_TIMER_WAKE);
        assert(g_lastBatteryPct == expectedPctAfterTimer);
        assert(g_lightNextUpper && rockerUpperIn == upperAlreadyIn &&
               rockerChanges == 0);
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assertNoNetworkCalls();

        // Wake 3: first light press after reset defaults to upper, leaves
        // charge and light state untouched until stroke completion, then flips
        // g_lightNextUpper and adds MAH_PER_LIGHT_PUSH on top of the timer charge.
        const float expectedChargeAfterPress =
            MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH;
        startLightWake();
        runLightWake(true);
        assert(g_bootCount == bootAfterCold + 3);
        assert(wakeTrace.chargeAtLightAttach == MAH_PER_TIMER_WAKE &&
               wakeTrace.nextUpperAtLightAttach == 1);
        assert(wakeTrace.chargeAtLightPeak == MAH_PER_TIMER_WAKE &&
               wakeTrace.nextUpperAtLightPeak == 1);
        assert(wakeTrace.chargeAtLightDetach == MAH_PER_TIMER_WAKE &&
               wakeTrace.nextUpperAtLightDetach == 1);
        assert(wakeTrace.chargeAtLightPowerOff == MAH_PER_TIMER_WAKE &&
               wakeTrace.nextUpperAtLightPowerOff == 1);
        assert(!g_lightNextUpper);
        assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
        assert(g_consumedMah == expectedChargeAfterPress);
        assert(g_lastBatteryPct == expectedPctAfterTimer);
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        const float pctAfterPressAccumulator = battery::estimatePercent(
            activeProfile(), fixtureRestVolts(), -1.0f, g_consumedMah,
            LOAD_CELL_MIN_V);
        assert(pctAfterPressAccumulator ==
               battery::percentFromConsumedMah(activeProfile(),
                                               expectedChargeAfterPress));
        assert(pctAfterPressAccumulator < expectedPctAfterTimer &&
               batteryLevel(pctAfterPressAccumulator) == battery::Level::Ok);
        assertNoNetworkCalls();

        // Wake 4: follow-up open-door timer wake confirms firmware's estimator
        // integrates timer + first press + timer from the zeroed baseline.
        const float expectedChargeAfterTimer2 =
            expectedChargeAfterPress + MAH_PER_TIMER_WAKE;
        const float expectedPctAfterTimer2 = battery::percentFromConsumedMah(
            activeProfile(), expectedChargeAfterTimer2);
        const float twoTimersOnlyPct = battery::percentFromConsumedMah(
            activeProfile(), 2.0f * MAH_PER_TIMER_WAKE);
        assert(expectedPctAfterTimer2 < twoTimersOnlyPct &&
               expectedPctAfterTimer2 < expectedPctAfterTimer &&
               expectedPctAfterTimer2 > 99.0f);
        runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
        assert(g_bootCount == bootAfterCold + 4);
        assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer2);
        assert(g_consumedMah == expectedChargeAfterTimer2);
        assert(g_lastBatteryPct == expectedPctAfterTimer2);
        assert(!g_lightNextUpper);
        assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assertNoNetworkCalls();

        // Wake 5: second post-reset light press runs lower and always toggles
        // the rocker, completing UC1 self-correction if upper was already in.
        startLightWake();
        runLightWake(false);
        assert(g_bootCount == bootAfterCold + 5);
        assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterTimer2 &&
               wakeTrace.nextUpperAtLightPowerOff == 0);
        assert(g_lightNextUpper);
        assert(!rockerUpperIn && rockerChanges == (upperAlreadyIn ? 1u : 2u));
        assert(g_consumedMah == expectedChargeAfterTimer2 + MAH_PER_LIGHT_PUSH);
        assert(g_lastBatteryPct == expectedPctAfterTimer2);
        assert(g_lockCycleCount == 7);
        assert(wakeCause == 0 && wakeExt1Status == 0);
        assertNoNetworkCalls();
      }
    }
  }

  // Part 2: prior light presses before reset leave either lower or upper
  // pending. Both Wake 1 (reset) and Wake 2 (timer wake) must preserve the
  // pending side so Wake 3 executes the exact pending side on the fresh
  // post-reset accumulator.
  for (const bool pendingUpper : {false, true}) {
    for (const int resetDoorLevel : {LOW, HIGH}) {
      resetFixture();
      doorSensorLevel = LOW;
      batteryAdcMilliVolts = 3000;
      g_lockCycleCount = 7;
      g_consumedMah = activeProfile().capacityMah * 0.9f;
      runWake();
      assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
      tapLightButton(true);  // Upper -> lower pending.
      if (pendingUpper) tapLightButton(true);  // Lower -> upper pending.

      const unsigned changesBeforeReset = rockerChanges;
      const uint32_t bootBeforeReset = g_bootCount;
      assert(g_lightNextUpper == pendingUpper && rockerUpperIn == !pendingUpper);

      // Wake 1: battery reset clears pre-reset + prior-tap charge to 0.0 mAh.
      doorSensorLevel = resetDoorLevel;
      runBatteryResetWake(8000, 8000);
      assert(g_bootCount == bootBeforeReset + 1);
      assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
      assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
      assert(g_lightNextUpper == pendingUpper &&
             rockerUpperIn == !pendingUpper &&
             rockerChanges == changesBeforeReset);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == 0 && wakeExt1Status == 0);

      // Wake 2: open-door timer wake adds MAH_PER_TIMER_WAKE and preserves
      // pendingUpper and rocker state.
      doorSensorLevel = LOW;
      const float expectedPctAfterTimer = battery::percentFromConsumedMah(
          activeProfile(), MAH_PER_TIMER_WAKE);
      runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
      assert(g_bootCount == bootBeforeReset + 2);
      assert(wakeTrace.chargeAtFirstAdc == MAH_PER_TIMER_WAKE);
      assert(g_consumedMah == MAH_PER_TIMER_WAKE);
      assert(g_lastBatteryPct == expectedPctAfterTimer);
      assert(g_lightNextUpper == pendingUpper &&
             rockerUpperIn == !pendingUpper &&
             rockerChanges == changesBeforeReset);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == 0 && wakeExt1Status == 0);
      assertNoNetworkCalls();

      // Wake 3: first light press after reset executes pendingUpper, toggles
      // the rocker, flips state and lands MAH_PER_LIGHT_PUSH after completion.
      const float expectedChargeAfterPress =
          MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH;
      startLightWake();
      runLightWake(pendingUpper);
      assert(g_bootCount == bootBeforeReset + 3);
      assert(wakeTrace.chargeAtLightAttach == MAH_PER_TIMER_WAKE &&
             wakeTrace.nextUpperAtLightAttach == (pendingUpper ? 1 : 0));
      assert(wakeTrace.chargeAtLightPeak == MAH_PER_TIMER_WAKE &&
             wakeTrace.nextUpperAtLightPeak == (pendingUpper ? 1 : 0));
      assert(wakeTrace.chargeAtLightDetach == MAH_PER_TIMER_WAKE &&
             wakeTrace.nextUpperAtLightDetach == (pendingUpper ? 1 : 0));
      assert(wakeTrace.chargeAtLightPowerOff == MAH_PER_TIMER_WAKE &&
             wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 1 : 0));
      assert(g_lightNextUpper == !pendingUpper);
      assert(rockerUpperIn == pendingUpper &&
             rockerChanges == changesBeforeReset + 1u);
      assert(g_consumedMah == expectedChargeAfterPress);
      assert(g_lastBatteryPct == expectedPctAfterTimer);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == 0 && wakeExt1Status == 0);
      assertNoNetworkCalls();

      // Wake 4: follow-up open-door timer wake confirms exact cumulative total.
      const float expectedChargeAfterTimer2 =
          expectedChargeAfterPress + MAH_PER_TIMER_WAKE;
      runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
      assert(g_bootCount == bootBeforeReset + 4);
      assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer2);
      assert(g_consumedMah == expectedChargeAfterTimer2);
      assert(g_lastBatteryPct < expectedPctAfterTimer &&
             g_lastBatteryPct > 99.0f);
      assert(g_lightNextUpper == !pendingUpper &&
             rockerUpperIn == pendingUpper &&
             rockerChanges == changesBeforeReset + 1u);
      assert(g_lockCycleCount == 7);
      assertNoNetworkCalls();
    }
  }
}

void testBatteryResetThenTimerWakeThenInterruptedLightPress() {
  // Companion to testBatteryResetThenTimerWakeThenLightPress() (#465): if the
  // first light press after a battery reset and timer wake is cut mid-stroke
  // (outbound or returning after peak angle), the reset accounting and timer
  // charge remain intact while neither the press charge nor the light-state
  // flip takes effect. A subsequent completed press retries the same pending
  // side, flips state and lands MAH_PER_LIGHT_PUSH only after completion.
  for (const CutAt interruption : {CutAt::Outbound, CutAt::Returning}) {
    for (const bool pendingUpper : {true, false}) {
      resetFixture();
      doorSensorLevel = LOW;
      batteryAdcMilliVolts = 3000;
      g_lockCycleCount = 7;
      g_consumedMah = activeProfile().capacityMah * 0.9f;
      runWake();
      if (!pendingUpper) tapLightButton(true);  // Leave lower pending.

      const uint32_t bootBeforeReset = g_bootCount;
      assert(g_lightNextUpper == pendingUpper);

      // Wake 1: battery reset clears pre-reset charge to 0.0 mAh.
      runBatteryResetWake(8000, 8000);
      assert(g_bootCount == bootBeforeReset + 1);
      assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
      assert(g_lightNextUpper == pendingUpper);

      // Wake 2: open-door timer wake charges MAH_PER_TIMER_WAKE and sleeps.
      runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
      const float pctAfterTimer = g_lastBatteryPct;
      assert(g_bootCount == bootBeforeReset + 2);
      assert(g_consumedMah == MAH_PER_TIMER_WAKE);
      assert(pctAfterTimer < 100.0f && pctAfterTimer > 99.0f);
      assert(g_lightNextUpper == pendingUpper);
      assertNoNetworkCalls();

      // Wake 3: first post-reset light press cut mid-stroke leaves pending
      // side, timer charge, and cached estimate unchanged.
      startLightWake();
      runLightWake(pendingUpper, interruption);
      assert(g_lightNextUpper == pendingUpper);
      assert(g_consumedMah == MAH_PER_TIMER_WAKE);
      assert(g_lastBatteryPct == pctAfterTimer);
      assertNoNetworkCalls();

      // Wake 4: retry completes the same pending side, flips state and adds
      // MAH_PER_LIGHT_PUSH only after completion, and sleeps cleanly.
      startLightWake();
      runLightWake(pendingUpper);
      assert(wakeTrace.chargeAtLightPowerOff == MAH_PER_TIMER_WAKE &&
             wakeTrace.nextUpperAtLightPowerOff == (pendingUpper ? 1 : 0));
      assert(g_lightNextUpper == !pendingUpper);
      assert(g_consumedMah == MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH);
      assert(g_lastBatteryPct == pctAfterTimer);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == 0 && wakeExt1Status == 0);
      assertNoNetworkCalls();

      // Wake 5: follow-up open-door timer wake sees exactly one press charge
      // between the two post-reset timer wakes.
      runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
      assert(wakeTrace.chargeAtFirstAdc ==
             MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE);
      assert(g_consumedMah ==
             MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE);
      assert(g_lastBatteryPct < pctAfterTimer && g_lastBatteryPct > 99.0f);
      assert(g_lightNextUpper == !pendingUpper && g_lockCycleCount == 7);
      assertNoNetworkCalls();
    }
  }
}

void testBatteryResetWithHeldLightButton() {
  // Pins current firmware behaviour when a battery-reset gesture (GPIO32 > 5 s)
  // is performed while the light button (GPIO33) is held HIGH (#425, following
  // #319/#389 and documented limitation #117). The door stays open, so
  // only the two button inputs can latch an EXT1 wake. A lock-only initial
  // latch represents GPIO33 going HIGH after the latch but before setup.
  //   - Wake 1 (reset wake): checkBatteryResetGesture() runs before EXT1
  //     dispatch (even if lightWakeBit is also set in ext1Status), clears
  //     g_consumedMah to 0.0 mAh and caches 100% before the 5 LED flashes,
  //     never reads GPIO33 or GPIO35, skips light/lock actuation and Wi-Fi,
  //     and preserves g_lightNextUpper, rocker state, and g_lockCycleCount.
  //     enterDeepSleep() still arms EXT1 ANY_HIGH on GPIO32 | GPIO33 | GPIO35,
  //     so a still-HIGH GPIO33 immediately latches a light-button re-wake.
  //   - Wake 2 (immediate latched EXT1 re-wake, no synthetic tap): runs
  //     pushLightSwitch() for the preserved pending side, adds
  //     MAH_PER_LIGHT_PUSH on top of the zeroed accumulator, keeps cached pct
  //     at 100%, and re-latches again while GPIO33 stays held (#117).
  //   - Wake 3 (second latched EXT1 re-wake, GPIO33 released before sleep):
  //     presses the opposite side, adds another MAH_PER_LIGHT_PUSH, and sleeps
  //     with no further re-wake latched.
  //   - Wake 4 (post-reset timer wake): integrates only the two held-button
  //     light presses plus MAH_PER_TIMER_WAKE from the zeroed baseline.
  for (const bool lastPressUpper : {false, true}) {
    for (const uint64_t initialWakeStatus :
         {lockWakeBit, lockWakeBit | lightWakeBit}) {
      resetFixture();
      modelDoorExt1Wake = true;
      assert(PIN_LOCK_BUTTON == 32 && PIN_LIGHT_BUTTON == 33 &&
             PIN_DOOR_SENSOR == 35);
      assert(digitalRead(PIN_LOCK_STATE) == HIGH);
      // Fresh 4x AA alkaline pack (1.65 V/cell -> 100% by voltage) so the
      // hybrid estimator is strictly charge-limited before and after reset.
      batteryAdcMilliVolts = 3000;
      g_lockCycleCount = 7;
      g_consumedMah = activeProfile().capacityMah * 0.9f;
      runWake();
      assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
      assert(ledBlinks == 3);
      assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
      if (lastPressUpper) tapLightButton(true);

      const bool nextUpperBefore = g_lightNextUpper;
      const bool rockerUpperBefore = rockerUpperIn;
      const unsigned rockerChangesBefore = rockerChanges;
      const uint32_t bootBeforeReset = g_bootCount;

      // Wake 1: battery-reset gesture completes while GPIO33 is held HIGH.
      lightButtonHeld = true;
      runBatteryResetWake(8000, 8000, initialWakeStatus);
      assert(g_bootCount == bootBeforeReset + 1);
      assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
      assert(isLightButtonHigh());
      assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
      assert(g_lightNextUpper == nextUpperBefore);
      assert(rockerUpperIn == rockerUpperBefore &&
             rockerChanges == rockerChangesBefore);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 &&
             wakeExt1Status == lightWakeBit);

      // Wake 2: immediate EXT1 re-wake latched by Wake 1's sleep entry
      // (no startLightWake). GPIO33 stays held, so Wake 2 latches Wake 3.
      runLightWake(nextUpperBefore);
      assert(g_bootCount == bootBeforeReset + 2);
      assert(rockerUpperIn == nextUpperBefore &&
             rockerChanges == rockerChangesBefore + 1u);
      assert(g_lightNextUpper == !nextUpperBefore);
      assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
      assert(g_lastBatteryPct == 100.0f);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 &&
             wakeExt1Status == lightWakeBit);
      assertNoNetworkCalls();

      // Wake 3: GPIO33 releases before sleep, so the opposite press completes
      // and enterDeepSleep() leaves no further re-wake latched.
      lightButtonHeld = false;
      runLightWake(!nextUpperBefore);
      const float chargeAfterHeldPresses = 2.0f * MAH_PER_LIGHT_PUSH;
      assert(g_bootCount == bootBeforeReset + 3);
      assert(rockerUpperIn == !nextUpperBefore &&
             rockerChanges == rockerChangesBefore + 2u);
      assert(g_lightNextUpper == nextUpperBefore);
      assert(g_consumedMah == chargeAfterHeldPresses);
      assert(g_lastBatteryPct == 100.0f);
      assert(g_lockCycleCount == 7);
      assert(wakeCause == 0 && wakeExt1Status == 0);
      assertNoNetworkCalls();

      // Wake 4: post-reset open-door timer wake confirms the estimator
      // integrates only the two held-button presses plus MAH_PER_TIMER_WAKE.
      const float expectedTotalCharge =
          chargeAfterHeldPresses + MAH_PER_TIMER_WAKE;
      const float expectedPostResetPct = battery::percentFromConsumedMah(
          activeProfile(), expectedTotalCharge);
      runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
      assert(g_bootCount == bootBeforeReset + 4);
      assert(wakeTrace.chargeAtFirstAdc == expectedTotalCharge);
      assert(g_consumedMah == expectedTotalCharge);
      assert(g_lastBatteryPct == expectedPostResetPct);
      assert(g_lastBatteryPct < 100.0f && g_lastBatteryPct > 99.0f);
      assert(g_lightNextUpper == nextUpperBefore);
      assert(rockerUpperIn == !nextUpperBefore &&
             rockerChanges == rockerChangesBefore + 2u);
      assert(g_lockCycleCount == 7);
      assertNoNetworkCalls();
    }
  }
}

void testBatteryResetWithLightButtonReleasedBeforeSleep() {
  // Contrast with testBatteryResetWithHeldLightButton(): GPIO33 is HIGH when
  // the reset wake starts (including when lightWakeBit is set in ext1Status),
  // then drops LOW before enterDeepSleep(). Because checkBatteryResetGesture()
  // sleeps immediately without reading GPIO33 or running EXT1 light dispatch,
  // neither a light press nor an immediate re-wake happens.
  for (const uint64_t initialWakeStatus :
       {lockWakeBit, lockWakeBit | lightWakeBit}) {
    resetFixture();
    modelDoorExt1Wake = true;
    assert(PIN_LOCK_BUTTON == 32 && PIN_LIGHT_BUTTON == 33 &&
           PIN_DOOR_SENSOR == 35);
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah * 0.9f;
    runWake();
    assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);

    lightButtonReleaseMs = nowMs + kWakeStartupMs + 1000u;
    assert(isLightButtonHigh());
    runBatteryResetWake(8000, 8000, initialWakeStatus);
    assert(!isLightButtonHigh());
    assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
    assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
    assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();
  }
}

void testBatteryResetReleaseCapWithHeldLightButton() {
  // When both GPIO32 (held past the 10 s release-wait cap) and GPIO33 remain
  // HIGH at enterDeepSleep(), sleep entry latches both bits. On the next wake
  // checkBatteryResetGesture() still takes priority over EXT1 light dispatch
  // while GPIO32 completes another reset; once GPIO32 is released before sleep,
  // GPIO33 alone stays latched and the following wake executes pushLightSwitch().
  resetFixture();
  modelDoorExt1Wake = true;
  assert(PIN_LOCK_BUTTON == 32 && PIN_LIGHT_BUTTON == 33);
  g_lockCycleCount = 7;
  g_consumedMah = activeProfile().capacityMah * 0.9f;
  runWake();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
  const uint32_t bootAfterCold = g_bootCount;
  const int adcAfterCold = adcReads;
  const int blinksAfterCold = ledBlinks;

  // Wake 1: GPIO32 stays held past the 10 s cap while GPIO33 is also HIGH.
  lightButtonHeld = true;
  runBatteryResetWake(kHeldResetGestureMs + kWakeStartupMs + 8000u,
                      kHeldResetGestureMs, lockWakeBit | lightWakeBit);
  assert(g_bootCount == bootAfterCold + 1);
  assert(digitalRead(PIN_LOCK_BUTTON) == HIGH && isLightButtonHigh());
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 &&
         wakeExt1Status == (lockWakeBit | lightWakeBit));

  // Wake 2: immediate latched re-wake with both bits set (no wake injection).
  // GPIO32 is released at 8000 ms into Wake 2's polling, so reset runs again
  // and sleeps before light dispatch, now latching only lightWakeBit.
  wakeDeadlineMs = nowMs + kWakeStartupMs + 8000u;
  runWake();
  assert(nowMs == wakeDeadlineMs);
  wakeDeadlineMs = 0;
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.lockButtonReads > 0 && wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.chargeAtFirstLedBlink == 0.0f);
  assert(wakeTrace.cachedPctAtFirstLedBlink == 100.0f);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(wakeTrace.chargeAtFirstAdc < 0.0f && adcReads == adcAfterCold);
  assert(ledBlinks == blinksAfterCold + 10);
  assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0);
  assert(!railEnabledThisWake && commands.empty());
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW && isLightButtonHigh());
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assertNoNetworkCalls();

  // Wake 3: immediate light re-wake once GPIO32 is clear; release GPIO33.
  lightButtonHeld = false;
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 3);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == 100.0f);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

// Drive the fixture from a cold boot into Low using only completed light
// presses. The crossing press still takes the light path alone: the sketch
// does not estimate or notify on a light wake, so the cached estimate stays
// the boot value and no Wi-Fi/HTTP call is expected.
void reachLowWithLightPresses() {
  resetFixture();
  runWake();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Ok);
  const float restVolts = fixtureRestVolts();
  unsigned presses = 0;
  float chargeBeforeCrossingPress = 0.0f;
  while (true) {
    const battery::Level level = batteryLevel(battery::estimatePercent(
        activeProfile(), restVolts, -1.0f, g_consumedMah, LOAD_CELL_MIN_V));
    if (level == battery::Level::Low) break;
    assert(level == battery::Level::Ok);
    chargeBeforeCrossingPress = g_consumedMah;
    startLightWake();
    runLightWake(presses % 2 == 0);
    ++presses;
  }
  // 0.4 mAh per press: the float accumulator crosses 40% on press 3000.
  assert(presses == 3000);
  assert(batteryLevel(battery::estimatePercent(
             activeProfile(), restVolts, -1.0f,
             chargeBeforeCrossingPress, LOAD_CELL_MIN_V)) ==
         battery::Level::Ok);
  assert(g_consumedMah == chargeBeforeCrossingPress + MAH_PER_LIGHT_PUSH);
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Ok);
  assertNoNetworkCalls();
}

#if LIGHT_FAULTS_NOTIFY_CONFIGURED
void expectNotification(battery::Level level, float pct, bool connects,
                        bool httpBeginOk, int postCode) {
  assert(level == battery::Level::Low || level == battery::Level::Replace);
  network = StubNetwork();
  network.expectCalls = true;
  network.connects = connects;
  network.httpBeginOk = httpBeginOk;
  network.postCode = postCode;
  network.expectedSsid = WIFI_SSID;
  network.expectedPassword = WIFI_PASSWORD;
  network.expectedUrl = NOTIFY_URL;
  network.expectedPayload =
      std::string("{\"device\":\"door-lock-switch\",\"battery_percent\":") +
      std::to_string(static_cast<int>(pct + 0.5f)) + ",\"level\":\"" +
      (level == battery::Level::Low ? "low" : "replace") + "\"}";
}

// Run a timer wake with the send-only notification stub configured.
// The firmware charges MAH_PER_NOTIFY whenever the Wi-Fi connection is
// established, even if HTTP begin or POST fails; a connection timeout returns
// before charging it. Both behaviors are pinned as current firmware limits.
void runTimerWakeWithNotification(battery::Level expectedLevel, bool connects,
                                  bool httpBeginOk, int postCode,
                                  uint64_t expectedWakeStatus = 0) {
  const float restVolts = fixtureRestVolts();
  const float expectedCharge = g_consumedMah + MAH_PER_TIMER_WAKE;
  const float expectedPct = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedCharge, LOAD_CELL_MIN_V);
  assert(batteryLevel(expectedPct) == expectedLevel);
  expectNotification(expectedLevel, expectedPct, connects, httpBeginOk, postCode);

  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const bool nextUpper = g_lightNextUpper;
  const bool rockerUpperBefore = rockerUpperIn;
  const unsigned rockerChangesBefore = rockerChanges;
  const uint32_t lockCyclesBefore = g_lockCycleCount;
  const uint32_t bootBefore = g_bootCount;
  const uint32_t timeBefore = nowMs;

  wakeCause = ESP_SLEEP_WAKEUP_TIMER;
  wakeExt1Status = 0;
  wakeDeadlineMs = timeBefore + WIFI_TIMEOUT_MS + 200u;
  runWake();  // Fails unless setup returns through enterDeepSleep().
  wakeDeadlineMs = 0;

  const float expectedChargeAfter =
      expectedCharge + (connects ? MAH_PER_NOTIFY : 0.0f);
  assert(g_bootCount == bootBefore + 1);
  assert(adcReads == adcBefore + 16 && ledBlinks == blinksBefore);
  assert(wakeTrace.chargeAtFirstAdc == expectedCharge);
  assert(wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.lockButtonReads == 0);
  assert(network.chargeAtWifiStart == expectedCharge);
  assert(network.cachedPctAtWifiStart == expectedPct);
  if (connects && httpBeginOk) {
    assert(network.chargeAtPost == expectedCharge);
    assert(network.cachedPctAtPost == expectedPct);
  }
  assert(wakeTrace.doorSensorReads == 1);
  assert(wakeTrace.chargeAtDoorSensorRead == expectedChargeAfter);
  assert(wakeTrace.cachedPctAtDoorSensorRead == expectedPct);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBefore + 16);
  assert(wakeTrace.wifiOffCallsAtDoorSensorRead == 1);
  assert(wakeTrace.lightAttachCount == 0);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty());
  assert(g_consumedMah == expectedChargeAfter);
  assert(g_lastBatteryPct == expectedPct);
  assert(batteryLevel(g_lastBatteryPct) == expectedLevel);
  assert(g_lightNextUpper == nextUpper && g_lockCycleCount == lockCyclesBefore);
  assert(rockerUpperIn == rockerUpperBefore &&
         rockerChanges == rockerChangesBefore);
  assert(!railEnabledThisWake && commands.empty());
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeExt1Status == expectedWakeStatus);
  assert(wakeCause == (expectedWakeStatus ? ESP_SLEEP_WAKEUP_EXT1 : 0));
  const uint32_t elapsed = nowMs - timeBefore;
  if (connects) {
    assert(elapsed < WIFI_TIMEOUT_MS);
    const float afterPct = battery::estimatePercent(
        activeProfile(), restVolts, -1.0f, g_consumedMah, LOAD_CELL_MIN_V);
    assert(afterPct < expectedPct);
    assert(afterPct == battery::estimatePercent(activeProfile(), restVolts,
                                                -1.0f, expectedChargeAfter,
                                                LOAD_CELL_MIN_V));
  } else {
    assert(elapsed >= WIFI_TIMEOUT_MS && elapsed < WIFI_TIMEOUT_MS + 200);
  }
}
#endif

void testBatteryResetWithHeldLightButtonThenPressAfterRelease() {
  // Pins a battery reset during a held light button followed by a fresh press
  // after release (#489, extending #425 reset-while-held and #457 held-button).
  // Runs in both notification configurations; the closing timer wake notifies
  // Low only in the configured build and makes no network calls otherwise.
  //   - Wake 1 (reset gesture, GPIO33 held): zeroes charge, caches 100%, skips
  //     light/lock/Wi-Fi, and latches an immediate light re-wake.
  //   - Wakes 2-3 (documented held-button limitation, #117, asserted as-is):
  //     the held button re-wakes the device, pressing both sides once each on
  //     top of the zeroed accumulator; GPIO33 releases before Wake 3 sleeps.
  //   - Wake 4 (first press after release): a fresh press, not a continuation
  //     of the held wakes. It flips the next side, adds MAH_PER_LIGHT_PUSH, and
  //     leaves no re-wake latched.
  //   - Wake 5 (open-door timer wake): integrates 3 presses + timer from zero.
  for (const bool lastPressUpper : {false, true}) {
    resetFixture();
    modelDoorExt1Wake = true;
    batteryAdcMilliVolts = 2240;  // Rest voltage alone gives Low.
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah * 0.9f;
    runWake();
    assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
    assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
    if (lastPressUpper) tapLightButton(true);

    const bool nextUpper = g_lightNextUpper;
    const unsigned changesBefore = rockerChanges;
    const uint32_t bootBefore = g_bootCount;

    // Wake 1: reset gesture completes while GPIO33 is held HIGH.
    lightButtonHeld = true;
    runBatteryResetWake(8000, 8000, lockWakeBit);
    assert(g_bootCount == bootBefore + 1);
    assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
    assert(g_lightNextUpper == nextUpper && rockerChanges == changesBefore);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);

    // Wake 2: held-button re-wake presses the preserved pending side and
    // re-latches while GPIO33 stays held.
    runLightWake(nextUpper);
    assert(g_bootCount == bootBefore + 2);
    assert(rockerUpperIn == nextUpper && g_lightNextUpper == !nextUpper);
    assert(g_consumedMah == MAH_PER_LIGHT_PUSH && g_lastBatteryPct == 100.0f);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
    assertNoNetworkCalls();

    // Wake 3: GPIO33 releases before sleep; opposite side pressed, no re-wake.
    lightButtonHeld = false;
    runLightWake(!nextUpper);
    assert(g_bootCount == bootBefore + 3);
    assert(rockerUpperIn == !nextUpper && g_lightNextUpper == nextUpper);
    assert(g_consumedMah == 2.0f * MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == 100.0f);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 4: first press after release is a fresh toggle with its own charge.
    tapLightButton(true);
    const float chargeAfterPresses = 3.0f * MAH_PER_LIGHT_PUSH;
    assert(g_bootCount == bootBefore + 4);
    assert(rockerUpperIn == nextUpper && g_lightNextUpper == !nextUpper);
    assert(rockerChanges == changesBefore + 3u);
    assert(g_consumedMah == chargeAfterPresses);
    assert(g_lastBatteryPct == 100.0f && g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

#ifdef LIGHT_FAULTS_REGRESSION_489
    // Deliberate regression: pretend the reset accounting was lost.
    g_consumedMah += activeProfile().capacityMah * 0.9f;
#endif

    // Wake 5: open-door timer wake sees only the post-reset charge.
    const float expectedCharge = chargeAfterPresses + MAH_PER_TIMER_WAKE;
    assert(g_consumedMah == chargeAfterPresses);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
    const float expectedPct = battery::estimatePercent(
        activeProfile(), fixtureRestVolts(), -1.0f, expectedCharge,
        LOAD_CELL_MIN_V);
    assert(batteryLevel(expectedPct) == battery::Level::Low);
    expectNotification(battery::Level::Low, expectedPct, true, true, 200);
    wakeCause = ESP_SLEEP_WAKEUP_TIMER;
    wakeExt1Status = 0;
    wakeDeadlineMs = nowMs + WIFI_TIMEOUT_MS + 200u;
    runWake();
    wakeDeadlineMs = 0;
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1 && network.postCalls == 1);
    assert(network.chargeAtPost == expectedCharge);
    assert(g_consumedMah == expectedCharge + MAH_PER_NOTIFY);
    assert(g_lastBatteryPct == expectedPct);
#else
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Low);
    assert(g_consumedMah == expectedCharge);
    assertNoNetworkCalls();
#endif
    assert(g_bootCount == bootBefore + 5);
    assert(wakeTrace.chargeAtFirstAdc == expectedCharge);
    assert(g_lightNextUpper == !nextUpper && rockerUpperIn == nextUpper);
    assert(rockerChanges == changesBefore + 3u && g_lockCycleCount == 7);
  }
}

void assertNextLightPressStillWorks() {
  network = StubNetwork();  // Unexpected network calls would assert.
  const bool nextUpper = g_lightNextUpper;
  const unsigned changesBefore = rockerChanges;
  startLightWake();
  runLightWake(nextUpper);
  assert(rockerChanges == changesBefore + 1);
  assertNoNetworkCalls();
}

// Combined EXT1 wake: pushLightSwitch() runs first and crosses the estimator
// from levelBefore into targetLevel (Ok -> Low at 1199.875 mAh for #449, or
// Low -> Replace at 1699.875 mAh for #347), then runLockSequence() runs in the
// same wake (triggered by either PIN_DOOR_SENSOR or a short PIN_LOCK_BUTTON
// press) and performs the battery estimate, LED indication, and notification
// attempt.
void runLightCrossesSameWake(float chargeBefore, battery::Level levelBefore,
                             battery::Level targetLevel, uint64_t secondWakeBit,
                             bool lockCloses, bool connects, bool httpBeginOk,
                             int postCode) {
  assert(secondWakeBit == doorWakeBit || secondWakeBit == lockWakeBit);
  assert((levelBefore == battery::Level::Ok &&
          targetLevel == battery::Level::Low) ||
         (levelBefore == battery::Level::Low &&
          targetLevel == battery::Level::Replace));
  const int initialBlinks = (levelBefore == battery::Level::Ok) ? 1 : 2;
  const int expectedBlinks = (targetLevel == battery::Level::Low) ? 2 : 3;

  resetFixture();
  doorSensorLevel = HIGH;
  allowLockServo = true;
  lockSwitchCloses = lockCloses;
  g_lockCycleCount = 7;

  // Seed just below the threshold (1200 mAh for 40% Low, 1700 mAh for 15%
  // Replace) so MAH_PER_LIGHT_PUSH alone crosses from levelBefore into
  // targetLevel at the steady rest voltage.
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore);
  assert(g_lastBatteryPct == pctBefore &&
         batteryLevel(pctBefore) == levelBefore);
  assert(ledBlinks == initialBlinks);
  assertNoNetworkCalls();

  // Verify the light press alone crosses into targetLevel before any lock
  // charge.
  const float chargeAfterLight = chargeBefore + MAH_PER_LIGHT_PUSH;
  const float pctAfterLight = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAfterLight, LOAD_CELL_MIN_V);
  assert(pctAfterLight < pctBefore &&
         batteryLevel(pctAfterLight) == targetLevel);

  // If the lock switch closes, MAH_PER_LOCK_CYCLE is charged before estimating;
  // otherwise runLockSequence() skips the lock charge and still estimates.
  const float chargeBeforeEstimate =
      chargeAfterLight + (lockCloses ? MAH_PER_LOCK_CYCLE : 0.0f);
  const float loadedCellVolts = restVolts / cellCount();
  assert(loadedCellVolts >= LOAD_CELL_MIN_V);
  const float expectedPct = battery::estimatePercent(
      activeProfile(), restVolts, loadedCellVolts, chargeBeforeEstimate,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(expectedPct) == targetLevel);
  assert(lockCloses ? expectedPct < pctAfterLight : expectedPct == pctAfterLight);

#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  expectNotification(targetLevel, expectedPct, connects, httpBeginOk, postCode);
#else
  assert(!connects && !httpBeginOk && postCode == 0);
#endif

  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const uint32_t lockCyclesBefore = g_lockCycleCount;
  const uint32_t bootBefore = g_bootCount;
  const uint32_t timeBefore = nowMs;
  if (secondWakeBit == lockWakeBit) {
    // Short press returns false from checkBatteryResetGesture() without reset.
    lockButtonReleaseMs = nowMs + kWakeStartupMs + 200u;
  }

  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = lightWakeBit | secondWakeBit;
  runWake();

  // Light press ran first, without ADC/LED/cache/Wi-Fi, and applied
  // MAH_PER_LIGHT_PUSH only after the stroke completed and rail power turned
  // off; then the lock sequence ran in the same wake.
  assert(g_bootCount == bootBefore + 1);
  assert(wakeTrace.lightAttachCount == 1);
  assert(wakeTrace.chargeAtLightAttach == chargeBefore &&
         wakeTrace.nextUpperAtLightAttach == 1);
  assert(wakeTrace.chargeAtLightPeak == chargeBefore &&
         wakeTrace.nextUpperAtLightPeak == 1);
  assert(wakeTrace.chargeAtLightDetach == chargeBefore &&
         wakeTrace.nextUpperAtLightDetach == 1);
  assert(wakeTrace.chargeAtLightPowerOff == chargeBefore &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assertCompletedMotion(true);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(wakeTrace.lightButtonReads == 0);
  assert(secondWakeBit == lockWakeBit ? wakeTrace.lockButtonReads > 0
                                      : wakeTrace.lockButtonReads == 0);
  assert(wakeTrace.doorSensorReads == 1);
  assert(wakeTrace.chargeAtDoorSensorRead == chargeAfterLight);
  assert(wakeTrace.cachedPctAtDoorSensorRead == pctBefore);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBefore);
  assert(wakeTrace.wifiOffCallsAtDoorSensorRead == 0);
  assert(wakeTrace.lockAttachCount == 1);
  assert(!wakeTrace.lockCommands.empty() &&
         wakeTrace.lockCommands.front().angle == LOCK_SERVO_PARK_ANGLE &&
         wakeTrace.lockCommands.back().angle == LOCK_SERVO_PARK_ANGLE);
  assert(commands.back().atMs < wakeTrace.lockCommands.front().atMs);
  assert(lockSwitchClosed == lockCloses);
  assert(g_lockCycleCount == lockCyclesBefore + (lockCloses ? 1u : 0u));

  // Charge ordering:
  // 1) pushLightSwitch() adds MAH_PER_LIGHT_PUSH without reading ADC/LED/cache.
  assert(wakeTrace.chargeAtLockAttach == chargeAfterLight);
  assert(wakeTrace.cachedPctAtLockAttach == pctBefore);
  assert(wakeTrace.adcReadsAtLockAttach == adcBefore);
  assert(wakeTrace.ledBlinksAtLockAttach == blinksBefore);
  // 2) Mid-sweep loaded ADC sample happens after MAH_PER_LIGHT_PUSH and before
  //    MAH_PER_LOCK_CYCLE.
  assert(wakeTrace.chargeAtFirstAdc == chargeAfterLight);
  assert(wakeTrace.chargeAtLoadedAdc == chargeAfterLight);
  // 3) Post-lock rest ADC sample happens after MAH_PER_LOCK_CYCLE (if reached)
  //    and before MAH_PER_NOTIFY.
  assert(wakeTrace.chargeAtRestAdc == chargeBeforeEstimate);
  assert(adcReads == adcBefore + 32);
  // 4) indicateBattery(targetLevel) runs after estimateBatteryPercent() and
  //    before notifyBatteryIfNeeded(), blinking 2 times for Low or 3 for
  //    Replace.
  assert(wakeTrace.chargeAtFirstLedBlink == chargeBeforeEstimate);
  assert(wakeTrace.cachedPctAtFirstLedBlink == expectedPct);
  assert(ledBlinks == blinksBefore + expectedBlinks);

  // 5) Final classification, cache and notification charge.
  const bool chargedNotify = LIGHT_FAULTS_NOTIFY_CONFIGURED && connects;
  const float expectedFinalCharge =
      chargeBeforeEstimate + (chargedNotify ? MAH_PER_NOTIFY : 0.0f);
  assert(g_consumedMah == expectedFinalCharge);
  assert(g_lastBatteryPct == expectedPct);
  assert(batteryLevel(g_lastBatteryPct) == targetLevel);
  assert(!powered && !attached);
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  if (chargedNotify) {
    assert(nowMs - timeBefore < WIFI_TIMEOUT_MS);
    const float pctAfterNotify = battery::estimatePercent(
        activeProfile(), restVolts, -1.0f, g_consumedMah, LOAD_CELL_MIN_V);
    assert(pctAfterNotify < expectedPct &&
           batteryLevel(pctAfterNotify) == targetLevel);
  }
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(network.chargeAtWifiStart == chargeBeforeEstimate);
  assert(network.cachedPctAtWifiStart == expectedPct);
  assert(network.ledBlinksAtWifiStart == blinksBefore + expectedBlinks);
  if (connects && httpBeginOk) {
    assert(network.chargeAtPost == chargeBeforeEstimate);
    assert(network.cachedPctAtPost == expectedPct);
  } else if (!connects) {
    assert(nowMs - timeBefore >= WIFI_TIMEOUT_MS);
  }
#else
  assertNoNetworkCalls();
#endif
}

void runLightCrossesIntoLowSameWake(uint64_t secondWakeBit, bool lockCloses,
                                    bool connects, bool httpBeginOk,
                                    int postCode) {
  runLightCrossesSameWake(1199.875f, battery::Level::Ok, battery::Level::Low,
                          secondWakeBit, lockCloses, connects, httpBeginOk,
                          postCode);
}

void runLightCrossesIntoReplaceSameWake(uint64_t secondWakeBit, bool lockCloses,
                                        bool connects, bool httpBeginOk,
                                        int postCode) {
  runLightCrossesSameWake(1699.875f, battery::Level::Low,
                          battery::Level::Replace, secondWakeBit, lockCloses,
                          connects, httpBeginOk, postCode);
}

// Run the door-sensor EXT1 wake that enterDeepSleep() latched when GPIO35 rose
// HIGH during a preceding light press. Pins the exact lock-sequence timing,
// charge ordering, ADC sampling, LED indication, and notification behaviour.
void runLatchedDoorLockWake(bool lockCloses, battery::Level expectedLevel,
                            bool connects, bool httpBeginOk, int postCode) {
  assert(PIN_DOOR_SENSOR == 35 && doorSensorLevel == HIGH);
  assert(!lockSwitchClosed);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);

  const float chargeBefore = g_consumedMah;
  const float pctBefore = g_lastBatteryPct;
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const uint32_t lockCyclesBefore = g_lockCycleCount;
  const uint32_t bootBefore = g_bootCount;
  const bool nextUpperBefore = g_lightNextUpper;
  const bool rockerUpperBefore = rockerUpperIn;
  const unsigned rockerChangesBefore = rockerChanges;
  const uint32_t wakeStartMs = nowMs;

  const float chargeBeforeEstimate =
      chargeBefore + (lockCloses ? MAH_PER_LOCK_CYCLE : 0.0f);
  const float restVolts = fixtureRestVolts();
  const float loadedCellVolts = restVolts / cellCount();
  assert(loadedCellVolts >= LOAD_CELL_MIN_V);
  const float expectedPct = battery::estimatePercent(
      activeProfile(), restVolts, loadedCellVolts, chargeBeforeEstimate,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(expectedPct) == expectedLevel);
  const int expectedBlinks = (expectedLevel == battery::Level::Ok) ? 1
                             : (expectedLevel == battery::Level::Low) ? 2
                                                                      : 3;
  const bool expectNotifyAttempt =
      LIGHT_FAULTS_NOTIFY_CONFIGURED && expectedLevel != battery::Level::Ok;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  if (expectNotifyAttempt) {
    expectNotification(expectedLevel, expectedPct, connects, httpBeginOk,
                       postCode);
  } else {
    assert(!connects && !httpBeginOk && postCode == 0);
  }
#else
  assert(!connects && !httpBeginOk && postCode == 0);
#endif

  allowLockServo = true;
  lockSwitchCloses = lockCloses;
  const uint32_t lockSweepMs =
      static_cast<uint32_t>(LOCK_SERVO_LOCK_ANGLE - LOCK_SERVO_PARK_ANGLE + 1) *
      LOCK_SWEEP_STEP_MS;
  const uint32_t baseWakeMs =
      kWakeStartupMs + 500u + 30u + 200u + lockSweepMs + 32u +
      (lockCloses ? 0u : 500u) + lockSweepMs + 100u + 32u +
      static_cast<uint32_t>(expectedBlinks) * 240u;
  wakeDeadlineMs =
      wakeStartMs + baseWakeMs +
      (expectNotifyAttempt && !connects ? WIFI_TIMEOUT_MS + 200u : 0u);
  runWake();
  if (!expectNotifyAttempt || connects) {
    assert(nowMs == wakeStartMs + baseWakeMs);
  }
  wakeDeadlineMs = 0;

  assert(g_bootCount == bootBefore + 1);
  assert(commands.empty());
  assert(g_lightNextUpper == nextUpperBefore);
  assert(rockerUpperIn == rockerUpperBefore &&
         rockerChanges == rockerChangesBefore);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(wakeTrace.doorSensorReads == 1);
  assert(wakeTrace.chargeAtDoorSensorRead == chargeBefore);
  assert(wakeTrace.cachedPctAtDoorSensorRead == pctBefore);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBefore);
  assert(wakeTrace.lockAttachCount == 1);
  assert(wakeTrace.chargeAtLockAttach == chargeBefore);
  assert(wakeTrace.cachedPctAtLockAttach == pctBefore);
  assert(wakeTrace.adcReadsAtLockAttach == adcBefore);
  assert(wakeTrace.ledBlinksAtLockAttach == blinksBefore);
  assert(!wakeTrace.lockCommands.empty() &&
         wakeTrace.lockCommands.front().angle == LOCK_SERVO_PARK_ANGLE &&
         wakeTrace.lockCommands.back().angle == LOCK_SERVO_PARK_ANGLE);
  assert(wakeTrace.lockCommands.front().atMs >=
         wakeStartMs + kWakeStartupMs + 500u + 30u);
  // Estimator charge order within Wake 2:
  // 1) Mid-sweep loaded ADC sees Wake 1's light charge before MAH_PER_LOCK_CYCLE.
  assert(wakeTrace.chargeAtLoadedAdc == chargeBefore);
  // 2) Post-lock rest ADC sees MAH_PER_LOCK_CYCLE (only if switch closed)
  //    before estimateBatteryPercent(), LED indication, and notification.
  assert(wakeTrace.chargeAtRestAdc == chargeBeforeEstimate);
  assert(adcReads == adcBefore + 32);
  assert(wakeTrace.chargeAtFirstLedBlink == chargeBeforeEstimate);
  assert(wakeTrace.cachedPctAtFirstLedBlink == expectedPct);
  assert(ledBlinks == blinksBefore + expectedBlinks);
  assert(lockSwitchClosed == lockCloses);
  assert(g_lockCycleCount == lockCyclesBefore + (lockCloses ? 1u : 0u));

  const bool chargedNotify = expectNotifyAttempt && connects;
  const float expectedFinalCharge =
      chargeBeforeEstimate + (chargedNotify ? MAH_PER_NOTIFY : 0.0f);
  assert(g_consumedMah == expectedFinalCharge);
  assert(g_lastBatteryPct == expectedPct);
  assert(batteryLevel(g_lastBatteryPct) == expectedLevel);
  assert(!powered && !attached);
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);

#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  if (expectNotifyAttempt) {
    assert(network.chargeAtWifiStart == chargeBeforeEstimate);
    assert(network.cachedPctAtWifiStart == expectedPct);
    assert(network.ledBlinksAtWifiStart == blinksBefore + expectedBlinks);
    if (connects && httpBeginOk) {
      assert(network.chargeAtPost == chargeBeforeEstimate);
      assert(network.cachedPctAtPost == expectedPct);
    } else if (!connects) {
      assert(nowMs - wakeStartMs >= baseWakeMs + WIFI_TIMEOUT_MS);
    }
  } else {
    assertNoNetworkCalls();
  }
#else
  assertNoNetworkCalls();
#endif
}

// Builds on #231 (door-open light wake) and #449 (light press crossing into
// Low) for a light press whose own MAH_PER_LIGHT_PUSH carries the estimator
// from Ok into Low while GPIO35 (door sensor) stays open (LOW) for the whole
// wake:
//   - Wake 1 (light-button-only EXT1 wake): the press runs exactly once, the
//     lock path stays skipped (no door read, no lock servo attach, lock
//     switch/cycle count untouched), and nothing is estimated, blinked, or
//     notified even though the true estimate is now Low; the cached Ok
//     estimate is preserved and MAH_PER_LIGHT_PUSH lands after the stroke.
//   - Wake 2, door stays open (afterDoorCloses == false): the timer wake
//     charges MAH_PER_TIMER_WAKE on top of the press charge before the first
//     ADC read, caches the Low estimate, and (configured) POSTs that estimate
//     before MAH_PER_NOTIFY is charged. The timer wake never blinks the LED.
//   - Wake 2, door closes (afterDoorCloses == true): the door-sensor EXT1 wake
//     runs the lock sequence; the loaded ADC sees only the press charge,
//     MAH_PER_LOCK_CYCLE (if the switch closes) lands before the rest ADC,
//     two Low blinks, and the (configured) notification.
void testLightPressCrossesIntoLowDoorOpen(bool afterDoorCloses, bool lockCloses,
                                          bool connects, bool httpBeginOk,
                                          int postCode) {
  const float chargeBefore = 1199.875f;
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && doorSensorLevel == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = g_lastBatteryPct;
  assert(batteryLevel(pctBefore) == battery::Level::Ok);
  assert(ledBlinks == 1);
  assertNoNetworkCalls();

  const float chargeAfterLight = chargeBefore + MAH_PER_LIGHT_PUSH;
  const float pctAfterLight = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAfterLight, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterLight) == battery::Level::Low);
  assert(batteryLevel(battery::estimatePercent(
             activeProfile(), restVolts, -1.0f, chargeBefore,
             LOAD_CELL_MIN_V)) == battery::Level::Ok);

  // Wake 1: light-only EXT1 wake with the door open; the lock path must not run.
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const uint32_t bootBefore = g_bootCount;
  const unsigned changesBefore = rockerChanges;
  allowLockServo = false;  // The servo stub rejects any lock attach.
  startLightWake();
  assert(wakeExt1Status == lightWakeBit);
  runLightWake(true);
  assert(g_bootCount == bootBefore + 1);
  assert(wakeTrace.lightAttachCount == 1);
  assert(rockerUpperIn && rockerChanges == changesBefore + 1u);
  assert(!g_lightNextUpper);
  assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0 &&
         wakeTrace.lockCommands.empty());
  assert(doorSensorLevel == LOW && !lockSwitchClosed && g_lockCycleCount == 7);
  assert(adcReads == adcBefore && ledBlinks == blinksBefore);
  assert(wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(g_consumedMah == chargeAfterLight);
  assert(g_lastBatteryPct == pctBefore &&
         batteryLevel(g_lastBatteryPct) == battery::Level::Ok);
  // The door stays open, so sleep entry latches no immediate re-wake.
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  if (!afterDoorCloses) {
    // Wake 2: timer wake with the door still open surfaces the Low crossing.
    assert(lockCloses);  // No lock attempt happens; callers pass true once.
    const float chargeAfterTimer = chargeAfterLight + MAH_PER_TIMER_WAKE;
    const int blinksBeforeTimer = ledBlinks;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
    runTimerWakeWithNotification(battery::Level::Low, connects, httpBeginOk,
                                 postCode);
    assert(network.chargeAtWifiStart == chargeAfterTimer);
    assert(g_consumedMah ==
           chargeAfterTimer + (connects ? MAH_PER_NOTIFY : 0.0f));
#else
    assert(!connects && !httpBeginOk && postCode == 0);
    runBatteryTimerWake(restVolts, battery::Level::Low);
    assert(g_consumedMah == chargeAfterTimer);
    assertNoNetworkCalls();
#endif
    assert(wakeTrace.chargeAtFirstAdc == chargeAfterTimer);
    assert(ledBlinks == blinksBeforeTimer);
    assert(g_lastBatteryPct < pctBefore);
    assert(g_lockCycleCount == 7 && !lockSwitchClosed);
  } else {
    // Wake 2: the door closes; the door-sensor wake locks and indicates Low.
    modelDoorExt1Wake = true;  // Still-HIGH GPIO35 re-latches at sleep entry.
    doorSensorLevel = HIGH;
    wakeCause = ESP_SLEEP_WAKEUP_EXT1;
    wakeExt1Status = doorWakeBit;
    runLatchedDoorLockWake(lockCloses, battery::Level::Low, connects,
                           httpBeginOk, postCode);
    assert(ledBlinks == blinksBefore + 2);
    assert(g_lockCycleCount == (lockCloses ? 8u : 7u));
  }

  // The next press still alternates cleanly with no unexpected network calls.
  allowLockServo = false;
  doorSensorLevel = afterDoorCloses ? HIGH : LOW;
  assertNextLightPressStillWorks();
}

void testLightPressCrossesIntoLowDoorOpen() {
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testLightPressCrossesIntoLowDoorOpen(false, true, true, true, 200);
  testLightPressCrossesIntoLowDoorOpen(false, true, true, true, 500);
  testLightPressCrossesIntoLowDoorOpen(false, true, true, false, 0);
  testLightPressCrossesIntoLowDoorOpen(false, true, false, false, 0);
  for (const bool lockCloses : {true, false}) {
    testLightPressCrossesIntoLowDoorOpen(true, lockCloses, true, true, 200);
    testLightPressCrossesIntoLowDoorOpen(true, lockCloses, true, true, 500);
    testLightPressCrossesIntoLowDoorOpen(true, lockCloses, true, false, 0);
    testLightPressCrossesIntoLowDoorOpen(true, lockCloses, false, false, 0);
  }
#else
  testLightPressCrossesIntoLowDoorOpen(false, true, false, false, 0);
  for (const bool lockCloses : {true, false}) {
    testLightPressCrossesIntoLowDoorOpen(true, lockCloses, false, false, 0);
  }
#endif
}

void testLightPressDoorClosesMidStroke() {
  // Builds on #231/#289 for a light press that starts while GPIO35 (door
  // sensor) reads open (LOW) and the door closes (GPIO35 rises HIGH) during
  // the press stroke (outbound sweep, peak hold, or return sweep):
  //   - Wake 1 (light-button EXT1 wake): setup() never reads GPIO35, completes
  //     the full light press stroke and alternates g_lightNextUpper, keeps the
  //     lock path completely skipped for that wake (servo stub rejects lock
  //     attach), lands MAH_PER_LIGHT_PUSH only after the stroke completes
  //     (never touching ADC, g_lastBatteryPct, LED, or Wi-Fi), and arms EXT1
  //     ANY_HIGH on GPIO32 | GPIO33 | GPIO35 so the now-HIGH GPIO35 latches an
  //     immediate door-sensor EXT1 re-wake at sleep entry.
  //   - Wake 2 (latched door-sensor EXT1 wake): runs the 500 ms close debounce
  //     and runLockSequence() without touching the light servo or rocker;
  //     loaded ADC sees Wake 1's charge, MAH_PER_LOCK_CYCLE lands only when
  //     the lock switch closes, and rest ADC/estimator/LED run afterward.
  //   - Wake 3 (when Wake 2 locked): still-HIGH GPIO35 wakes into the
  //     already-locked guard and skips actuation and charges cleanly.
  //   - Follow-up light press still alternates the opposite rocker side.
  for (const CloseDoorAt phase :
       {CloseDoorAt::Outbound, CloseDoorAt::Hold, CloseDoorAt::Returning}) {
    for (const bool pressUpper : {true, false}) {
      for (const bool lockCloses : {true, false}) {
        resetFixture();
        assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
        assert(digitalRead(PIN_LOCK_STATE) == HIGH);
        // Seed prior use so the hybrid estimate is charge-limited at fixture voltage.
        g_lockCycleCount = 7;
        g_consumedMah = activeProfile().capacityMah / 4.0f;
        runWake();
        if (!pressUpper) tapLightButton(true);  // Leave lower pending while open.

        const float chargeBeforeLight = g_consumedMah;
        const float pctBeforeLight = g_lastBatteryPct;
        const unsigned changesBeforeLight = rockerChanges;
        const uint32_t bootBeforeLight = g_bootCount;

        // Wake 1: light-only EXT1 wake with door initially open; GPIO35 rises
        // HIGH mid-stroke. Lock attach remains forbidden throughout Wake 1.
        modelDoorExt1Wake = true;
        allowLockServo = false;
        closeDoorAt = phase;
        startLightWake();
        assert(wakeExt1Status == (1ULL << 33));
        runLightWake(pressUpper);

        const float chargeAfterLight = chargeBeforeLight + MAH_PER_LIGHT_PUSH;
        assert(closeDoorAt == CloseDoorAt::None && wakeTrace.doorClosedMidStroke);
        assert(wakeTrace.chargeAtDoorClose == chargeBeforeLight);
        assert(doorSensorLevel == HIGH);
        assert(g_bootCount == bootBeforeLight + 1);
        assert(rockerUpperIn == pressUpper &&
               rockerChanges == changesBeforeLight + 1u);
        assert(g_lightNextUpper == !pressUpper);
        assert(g_consumedMah == chargeAfterLight);
        assert(g_lastBatteryPct == pctBeforeLight);
        assert(g_lockCycleCount == 7 && !lockSwitchClosed);
        assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
        assertNoNetworkCalls();

        // Wake 2: immediate door-sensor EXT1 wake latched by Wake 1's sleep entry.
        runLatchedDoorLockWake(lockCloses, battery::Level::Ok, false, false, 0);
        const float chargeAfterWake2 = g_consumedMah;
        const float pctAfterWake2 = g_lastBatteryPct;
        assert(g_bootCount == bootBeforeLight + 2);
        assert(pctAfterWake2 < pctBeforeLight);
        assert(g_lockCycleCount == (lockCloses ? 8u : 7u));

        // Wake 3 (when locked): GPIO35 stays HIGH; already-locked guard skips
        // servo, ADC, LED, and charges.
        if (lockCloses) {
          const int adcBeforeWake3 = adcReads;
          const int blinksBeforeWake3 = ledBlinks;
          const uint32_t wake3StartMs = nowMs;
          wakeDeadlineMs = wake3StartMs + kWakeStartupMs + 500u;
          runWake();
          assert(nowMs == wakeDeadlineMs);
          wakeDeadlineMs = 0;
          assert(g_bootCount == bootBeforeLight + 3);
          assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 0);
          assert(!railEnabledThisWake && commands.empty() &&
                 wakeTrace.lockCommands.empty());
          assert(lockSwitchClosed && g_lockCycleCount == 8);
          assert(g_consumedMah == chargeAfterWake2 &&
                 g_lastBatteryPct == pctAfterWake2);
          assert(adcReads == adcBeforeWake3 && ledBlinks == blinksBeforeWake3);
          assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 &&
                 wakeExt1Status == doorWakeBit);
          assertNoNetworkCalls();
        }

        // Next light press alternates to the opposite rocker side cleanly.
        allowLockServo = false;
        startLightWake();
        runLightWake(!pressUpper);
        assert(rockerUpperIn == !pressUpper &&
               rockerChanges == changesBeforeLight + 2u);
        assert(g_lightNextUpper == pressUpper);
        assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
        assert(g_lastBatteryPct == pctAfterWake2);
        assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
        assertNoNetworkCalls();
      }
    }
  }
}

void testLightPressDoorClosesMidStrokeAlreadyLocked() {
  // When the door closes during a light press stroke while the lock switch
  // already reads locked (GPIO36 LOW), Wake 1 completes the light press and
  // skips the lock path as usual; Wake 2 (latched door-sensor EXT1 wake) hits
  // the already-locked guard and adds no lock charge or ADC read; Wake 3
  // (timer wake) integrates MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE.
  for (const CloseDoorAt phase :
       {CloseDoorAt::Outbound, CloseDoorAt::Hold, CloseDoorAt::Returning}) {
    resetFixture();
    assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
    lockSwitchClosed = true;
    assert(digitalRead(PIN_LOCK_STATE) == LOW);
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah / 4.0f;
    runWake();
    const float chargeBeforeLight = g_consumedMah;
    const float pctBeforeLight = g_lastBatteryPct;
    const uint32_t bootBeforeLight = g_bootCount;

    modelDoorExt1Wake = true;
    allowLockServo = false;
    closeDoorAt = phase;
    startLightWake();
    runLightWake(true);
    const float chargeAfterLight = chargeBeforeLight + MAH_PER_LIGHT_PUSH;
    assert(closeDoorAt == CloseDoorAt::None && wakeTrace.doorClosedMidStroke);
    assert(wakeTrace.chargeAtDoorClose == chargeBeforeLight);
    assert(doorSensorLevel == HIGH);
    assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
    assert(g_consumedMah == chargeAfterLight && g_lastBatteryPct == pctBeforeLight);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
    assertNoNetworkCalls();

    // Wake 2: latched door wake sees door closed + already locked -> no drive.
    const int adcBeforeWake2 = adcReads;
    const int blinksBeforeWake2 = ledBlinks;
    const uint32_t wake2StartMs = nowMs;
    wakeDeadlineMs = wake2StartMs + kWakeStartupMs + 500u;
    runWake();
    assert(nowMs == wakeDeadlineMs);
    wakeDeadlineMs = 0;
    assert(g_bootCount == bootBeforeLight + 2);
    assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 0);
    assert(!railEnabledThisWake && commands.empty() &&
           wakeTrace.lockCommands.empty());
    assert(adcReads == adcBeforeWake2 && ledBlinks == blinksBeforeWake2);
    assert(g_consumedMah == chargeAfterLight && g_lastBatteryPct == pctBeforeLight);
    assert(g_lockCycleCount == 7 && !g_lightNextUpper);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
    assertNoNetworkCalls();

    // Wake 3: timer wake integrates MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE
    // and still skips lock actuation on the already-locked door.
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok, doorWakeBit);
    assert(g_bootCount == bootBeforeLight + 3);
    assert(g_consumedMah == chargeAfterLight + MAH_PER_TIMER_WAKE);
    assert(g_lastBatteryPct < pctBeforeLight);
    assert(g_lockCycleCount == 7 && !g_lightNextUpper);
    assertNoNetworkCalls();
  }
}

void testLightPressDoorClosesAndReopensMidStroke() {
  // Transient door closure during a light press stroke (GPIO35 rises HIGH
  // mid-outbound and drops back LOW mid-return before enterDeepSleep()):
  // Wake 1 completes the light press, never reads GPIO35, skips the lock path,
  // and leaves no EXT1 re-wake latched at sleep entry. A later open-door timer
  // wake (#289) integrates MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE in order.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = activeProfile().capacityMah / 4.0f;
  runWake();
  const float chargeBeforeLight = g_consumedMah;
  const float pctBeforeLight = g_lastBatteryPct;
  const uint32_t bootBeforeLight = g_bootCount;

  modelDoorExt1Wake = true;
  allowLockServo = false;
  closeDoorAt = CloseDoorAt::Outbound;
  reopenDoorOnReturn = true;
  startLightWake();
  runLightWake(true);

  const float chargeAfterLight = chargeBeforeLight + MAH_PER_LIGHT_PUSH;
  assert(closeDoorAt == CloseDoorAt::None && !reopenDoorOnReturn);
  assert(wakeTrace.doorClosedMidStroke && wakeTrace.doorReopenedMidStroke);
  assert(wakeTrace.chargeAtDoorClose == chargeBeforeLight);
  assert(doorSensorLevel == LOW);
  assert(g_bootCount == bootBeforeLight + 1);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterLight && g_lastBatteryPct == pctBeforeLight);
  assert(g_lockCycleCount == 7 && !lockSwitchClosed);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 2: open-door timer wake sees Wake 1's light charge plus its own
  // timer charge and keeps the lock path skipped.
  runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
  assert(g_bootCount == bootBeforeLight + 2);
  assert(g_consumedMah == chargeAfterLight + MAH_PER_TIMER_WAKE);
  assert(g_lastBatteryPct < pctBeforeLight);
  assert(g_lockCycleCount == 7 && !g_lightNextUpper);
  assertNoNetworkCalls();

  // Wake 3: next light press alternates to lower cleanly.
  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 2 && g_lightNextUpper);
  assert(g_consumedMah ==
         chargeAfterLight + MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH);
  assertNoNetworkCalls();
}

#if LIGHT_FAULTS_NOTIFY_CONFIGURED
void assertSuccessfulNotification() {
  assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
  assert(network.beginCalls == 1 && network.statusCalls == 2);
  assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
  assert(network.httpBeginCalls == 1 && network.headerCalls == 1);
  assert(network.postCalls == 1 && network.endCalls == 1);
  assert(!network.staMode && !network.httpStarted && network.clientInsecure);
}

void testNotificationAfterCompletedBatteryResetWake() {
  resetFixture();
  doorSensorLevel = HIGH;
  batteryAdcMilliVolts = 2240;  // Rest voltage alone gives Low.
  g_lockCycleCount = 7;
  g_consumedMah = activeProfile().capacityMah * 0.9f;
  runWake();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);

  // A completed gesture sleeps before lock dispatch, even with the door
  // closed and notifications configured. The reset helper checks zero
  // charge, a 100% cache, and no ADC reads or network calls in that wake.
  const int doorReadsBeforeReset = doorSensorReads;
  runBatteryResetWake(8000, 8000);
  assert(doorSensorReads == doorReadsBeforeReset);

  // Inject a separate timer wake. The open door isolates the timer and
  // notification charges from the lock sequence.
  doorSensorLevel = LOW;
  const float expectedPct = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, MAH_PER_TIMER_WAKE,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(expectedPct) == battery::Level::Low);
  expectNotification(battery::Level::Low, expectedPct, true, true, 200);
  wakeCause = ESP_SLEEP_WAKEUP_TIMER;
  runWake();

  assertSuccessfulNotification();
  assert(network.chargeAtPost == MAH_PER_TIMER_WAKE);
  assert(network.cachedPctAtPost == expectedPct);
  assert(g_consumedMah == MAH_PER_TIMER_WAKE + MAH_PER_NOTIFY);
  assert(g_lastBatteryPct == expectedPct);
  assert(g_lockCycleCount == 7);
}

void testBatteryResetThenLightPressBeforeLowNotification() {
  resetFixture();
  doorSensorLevel = HIGH;
  batteryAdcMilliVolts = 2240;  // Rest voltage alone gives Low.
  g_lockCycleCount = 7;
  g_consumedMah = activeProfile().capacityMah * 0.9f;
  runWake();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
  assert(g_lightNextUpper);

  // Wake 1: completed battery-reset gesture clears charge and sleeps before
  // lock dispatch or notification, even with the door closed.
  const uint32_t bootAfterCold = g_bootCount;
  runBatteryResetWake(8000, 8000);
  assert(g_bootCount == bootAfterCold + 1);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_lightNextUpper);

  // Wake 2: later light-button press defaults to upper, charges the zeroed
  // accumulator, and sleeps without ADC reads, lock dispatch, or Wi-Fi calls.
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == 100.0f);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 3: separate open-door timer wake sees the fresh accumulator including
  // MAH_PER_LIGHT_PUSH, posts Low (not Replace), charges MAH_PER_NOTIFY, and sleeps.
  doorSensorLevel = LOW;
  const float expectedChargeBeforeNotify =
      MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE;
  const float expectedPct = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, expectedChargeBeforeNotify,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(expectedPct) == battery::Level::Low);
  expectNotification(battery::Level::Low, expectedPct, true, true, 200);
  wakeCause = ESP_SLEEP_WAKEUP_TIMER;
  wakeExt1Status = 0;
  runWake();

  assertSuccessfulNotification();
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeNotify);
  assert(network.chargeAtPost == expectedChargeBeforeNotify);
  assert(network.cachedPctAtPost == expectedPct);
  assert(g_consumedMah == expectedChargeBeforeNotify + MAH_PER_NOTIFY);
  assert(g_lastBatteryPct == expectedPct);
  assert(!g_lightNextUpper && g_lockCycleCount == 7);
  assert(!railEnabledThisWake && commands.empty());
  assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 0);
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeCause == 0 && wakeExt1Status == 0);
}

void testBatteryResetWithHeldLightButtonLowVoltageNotify(bool connects) {
  // Configured-notification counterpart (#425, following #319/#389):
  // With a Low rest voltage (2240 mV), Replace-level prior charge, open door,
  // and notifications enabled:
  //   - Wake 1 (battery-reset gesture with GPIO33 held HIGH) clears charge to
  //     0.0 mAh and caches 100%, skips ADC/door/lock/light/Wi-Fi, and latches
  //     an immediate EXT1 light re-wake (#117).
  //   - Wakes 2-3 (latched EXT1 light re-wakes) alternate upper -> lower,
  //     charge 2 * MAH_PER_LIGHT_PUSH on the zeroed accumulator, preserve the
  //     100% cache, and make no Wi-Fi/HTTP calls.
  //   - Wake 4 (subsequent open-door timer wake) sees only the post-reset light
  //     and timer charges, posts Low (not Replace), and charges MAH_PER_NOTIFY
  //     only when Wi-Fi connects.
  for (const uint64_t initialWakeStatus :
       {lockWakeBit, lockWakeBit | lightWakeBit}) {
    resetFixture();
    modelDoorExt1Wake = true;
    batteryAdcMilliVolts = 2240;  // Rest voltage alone gives Low.
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah * 0.9f;
    runWake();
    assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
    assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
    assertNoNetworkCalls();

    // Wake 1: battery-reset gesture completes while GPIO33 is held HIGH.
    const uint32_t bootAfterCold = g_bootCount;
    lightButtonHeld = true;
    runBatteryResetWake(8000, 8000, initialWakeStatus);
    assert(g_bootCount == bootAfterCold + 1);
    assert(digitalRead(PIN_LOCK_BUTTON) == LOW && isLightButtonHigh());
    assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
    assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);

    // Wake 2: immediate EXT1 light re-wake while GPIO33 remains held HIGH.
    runLightWake(true);
    assert(g_bootCount == bootAfterCold + 2);
    assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
    assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == 100.0f);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
    assertNoNetworkCalls();

    // Wake 3: second latched light re-wake; release GPIO33 before sleep.
    lightButtonHeld = false;
    runLightWake(false);
    assert(g_bootCount == bootAfterCold + 3);
    assert(!rockerUpperIn && rockerChanges == 2 && g_lightNextUpper);
    assert(g_consumedMah == 2.0f * MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == 100.0f);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 4: separate open-door timer wake sees the post-reset accumulator
    // (2 * MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE) and notifies Low, not Replace.
    const float expectedChargeBeforeNotify =
        2.0f * MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE;
    const float expectedPct = battery::estimatePercent(
        activeProfile(), fixtureRestVolts(), -1.0f, expectedChargeBeforeNotify,
        LOAD_CELL_MIN_V);
    assert(batteryLevel(expectedPct) == battery::Level::Low);
    expectNotification(battery::Level::Low, expectedPct, connects, connects,
                       connects ? 200 : 0);
    const uint32_t timeBeforeTimer = nowMs;
    wakeCause = ESP_SLEEP_WAKEUP_TIMER;
    wakeExt1Status = 0;
    wakeDeadlineMs = timeBeforeTimer + WIFI_TIMEOUT_MS + 200u;
    runWake();
    wakeDeadlineMs = 0;

    if (connects) {
      assertSuccessfulNotification();
      assert(network.chargeAtPost == expectedChargeBeforeNotify);
      assert(network.cachedPctAtPost == expectedPct);
      assert(g_consumedMah == expectedChargeBeforeNotify + MAH_PER_NOTIFY);
    } else {
      assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
      assert(network.beginCalls == 1);
      assert(network.disconnectCalls == 0 && network.postCalls == 0);
      assert(g_consumedMah == expectedChargeBeforeNotify);
    }
    assert(g_bootCount == bootAfterCold + 4);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeNotify);
    assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
    assert(network.chargeAtWifiStart == expectedChargeBeforeNotify);
    assert(network.cachedPctAtWifiStart == expectedPct);
    assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 0);
    assert(wakeTrace.chargeAtDoorSensorRead == g_consumedMah);
    assert(g_lastBatteryPct == expectedPct);
    assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2);
    assert(g_lockCycleCount == 7);
    assert(!railEnabledThisWake && commands.empty());
    assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
    assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
    assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
    assert(timerWakeUs == TIMER_WAKEUP_US);
    assert(wakeCause == 0 && wakeExt1Status == 0);
  }
}

void testTimerWakeCrossingThenBatteryReset(float chargeBefore,
                                           battery::Level levelBefore,
                                           battery::Level expectedLevel,
                                           bool connects) {
  // Configured-notify counterpart of testTimerWakeThenBatteryReset():
  // Wake 1 (timer wake) adds MAH_PER_TIMER_WAKE before ADC/estimation, crosses
  // into Low/Replace, notifies (adding MAH_PER_NOTIFY after POST only when
  // Wi-Fi connects), and skips lock actuation on the open door. Wake 2
  // (immediate battery-reset gesture, no presses between) wipes the pre-reset,
  // timer, and notify charges to 0.0 mAh and caches 100% without reading ADC,
  // actuating lock, or notifying even with the door closed. Wake 3 (post-reset
  // timer wake) classifies as Ok with no network calls, and Wake 4 (first light
  // press after reset) defaults to upper.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore);
  assert(g_lastBatteryPct == pctBefore && batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: timer wake crosses threshold and runs notification path.
  const uint32_t bootAfterCold = g_bootCount;
  runTimerWakeWithNotification(expectedLevel, connects, connects,
                               connects ? 200 : 0);
  if (connects) {
    assertSuccessfulNotification();
    assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE + MAH_PER_NOTIFY);
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
    assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE);
  }
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(pctAfterWake1 < pctBefore);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Wake 2: immediate battery-reset gesture in the same session, no presses
  // between. Wipes prior + timer (+ notify) charge even with door closed.
  network = StubNetwork();
  doorSensorLevel = HIGH;
  runBatteryResetWake(8000, 8000);
  assert(g_bootCount == bootAfterCold + 2);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Wake 3: post-reset open-door timer wake sees only MAH_PER_TIMER_WAKE,
  // classifies as Ok (not Low/Replace), and makes no network calls.
  doorSensorLevel = LOW;
  runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
  const float pctAfterPostResetTimer = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == MAH_PER_TIMER_WAKE);
  assert(g_consumedMah == MAH_PER_TIMER_WAKE);
  assert(pctAfterPostResetTimer > pctAfterWake1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();

  // Wake 4: first post-reset light press defaults to upper.
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 4);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah == MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterPostResetTimer);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testTimerWakeLowVoltageReplaceThenBatteryResetThenLowNotification() {
  // Low rest voltage (2240 mV -> Low alone) plus Replace-level prior charge:
  // Wake 1 (timer wake) posts Replace and adds MAH_PER_TIMER_WAKE + MAH_PER_NOTIFY.
  // Wake 2 (immediate battery-reset gesture, no presses between, door closed)
  // wipes the accumulated charge to 0.0 mAh and caches 100% with no ADC/lock/Wi-Fi.
  // Wake 3 (first post-reset light press) defaults to upper and lands
  // MAH_PER_LIGHT_PUSH on the zeroed baseline.
  // Wake 4 (post-reset timer wake) sees only MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE
  // and posts Low (not Replace), confirming Wake 1's charges were cleared.
  resetFixture();
  doorSensorLevel = LOW;
  batteryAdcMilliVolts = 2240;  // Rest voltage alone gives Low.
  g_lockCycleCount = 7;
  const float chargeBefore = activeProfile().capacityMah * 0.9f;
  g_consumedMah = chargeBefore;
  runWake();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: open-door timer wake posts Replace before reset.
  const uint32_t bootAfterCold = g_bootCount;
  runTimerWakeWithNotification(battery::Level::Replace, true, true, 200);
  assertSuccessfulNotification();
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeBefore + MAH_PER_TIMER_WAKE);
  assert(network.chargeAtPost == chargeBefore + MAH_PER_TIMER_WAKE);
  assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE + MAH_PER_NOTIFY);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);

  // Wake 2: immediate battery-reset gesture with door closed and no presses
  // between. Wipes prior + timer + notify charge and skips ADC/lock/Wi-Fi.
  network = StubNetwork();
  doorSensorLevel = HIGH;
  runBatteryResetWake(8000, 8000);
  assert(g_bootCount == bootAfterCold + 2);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Wake 3: first post-reset light press defaults to upper.
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 3);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == 100.0f);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 4: post-reset open-door timer wake sees only post-reset consumption
  // and posts Low (not Replace) from the 2240 mV rest voltage, then adds
  // MAH_PER_NOTIFY (the hybrid estimate is voltage-limited here).
  doorSensorLevel = LOW;
  const float expectedChargeBeforeNotify =
      MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE;
  const float expectedPostResetPct = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, expectedChargeBeforeNotify,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(expectedPostResetPct) == battery::Level::Low);
  expectNotification(battery::Level::Low, expectedPostResetPct, true, true, 200);
  wakeCause = ESP_SLEEP_WAKEUP_TIMER;
  wakeExt1Status = 0;
  runWake();

  assertSuccessfulNotification();
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeNotify);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(network.chargeAtWifiStart == expectedChargeBeforeNotify);
  assert(network.cachedPctAtWifiStart == expectedPostResetPct);
  assert(network.chargeAtPost == expectedChargeBeforeNotify);
  assert(network.cachedPctAtPost == expectedPostResetPct);
  assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 0);
  assert(wakeTrace.chargeAtDoorSensorRead ==
         expectedChargeBeforeNotify + MAH_PER_NOTIFY);
  assert(g_consumedMah == expectedChargeBeforeNotify + MAH_PER_NOTIFY);
  assert(g_lastBatteryPct == expectedPostResetPct);
  assert(!g_lightNextUpper && g_lockCycleCount == 7);
  assert(!railEnabledThisWake && commands.empty());
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeCause == 0 && wakeExt1Status == 0);
}

void testHeldLockButtonAtLowVoltageThenReleaseLocksAndNotifies() {
  // With notifications configured and a Low rest voltage (2240 mV), holding
  // GPIO32 across Wakes 1 and 2 with GPIO35 HIGH suppresses ADC reads, lock
  // attempts, and Wi-Fi notifications while erasing prior Replace charge to
  // 0.0 mAh. Releasing GPIO32 early (200 ms) on Wake 3 falls through to
  // runLockSequence(), which locks once, reads Low (not Replace), blinks twice,
  // posts the Low notification, and charges MAH_PER_LOCK_CYCLE + MAH_PER_NOTIFY.
  resetFixture();
  doorSensorLevel = HIGH;
  allowLockServo = true;
  lockSwitchCloses = true;
  lockSwitchClosed = false;
  batteryAdcMilliVolts = 2240;  // Rest voltage alone gives Low.
  g_lockCycleCount = 7;
  g_consumedMah = activeProfile().capacityMah * 0.9f;
  runWake();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
  assertNoNetworkCalls();

  const uint32_t holdStartMs = nowMs;
  const uint32_t bootBeforeHeld = g_bootCount;
  const int adcBeforeHeld = adcReads;
  const int blinksBeforeHeld = ledBlinks;
  lockButtonReleaseMs = holdStartMs + 2u * kHeldLockWakeMs + kWakeStartupMs + 200u;

  modelDoorExt1Wake = true;
  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = lockWakeBit | doorWakeBit;
  runHeldLockButtonResetWake(true, kHeldResetGestureMs);
  runHeldLockButtonResetWake(true, kHeldResetGestureMs);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(!lockSwitchClosed && g_lockCycleCount == 7);
  assertNoNetworkCalls();

  const float restVolts = fixtureRestVolts();
  const float loadedCellVolts = restVolts / cellCount();
  assert(loadedCellVolts >= LOAD_CELL_MIN_V);
  const float expectedPct = battery::estimatePercent(
      activeProfile(), restVolts, loadedCellVolts, MAH_PER_LOCK_CYCLE,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(expectedPct) == battery::Level::Low);
  expectNotification(battery::Level::Low, expectedPct, true, true, 200);

  runWake();

  assertSuccessfulNotification();
  assert(g_bootCount == bootBeforeHeld + 3);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
  assert(lockSwitchClosed && g_lockCycleCount == 8);
  assert(wakeTrace.doorSensorReads == 2 && wakeTrace.lockAttachCount == 1);
  assert(wakeTrace.chargeAtLoadedAdc == 0.0f);
  assert(wakeTrace.chargeAtRestAdc == MAH_PER_LOCK_CYCLE);
  assert(wakeTrace.chargeAtFirstLedBlink == MAH_PER_LOCK_CYCLE);
  assert(wakeTrace.cachedPctAtFirstLedBlink == expectedPct);
  assert(network.chargeAtWifiStart == MAH_PER_LOCK_CYCLE);
  assert(network.cachedPctAtWifiStart == expectedPct);
  assert(network.ledBlinksAtWifiStart == blinksBeforeHeld + 12);
  assert(network.chargeAtPost == MAH_PER_LOCK_CYCLE);
  assert(network.cachedPctAtPost == expectedPct);
  assert(g_consumedMah == MAH_PER_LOCK_CYCLE + MAH_PER_NOTIFY);
  assert(g_lastBatteryPct == expectedPct);
  assert(adcReads == adcBeforeHeld + 32);
  assert(ledBlinks == blinksBeforeHeld + 12);  // 10 reset blinks + 2 Low blinks.
  assert(!powered && !attached);
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
}

void testTimerWakeCrossesBatteryThreshold(float chargeBefore, battery::Level levelBefore,
                                          battery::Level expectedLevel) {
  resetFixture();
  // Seed the accumulator and take a reading at the fixture's steady rest voltage.
  // The next timer charge is enough to cross the threshold at that same voltage.
  g_consumedMah = chargeBefore;
  runWake();
  assert(g_consumedMah == chargeBefore);
  const float pctBefore = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_lastBatteryPct == pctBefore && batteryLevel(pctBefore) == levelBefore);
  assertNoNetworkCalls();

  runTimerWakeWithNotification(expectedLevel, true, true, 200);
  assertSuccessfulNotification();
  // The cache holds the timer wake estimate. The POST adds charge for the next estimate.
  assert(g_consumedMah == chargeBefore + 0.3f + 1.5f);
}

void testTimerWakeCrossingWithHeldLightButton(float chargeBefore,
                                              battery::Level levelBefore,
                                              battery::Level expectedLevel,
                                              bool connects) {
  // Builds on #267 timer-wake notification crossings when GPIO33 is held HIGH:
  // the timer wake notifies (and charges MAH_PER_NOTIFY only when connected)
  // without pressing the light switch, then enterDeepSleep() latches an
  // immediate EXT1 light re-wake that presses the switch without re-notifying.
  resetFixture();
  assert(PIN_LIGHT_BUTTON == 33 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore);
  assert(g_lastBatteryPct == pctBefore && batteryLevel(pctBefore) == levelBefore);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  lightButtonHeld = true;
  runTimerWakeWithNotification(expectedLevel, connects, connects,
                               connects ? 200 : 0, lightWakeBit);
  if (connects) {
    assertSuccessfulNotification();
    assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE + MAH_PER_NOTIFY);
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
    assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE);
  }
  const float pctAfterTimer = g_lastBatteryPct;
  const float chargeAfterTimer = g_consumedMah;
  assert(g_bootCount == bootAfterCold + 1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);

  // Immediate EXT1 re-wake latched by the timer wake's sleep entry.
  network = StubNetwork();
  lightButtonHeld = false;
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterTimer + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterTimer);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testLockShortPressWithDoorOpenThenTimerWakeCrossing(
    float chargeBefore, battery::Level levelBefore,
    battery::Level expectedLevel, bool connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 12;
  g_consumedMah = chargeBefore;
  runWake();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore);
  assert(g_lastBatteryPct == pctBefore && batteryLevel(pctBefore) == levelBefore);
  assertNoNetworkCalls();

  // Wake 1: open-door lock short press does not charge, estimate, or notify
  // even when already at Low with notifications configured.
  const uint32_t bootAfterCold = g_bootCount;
  runLockShortPressWake(200);
  assert(g_bootCount == bootAfterCold + 1);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);

  // Wake 2: later timer wake with door still open adds MAH_PER_TIMER_WAKE
  // before estimating/notifying, charges MAH_PER_NOTIFY only when Wi-Fi
  // connects, then skips lock actuation on GPIO35 low and returns to sleep.
  runTimerWakeWithNotification(expectedLevel, connects, connects,
                               connects ? 200 : 0);
  if (connects) {
    assertSuccessfulNotification();
    assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE + MAH_PER_NOTIFY);
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
    assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE);
  }
  assert(g_bootCount == bootAfterCold + 2);
  assert(g_lastBatteryPct < pctBefore);
  assert(g_lockCycleCount == 12);
}

void testNotificationAttemptAtLowStubSuccess() {
  reachLowWithLightPresses();
  runTimerWakeWithNotification(battery::Level::Low, true, true, 200);
  assertSuccessfulNotification();
  assertNextLightPressStillWorks();
}

void testNotificationAttemptAtLowPostFailure() {
  reachLowWithLightPresses();
  runTimerWakeWithNotification(battery::Level::Low, true, true, 500);
  // A failed POST status is logged only; the attempt is still charged.
  assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
  assert(network.beginCalls == 1 && network.statusCalls == 2);
  assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
  assert(network.httpBeginCalls == 1 && network.headerCalls == 1);
  assert(network.postCalls == 1 && network.endCalls == 1);
  assert(!network.staMode && !network.httpStarted);
}

void testNotificationAttemptAtLowHttpBeginFailure() {
  reachLowWithLightPresses();
  runTimerWakeWithNotification(battery::Level::Low, true, false, 0);
  // HTTP begin failure skips addHeader/POST/end but the connected attempt is
  // still charged MAH_PER_NOTIFY and the connection is torn down.
  assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
  assert(network.beginCalls == 1 && network.statusCalls == 2);
  assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
  assert(network.httpBeginCalls == 1 && network.headerCalls == 0);
  assert(network.postCalls == 0 && network.endCalls == 0);
  assert(!network.staMode && !network.httpStarted);
}

void testNotificationAttemptAtLowConnectTimeout() {
  reachLowWithLightPresses();
  runTimerWakeWithNotification(battery::Level::Low, false, false, 0);
  // Current limit: the connection timeout skips HTTP and returns before
  // charging MAH_PER_NOTIFY; the device still enters deep sleep.
  assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
  assert(network.beginCalls == 1);
  assert(network.statusCalls == WIFI_TIMEOUT_MS / 200 + 2);
  assert(network.disconnectCalls == 0 && network.insecureCalls == 0);
  assert(network.httpBeginCalls == 0 && network.headerCalls == 0);
  assert(network.postCalls == 0 && network.endCalls == 0);
  assert(!network.staMode && !network.httpStarted);
  assertNextLightPressStillWorks();
}

void testLightCrossesIntoLowSameWakeNotifySuccess() {
  for (const uint64_t secondWakeBit : {doorWakeBit, lockWakeBit}) {
    for (const bool lockCloses : {true, false}) {
      runLightCrossesIntoLowSameWake(secondWakeBit, lockCloses, true, true, 200);
      assertSuccessfulNotification();
      allowLockServo = false;
      assertNextLightPressStillWorks();
    }
  }
}

void testLightCrossesIntoLowSameWakePostFailure() {
  for (const bool lockCloses : {true, false}) {
    runLightCrossesIntoLowSameWake(doorWakeBit, lockCloses, true, true, 500);
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1 && network.statusCalls == 2);
    assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
    assert(network.httpBeginCalls == 1 && network.headerCalls == 1);
    assert(network.postCalls == 1 && network.endCalls == 1);
    assert(!network.staMode && !network.httpStarted);
  }
}

void testLightCrossesIntoLowSameWakeHttpBeginFailure() {
  for (const bool lockCloses : {true, false}) {
    runLightCrossesIntoLowSameWake(doorWakeBit, lockCloses, true, false, 0);
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1 && network.statusCalls == 2);
    assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
    assert(network.httpBeginCalls == 1 && network.headerCalls == 0);
    assert(network.postCalls == 0 && network.endCalls == 0);
    assert(!network.staMode && !network.httpStarted);
  }
}

void testLightCrossesIntoLowSameWakeConnectTimeout() {
  for (const bool lockCloses : {true, false}) {
    runLightCrossesIntoLowSameWake(doorWakeBit, lockCloses, false, false, 0);
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.statusCalls == WIFI_TIMEOUT_MS / 200 + 2);
    assert(network.disconnectCalls == 0 && network.insecureCalls == 0);
    assert(network.httpBeginCalls == 0 && network.headerCalls == 0);
    assert(network.postCalls == 0 && network.endCalls == 0);
    assert(!network.staMode && !network.httpStarted);
    allowLockServo = false;
    assertNextLightPressStillWorks();
  }
}

void testLightCrossesIntoReplaceSameWakeNotifySuccess() {
  for (const uint64_t secondWakeBit : {doorWakeBit, lockWakeBit}) {
    for (const bool lockCloses : {true, false}) {
      runLightCrossesIntoReplaceSameWake(secondWakeBit, lockCloses, true, true, 200);
      assertSuccessfulNotification();
      allowLockServo = false;
      assertNextLightPressStillWorks();
    }
  }
}

void testLightCrossesIntoReplaceSameWakePostFailure() {
  runLightCrossesIntoReplaceSameWake(doorWakeBit, true, true, true, 500);
  assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
  assert(network.beginCalls == 1 && network.statusCalls == 2);
  assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
  assert(network.httpBeginCalls == 1 && network.headerCalls == 1);
  assert(network.postCalls == 1 && network.endCalls == 1);
  assert(!network.staMode && !network.httpStarted);
}

void testLightCrossesIntoReplaceSameWakeHttpBeginFailure() {
  runLightCrossesIntoReplaceSameWake(doorWakeBit, true, true, false, 0);
  assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
  assert(network.beginCalls == 1 && network.statusCalls == 2);
  assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
  assert(network.httpBeginCalls == 1 && network.headerCalls == 0);
  assert(network.postCalls == 0 && network.endCalls == 0);
  assert(!network.staMode && !network.httpStarted);
}

void testLightCrossesIntoReplaceSameWakeConnectTimeout() {
  runLightCrossesIntoReplaceSameWake(doorWakeBit, true, false, false, 0);
  assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
  assert(network.beginCalls == 1);
  assert(network.statusCalls == WIFI_TIMEOUT_MS / 200 + 2);
  assert(network.disconnectCalls == 0 && network.insecureCalls == 0);
  assert(network.httpBeginCalls == 0 && network.headerCalls == 0);
  assert(network.postCalls == 0 && network.endCalls == 0);
  assert(!network.staMode && !network.httpStarted);
  allowLockServo = false;
  assertNextLightPressStillWorks();
}

void testLightPressDoorClosesMidStrokeCrossing(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterLight, battery::Level expectedWake2Level,
    bool lockCloses, bool connects, bool httpBeginOk, int postCode) {
  // Configured-notify threshold crossing when GPIO35 rises HIGH during a light
  // press stroke:
  //   - Wake 1 completes the light press and adds MAH_PER_LIGHT_PUSH without
  //     reading ADC, blinking LED, locking, or notifying (even when Wake 1
  //     alone crosses into Replace), then latches doorWakeBit at sleep entry.
  //   - Wake 2 runs runLockSequence(): loaded ADC sees chargeBefore + 0.4 mAh,
  //     MAH_PER_LOCK_CYCLE lands only when lockCloses is true, rest ADC and
  //     estimateBatteryPercent() see that total, LED indicates the level,
  //     Wi-Fi POST sends that estimate before adding MAH_PER_NOTIFY (only when
  //     connected).
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assertNoNetworkCalls();

  const float chargeAfterLight = chargeBefore + MAH_PER_LIGHT_PUSH;
  const float pctAfterLight = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAfterLight, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterLight) == levelAfterLight);

  // Wake 1: door closes mid-outbound during the light press.
  const uint32_t bootBeforeLight = g_bootCount;
  modelDoorExt1Wake = true;
  allowLockServo = false;
  closeDoorAt = CloseDoorAt::Outbound;
  startLightWake();
  runLightWake(true);
  assert(closeDoorAt == CloseDoorAt::None && wakeTrace.doorClosedMidStroke);
  assert(wakeTrace.chargeAtDoorClose == chargeBefore);
  assert(doorSensorLevel == HIGH);
  assert(g_bootCount == bootBeforeLight + 1);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterLight && g_lastBatteryPct == pctBefore);
  assert(g_lockCycleCount == 7 && !lockSwitchClosed);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
  assertNoNetworkCalls();

  // Wake 2: latched door-sensor wake locks, updates estimate, blinks, notifies.
  runLatchedDoorLockWake(lockCloses, expectedWake2Level, connects, httpBeginOk,
                         postCode);
  assert(g_bootCount == bootBeforeLight + 2);
  if (connects && httpBeginOk) {
    assertSuccessfulNotification();
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
  const float expectedFinalCharge =
      chargeAfterLight + (lockCloses ? MAH_PER_LOCK_CYCLE : 0.0f) +
      (connects ? MAH_PER_NOTIFY : 0.0f);
  assert(g_consumedMah == expectedFinalCharge);
  assert(g_lastBatteryPct < pctBefore);
  assert(g_lockCycleCount == (lockCloses ? 8u : 7u));

  // Follow-up light press still runs cleanly without unexpected network calls.
  allowLockServo = false;
  network = StubNetwork();
  const float pctAfterWake2 = g_lastBatteryPct;
  startLightWake();
  runLightWake(false);
  assert(!rockerUpperIn && rockerChanges == 2 && g_lightNextUpper);
  assert(g_consumedMah == expectedFinalCharge + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterWake2);
  assertNoNetworkCalls();
}

void testTwoTimerWakesWithManualToggleCrossing(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterWake1, battery::Level levelAfterWake2,
    bool wake1Connects, bool wake2Connects) {
  // Configured-notify threshold crossing across two consecutive timer wakes
  // with a manual toggle between them and no button presses:
  //   - Neither single timer charge alone crosses into levelAfterWake2; the
  //     cumulative charges from Wake 1 and Wake 2 cross on Wake 2.
  //   - The manual toggle between wakes leaves g_lightNextUpper untouched.
  //   - After Wake 2 notifies (charging MAH_PER_NOTIFY only when connected),
  //     the next light press misses on the already-in upper half without
  //     notifying, flips g_lightNextUpper to lower, and the following press
  //     toggles cleanly.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: first timer wake (Ok stays silent; Low notifies).
  const uint32_t bootAfterCold = g_bootCount;
  float expectedChargeAfterWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  if (levelAfterWake1 == battery::Level::Ok) {
    assert(!wake1Connects);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
    assertNoNetworkCalls();
  } else {
    runTimerWakeWithNotification(levelAfterWake1, wake1Connects, wake1Connects,
                                 wake1Connects ? 200 : 0);
    if (wake1Connects) {
      assertSuccessfulNotification();
      expectedChargeAfterWake1 += MAH_PER_NOTIFY;
    } else {
      assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
      assert(network.beginCalls == 1);
      assert(network.disconnectCalls == 0 && network.postCalls == 0);
    }
  }
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeBefore + MAH_PER_TIMER_WAKE);
  assert(g_consumedMah == expectedChargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == levelAfterWake1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);

  // Manual toggle between the two consecutive timer wakes.
  network = StubNetwork();
  toggleRockerByHand();
  assert(rockerUpperIn && rockerChanges == 1u);
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_consumedMah == expectedChargeAfterWake1);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lightNextUpper && g_lightNextUpper == rockerUpperIn);

  // Wake 2: second consecutive timer wake crosses into levelAfterWake2.
  const float expectedChargeBeforeWake2Notify =
      expectedChargeAfterWake1 + MAH_PER_TIMER_WAKE;
  float expectedChargeAfterWake2 = expectedChargeBeforeWake2Notify;
  runTimerWakeWithNotification(levelAfterWake2, wake2Connects, wake2Connects,
                               wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    expectedChargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
  const float pctAfterWake2 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeWake2Notify);
  assert(g_consumedMah == expectedChargeAfterWake2);
  assert(pctAfterWake2 < pctAfterWake1 &&
         batteryLevel(pctAfterWake2) == levelAfterWake2);
  assert(g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_lockCycleCount == 7);

  // Re-converging light presses after the sequence: miss on upper, then toggle
  // on lower, without triggering ADC or unexpected Wi-Fi calls.
  network = StubNetwork();
  tapLightButton(false);
  const float expectedChargeAfterMiss =
      expectedChargeAfterWake2 + MAH_PER_LIGHT_PUSH;
  assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
  assert(g_consumedMah == expectedChargeAfterMiss);
  assert(g_lastBatteryPct == pctAfterWake2);
  assertNoNetworkCalls();

  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 2u && g_lightNextUpper);
  assert(g_consumedMah == expectedChargeAfterMiss + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterWake2);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();
}

void testTimerWakeThenLightPressCrossing(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterWake1, battery::Level levelAfterLight,
    battery::Level levelAfterWake3, bool wake1Connects, bool wake1HttpBeginOk,
    int wake1PostCode, bool wake3Connects) {
  // Configured-notify counterpart of testTimerWakeThenImmediateLightPress()
  // (#433, following #401/#417):
  //   - Wake 1 (timer wake, open door): charges MAH_PER_TIMER_WAKE (0.3 mAh)
  //     before ADC sampling and estimation. At 1199.625 mAh / 1699.625 mAh,
  //     +0.3 mAh stays on the Ok / Low side of the threshold while +0.4 mAh
  //     (swapped press charge) would prematurely cross into Low / Replace.
  //     Notifies only when levelAfterWake1 != Ok, adding MAH_PER_NOTIFY only
  //     when Wi-Fi connects, then skips lock actuation and returns to sleep.
  //   - Wake 2 (immediate light press in same session): runs pushLightSwitch()
  //     without ADC/door/lock/Wi-Fi even when Low or Replace, keeps both
  //     g_consumedMah and g_lightNextUpper unchanged until the press completes
  //     (detach + rail power-off), then flips g_lightNextUpper and adds
  //     MAH_PER_LIGHT_PUSH (0.4 mAh), leaving g_lastBatteryPct at Wake 1's
  //     cached value and returning to deep sleep.
  //   - Wake 3 (follow-up open-door timer wake): sees exact
  //     chargeAfterWake1 + MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE before ADC,
  //     notifies levelAfterWake3, and returns to deep sleep.
  //   - Wake 4 (follow-up light press): alternates cleanly to lower without
  //     re-notifying.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: timer wake applies MAH_PER_TIMER_WAKE before ADC and notification.
  const uint32_t bootAfterCold = g_bootCount;
  const float expectedChargeBeforeWake1Notify =
      chargeBefore + MAH_PER_TIMER_WAKE;
  float expectedChargeAfterWake1 = expectedChargeBeforeWake1Notify;
  if (levelAfterWake1 == battery::Level::Ok) {
    assert(!wake1Connects && !wake1HttpBeginOk && wake1PostCode == 0);
    runBatteryTimerWake(restVolts, battery::Level::Ok);
    assertNoNetworkCalls();
  } else {
    runTimerWakeWithNotification(levelAfterWake1, wake1Connects,
                                 wake1HttpBeginOk, wake1PostCode);
    if (wake1Connects) {
      if (wake1HttpBeginOk) {
        assertSuccessfulNotification();
      } else {
        assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
        assert(network.beginCalls == 1 && network.statusCalls == 2);
        assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
        assert(network.httpBeginCalls == 1 && network.headerCalls == 0);
        assert(network.postCalls == 0 && network.endCalls == 0);
        assert(!network.staMode && !network.httpStarted);
      }
      expectedChargeAfterWake1 += MAH_PER_NOTIFY;
    } else {
      assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
      assert(network.beginCalls == 1);
      assert(network.disconnectCalls == 0 && network.postCalls == 0);
    }
  }
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeWake1Notify);
  assert(g_consumedMah == expectedChargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == levelAfterWake1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Wake 2: immediate light press in the same session.
  network = StubNetwork();
  const float expectedChargeAfterLight =
      expectedChargeAfterWake1 + MAH_PER_LIGHT_PUSH;
  const float pctAfterLightAccumulator = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterLight,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterLightAccumulator) == levelAfterLight);
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightAttach == 1);
  assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightPeak == 1);
  assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightDetach == 1);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_consumedMah == expectedChargeAfterLight);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 3: follow-up open-door timer wake sees Wake 1 + Wake 2 + Wake 3
  // charges in order and notifies levelAfterWake3.
  const float expectedChargeBeforeWake3Notify =
      expectedChargeAfterLight + MAH_PER_TIMER_WAKE;
  float expectedChargeAfterWake3 = expectedChargeBeforeWake3Notify;
  runTimerWakeWithNotification(levelAfterWake3, wake3Connects, wake3Connects,
                               wake3Connects ? 200 : 0);
  if (wake3Connects) {
    assertSuccessfulNotification();
    expectedChargeAfterWake3 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
  const float pctAfterWake3 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeWake3Notify);
  assert(g_consumedMah == expectedChargeAfterWake3);
  assert(pctAfterWake3 < pctAfterWake1 &&
         batteryLevel(pctAfterWake3) == levelAfterWake3);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Wake 4: follow-up light press alternates cleanly to lower without Wi-Fi.
  network = StubNetwork();
  startLightWake();
  runLightWake(false);
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake3 &&
         wakeTrace.nextUpperAtLightPowerOff == 0);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2u);
  assert(g_consumedMah == expectedChargeAfterWake3 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterWake3);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testTwoLightPressesWithManualToggleCrossing(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterPress1, battery::Level levelAfterPress2,
    battery::Level levelAfterPress3, battery::Level levelAfterTimer,
    bool timerConnects, bool timerHttpBeginOk, int timerPostCode) {
  // Configured-notify threshold crossing across two light presses in a row
  // with a manual toggle between them and no other wake source (#441,
  // following #236/#417):
  //   - Wake 1 (Press 1, upper), manual toggle, Wake 2 (Press 2, lower UC1
  //     miss -> re-converged), and Wake 3 (Press 3, upper toggle) run with no
  //     other wake source, charging MAH_PER_LIGHT_PUSH in order per completed
  //     press, flipping g_lightNextUpper per completed press only, leaving
  //     g_lastBatteryPct at bootPct, and making zero Wi-Fi/HTTP calls even
  //     after crossing into Low or Replace.
  //   - At 1199.25 mAh (1699.25 mAh), +0.4 mAh stays Ok (Low) while two press
  //     charges (+0.8 mAh -> 1200.05 / 1700.05 mAh) cross into Low (Replace)
  //     on Wake 2. At 1198.75 mAh (1698.75 mAh), all three completed press
  //     charges (+1.2 mAh) plus the post-sequence timer wake (+0.3 mAh) are
  //     required to cross (dropping any one press charge stays Ok / Low).
  //   - A separate post-sequence open-door timer wake confirms firmware's own
  //     estimator and notification path observe the exact cumulative press
  //     charges in order.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: first light press (upper).
  const uint32_t bootAfterCold = g_bootCount;
  const float expectedChargeAfterPress1 = chargeBefore + MAH_PER_LIGHT_PUSH;
  const float pctAfterPress1Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterPress1,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterPress1Acc) == levelAfterPress1);
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtLightAttach == chargeBefore &&
         wakeTrace.nextUpperAtLightAttach == 1);
  assert(wakeTrace.chargeAtLightPeak == chargeBefore &&
         wakeTrace.nextUpperAtLightPeak == 1);
  assert(wakeTrace.chargeAtLightDetach == chargeBefore &&
         wakeTrace.nextUpperAtLightDetach == 1);
  assert(wakeTrace.chargeAtLightPowerOff == chargeBefore &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_consumedMah == expectedChargeAfterPress1);
  assert(g_lastBatteryPct == pctBefore);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Manual toggle between the two light presses: no wake, no charge, and
  // g_lightNextUpper stays untouched (desynced on lower).
  toggleRockerByHand();
  assert(!rockerUpperIn && rockerChanges == 2u);
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_consumedMah == expectedChargeAfterPress1);
  assert(g_lastBatteryPct == pctBefore);
  assert(!g_lightNextUpper && g_lightNextUpper == rockerUpperIn);
  assertNoNetworkCalls();

  // Wake 2: second light press (lower, UC1 miss). Flips g_lightNextUpper to
  // upper and charges MAH_PER_LIGHT_PUSH only after completion; still no Wi-Fi.
  const float expectedChargeAfterPress2 =
      expectedChargeAfterPress1 + MAH_PER_LIGHT_PUSH;
  const float pctAfterPress2Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterPress2,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterPress2Acc) == levelAfterPress2);
  startLightWake();
  runLightWake(false);
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterPress1 &&
         wakeTrace.nextUpperAtLightAttach == 0);
  assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterPress1 &&
         wakeTrace.nextUpperAtLightPeak == 0);
  assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterPress1 &&
         wakeTrace.nextUpperAtLightDetach == 0);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress1 &&
         wakeTrace.nextUpperAtLightPowerOff == 0);
  assert(g_lightNextUpper && g_lightNextUpper == !rockerUpperIn);
  assert(!rockerUpperIn && rockerChanges == 2u);
  assert(g_consumedMah == expectedChargeAfterPress2);
  assert(g_lastBatteryPct == pctBefore);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 3: third light press (upper) toggles, confirming re-convergence with
  // still no other wake source and still no Wi-Fi calls.
  const float expectedChargeAfterPress3 =
      expectedChargeAfterPress2 + MAH_PER_LIGHT_PUSH;
  const float pctAfterPress3Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterPress3,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterPress3Acc) == levelAfterPress3);
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress2 &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && g_lightNextUpper == !rockerUpperIn);
  assert(rockerUpperIn && rockerChanges == 3u);
  assert(g_consumedMah == expectedChargeAfterPress3);
  assert(g_lastBatteryPct == pctBefore);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Post-sequence timer wake: confirms firmware's own estimator and outgoing
  // notification path observe all three press charges plus MAH_PER_TIMER_WAKE.
  const float expectedChargeBeforeNotify =
      expectedChargeAfterPress3 + MAH_PER_TIMER_WAKE;
  float expectedChargeAfterTimer = expectedChargeBeforeNotify;
  runTimerWakeWithNotification(levelAfterTimer, timerConnects, timerHttpBeginOk,
                               timerPostCode);
  if (timerConnects) {
    if (timerHttpBeginOk) {
      assertSuccessfulNotification();
    } else {
      assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
      assert(network.beginCalls == 1 && network.statusCalls == 2);
      assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
      assert(network.httpBeginCalls == 1 && network.headerCalls == 0);
      assert(network.postCalls == 0 && network.endCalls == 0);
      assert(!network.staMode && !network.httpStarted);
    }
    expectedChargeAfterTimer += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
  const float pctAfterTimer = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeNotify);
  assert(g_consumedMah == expectedChargeAfterTimer);
  assert(pctAfterTimer < pctBefore &&
         batteryLevel(pctAfterTimer) == levelAfterTimer);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 3u);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Follow-up light press continues normal alternation without Wi-Fi.
  network = StubNetwork();
  startLightWake();
  runLightWake(false);
  assert(g_bootCount == bootAfterCold + 5);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterTimer &&
         wakeTrace.nextUpperAtLightPowerOff == 0);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 4u);
  assert(g_consumedMah == expectedChargeAfterTimer + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterTimer);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testTimerWakeThenHeldLightButtonCrossing(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterWake1, battery::Level levelAfterHeld1,
    battery::Level levelAfterHeld2, battery::Level levelAfterWake4,
    bool wake1Connects, bool wake1HttpBeginOk, int wake1PostCode,
    bool wake4Connects, bool wake4HttpBeginOk, int wake4PostCode) {
  // Configured-notify counterpart of testTimerWakeThenHeldLightButton() (#457,
  // extending #389 held-button and #433 press-after-timer):
  //   - Wake 1 (timer wake, open door, GPIO33 LOW): charges MAH_PER_TIMER_WAKE
  //     (0.3 mAh) before ADC sampling, estimation, and notification. At
  //     1199.625 / 1699.625 mAh, +0.3 mAh stays Ok / Low whereas misordering
  //     press (+0.4 mAh) ahead of timer would prematurely cross into Low /
  //     Replace. Notifies only when levelAfterWake1 != Ok, adds MAH_PER_NOTIFY
  //     only when Wi-Fi connects, re-arms RTC pulldowns + EXT1 ANY_HIGH + 6 h
  //     timer, and sleeps cleanly with wakeExt1Status == 0.
  //   - Wake 2 (immediately held GPIO33, first press): runs pushLightSwitch()
  //     without ADC/door/button reads or Wi-Fi even when crossing into Low or
  //     Replace, keeps charge and g_lightNextUpper unchanged until detach +
  //     rail power-off, adds MAH_PER_LIGHT_PUSH (0.4 mAh), preserves Wake 1's
  //     cached g_lastBatteryPct, re-arms all wake sources, and immediately
  //     latches Wake 3 while GPIO33 remains HIGH (#117).
  //   - Wake 3 (latched re-wake while held, no synthetic tap; GPIO33 released
  //     mid-stroke before sleep): alternates to lower, adds a second
  //     MAH_PER_LIGHT_PUSH after completion without Wi-Fi or estimator refresh
  //     (crossing Low/Replace at 1199.25 / 1699.25 / 1697.75 mAh), re-arms all
  //     wake sources, and leaves wakeExt1Status == 0 once released.
  //   - Wake 4 (follow-up open-door timer wake): observes exact
  //     chargeAfterWake1 + 2 * MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE before
  //     ADC (requiring all 4 wakes at 1198.75 / 1698.75 / 1697.25 mAh),
  //     refreshes g_lastBatteryPct to levelAfterWake4, and notifies.
  //   - Wake 5 (momentary light press): continues alternation without Wi-Fi.
  resetFixture();
  modelDoorExt1Wake = true;
  assert(PIN_LOCK_BUTTON == 32 && PIN_LIGHT_BUTTON == 33 &&
         PIN_DOOR_SENSOR == 35);
  assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: timer wake with GPIO33 LOW applies MAH_PER_TIMER_WAKE before ADC.
  const uint32_t bootAfterCold = g_bootCount;
  const float expectedChargeBeforeWake1Notify =
      chargeBefore + MAH_PER_TIMER_WAKE;
  float expectedChargeAfterWake1 = expectedChargeBeforeWake1Notify;
  if (levelAfterWake1 == battery::Level::Ok) {
    assert(!wake1Connects && !wake1HttpBeginOk && wake1PostCode == 0);
    runBatteryTimerWake(restVolts, battery::Level::Ok);
    assertNoNetworkCalls();
  } else {
    runTimerWakeWithNotification(levelAfterWake1, wake1Connects,
                                 wake1HttpBeginOk, wake1PostCode);
    if (wake1Connects) {
      if (wake1HttpBeginOk) {
        assertSuccessfulNotification();
      } else {
        assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
        assert(network.beginCalls == 1 && network.statusCalls == 2);
        assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
        assert(network.httpBeginCalls == 1 && network.headerCalls == 0);
        assert(network.postCalls == 0 && network.endCalls == 0);
        assert(!network.staMode && !network.httpStarted);
      }
      expectedChargeAfterWake1 += MAH_PER_NOTIFY;
    } else {
      assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
      assert(network.beginCalls == 1);
      assert(network.statusCalls == WIFI_TIMEOUT_MS / 200 + 2);
      assert(network.disconnectCalls == 0 && network.postCalls == 0);
    }
  }
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeWake1Notify);
  assert(g_consumedMah == expectedChargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == levelAfterWake1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Wake 2: immediately press and hold GPIO33 HIGH (upper). No Wi-Fi even if
  // Low or Replace; latches Wake 3 at sleep entry (#117).
  network = StubNetwork();
  const float expectedChargeAfterHeld1 =
      expectedChargeAfterWake1 + MAH_PER_LIGHT_PUSH;
  const float pctAfterHeld1Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterHeld1,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterHeld1Acc) == levelAfterHeld1);
  holdLightButtonAfterSleep();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightAttach == 1);
  assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightPeak == 1);
  assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightDetach == 1);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_consumedMah == expectedChargeAfterHeld1);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assertNoNetworkCalls();

  // Wake 3: immediate latched re-wake (lower, no startLightWake). GPIO33 stays
  // HIGH at wake start and releases mid-stroke before enterDeepSleep().
  const float expectedChargeAfterHeld2 =
      expectedChargeAfterHeld1 + MAH_PER_LIGHT_PUSH;
  const float pctAfterHeld2Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterHeld2,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterHeld2Acc) == levelAfterHeld2);
  runLightWakeReleasingMidStroke(false);
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterHeld1 &&
         wakeTrace.nextUpperAtLightAttach == 0);
  assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterHeld1 &&
         wakeTrace.nextUpperAtLightPeak == 0);
  assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterHeld1 &&
         wakeTrace.nextUpperAtLightDetach == 0);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterHeld1 &&
         wakeTrace.nextUpperAtLightPowerOff == 0);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2u);
  assert(g_consumedMah == expectedChargeAfterHeld2);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 4: follow-up open-door timer wake sees Wake 1 + Held 1 + Held 2 +
  // Wake 4 timer charges in order and notifies levelAfterWake4.
  const float expectedChargeBeforeWake4Notify =
      expectedChargeAfterHeld2 + MAH_PER_TIMER_WAKE;
  float expectedChargeAfterWake4 = expectedChargeBeforeWake4Notify;
  runTimerWakeWithNotification(levelAfterWake4, wake4Connects,
                               wake4HttpBeginOk, wake4PostCode);
  if (wake4Connects) {
    if (wake4HttpBeginOk) {
      assertSuccessfulNotification();
    } else {
      assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
      assert(network.beginCalls == 1 && network.statusCalls == 2);
      assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
      assert(network.httpBeginCalls == 1 && network.headerCalls == 0);
      assert(network.postCalls == 0 && network.endCalls == 0);
      assert(!network.staMode && !network.httpStarted);
    }
    expectedChargeAfterWake4 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.statusCalls == WIFI_TIMEOUT_MS / 200 + 2);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
  const float pctAfterWake4 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeWake4Notify);
  assert(g_consumedMah == expectedChargeAfterWake4);
  assert(pctAfterWake4 < pctAfterWake1 &&
         batteryLevel(pctAfterWake4) == levelAfterWake4);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2u);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Wake 5: follow-up momentary light press continues clean alternation.
  network = StubNetwork();
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 5);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake4 &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 3u);
  assert(g_consumedMah == expectedChargeAfterWake4 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterWake4);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testBatteryResetThenTimerWakeNotifyThenLightPress(
    int adcMilliVolts, battery::Level expectedLevel, bool connects,
    bool httpBeginOk, int postCode) {
  // Configured-notify counterpart of testBatteryResetThenTimerWakeThenLightPress()
  // (#465, extending #371 and #401):
  // With a Low (2240 mV) or Replace (2100 mV) rest voltage and Replace-level
  // prior consumption (0.9 * capacity):
  //   - Wake 1 (battery-reset gesture, door closed): wipes pre-reset charge to
  //     0.0 mAh and caches 100%, skips ADC/door/lock/Wi-Fi, and preserves light
  //     and rocker state.
  //   - Wake 2 (open-door timer wake): adds MAH_PER_TIMER_WAKE before ADC,
  //     evaluates from the zeroed baseline (posting Low rather than Replace at
  //     2240 mV, or Replace at 2100 mV), adds MAH_PER_NOTIFY only when Wi-Fi
  //     connects (even on HTTP begin or POST failure; connect timeout skips
  //     the charge), checks the open door after Wi-Fi off, preserves light
  //     state, and returns to deep sleep.
  //   - Wake 3 (first light press after reset): executes the preserved pending
  //     side without ADC/door/lock/Wi-Fi, holds Wake 2's post-wake charge and
  //     light state through stroke completion, then flips g_lightNextUpper and
  //     adds MAH_PER_LIGHT_PUSH, leaving g_lastBatteryPct at Wake 2's cached
  //     estimate.
  //   - Wake 4 (follow-up open-door timer wake): confirms firmware's estimator
  //     sees Wake 2 + Wake 3 + Wake 4 charges in order and notifies again.
  //   - Wake 5 (second post-reset light press): alternates cleanly without Wi-Fi.
  for (const bool priorTap : {false, true}) {
    resetFixture();
    doorSensorLevel = HIGH;
    batteryAdcMilliVolts = adcMilliVolts;
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah * 0.9f;
    runWake();
    assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
    assert(ledBlinks == 3);
    assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
    assert(!rockerUpperIn && rockerChanges == 0);
    assertNoNetworkCalls();

    if (priorTap) {
      tapLightButton(true);  // Upper -> lower pending.
      assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
    }
    const bool expectedNextUpper = !priorTap;
    const unsigned changesBeforeReset = priorTap ? 1u : 0u;
    const uint32_t bootBeforeReset = g_bootCount;

    // Wake 1: completed battery-reset gesture with door closed clears charge
    // and skips ADC/door/lock/Wi-Fi.
    runBatteryResetWake(8000, 8000);
    assert(g_bootCount == bootBeforeReset + 1);
    assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
    assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
    assert(g_lightNextUpper == expectedNextUpper);
    assert(rockerUpperIn == priorTap && rockerChanges == changesBeforeReset);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);

    // Wake 2: open-door timer wake adds MAH_PER_TIMER_WAKE before ADC and
    // notifies expectedLevel (Low, not Replace, at 2240 mV; Replace at 2100 mV).
    doorSensorLevel = LOW;
    const float restVolts = fixtureRestVolts();
    const float expectedPctAfterTimer = battery::estimatePercent(
        activeProfile(), restVolts, -1.0f, MAH_PER_TIMER_WAKE, LOAD_CELL_MIN_V);
    assert(batteryLevel(expectedPctAfterTimer) == expectedLevel);
    expectNotification(expectedLevel, expectedPctAfterTimer, connects,
                       httpBeginOk, postCode);
    const int adcBeforeWake2 = adcReads;
    const int blinksBeforeWake2 = ledBlinks;
    const uint32_t timeBeforeWake2 = nowMs;
    wakeCause = ESP_SLEEP_WAKEUP_TIMER;
    wakeExt1Status = 0;
    wakeDeadlineMs = timeBeforeWake2 + WIFI_TIMEOUT_MS + 200u;
    runWake();
    wakeDeadlineMs = 0;

    const float expectedChargeAfterWake2 =
        MAH_PER_TIMER_WAKE + (connects ? MAH_PER_NOTIFY : 0.0f);
    const uint32_t wake2Elapsed = nowMs - timeBeforeWake2;
    if (connects) {
      assert(wake2Elapsed < WIFI_TIMEOUT_MS);
      if (httpBeginOk) {
        assertSuccessfulNotification();
        assert(network.chargeAtPost == MAH_PER_TIMER_WAKE);
        assert(network.cachedPctAtPost == expectedPctAfterTimer);
      } else {
        assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
        assert(network.beginCalls == 1 && network.statusCalls == 2);
        assert(network.disconnectCalls == 1 && network.insecureCalls == 1);
        assert(network.httpBeginCalls == 1 && network.headerCalls == 0);
        assert(network.postCalls == 0 && network.endCalls == 0);
        assert(!network.staMode && !network.httpStarted);
      }
    } else {
      assert(wake2Elapsed >= WIFI_TIMEOUT_MS &&
             wake2Elapsed < WIFI_TIMEOUT_MS + 200u);
      assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
      assert(network.beginCalls == 1);
      assert(network.disconnectCalls == 0 && network.postCalls == 0);
    }
    assert(g_bootCount == bootBeforeReset + 2);
    assert(adcReads == adcBeforeWake2 + 16 && ledBlinks == blinksBeforeWake2);
    assert(wakeTrace.chargeAtFirstAdc == MAH_PER_TIMER_WAKE);
    assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
    assert(network.chargeAtWifiStart == MAH_PER_TIMER_WAKE);
    assert(network.cachedPctAtWifiStart == expectedPctAfterTimer);
    assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 0);
    assert(wakeTrace.chargeAtDoorSensorRead == expectedChargeAfterWake2);
    assert(wakeTrace.cachedPctAtDoorSensorRead == expectedPctAfterTimer);
    assert(wakeTrace.wifiOffCallsAtDoorSensorRead == 1);
    assert(wakeTrace.lightAttachCount == 0 && !railEnabledThisWake &&
           commands.empty());
    assert(g_consumedMah == expectedChargeAfterWake2);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lightNextUpper == expectedNextUpper);
    assert(rockerUpperIn == priorTap && rockerChanges == changesBeforeReset);
    assert(g_lockCycleCount == 7);
    assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
    assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
    assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
    assert(timerWakeUs == TIMER_WAKEUP_US);
    assert(wakeCause == 0 && wakeExt1Status == 0);

    // Wake 3: first light press after reset executes expectedNextUpper without
    // ADC/door/lock/Wi-Fi, holds Wake 2's post-wake charge until completion,
    // flips g_lightNextUpper, lands MAH_PER_LIGHT_PUSH, and keeps Wake 2's
    // cached g_lastBatteryPct.
    network = StubNetwork();
    const float expectedChargeAfterWake3 =
        expectedChargeAfterWake2 + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(expectedNextUpper);
    assert(g_bootCount == bootBeforeReset + 3);
    assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterWake2 &&
           wakeTrace.nextUpperAtLightAttach == (expectedNextUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterWake2 &&
           wakeTrace.nextUpperAtLightPeak == (expectedNextUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterWake2 &&
           wakeTrace.nextUpperAtLightDetach == (expectedNextUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake2 &&
           wakeTrace.nextUpperAtLightPowerOff == (expectedNextUpper ? 1 : 0));
    assert(g_lightNextUpper == !expectedNextUpper);
    assert(rockerUpperIn == expectedNextUpper &&
           rockerChanges == changesBeforeReset + 1u);
    assert(g_consumedMah == expectedChargeAfterWake3);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 4: follow-up open-door timer wake sees the exact cumulative charge
    // before ADC and notifies expectedLevel again.
    const float expectedChargeBeforeWake4Notify =
        expectedChargeAfterWake3 + MAH_PER_TIMER_WAKE;
    const float expectedPctAfterWake4 = battery::estimatePercent(
        activeProfile(), restVolts, -1.0f, expectedChargeBeforeWake4Notify,
        LOAD_CELL_MIN_V);
    assert(batteryLevel(expectedPctAfterWake4) == expectedLevel);
    expectNotification(expectedLevel, expectedPctAfterWake4, true, true, 200);
    const int adcBeforeWake4 = adcReads;
    const int blinksBeforeWake4 = ledBlinks;
    wakeCause = ESP_SLEEP_WAKEUP_TIMER;
    wakeExt1Status = 0;
    runWake();

    const float expectedChargeAfterWake4 =
        expectedChargeBeforeWake4Notify + MAH_PER_NOTIFY;
    assertSuccessfulNotification();
    assert(g_bootCount == bootBeforeReset + 4);
    assert(adcReads == adcBeforeWake4 + 16 && ledBlinks == blinksBeforeWake4);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeBeforeWake4Notify);
    assert(network.chargeAtWifiStart == expectedChargeBeforeWake4Notify);
    assert(network.cachedPctAtWifiStart == expectedPctAfterWake4);
    assert(network.chargeAtPost == expectedChargeBeforeWake4Notify);
    assert(network.cachedPctAtPost == expectedPctAfterWake4);
    assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 0);
    assert(wakeTrace.chargeAtDoorSensorRead == expectedChargeAfterWake4);
    assert(g_consumedMah == expectedChargeAfterWake4);
    assert(g_lastBatteryPct == expectedPctAfterWake4);
    assert(g_lightNextUpper == !expectedNextUpper);
    assert(rockerUpperIn == expectedNextUpper &&
           rockerChanges == changesBeforeReset + 1u);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);

    // Wake 5: second post-reset light press alternates cleanly without Wi-Fi.
    network = StubNetwork();
    startLightWake();
    runLightWake(!expectedNextUpper);
    assert(g_bootCount == bootBeforeReset + 5);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake4 &&
           wakeTrace.nextUpperAtLightPowerOff == (!expectedNextUpper ? 1 : 0));
    assert(g_lightNextUpper == expectedNextUpper);
    assert(rockerUpperIn == !expectedNextUpper &&
           rockerChanges == changesBeforeReset + 2u);
    assert(g_consumedMah == expectedChargeAfterWake4 + MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == expectedPctAfterWake4);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();
  }
}
#else
void testLockShortPressWithDoorOpenThenTimerWakeCrossingDisabled(
    float chargeBefore, battery::Level levelBefore,
    battery::Level expectedLevel) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 12;
  g_consumedMah = chargeBefore;
  runWake();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore);
  assert(g_lastBatteryPct == pctBefore && batteryLevel(pctBefore) == levelBefore);
  assertNoNetworkCalls();

  // Wake 1: open-door lock short press skips actuation and leaves charge unchanged.
  const uint32_t bootAfterCold = g_bootCount;
  runLockShortPressWake(200);
  assert(g_bootCount == bootAfterCold + 1);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);

  // Wake 2: later timer wake with door still open adds MAH_PER_TIMER_WAKE,
  // crosses the threshold with notifications disabled, skips lock actuation,
  // and returns to deep sleep.
  runBatteryTimerWake(fixtureRestVolts(), expectedLevel);
  assert(g_bootCount == bootAfterCold + 2);
  assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE);
  assert(g_lastBatteryPct < pctBefore);
  assert(g_lockCycleCount == 12);
  assertNoNetworkCalls();
}

void testTimerWakeCrossingWithHeldLightButtonDisabled(
    float chargeBefore, battery::Level levelBefore,
    battery::Level expectedLevel) {
  // Default-config (#227) counterpart: timer wake crosses into Low/Replace
  // while GPIO33 is held HIGH, charges only MAH_PER_TIMER_WAKE without Wi-Fi
  // or light actuation, and latches an immediate EXT1 light re-wake.
  resetFixture();
  assert(PIN_LIGHT_BUTTON == 33 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore);
  assert(g_lastBatteryPct == pctBefore && batteryLevel(pctBefore) == levelBefore);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  lightButtonHeld = true;
  runBatteryTimerWake(fixtureRestVolts(), expectedLevel, lightWakeBit);
  const float pctAfterTimer = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE);
  assert(pctAfterTimer < pctBefore);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assertNoNetworkCalls();

  // Immediate EXT1 re-wake runs the light press without changing cached pct.
  lightButtonHeld = false;
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah ==
         chargeBefore + MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterTimer);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testTimerWakeCrossingThenBatteryResetDisabled(
    float chargeBefore, battery::Level levelBefore,
    battery::Level expectedLevel) {
  // Default-config counterpart of testTimerWakeCrossingThenBatteryReset():
  // Wake 1 (timer wake) adds MAH_PER_TIMER_WAKE before ADC/estimation and
  // crosses into Low/Replace with notifications disabled. Wake 2 (immediate
  // battery-reset gesture, no presses between, door closed) clears the
  // accumulator to 0.0 mAh and caches 100% without ADC/lock/Wi-Fi. Wake 3
  // (post-reset timer wake) classifies as Ok from MAH_PER_TIMER_WAKE alone,
  // and Wake 4 (first post-reset light press) defaults to upper.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore);
  assert(g_lastBatteryPct == pctBefore && batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: open-door timer wake crosses threshold with notifications disabled.
  const uint32_t bootAfterCold = g_bootCount;
  runBatteryTimerWake(fixtureRestVolts(), expectedLevel);
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeBefore + MAH_PER_TIMER_WAKE);
  assert(g_consumedMah == chargeBefore + MAH_PER_TIMER_WAKE);
  assert(pctAfterWake1 < pctBefore);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();

  // Wake 2: immediate battery-reset gesture with door closed and no presses
  // between. Clears prior + timer charge to 0.0 mAh and caches 100%.
  doorSensorLevel = HIGH;
  runBatteryResetWake(8000, 8000);
  assert(g_bootCount == bootAfterCold + 2);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Wake 3: post-reset open-door timer wake sees only MAH_PER_TIMER_WAKE and
  // classifies as Ok.
  doorSensorLevel = LOW;
  runBatteryTimerWake(fixtureRestVolts(), battery::Level::Ok);
  const float pctAfterPostResetTimer = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == MAH_PER_TIMER_WAKE);
  assert(g_consumedMah == MAH_PER_TIMER_WAKE);
  assert(pctAfterPostResetTimer > pctAfterWake1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();

  // Wake 4: first post-reset light press defaults to upper.
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 4);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah == MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterPostResetTimer);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testBatteryResetWithHeldLightButtonLowVoltageDisabled() {
  // Default-config counterpart of testBatteryResetWithHeldLightButtonLowVoltageNotify():
  // With a Low rest voltage (2240 mV), Replace-level prior charge, open door,
  // and notifications disabled, the battery-reset gesture clears charge to
  // 0.0 mAh and caches 100%, immediately latches EXT1 light re-wakes while
  // GPIO33 is held (#117), and a subsequent open-door timer wake classifies as
  // Low (not Replace) from the fresh post-reset charge with no Wi-Fi calls.
  for (const uint64_t initialWakeStatus :
       {lockWakeBit, lockWakeBit | lightWakeBit}) {
    resetFixture();
    modelDoorExt1Wake = true;
    batteryAdcMilliVolts = 2240;  // Rest voltage alone gives Low.
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah * 0.9f;
    runWake();
    assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
    assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
    assertNoNetworkCalls();

    // Wake 1: battery-reset gesture completes while GPIO33 is held HIGH.
    const uint32_t bootAfterCold = g_bootCount;
    lightButtonHeld = true;
    runBatteryResetWake(8000, 8000, initialWakeStatus);
    assert(g_bootCount == bootAfterCold + 1);
    assert(digitalRead(PIN_LOCK_BUTTON) == LOW && isLightButtonHigh());
    assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
    assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);

    // Wake 2: immediate EXT1 light re-wake while GPIO33 remains held HIGH.
    runLightWake(true);
    assert(g_bootCount == bootAfterCold + 2);
    assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
    assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == 100.0f);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
    assertNoNetworkCalls();

    // Wake 3: second latched light re-wake; release GPIO33 before sleep.
    lightButtonHeld = false;
    runLightWake(false);
    assert(g_bootCount == bootAfterCold + 3);
    assert(!rockerUpperIn && rockerChanges == 2 && g_lightNextUpper);
    assert(g_consumedMah == 2.0f * MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == 100.0f);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 4: separate open-door timer wake sees the post-reset accumulator
    // and classifies as Low (not Replace) without Wi-Fi/HTTP calls.
    const float expectedCharge = 2.0f * MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE;
    const float expectedPct = battery::estimatePercent(
        activeProfile(), fixtureRestVolts(), -1.0f, expectedCharge,
        LOAD_CELL_MIN_V);
    assert(batteryLevel(expectedPct) == battery::Level::Low);
    runBatteryTimerWake(fixtureRestVolts(), battery::Level::Low);
    assert(g_bootCount == bootAfterCold + 4);
    assert(wakeTrace.chargeAtFirstAdc == expectedCharge);
    assert(g_consumedMah == expectedCharge);
    assert(g_lastBatteryPct == expectedPct);
    assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2);
    assert(g_lockCycleCount == 7);
    assertNoNetworkCalls();
  }
}

void testNotificationAttemptAtLowDisabled() {
  reachLowWithLightPresses();
  // Shipped default config: the timer wake at Low updates the estimate and
  // charges only MAH_PER_TIMER_WAKE, with no network calls.
  runBatteryTimerWake(fixtureRestVolts(), battery::Level::Low);
  assertNoNetworkCalls();
  assertNextLightPressStillWorks();
}

void testLightCrossesIntoLowSameWakeNotifyDisabled() {
  for (const uint64_t secondWakeBit : {doorWakeBit, lockWakeBit}) {
    for (const bool lockCloses : {true, false}) {
      runLightCrossesIntoLowSameWake(secondWakeBit, lockCloses, false, false, 0);
      allowLockServo = false;
      assertNextLightPressStillWorks();
    }
  }
}

void testLightCrossesIntoReplaceSameWakeNotifyDisabled() {
  for (const uint64_t secondWakeBit : {doorWakeBit, lockWakeBit}) {
    for (const bool lockCloses : {true, false}) {
      runLightCrossesIntoReplaceSameWake(secondWakeBit, lockCloses, false, false, 0);
      allowLockServo = false;
      assertNextLightPressStillWorks();
    }
  }
}

void testLightPressDoorClosesMidStrokeCrossingDisabled(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterLight, battery::Level expectedWake2Level,
    bool lockCloses) {
  // Default-config counterpart of testLightPressDoorClosesMidStrokeCrossing():
  // verifies the exact Wake 1 -> Wake 2 charge ordering across Low and Replace
  // boundaries with notifications disabled.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assertNoNetworkCalls();

  const float chargeAfterLight = chargeBefore + MAH_PER_LIGHT_PUSH;
  const float pctAfterLight = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAfterLight, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterLight) == levelAfterLight);

  // Wake 1: door closes mid-outbound during the light press.
  const uint32_t bootBeforeLight = g_bootCount;
  modelDoorExt1Wake = true;
  allowLockServo = false;
  closeDoorAt = CloseDoorAt::Outbound;
  startLightWake();
  runLightWake(true);
  assert(closeDoorAt == CloseDoorAt::None && wakeTrace.doorClosedMidStroke);
  assert(wakeTrace.chargeAtDoorClose == chargeBefore);
  assert(doorSensorLevel == HIGH);
  assert(g_bootCount == bootBeforeLight + 1);
  assert(rockerUpperIn && rockerChanges == 1 && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterLight && g_lastBatteryPct == pctBefore);
  assert(g_lockCycleCount == 7 && !lockSwitchClosed);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
  assertNoNetworkCalls();

  // Wake 2: latched door-sensor wake locks, updates estimate, blinks; no Wi-Fi.
  runLatchedDoorLockWake(lockCloses, expectedWake2Level, false, false, 0);
  const float expectedFinalCharge =
      chargeAfterLight + (lockCloses ? MAH_PER_LOCK_CYCLE : 0.0f);
  assert(g_bootCount == bootBeforeLight + 2);
  assert(g_consumedMah == expectedFinalCharge);
  assert(g_lastBatteryPct < pctBefore);
  assert(g_lockCycleCount == (lockCloses ? 8u : 7u));
  assertNoNetworkCalls();

  // Follow-up light press still alternates cleanly.
  allowLockServo = false;
  const float pctAfterWake2 = g_lastBatteryPct;
  startLightWake();
  runLightWake(false);
  assert(!rockerUpperIn && rockerChanges == 2 && g_lightNextUpper);
  assert(g_consumedMah == expectedFinalCharge + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterWake2);
  assertNoNetworkCalls();
}

void testTwoTimerWakesWithManualToggleCrossingDisabled(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterWake1, battery::Level levelAfterWake2) {
  // Default-config counterpart of testTwoTimerWakesWithManualToggleCrossing():
  // both consecutive timer charges are required to cross into levelAfterWake2
  // on Wake 2 with notifications disabled, the manual toggle between them
  // leaves g_lightNextUpper untouched, and the next light presses re-converge.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: first timer wake stays at levelAfterWake1.
  const uint32_t bootAfterCold = g_bootCount;
  const float expectedChargeAfterWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  runBatteryTimerWake(fixtureRestVolts(), levelAfterWake1);
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterWake1);
  assert(g_consumedMah == expectedChargeAfterWake1);
  assert(pctAfterWake1 < pctBefore);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();

  // Manual toggle between the two consecutive timer wakes.
  toggleRockerByHand();
  assert(rockerUpperIn && rockerChanges == 1u);
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_consumedMah == expectedChargeAfterWake1);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lightNextUpper && g_lightNextUpper == rockerUpperIn);

  // Wake 2: second consecutive timer wake crosses into levelAfterWake2.
  const float expectedChargeAfterWake2 =
      expectedChargeAfterWake1 + MAH_PER_TIMER_WAKE;
  runBatteryTimerWake(fixtureRestVolts(), levelAfterWake2);
  const float pctAfterWake2 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterWake2);
  assert(g_consumedMah == expectedChargeAfterWake2);
  assert(pctAfterWake2 < pctAfterWake1);
  assert(g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();

  // Re-converging light presses after the sequence.
  tapLightButton(false);
  const float expectedChargeAfterMiss =
      expectedChargeAfterWake2 + MAH_PER_LIGHT_PUSH;
  assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
  assert(g_consumedMah == expectedChargeAfterMiss);
  assert(g_lastBatteryPct == pctAfterWake2);
  assertNoNetworkCalls();

  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 2u && g_lightNextUpper);
  assert(g_consumedMah == expectedChargeAfterMiss + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterWake2);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();
}

void testTimerWakeThenLightPressCrossingDisabled(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterWake1, battery::Level levelAfterLight,
    battery::Level levelAfterWake3) {
  // Default-config (notifications disabled) counterpart of
  // testTimerWakeThenLightPressCrossing() (#433): pins timer charge before
  // press charge, light state flip and press charge only after the stroke
  // completes, cached estimate behaviour, and return to deep sleep with no
  // network calls across Ok -> Low and Low -> Replace boundaries.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: timer wake charges MAH_PER_TIMER_WAKE before ADC and sleeps.
  const uint32_t bootAfterCold = g_bootCount;
  const float expectedChargeAfterWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  runBatteryTimerWake(restVolts, levelAfterWake1);
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterWake1);
  assert(g_consumedMah == expectedChargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == levelAfterWake1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 2: immediate light press completes, flips state and charges
  // MAH_PER_LIGHT_PUSH only after completion, leaves cached pct untouched,
  // and returns to deep sleep.
  const float expectedChargeAfterLight =
      expectedChargeAfterWake1 + MAH_PER_LIGHT_PUSH;
  const float pctAfterLightAccumulator = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterLight,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterLightAccumulator) == levelAfterLight);
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightAttach == 1);
  assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightPeak == 1);
  assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightDetach == 1);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_consumedMah == expectedChargeAfterLight);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 3: follow-up open-door timer wake integrates all prior charges and
  // updates g_lastBatteryPct to levelAfterWake3 without network calls.
  const float expectedChargeAfterWake3 =
      expectedChargeAfterLight + MAH_PER_TIMER_WAKE;
  runBatteryTimerWake(restVolts, levelAfterWake3);
  const float pctAfterWake3 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterWake3);
  assert(g_consumedMah == expectedChargeAfterWake3);
  assert(pctAfterWake3 < pctAfterWake1 &&
         batteryLevel(pctAfterWake3) == levelAfterWake3);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 4: follow-up light press alternates cleanly to lower.
  startLightWake();
  runLightWake(false);
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake3 &&
         wakeTrace.nextUpperAtLightPowerOff == 0);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2u);
  assert(g_consumedMah == expectedChargeAfterWake3 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterWake3);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testTwoLightPressesWithManualToggleCrossingDisabled(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterPress1, battery::Level levelAfterPress2,
    battery::Level levelAfterPress3, battery::Level levelAfterTimer) {
  // Default-config (notifications disabled) counterpart of
  // testTwoLightPressesWithManualToggleCrossing() (#441): pins two light
  // presses in a row with a manual toggle between them and no other wake
  // source across Ok -> Low and Low -> Replace boundaries, re-convergence on
  // the third press, and cumulative press charge integration on a separate
  // post-sequence timer wake with no network calls.
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: first light press (upper).
  const uint32_t bootAfterCold = g_bootCount;
  const float expectedChargeAfterPress1 = chargeBefore + MAH_PER_LIGHT_PUSH;
  const float pctAfterPress1Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterPress1,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterPress1Acc) == levelAfterPress1);
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtLightAttach == chargeBefore &&
         wakeTrace.nextUpperAtLightAttach == 1);
  assert(wakeTrace.chargeAtLightPeak == chargeBefore &&
         wakeTrace.nextUpperAtLightPeak == 1);
  assert(wakeTrace.chargeAtLightDetach == chargeBefore &&
         wakeTrace.nextUpperAtLightDetach == 1);
  assert(wakeTrace.chargeAtLightPowerOff == chargeBefore &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_consumedMah == expectedChargeAfterPress1);
  assert(g_lastBatteryPct == pctBefore);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Manual toggle between the two light presses.
  toggleRockerByHand();
  assert(!rockerUpperIn && rockerChanges == 2u);
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_consumedMah == expectedChargeAfterPress1);
  assert(g_lastBatteryPct == pctBefore);
  assert(!g_lightNextUpper && g_lightNextUpper == rockerUpperIn);
  assertNoNetworkCalls();

  // Wake 2: second light press (lower, UC1 miss) flips state and charges
  // MAH_PER_LIGHT_PUSH only after completion.
  const float expectedChargeAfterPress2 =
      expectedChargeAfterPress1 + MAH_PER_LIGHT_PUSH;
  const float pctAfterPress2Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterPress2,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterPress2Acc) == levelAfterPress2);
  startLightWake();
  runLightWake(false);
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterPress1 &&
         wakeTrace.nextUpperAtLightAttach == 0);
  assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterPress1 &&
         wakeTrace.nextUpperAtLightPeak == 0);
  assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterPress1 &&
         wakeTrace.nextUpperAtLightDetach == 0);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress1 &&
         wakeTrace.nextUpperAtLightPowerOff == 0);
  assert(g_lightNextUpper && g_lightNextUpper == !rockerUpperIn);
  assert(!rockerUpperIn && rockerChanges == 2u);
  assert(g_consumedMah == expectedChargeAfterPress2);
  assert(g_lastBatteryPct == pctBefore);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 3: third light press (upper) toggles, confirming re-convergence.
  const float expectedChargeAfterPress3 =
      expectedChargeAfterPress2 + MAH_PER_LIGHT_PUSH;
  const float pctAfterPress3Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterPress3,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterPress3Acc) == levelAfterPress3);
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterPress2 &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && g_lightNextUpper == !rockerUpperIn);
  assert(rockerUpperIn && rockerChanges == 3u);
  assert(g_consumedMah == expectedChargeAfterPress3);
  assert(g_lastBatteryPct == pctBefore);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Post-sequence timer wake refreshes g_lastBatteryPct from all three press
  // charges plus MAH_PER_TIMER_WAKE without network calls.
  const float expectedChargeAfterTimer =
      expectedChargeAfterPress3 + MAH_PER_TIMER_WAKE;
  runBatteryTimerWake(restVolts, levelAfterTimer);
  const float pctAfterTimer = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterTimer);
  assert(g_consumedMah == expectedChargeAfterTimer);
  assert(pctAfterTimer < pctBefore &&
         batteryLevel(pctAfterTimer) == levelAfterTimer);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 3u);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Follow-up light press continues normal alternation.
  startLightWake();
  runLightWake(false);
  assert(g_bootCount == bootAfterCold + 5);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterTimer &&
         wakeTrace.nextUpperAtLightPowerOff == 0);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 4u);
  assert(g_consumedMah == expectedChargeAfterTimer + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterTimer);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testTimerWakeThenHeldLightButtonCrossingDisabled(
    float chargeBefore, battery::Level levelBefore,
    battery::Level levelAfterWake1, battery::Level levelAfterHeld1,
    battery::Level levelAfterHeld2, battery::Level levelAfterWake4) {
  // Default-config (notifications disabled) counterpart of
  // testTimerWakeThenHeldLightButtonCrossing() (#457): pins timer charge
  // before held-button press charges, armed wake sources and #117 retrigger
  // while GPIO33 is held, light state flip and press charge only after each
  // stroke completes, cached estimator behaviour, and follow-up timer
  // integration across Ok -> Low and Low -> Replace with no Wi-Fi calls.
  resetFixture();
  modelDoorExt1Wake = true;
  assert(PIN_LOCK_BUTTON == 32 && PIN_LIGHT_BUTTON == 33 &&
         PIN_DOOR_SENSOR == 35);
  assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == levelBefore);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: open-door timer wake with GPIO33 LOW charges MAH_PER_TIMER_WAKE
  // before ADC and sleeps cleanly.
  const uint32_t bootAfterCold = g_bootCount;
  const float expectedChargeAfterWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  runBatteryTimerWake(restVolts, levelAfterWake1);
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterWake1);
  assert(g_consumedMah == expectedChargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == levelAfterWake1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 2: immediately press and hold GPIO33 HIGH (upper). Flips state and
  // adds MAH_PER_LIGHT_PUSH only after completion, preserves cached pct, and
  // latches Wake 3 while held (#117).
  const float expectedChargeAfterHeld1 =
      expectedChargeAfterWake1 + MAH_PER_LIGHT_PUSH;
  const float pctAfterHeld1Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterHeld1,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterHeld1Acc) == levelAfterHeld1);
  holdLightButtonAfterSleep();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightAttach == 1);
  assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightPeak == 1);
  assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightDetach == 1);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake1 &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_consumedMah == expectedChargeAfterHeld1);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assertNoNetworkCalls();

  // Wake 3: immediate latched re-wake (lower, no startLightWake). GPIO33 drops
  // LOW mid-stroke before enterDeepSleep(), leaving no further re-wake latched.
  const float expectedChargeAfterHeld2 =
      expectedChargeAfterHeld1 + MAH_PER_LIGHT_PUSH;
  const float pctAfterHeld2Acc = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, expectedChargeAfterHeld2,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterHeld2Acc) == levelAfterHeld2);
  runLightWakeReleasingMidStroke(false);
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtLightAttach == expectedChargeAfterHeld1 &&
         wakeTrace.nextUpperAtLightAttach == 0);
  assert(wakeTrace.chargeAtLightPeak == expectedChargeAfterHeld1 &&
         wakeTrace.nextUpperAtLightPeak == 0);
  assert(wakeTrace.chargeAtLightDetach == expectedChargeAfterHeld1 &&
         wakeTrace.nextUpperAtLightDetach == 0);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterHeld1 &&
         wakeTrace.nextUpperAtLightPowerOff == 0);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2u);
  assert(g_consumedMah == expectedChargeAfterHeld2);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 4: follow-up open-door timer wake integrates all prior charges and
  // updates g_lastBatteryPct to levelAfterWake4 with no network calls.
  const float expectedChargeAfterWake4 =
      expectedChargeAfterHeld2 + MAH_PER_TIMER_WAKE;
  runBatteryTimerWake(restVolts, levelAfterWake4);
  const float pctAfterWake4 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterWake4);
  assert(g_consumedMah == expectedChargeAfterWake4);
  assert(pctAfterWake4 < pctAfterWake1 &&
         batteryLevel(pctAfterWake4) == levelAfterWake4);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2u);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 5: follow-up momentary light press continues clean alternation.
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 5);
  assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake4 &&
         wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 3u);
  assert(g_consumedMah == expectedChargeAfterWake4 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAfterWake4);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testBatteryResetThenTimerWakeLowVoltageThenLightPressDisabled(
    int adcMilliVolts, battery::Level expectedLevel) {
  // Default-config (notifications disabled) counterpart of
  // testBatteryResetThenTimerWakeNotifyThenLightPress() (#465):
  // With a Low (2240 mV) or Replace (2100 mV) rest voltage and Replace-level
  // prior consumption, Wake 1 (battery reset, door closed) clears charge to
  // 0.0 mAh and caches 100%, Wake 2 (open-door timer wake) classifies
  // expectedLevel (Low rather than Replace at 2240 mV; Replace at 2100 mV)
  // from MAH_PER_TIMER_WAKE alone with zero network calls, Wake 3 (first
  // post-reset light press) executes the preserved pending side, lands
  // MAH_PER_LIGHT_PUSH after completion, and keeps Wake 2's cached estimate,
  // Wake 4 verifies cumulative integration on a follow-up timer wake, and
  // Wake 5 alternates cleanly to the opposite side.
  for (const bool priorTap : {false, true}) {
    resetFixture();
    doorSensorLevel = HIGH;
    batteryAdcMilliVolts = adcMilliVolts;
    g_lockCycleCount = 7;
    g_consumedMah = activeProfile().capacityMah * 0.9f;
    runWake();
    assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
    assert(ledBlinks == 3);
    assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
    assert(!rockerUpperIn && rockerChanges == 0);
    assertNoNetworkCalls();

    if (priorTap) {
      tapLightButton(true);  // Upper -> lower pending.
      assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
    }
    const bool expectedNextUpper = !priorTap;
    const unsigned changesBeforeReset = priorTap ? 1u : 0u;
    const uint32_t bootBeforeReset = g_bootCount;

    // Wake 1: battery-reset gesture clears charge and skips ADC/door/lock/Wi-Fi.
    runBatteryResetWake(8000, 8000);
    assert(g_bootCount == bootBeforeReset + 1);
    assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
    assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
    assert(g_lightNextUpper == expectedNextUpper);
    assert(rockerUpperIn == priorTap && rockerChanges == changesBeforeReset);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);

    // Wake 2: open-door timer wake classifies expectedLevel from the zeroed
    // baseline with MAH_PER_TIMER_WAKE alone and zero network calls.
    doorSensorLevel = LOW;
    const float restVolts = fixtureRestVolts();
    const float expectedPctAfterTimer = battery::estimatePercent(
        activeProfile(), restVolts, -1.0f, MAH_PER_TIMER_WAKE, LOAD_CELL_MIN_V);
    assert(batteryLevel(expectedPctAfterTimer) == expectedLevel);
    runBatteryTimerWake(restVolts, expectedLevel);
    assert(g_bootCount == bootBeforeReset + 2);
    assert(wakeTrace.chargeAtFirstAdc == MAH_PER_TIMER_WAKE);
    assert(g_consumedMah == MAH_PER_TIMER_WAKE);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lightNextUpper == expectedNextUpper);
    assert(rockerUpperIn == priorTap && rockerChanges == changesBeforeReset);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 3: first post-reset light press executes expectedNextUpper, holds
    // charge and light state through stroke completion, then flips state and
    // adds MAH_PER_LIGHT_PUSH while keeping Wake 2's cached estimate.
    const float expectedChargeAfterWake3 =
        MAH_PER_TIMER_WAKE + MAH_PER_LIGHT_PUSH;
    startLightWake();
    runLightWake(expectedNextUpper);
    assert(g_bootCount == bootBeforeReset + 3);
    assert(wakeTrace.chargeAtLightAttach == MAH_PER_TIMER_WAKE &&
           wakeTrace.nextUpperAtLightAttach == (expectedNextUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightPeak == MAH_PER_TIMER_WAKE &&
           wakeTrace.nextUpperAtLightPeak == (expectedNextUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightDetach == MAH_PER_TIMER_WAKE &&
           wakeTrace.nextUpperAtLightDetach == (expectedNextUpper ? 1 : 0));
    assert(wakeTrace.chargeAtLightPowerOff == MAH_PER_TIMER_WAKE &&
           wakeTrace.nextUpperAtLightPowerOff == (expectedNextUpper ? 1 : 0));
    assert(g_lightNextUpper == !expectedNextUpper);
    assert(rockerUpperIn == expectedNextUpper &&
           rockerChanges == changesBeforeReset + 1u);
    assert(g_consumedMah == expectedChargeAfterWake3);
    assert(g_lastBatteryPct == expectedPctAfterTimer);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 4: follow-up open-door timer wake integrates all post-reset charges
    // with zero network calls.
    const float expectedChargeAfterWake4 =
        expectedChargeAfterWake3 + MAH_PER_TIMER_WAKE;
    runBatteryTimerWake(restVolts, expectedLevel);
    const float pctAfterWake4 = g_lastBatteryPct;
    assert(g_bootCount == bootBeforeReset + 4);
    assert(wakeTrace.chargeAtFirstAdc == expectedChargeAfterWake4);
    assert(g_consumedMah == expectedChargeAfterWake4);
    assert(g_lightNextUpper == !expectedNextUpper);
    assert(rockerUpperIn == expectedNextUpper &&
           rockerChanges == changesBeforeReset + 1u);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 5: second post-reset light press alternates cleanly.
    startLightWake();
    runLightWake(!expectedNextUpper);
    assert(g_bootCount == bootBeforeReset + 5);
    assert(wakeTrace.chargeAtLightPowerOff == expectedChargeAfterWake4 &&
           wakeTrace.nextUpperAtLightPowerOff == (!expectedNextUpper ? 1 : 0));
    assert(g_lightNextUpper == expectedNextUpper);
    assert(rockerUpperIn == !expectedNextUpper &&
           rockerChanges == changesBeforeReset + 2u);
    assert(g_consumedMah == expectedChargeAfterWake4 + MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == pctAfterWake4);
    assert(g_lockCycleCount == 7);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();
  }
}
#endif

// Timer wake that crosses the estimator into Replace while the door reads open
// (GPIO35 low), followed by a light press (#504). Builds on the Replace rows of
// testTimerWakeThenLightPressCrossing*() with a dedicated boundary: at
// 1699.75 mAh the fixture reads Low, and only MAH_PER_TIMER_WAKE (charged before
// the ADC sample and classification) lifts the estimate to Replace. Charging the
// timer cost after classifying would leave this wake at Low. Pins:
//   - the timer wake skips the lock path (no servo, no rail, no LED blinks);
//   - the Replace crossing is classified, cached, and (when configured)
//     notified in that wake, with the notify charge added after classification;
//   - the following light press runs without ADC/Wi-Fi/LED indication, charges
//     MAH_PER_LIGHT_PUSH only after the stroke, and leaves the cached estimate.
void testTimerWakeReplaceCrossingDoorOpenThenLightPress(bool connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  g_lockCycleCount = 7;
  const float chargeBefore = 1699.75f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assertNoNetworkCalls();

  // The timer charge is what crosses the boundary; the press charge is not
  // applied yet, and the notify charge is applied after classification.
  const float chargeAtClassification = chargeBefore + MAH_PER_TIMER_WAKE;
  const float pctAtClassification = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtClassification,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtClassification) == battery::Level::Replace);
  assert(pctAtClassification < pctBefore);

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;
  const unsigned changesBefore = rockerChanges;
  const bool nextUpperBefore = g_lightNextUpper;
  float chargeAfterWake1 = chargeAtClassification;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, connects, connects,
                               connects ? 200 : 0);
  if (connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  assert(!connects);
  assert(!notifyConfigured());
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtClassification);
  assert(g_lastBatteryPct == pctAtClassification);
  assert(g_consumedMah == chargeAfterWake1);
  // Lock path skipped for the open door: no servo, no rail, no indication.
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty());
  assert(!railEnabledThisWake && commands.empty());
  assert(ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(g_lightNextUpper == nextUpperBefore && !rockerUpperIn &&
         rockerChanges == changesBefore);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Light press in the next wake behaves like any other press at Replace.
  network = StubNetwork();
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterWake1 &&
         wakeTrace.chargeAtLightPeak == chargeAfterWake1 &&
         wakeTrace.chargeAtLightDetach == chargeAfterWake1 &&
         wakeTrace.chargeAtLightPowerOff == chargeAfterWake1);
  assert(!g_lightNextUpper && rockerUpperIn &&
         rockerChanges == changesBefore + 1);
  assert(g_consumedMah == chargeAfterWake1 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtClassification);
  assert(ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();  // Replace is not re-notified by the light wake.
}

// Timer wake that crosses the estimator into Low while the door reads open
// (GPIO35 low), followed by a light press (#527). At 1199.875 mAh the fixture
// reads Ok, and only MAH_PER_TIMER_WAKE (charged before the ADC sample and
// classification) lifts the estimate to Low. Pins, in both notification
// configurations:
//   - the timer wake skips the lock path (no servo, no rail, no commands, no
//     LED blinks) and reads the door sensor once;
//   - the Low crossing is classified, cached and (when configured) notified in
//     that wake, with the notify charge added after classification;
//   - the following light press runs without ADC/Wi-Fi/LED indication, charges
//     MAH_PER_LIGHT_PUSH only after the stroke, and leaves the cached estimate.
void testTimerWakeLowCrossingDoorOpenThenLightPress(bool connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  const float chargeBefore = 1199.875f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Ok);
  assertNoNetworkCalls();

  const float chargeAtClassification = chargeBefore + MAH_PER_TIMER_WAKE;
  const float pctAtClassification = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtClassification,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtClassification) == battery::Level::Low);
  assert(pctAtClassification < pctBefore);

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;
  const unsigned changesBefore = rockerChanges;
  const bool nextUpperBefore = g_lightNextUpper;
  float chargeAfterWake1 = chargeAtClassification;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, connects, connects,
                               connects ? 200 : 0);
  if (connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  assert(!connects);
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtClassification);
  assert(g_lastBatteryPct == pctAtClassification);
  assert(g_consumedMah == chargeAfterWake1);
  assert(wakeTrace.doorSensorReads == 1);
  // Lock path skipped for the open door: no servo, no rail, no indication.
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty());
  assert(!railEnabledThisWake && commands.empty());
  assert(ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7 && !lockSwitchClosed);
  assert(g_lightNextUpper == nextUpperBefore && !rockerUpperIn &&
         rockerChanges == changesBefore);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Light press in the next wake behaves like any other press at Low.
  network = StubNetwork();
  const int adcBeforePress = adcReads;
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(adcReads == adcBeforePress);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterWake1 &&
         wakeTrace.chargeAtLightPeak == chargeAfterWake1 &&
         wakeTrace.chargeAtLightDetach == chargeAfterWake1 &&
         wakeTrace.chargeAtLightPowerOff == chargeAfterWake1);
  assert(!g_lightNextUpper && rockerUpperIn &&
         rockerChanges == changesBefore + 1);
  assert(g_consumedMah == chargeAfterWake1 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtClassification);
  assert(ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();  // Low is not re-notified by the light wake.
}

// Lock-button short press with the door closed (GPIO35 high) that crosses the
// estimator into Low (#529). At 1199.5 mAh the fixture reads Ok, and only the
// wake's own MAH_PER_LOCK_CYCLE (charged once the lock is confirmed, before the
// rest ADC sample) lifts the estimate to Low. EXT1 wakes add no timer charge.
// Pins, in both notification configurations:
//   - the short press is released before the reset gesture completes, so the
//     wake falls through to the lock sequence: one lock, one door read, a
//     loaded ADC sample that still sees the pre-lock charge;
//   - the rest ADC, classification, cache, 2 Low blinks and the (configured)
//     Wi-Fi start/POST all see MAH_PER_LOCK_CYCLE, and MAH_PER_NOTIFY is only
//     charged afterwards when the POST connects;
//   - the following light press runs without ADC/Wi-Fi/LED indication,
//     charges MAH_PER_LIGHT_PUSH only after the stroke, and keeps the cache.
void testLockShortPressLowCrossingDoorClosedThenLightPress(bool connects) {
  resetFixture();
  doorSensorLevel = HIGH;
  allowLockServo = true;
  lockSwitchCloses = true;
  assert(PIN_DOOR_SENSOR == 35 && PIN_LOCK_BUTTON == 32);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  const float chargeBefore = 1199.5f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Ok);
  assertNoNetworkCalls();

  const float chargeAtEstimate = chargeBefore + MAH_PER_LOCK_CYCLE;
  const float loadedCellVolts = restVolts / cellCount();
  assert(loadedCellVolts >= LOAD_CELL_MIN_V);
  const float pctAtEstimate = battery::estimatePercent(
      activeProfile(), restVolts, loadedCellVolts, chargeAtEstimate,
      LOAD_CELL_MIN_V);
  assert(pctAtEstimate < pctBefore);
  assert(batteryLevel(pctAtEstimate) == battery::Level::Low);
  // Without the lock charge the same estimate would stay Ok.
  assert(batteryLevel(battery::estimatePercent(
             activeProfile(), restVolts, loadedCellVolts, chargeBefore,
             LOAD_CELL_MIN_V)) == battery::Level::Ok);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  expectNotification(battery::Level::Low, pctAtEstimate, connects, connects,
                     connects ? 200 : 0);
#else
  assert(!connects);
#endif

  const uint32_t bootBefore = g_bootCount;
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const unsigned changesBefore = rockerChanges;
  const bool nextUpperBefore = g_lightNextUpper;
  const uint32_t timeBefore = nowMs;
  (void)timeBefore;  // Only the configured build checks Wi-Fi timing.
  // Short press: released before the 5 s reset gesture completes.
  lockButtonReleaseMs = nowMs + kWakeStartupMs + 200u;
  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = lockWakeBit;
  runWake();

  assert(g_bootCount == bootBefore + 1);
  assert(wakeTrace.lockButtonReads > 0 && wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.lightAttachCount == 0);
  assert(g_lightNextUpper == nextUpperBefore && rockerChanges == changesBefore);
  assert(wakeTrace.doorSensorReads == 1);
  assert(wakeTrace.chargeAtDoorSensorRead == chargeBefore);
  assert(wakeTrace.cachedPctAtDoorSensorRead == pctBefore);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBefore);
  assert(wakeTrace.lockAttachCount == 1 && lockSwitchClosed);
  assert(g_lockCycleCount == 8);
  assert(wakeTrace.chargeAtLockAttach == chargeBefore);
  assert(wakeTrace.cachedPctAtLockAttach == pctBefore);
  assert(wakeTrace.adcReadsAtLockAttach == adcBefore);
  assert(wakeTrace.ledBlinksAtLockAttach == blinksBefore);
  // Charge ordering: no timer charge; loaded ADC before the lock charge; rest
  // ADC, classification, blinks and Wi-Fi after it; notify charge last.
  assert(wakeTrace.chargeAtFirstAdc == chargeBefore);
  assert(wakeTrace.chargeAtLoadedAdc == chargeBefore);
  assert(wakeTrace.chargeAtRestAdc == chargeAtEstimate);
  assert(adcReads == adcBefore + 32);
  assert(wakeTrace.chargeAtFirstLedBlink == chargeAtEstimate);
  assert(wakeTrace.cachedPctAtFirstLedBlink == pctAtEstimate);
  assert(ledBlinks == blinksBefore + 2);
  const float chargeAfterWake =
      chargeAtEstimate + (connects ? MAH_PER_NOTIFY : 0.0f);
  assert(g_consumedMah == chargeAfterWake);
  assert(g_lastBatteryPct == pctAtEstimate &&
         batteryLevel(g_lastBatteryPct) == battery::Level::Low);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(network.chargeAtWifiStart == chargeAtEstimate);
  assert(network.cachedPctAtWifiStart == pctAtEstimate);
  assert(network.ledBlinksAtWifiStart == blinksBefore + 2);
  if (connects) {
    assertSuccessfulNotification();
    assert(network.chargeAtPost == chargeAtEstimate);
    assert(network.cachedPctAtPost == pctAtEstimate);
    assert(nowMs - timeBefore < WIFI_TIMEOUT_MS);
  } else {
    assert(network.beginCalls == 1 && network.postCalls == 0);
    assert(nowMs - timeBefore >= WIFI_TIMEOUT_MS);
  }
#else
  assertNoNetworkCalls();
#endif
  assert(!powered && !attached && commands.empty());
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Following light press behaves like any other press at Low.
  allowLockServo = false;
  network = StubNetwork();
  const int adcBeforePress = adcReads;
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == bootBefore + 2);
  assert(adcReads == adcBeforePress && ledBlinks == blinksBefore + 2);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.doorSensorReads == 0);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterWake &&
         wakeTrace.chargeAtLightPeak == chargeAfterWake &&
         wakeTrace.chargeAtLightDetach == chargeAfterWake &&
         wakeTrace.chargeAtLightPowerOff == chargeAfterWake);
  assert(rockerUpperIn && rockerChanges == changesBefore + 1 &&
         !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtEstimate);
  assert(g_lockCycleCount == 8 && lockSwitchClosed);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();  // Low is not re-notified by the light wake.
}

// Held lock button across wakes with the door closed (GPIO35 high) while the
// estimator crosses into Low (#531). A first wake at the normal rest voltage
// caches Ok; while the button is held the pack sags to 2240 mV, which the held
// wakes cannot see because they never sample the ADC. Pins, in both
// notification configurations:
//   - wakes 1 and 2 run the full reset gesture (5020 ms poll, 5 flashes, 10 s
//     release-wait cap), zero the charge, cache 100%, skip ADC/door/servo/Wi-Fi
//     and re-wake immediately;
//   - releaseDuringWait == false: wake 3 is released at 200 ms, before the
//     reset completes, so it falls through to one lock whose MAH_PER_LOCK_CYCLE
//     lifts the sagged rest reading to Low (loaded ADC sees the zero charge,
//     rest ADC / blinks / Wi-Fi see the lock charge, notify charge last);
//   - releaseDuringWait == true: wake 3 completes the reset and leaves the
//     release wait early, so it still adds no charge or indication, and the
//     door-only EXT1 wake 4 performs the lock and Low indication instead;
//   - the following light press runs without ADC/Wi-Fi/LED indication and
//     charges MAH_PER_LIGHT_PUSH only after the stroke.
void testHeldLockButtonLowCrossingDoorClosed(bool connects,
                                             bool releaseDuringWait) {
  resetFixture();
  doorSensorLevel = HIGH;
  allowLockServo = true;
  lockSwitchCloses = true;
  lockSwitchClosed = false;
  assert(PIN_DOOR_SENSOR == 35 && PIN_LOCK_BUTTON == 32);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  runWake();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Ok);
  assertNoNetworkCalls();

  batteryAdcMilliVolts = 2240;  // Sag while the button is held.
  const float restVolts = fixtureRestVolts();
  const float loadedCellVolts = restVolts / cellCount();
  assert(loadedCellVolts >= LOAD_CELL_MIN_V);
  const float pctAtEstimate = battery::estimatePercent(
      activeProfile(), restVolts, loadedCellVolts, MAH_PER_LOCK_CYCLE,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtEstimate) == battery::Level::Low);
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!connects);
#endif

  const uint32_t holdStartMs = nowMs;
  const uint32_t bootBefore = g_bootCount;
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const unsigned changesBefore = rockerChanges;
  const uint32_t wake3ReleaseOffsetMs =
      releaseDuringWait ? kResetHoldPollMs + kResetBlinkMs + 2001u : 200u;
  lockButtonReleaseMs =
      holdStartMs + 2u * kHeldLockWakeMs + kWakeStartupMs + wake3ReleaseOffsetMs;
  modelDoorExt1Wake = releaseDuringWait;
  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = releaseDuringWait ? (lockWakeBit | doorWakeBit) : lockWakeBit;
  runHeldLockButtonResetWake(true, kHeldResetGestureMs);
  runHeldLockButtonResetWake(true, kHeldResetGestureMs);
  assert(nowMs == holdStartMs + 2u * kHeldLockWakeMs);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(!lockSwitchClosed && g_lockCycleCount == 7);
  assertNoNetworkCalls();

  int resetBlinks = 10;
  if (releaseDuringWait) {
    runHeldLockButtonResetWake(false, kResetHoldPollMs + kResetBlinkMs + 2020u);
    resetBlinks = 15;
    assert(g_bootCount == bootBefore + 3);
    assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
    assert(!lockSwitchClosed && g_lockCycleCount == 7 && adcReads == adcBefore);
    assertNoNetworkCalls();
    assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
  }
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  // Armed only now: held reset wakes must not touch the network.
  expectNotification(battery::Level::Low, pctAtEstimate, connects, connects,
                     connects ? 200 : 0);
#endif
  const uint32_t timeBefore = nowMs;
  (void)timeBefore;  // Only the configured build checks Wi-Fi timing.
  runWake();

  const uint32_t lockWakeBoot = bootBefore + (releaseDuringWait ? 4u : 3u);
  assert(g_bootCount == lockWakeBoot);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 1);
  assert(lockSwitchClosed && g_lockCycleCount == 8);
  assert(wakeTrace.chargeAtFirstAdc == 0.0f);
  assert(wakeTrace.chargeAtLoadedAdc == 0.0f);
  assert(wakeTrace.chargeAtRestAdc == MAH_PER_LOCK_CYCLE);
  assert(adcReads == adcBefore + 32);
  assert(wakeTrace.chargeAtFirstLedBlink == MAH_PER_LOCK_CYCLE);
  assert(wakeTrace.cachedPctAtFirstLedBlink == pctAtEstimate);
  assert(ledBlinks == blinksBefore + resetBlinks + 2);
  const float chargeAfterWake =
      MAH_PER_LOCK_CYCLE + (connects ? MAH_PER_NOTIFY : 0.0f);
  assert(g_consumedMah == chargeAfterWake);
  assert(g_lastBatteryPct == pctAtEstimate &&
         batteryLevel(g_lastBatteryPct) == battery::Level::Low);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(network.chargeAtWifiStart == MAH_PER_LOCK_CYCLE);
  assert(network.cachedPctAtWifiStart == pctAtEstimate);
  assert(network.ledBlinksAtWifiStart == blinksBefore + resetBlinks + 2);
  if (connects) {
    assertSuccessfulNotification();
    assert(network.chargeAtPost == MAH_PER_LOCK_CYCLE);
    assert(network.cachedPctAtPost == pctAtEstimate);
    assert(nowMs - timeBefore < WIFI_TIMEOUT_MS);
  } else {
    assert(network.beginCalls == 1 && network.postCalls == 0);
    assert(nowMs - timeBefore >= WIFI_TIMEOUT_MS);
  }
#else
  assertNoNetworkCalls();
#endif
  assert(!powered && !attached && commands.empty());
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);

  // Following light press behaves like any other press at Low.
  allowLockServo = false;
  modelDoorExt1Wake = false;
  network = StubNetwork();
  wakeCause = 0;
  wakeExt1Status = 0;
  const int adcBeforePress = adcReads;
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == lockWakeBoot + 1);
  assert(adcReads == adcBeforePress &&
         ledBlinks == blinksBefore + resetBlinks + 2);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.doorSensorReads == 0);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterWake &&
         wakeTrace.chargeAtLightPeak == chargeAfterWake &&
         wakeTrace.chargeAtLightDetach == chargeAfterWake &&
         wakeTrace.chargeAtLightPowerOff == chargeAfterWake);
  assert(rockerChanges == changesBefore + 1);
  assert(g_consumedMah == chargeAfterWake + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtEstimate);
  assert(g_lockCycleCount == 8 && lockSwitchClosed);
  assertNoNetworkCalls();  // Low is not re-notified by the light wake.
}

// Battery reset right after a light press that crossed the estimator into
// Replace (#506). At 1699.75 mAh the fixture reads Low; the press charge
// (MAH_PER_LIGHT_PUSH, applied after the stroke) lifts the accumulator to
// Replace, but light wakes never classify, so the cached percentage stays Low.
// Pins, in both notification configurations (the stub-enabled build must not
// notify because nothing is classified Low/Replace after the reset):
//   - the reset wake zeroes the pre-press, press charge and caches 100% without
//     ADC, lock or Wi-Fi activity, and leaves the tracked light side alone;
//   - the following timer wake classifies Ok from MAH_PER_TIMER_WAKE alone;
//   - after RTC loss the light state defaults to upper (docs/LIGHT_SWITCH.md)
//     and the next press is a first press that charges only MAH_PER_LIGHT_PUSH.
void testBatteryResetAfterReplaceCrossingLightPress() {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  const float chargeBefore = 1699.75f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assertNoNetworkCalls();

  // Wake 1: the press crosses the estimator into Replace but is not classified.
  const uint32_t bootAfterCold = g_bootCount;
  startLightWake();
  runLightWake(true);
  const float chargeAfterPress = chargeBefore + MAH_PER_LIGHT_PUSH;
  assert(g_bootCount == bootAfterCold + 1);
  assert(g_consumedMah == chargeAfterPress);
  assert(batteryLevel(battery::estimatePercent(activeProfile(), restVolts, -1.0f,
                                               chargeAfterPress,
                                               LOAD_CELL_MIN_V)) ==
         battery::Level::Replace);
  assert(g_lastBatteryPct == pctBefore);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assertNoNetworkCalls();

  // Wake 2: battery-reset gesture (door closed) wipes the press-crossed charge.
  doorSensorLevel = HIGH;
  runBatteryResetWake(8000, 8000);
  assert(g_bootCount == bootAfterCold + 2);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // Wake 3: open-door timer wake sees only the timer charge and classifies Ok.
  doorSensorLevel = LOW;
  runBatteryTimerWake(restVolts, battery::Level::Ok);
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == MAH_PER_TIMER_WAKE);
  assert(g_consumedMah == MAH_PER_TIMER_WAKE && g_lastBatteryPct > pctBefore);
  assert(!g_lightNextUpper && g_lockCycleCount == 7);
  assertNoNetworkCalls();

  // RTC loss (battery change): light state returns to the documented default
  // and the next press is a first press on a fresh estimator. The upper half
  // is already in, so the rocker does not change.
  simulateColdBoot();
  runWake();
  const float pctAfterColdBoot = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, 0.0f, LOAD_CELL_MIN_V);
  assert(g_bootCount == 1 && wakeTrace.chargeAtFirstAdc == 0.0f);
  assert(g_lightNextUpper && g_consumedMah == 0.0f);
  assert(g_lastBatteryPct == pctAfterColdBoot);
  assert(!railEnabledThisWake && commands.empty());
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == 2);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH && g_lastBatteryPct == pctAfterColdBoot);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

// Two consecutive timer wakes that cross the estimator first into Low and then
// into Replace, with a manual light toggle between them (#508). Each timer
// charge alone is far too small to cover both boundaries (500 mAh apart), so
// Wake 1 crosses into Low on charge (1199.875 -> 1200.175 mAh; the pre-charge
// estimate would still read Ok) and Wake 2 crosses into Replace because the rest
// voltage sags to the Replace range between wakes. Pins, in both notification
// configurations:
//   - each wake charges MAH_PER_TIMER_WAKE before its first ADC sample and
//     classifies in order (Ok -> Low -> Replace), notify charges coming after
//     classification and only when the stub connects;
//   - neither timer wake touches the light state, so the manual toggle leaves
//     g_lightNextUpper stale (desynchronised from the physical rocker);
//   - the next press misses on the already-in upper half, and the one after
//     that toggles cleanly: re-convergence within one tap.
void testTwoTimerWakesLowThenReplaceWithManualToggle(bool wake1Connects,
                                                     bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  const float chargeBefore = 1199.875f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVoltsOk = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVoltsOk, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Ok);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: the timer charge crosses Ok -> Low.
  const uint32_t bootAfterCold = g_bootCount;
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  assert(batteryLevel(battery::estimatePercent(
             activeProfile(), restVoltsOk, -1.0f, chargeAtWake1,
             LOAD_CELL_MIN_V)) == battery::Level::Low);
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  assert(!wake1Connects && !wake2Connects);
  runBatteryTimerWake(restVoltsOk, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Low);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);

  // Manual toggle between the wakes: the rocker moves, the tracked side not.
  network = StubNetwork();
  toggleRockerByHand();
  assert(rockerUpperIn && rockerChanges == 1u);
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_consumedMah == chargeAfterWake1 && g_lastBatteryPct == pctAfterWake1);
  assert(g_lightNextUpper && g_lightNextUpper == rockerUpperIn);

  // Wake 2: rest voltage sags into the Replace range; the wake still charges
  // its own timer cost before sampling and classifying Low -> Replace.
  batteryAdcMilliVolts = 2100;
  const float restVoltsReplace = fixtureRestVolts();
  const float chargeAtWake2 = chargeAfterWake1 + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVoltsReplace, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Replace);
  assert(pctAtWake2 < pctAfterWake1);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVoltsReplace, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_lockCycleCount == 7);

  // Re-convergence within one tap: miss on the stale upper side, then toggle.
  network = StubNetwork();
  tapLightButton(false);
  assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assertNoNetworkCalls();

  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 2u && g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + 2 * MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();
}

// Two consecutive timer wakes that both classify as Replace, with a manual
// light toggle between them (#533). At 1699.75 mAh the fixture reads Low, so
// wake 1's own MAH_PER_TIMER_WAKE crosses into Replace and wake 2 starts and
// ends at Replace. Pins, in both notification configurations:
//   - each wake charges MAH_PER_TIMER_WAKE before its first ADC sample, shows
//     no LED indication and skips the lock path on the open door;
//   - with notification configured, each Replace wake attempts its own
//     notification (wake 2 is not suppressed because wake 1 already notified),
//     and MAH_PER_NOTIFY is charged per connected wake only; the shipped
//     disabled default makes no network call and charges no notify cost;
//   - the manual toggle between the wakes moves only the rocker; the tracked
//     side, charge and cached percentage are untouched;
//   - the following taps re-converge: a miss on the stale side, then a toggle.
void testTwoTimerWakesBothReplaceWithManualToggle(bool wake1Connects,
                                                  bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  const float chargeBefore = 1699.75f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: the timer charge crosses Low -> Replace.
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Replace);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);

  // Manual toggle between the wakes: the rocker moves, the tracked side not.
  network = StubNetwork();
  toggleRockerByHand();
  assert(rockerUpperIn && rockerChanges == 1u);
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_consumedMah == chargeAfterWake1 && g_lastBatteryPct == pctAfterWake1);
  assert(g_lightNextUpper && g_lightNextUpper == rockerUpperIn);

  // Wake 2: already Replace; it still charges its own timer cost first and
  // attempts its own notification (when configured).
  const float chargeAtWake2 = chargeAfterWake1 + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Replace);
  assert(pctAtWake2 <= pctAfterWake1);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  assert(g_lockCycleCount == 7);

  // Re-convergence within one tap: miss on the stale upper side, then toggle.
  network = StubNetwork();
  tapLightButton(false);
  assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assertNoNetworkCalls();

  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 2u && g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + 2 * MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(g_lockCycleCount == 7 && ledBlinks == blinksBefore);
  assertNoNetworkCalls();
}

// Battery reset performed between two timer wakes (#535). A light press moves
// the tracked side off its default, then wake 1 is a timer wake at Replace.
// A battery-reset gesture follows, then wake 2 is a timer wake on the fresh
// estimator. Pins, in both notification configurations:
//   - wake 1 charges MAH_PER_TIMER_WAKE before its first ADC sample, shows no
//     LED indication, skips the lock path on the open door and (when
//     configured) attempts its own Replace notification, charging
//     MAH_PER_NOTIFY only if the stub connects; the disabled default makes no
//     network call;
//   - the reset wake discards all pre-reset consumption (including the
//     wake 1 timer and notify charges) and caches 100% without ADC, lock or
//     Wi-Fi activity, leaving the tracked light side alone;
//   - wake 2 starts from zero consumption, charges only MAH_PER_TIMER_WAKE,
//     classifies Ok and never notifies, even though wake 1 notified;
//   - after RTC loss the light state returns to the documented default
//     (upper, docs/LIGHT_SWITCH.md) on a fresh estimator.
void testBatteryResetBetweenReplaceTimerWakes(bool wake1Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1700.5f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Replace);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assertNoNetworkCalls();

  // Move the tracked side off the default so the later default is observable.
  const uint32_t bootAfterCold = g_bootCount;
  startLightWake();
  runLightWake(true);
  const float chargeAfterPress = chargeBefore + MAH_PER_LIGHT_PUSH;
  assert(g_bootCount == bootAfterCold + 1);
  assert(g_consumedMah == chargeAfterPress && g_lastBatteryPct == pctBefore);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assertNoNetworkCalls();

  // Wake 1: timer wake at Replace.
  const int blinksBefore = ledBlinks;
  const float chargeAtWake1 = chargeAfterPress + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(g_consumedMah == chargeAfterWake1);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_lockCycleCount == 7);

  // Reset wake: every pre-reset charge, including wake 1's, is discarded.
  network = StubNetwork();
  runBatteryResetWake(8000, 8000);
  assert(g_bootCount == bootAfterCold + 3);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 2: fresh estimator; only the timer charge counts, Ok, no notify.
  runBatteryTimerWake(restVolts, battery::Level::Ok);
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtFirstAdc == MAH_PER_TIMER_WAKE);
  assert(g_consumedMah == MAH_PER_TIMER_WAKE);
  assert(g_lastBatteryPct > pctBefore);
  assert(!g_lightNextUpper && g_lockCycleCount == 7);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore + 5);
  assertNoNetworkCalls();

  // RTC loss: the light state returns to the documented upper default.
  simulateColdBoot();
  runWake();
  assert(g_bootCount == 1 && wakeTrace.chargeAtFirstAdc == 0.0f);
  assert(g_lightNextUpper && g_consumedMah == 0.0f);
  assertNoNetworkCalls();
  startLightWake();
  runLightWake(true);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assertNoNetworkCalls();
}

// Power loss between two Replace-level timer wakes (#537). A light press moves
// the tracked side off its default, then wake 1 is a timer wake at Replace.
// RTC memory is lost (battery change) and wake 2 cold-boots. Pins, in both
// notification configurations:
//   - wake 1 charges MAH_PER_TIMER_WAKE before its first ADC sample, shows no
//     LED indication, skips the lock path on the open door and (when
//     configured) attempts its own Replace notification, charging
//     MAH_PER_NOTIFY only if the stub connects; the disabled default makes no
//     network call;
//   - the wake after the power loss is a cold boot: boot count 1, no charge
//     before its first ADC sample, no consumption carried over from wake 1
//     (timer and notify charges included), Ok level and no notification even
//     though wake 1 notified;
//   - the light state returns to the documented upper default
//     (docs/LIGHT_SWITCH.md) while the physical rocker stays where it was, so
//     the first press after power returns is an upper press that misses on
//     the half already in, and the following press converges.
void testPowerLossBetweenReplaceTimerWakes(bool wake1Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1700.5f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Replace);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assertNoNetworkCalls();

  // Move the tracked side off the default so the later default is observable.
  const uint32_t bootAfterCold = g_bootCount;
  startLightWake();
  runLightWake(true);
  const float chargeAfterPress = chargeBefore + MAH_PER_LIGHT_PUSH;
  assert(g_bootCount == bootAfterCold + 1);
  assert(g_consumedMah == chargeAfterPress && g_lastBatteryPct == pctBefore);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assertNoNetworkCalls();

  // Wake 1: timer wake at Replace.
  const int blinksBefore = ledBlinks;
  const float chargeAtWake1 = chargeAfterPress + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(g_consumedMah == chargeAfterWake1);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_lockCycleCount == 7);

  // Power loss: RTC state returns to power-on values; the rocker stays in.
  network = StubNetwork();
  simulateColdBoot();
  assert(g_bootCount == 0 && g_consumedMah == 0.0f &&
         g_lastBatteryPct == 100.0f && g_lockCycleCount == 0);
  assert(g_lightNextUpper && rockerUpperIn && rockerChanges == 1);

  // Wake 2: cold boot on a fresh estimator.
  runWake();
  assert(g_bootCount == 1 && wakeTrace.chargeAtFirstAdc == 0.0f);
  assert(g_consumedMah == 0.0f);
  assert(g_lastBatteryPct > pctBefore &&
         batteryLevel(g_lastBatteryPct) == battery::Level::Ok);
  assert(g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_lockCycleCount == 0);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty());
  assertNoNetworkCalls();

  // First press after power returns is upper: it misses on the half already
  // in, flips the tracked side, and the next press toggles.
  startLightWake();
  runLightWake(true);
  assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assertNoNetworkCalls();
  startLightWake();
  runLightWake(false);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2);
  assert(g_consumedMah == 2 * MAH_PER_LIGHT_PUSH);
  assertNoNetworkCalls();
}

// Door opening between two Replace-level timer wakes (#539). At 1699.75 mAh
// the fixture reads Low, so wake 1's own MAH_PER_TIMER_WAKE crosses into
// Replace and wake 2 starts and ends at Replace. Wake 1 runs with the door
// closed and the lock already engaged (no servo work is needed); before wake 2
// the door is unlocked by hand and opened. Pins, in both notification
// configurations:
//   - wake 1 charges MAH_PER_TIMER_WAKE before its first ADC sample, reads
//     the closed door once after any notification, finds the lock engaged and
//     so attaches no servo, powers no rail and blinks no LED; when configured
//     it attempts its Replace notification, charging MAH_PER_NOTIFY only if
//     the stub connects; the shipped disabled default makes no network call;
//   - wake 2 reads the door open: it skips the lock path (no servo attach, no
//     lock-cycle or lock charge), charges its own MAH_PER_TIMER_WAKE before
//     the first ADC sample, shows no LED indication and, when configured,
//     attempts its own notification before the door read (not suppressed by
//     wake 1's notification), charging MAH_PER_NOTIFY per connected wake only;
//   - the light state and rocker are untouched by either wake, and the
//     following taps still re-converge from the default.
void testDoorOpensBetweenReplaceTimerWakes(bool wake1Connects,
                                           bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1699.75f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: door closed and locked; the timer charge crosses Low -> Replace.
  doorSensorLevel = HIGH;
  lockSwitchClosed = true;
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == HIGH);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Replace);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(lockSwitchClosed && g_lockCycleCount == 7);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);

  // Between the wakes: unlock by hand and open the door. Nothing is latched
  // (the door model raises no EXT1 wake) and no firmware state changes.
  network = StubNetwork();
  lockSwitchClosed = false;
  doorSensorLevel = LOW;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_consumedMah == chargeAfterWake1 && g_lastBatteryPct == pctAfterWake1);

  // Wake 2: door open. Lock path skipped; own timer charge and notification.
  const float chargeAtWake2 = chargeAfterWake1 + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Replace);
  assert(pctAtWake2 <= pctAfterWake1);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         !railEnabledThisWake && commands.empty() && ledBlinks == blinksBefore);
  assert(!lockSwitchClosed && g_lockCycleCount == 7);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);

  // The light path is unaffected: first tap is upper, next is lower.
  network = StubNetwork();
  tapLightButton(true);
  assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assertNoNetworkCalls();
  tapLightButton(true);
  assert(g_consumedMah == chargeAfterWake2 + 2 * MAH_PER_LIGHT_PUSH);
  assert(g_lockCycleCount == 7 && ledBlinks == blinksBefore);
  assertNoNetworkCalls();
}

// Door closing between two Replace-level timer wakes (#541). At 1699.75 mAh
// the fixture reads Low, so wake 1's own MAH_PER_TIMER_WAKE crosses into
// Replace and wake 2 starts and ends at Replace. Wake 1 runs with the door
// open and the lock released; before wake 2 the door is closed by hand (the
// door model raises no EXT1 wake, so wake 2 stays a timer wake). Pins, in both
// notification configurations:
//   - wake 1 charges MAH_PER_TIMER_WAKE before its first ADC sample, reads the
//     open door once after any notification, skips the lock path (no servo
//     attach, no rail, no LED blink) and, when configured, attempts its
//     Replace notification, charging MAH_PER_NOTIFY only if the stub connects;
//     the shipped disabled default makes no network call;
//   - wake 2 charges its own MAH_PER_TIMER_WAKE before its first ADC sample
//     and, when configured, attempts its own notification (not suppressed by
//     wake 1's) BEFORE the door read; it then reads the door closed, finds the
//     lock released and runs one lock cycle: the mid-sweep loaded ADC sees the
//     pre-lock charge, MAH_PER_LOCK_CYCLE lands before the post-lock rest ADC,
//     three Replace blinks follow, and (when configured) the post-lock
//     indication makes a second notification attempt carrying the post-lock
//     percentage; MAH_PER_NOTIFY is charged per connected attempt only;
//   - the light state and rocker are untouched by either wake, and the
//     following taps still re-converge from the default.
void testDoorClosesBetweenReplaceTimerWakes(bool wake1Connects,
                                            bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1699.75f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: door open, lock released; the timer charge crosses Low -> Replace.
  // The lock servo is not allowed, so any lock attempt would fail the run.
  assert(doorSensorLevel == LOW && !lockSwitchClosed && !allowLockServo);
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Replace);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(!lockSwitchClosed && g_lockCycleCount == 7);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);

  // Between the wakes: the door is closed by hand. Nothing is latched and no
  // firmware state changes.
  network = StubNetwork();
  doorSensorLevel = HIGH;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_consumedMah == chargeAfterWake1 && g_lastBatteryPct == pctAfterWake1);

  // Wake 2: door closed, lock released. Timer charge and notification first,
  // then the lock cycle, then the post-lock indication and notification.
  const float chargeAtWake2 = chargeAfterWake1 + MAH_PER_TIMER_WAKE;
  const float pct1 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pct1) == battery::Level::Replace);
  assert(pct1 <= pctAfterWake1);
  const float notify1 =
      (LIGHT_FAULTS_NOTIFY_CONFIGURED && wake2Connects) ? MAH_PER_NOTIFY : 0.0f;
  const float chargeAtDoorRead = chargeAtWake2 + notify1;
  const float chargeAfterLock = chargeAtDoorRead + MAH_PER_LOCK_CYCLE;
  // Sag under lock load makes the two Replace percentages distinct even
  // after rounding for the notification payload.
  loadedBatteryAdcMilliVolts = 1700;
  const float loadedCellVolts =
      loadedBatteryAdcMilliVolts / 1000.0f * DIVIDER_RATIO * ADC_CAL / cellCount();
  assert(loadedCellVolts < LOAD_CELL_MIN_V);
  const float pct2 = battery::estimatePercent(
      activeProfile(), restVolts, loadedCellVolts, chargeAfterLock,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pct2) == battery::Level::Replace);
  const float notify2 = notify1;
  const float chargeAfterWake2 = chargeAfterLock + notify2;

#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  expectNotification(battery::Level::Replace, pct2, wake2Connects,
                     wake2Connects, wake2Connects ? 200 : 0);
  const std::string payload2 = network.expectedPayload;
  expectNotification(battery::Level::Replace, pct1, wake2Connects,
                     wake2Connects, wake2Connects ? 200 : 0);
  assert(payload2 != network.expectedPayload);
  network.expectSecondAttempt = true;
  network.expectedPayload2 = payload2;
#endif

  allowLockServo = true;
  lockSwitchCloses = true;
  const int adcBefore = adcReads;
  const uint32_t wakeStartMs = nowMs;
  wakeCause = ESP_SLEEP_WAKEUP_TIMER;
  wakeExt1Status = 0;
  wakeDeadlineMs = wakeStartMs + 60000u + 2u * WIFI_TIMEOUT_MS;
  runWake();
  wakeDeadlineMs = 0;

  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  // The door is read once, after the first notification attempt and before
  // any servo work.
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == HIGH);
  assert(wakeTrace.chargeAtDoorSensorRead == chargeAtDoorRead);
  assert(wakeTrace.cachedPctAtDoorSensorRead == pct1);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBefore + 16);
  assert(wakeTrace.wifiOffCallsAtDoorSensorRead ==
         (LIGHT_FAULTS_NOTIFY_CONFIGURED ? 1 : 0));
  // One lock cycle on the closed, released door.
  assert(wakeTrace.lockAttachCount == 1);
  assert(wakeTrace.chargeAtLockAttach == chargeAtDoorRead);
  assert(wakeTrace.cachedPctAtLockAttach == pct1);
  assert(wakeTrace.adcReadsAtLockAttach == adcBefore + 16);
  assert(wakeTrace.ledBlinksAtLockAttach == blinksBefore);
  assert(!wakeTrace.lockCommands.empty() &&
         wakeTrace.lockCommands.front().angle == LOCK_SERVO_PARK_ANGLE &&
         wakeTrace.lockCommands.back().angle == LOCK_SERVO_PARK_ANGLE);
  assert(lockSwitchClosed && g_lockCycleCount == 8);
  // Charge order: loaded ADC before MAH_PER_LOCK_CYCLE, rest ADC after it.
  assert(wakeTrace.chargeAtLoadedAdc == chargeAtDoorRead);
  assert(wakeTrace.chargeAtRestAdc == chargeAfterLock);
  assert(adcReads == adcBefore + 48);
  assert(wakeTrace.chargeAtFirstLedBlink == chargeAfterLock);
  assert(wakeTrace.cachedPctAtFirstLedBlink == pct2);
  assert(ledBlinks == blinksBefore + 3);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pct2);
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
  assert(!powered && !attached && commands.empty());
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assert(wakeCause == 0 && wakeExt1Status == 0);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  // Attempt 1 precedes the door read and lock; attempt 2 follows the blinks.
  assert(network.modeStaCalls == 2 && network.modeOffCalls == 2);
  assert(network.beginCalls == 2);
  assert(network.firstChargeAtWifiStart == chargeAtWake2);
  assert(network.firstCachedPctAtWifiStart == pct1);
  assert(network.firstLedBlinksAtWifiStart == blinksBefore);
  assert(network.chargeAtWifiStart == chargeAfterLock);
  assert(network.cachedPctAtWifiStart == pct2);
  assert(network.ledBlinksAtWifiStart == blinksBefore + 3);
  if (wake2Connects) {
    assert(network.statusCalls == 4 && network.disconnectCalls == 2);
    assert(network.insecureCalls == 2 && network.httpBeginCalls == 2);
    assert(network.headerCalls == 2 && network.postCalls == 2);
    assert(network.endCalls == 2);
    assert(!network.staMode && !network.httpStarted && network.clientInsecure);
    assert(network.firstChargeAtPost == chargeAtWake2);
    assert(network.firstCachedPctAtPost == pct1);
    assert(network.chargeAtPost == chargeAfterLock);
    assert(network.cachedPctAtPost == pct2);
  } else {
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  assertNoNetworkCalls();
#endif

  // The light path is unaffected: first tap is upper, next is lower.
  allowLockServo = false;
  network = StubNetwork();
  tapLightButton(true);
  assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pct2);
  assertNoNetworkCalls();
  tapLightButton(true);
  assert(g_consumedMah == chargeAfterWake2 + 2 * MAH_PER_LIGHT_PUSH);
  assert(g_lockCycleCount == 8 && ledBlinks == blinksBefore + 3);
  assertNoNetworkCalls();
}

// Light button held between two Replace-level timer wakes (#543). At 1699.75
// mAh the fixture reads Low, so wake 1's own MAH_PER_TIMER_WAKE crosses into
// Replace and the final timer wake starts and ends at Replace. The door stays
// open throughout so the lock path is never taken. Pins, in both notification
// configurations:
//   - wake 1 (open-door timer wake) charges MAH_PER_TIMER_WAKE before its
//     first ADC sample, reads the door once, skips servo/rail/LED work and,
//     when configured, attempts its Replace notification (MAH_PER_NOTIFY only
//     if the stub connects); the shipped disabled default makes no network call;
//   - the light button is then held HIGH. Per known limitation #117 (asserted
//     as-is) the held button latches an immediate re-wake: two held wakes press
//     upper then lower, a third finishes its stroke after release. Each adds
//     MAH_PER_LIGHT_PUSH only, with no ADC, door read, LED blink, notification
//     or percentage update, and the latch ends once the button is released;
//   - the following timer wake still behaves as documented at Replace: own
//     MAH_PER_TIMER_WAKE before its first ADC sample on top of wake 1 and the
//     held-press charges, own notification (not suppressed by wake 1's) when
//     configured, one door read, no lock path, and the estimator integrates
//     all prior charge in order;
//   - the rocker ends after three presses and the next tap continues the
//     alternation.
void testHeldLightBetweenReplaceTimerWakes(bool wake1Connects,
                                           bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1699.75f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: door open; the timer charge crosses Low -> Replace.
  assert(doorSensorLevel == LOW && !lockSwitchClosed && !allowLockServo);
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Replace);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // The light button is pressed and held after wake 1 sleeps (#117).
  network = StubNetwork();
  holdLightButtonAfterSleep();
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);

  // Held wake 1: upper press; re-latches while held.
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterWake1);
  const float chargeAfterHeld1 = chargeAfterWake1 + MAH_PER_LIGHT_PUSH;
  assert(g_consumedMah == chargeAfterHeld1);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assertNoNetworkCalls();

  // Held wake 2: lower press; re-latches while still held.
  runLightWake(false);
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterHeld1);
  const float chargeAfterHeld2 = chargeAfterHeld1 + MAH_PER_LIGHT_PUSH;
  assert(g_consumedMah == chargeAfterHeld2);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assertNoNetworkCalls();

  // Held wake 3: upper press; the button drops mid-stroke, so no re-latch.
  runLightWakeReleasingMidStroke(true);
  const float chargeAfterHeld = chargeAfterHeld2 + MAH_PER_LIGHT_PUSH;
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterHeld2);
  assert(g_consumedMah == chargeAfterHeld);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 3);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_lockCycleCount == 7 && ledBlinks == blinksBefore);
  assertNoNetworkCalls();

  // Wake 2 (timer): still Replace; own timer charge and notification.
  const float chargeAtWake2 = chargeAfterHeld + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Replace);
  assert(pctAtWake2 <= pctAfterWake1);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 5);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         wakeTrace.lightAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 3);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // The light path continues the alternation: next tap is lower.
  network = StubNetwork();
  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 4u && g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assertNoNetworkCalls();
}

// Light button held between two Low-level timer wakes (#561). At 1400 mAh
// the fixture reads Low with margin, so both timer wakes start and end at Low
// (no level crossing). The door stays
// open throughout so the lock path is never taken. Pins, in both notification
// configurations:
//   - wake 1 (open-door timer wake) charges MAH_PER_TIMER_WAKE before its
//     first ADC sample, reads the door once, skips servo/rail/LED work and,
//     when configured, attempts its Low notification (MAH_PER_NOTIFY only
//     if the stub connects); the shipped disabled default makes no network call;
//   - the light button is then held HIGH. Per known limitation #117 (asserted
//     as-is) the held button latches an immediate re-wake: two held wakes press
//     upper then lower, a third finishes its stroke after release. Each adds
//     MAH_PER_LIGHT_PUSH only, with no ADC, door read, LED blink, notification
//     or percentage update, and the latch ends once the button is released;
//   - the following timer wake still behaves as documented at Low: own
//     MAH_PER_TIMER_WAKE before its first ADC sample on top of wake 1 and the
//     held-press charges, own notification (not suppressed by wake 1's) when
//     configured, one door read, no lock path, and the estimator integrates
//     all prior charge in order;
//   - the rocker ends after three presses and the next tap continues the
//     alternation.
void testHeldLightBetweenLowTimerWakes(bool wake1Connects,
                                           bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1400.0f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: door open; timer wake stays at Low.
  assert(doorSensorLevel == LOW && !lockSwitchClosed && !allowLockServo);
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Low);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // The light button is pressed and held after wake 1 sleeps (#117).
  network = StubNetwork();
  holdLightButtonAfterSleep();
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);

  // Held wake 1: upper press; re-latches while held.
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterWake1);
  const float chargeAfterHeld1 = chargeAfterWake1 + MAH_PER_LIGHT_PUSH;
  assert(g_consumedMah == chargeAfterHeld1);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assertNoNetworkCalls();

  // Held wake 2: lower press; re-latches while still held.
  runLightWake(false);
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterHeld1);
  const float chargeAfterHeld2 = chargeAfterHeld1 + MAH_PER_LIGHT_PUSH;
  assert(g_consumedMah == chargeAfterHeld2);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assertNoNetworkCalls();

  // Held wake 3: upper press; the button drops mid-stroke, so no re-latch.
  runLightWakeReleasingMidStroke(true);
  const float chargeAfterHeld = chargeAfterHeld2 + MAH_PER_LIGHT_PUSH;
  assert(g_bootCount == bootAfterCold + 4);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterHeld2);
  assert(g_consumedMah == chargeAfterHeld);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 3);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_lockCycleCount == 7 && ledBlinks == blinksBefore);
  assertNoNetworkCalls();

  // Wake 2 (timer): still Low; own timer charge and notification.
  const float chargeAtWake2 = chargeAfterHeld + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Low);
  assert(pctAtWake2 < pctAfterWake1);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 5);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         wakeTrace.lightAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 3);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // The light path continues the alternation: next tap is lower.
  network = StubNetwork();
  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 4u && g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assertNoNetworkCalls();
}

// Light press between two Replace-level timer wakes (#545). At 1699.75 mAh
// the fixture reads Low, so wake 1's own MAH_PER_TIMER_WAKE crosses into
// Replace and the final timer wake starts and ends at Replace. The door stays
// open throughout so the lock path is never taken. Pins, in both notification
// configurations:
//   - wake 1 (open-door timer wake) charges MAH_PER_TIMER_WAKE before its
//     first ADC sample, reads the door once, skips servo/rail/LED work and,
//     when configured, attempts its Replace notification (MAH_PER_NOTIFY only
//     if the stub connects); the shipped disabled default makes no network call;
//   - a released light tap then runs exactly once: it charges
//     MAH_PER_LIGHT_PUSH only, with no ADC, door read, LED blink, notification
//     or percentage update, and flips the light state only after the press
//     has completed (attach/peak/detach/power-off all see the pre-flip state);
//   - the following timer wake still behaves as documented at Replace: own
//     MAH_PER_TIMER_WAKE before its first ADC sample on top of wake 1 and the
//     press charge, own notification (not suppressed by wake 1's) when
//     configured, one door read, no lock path, and the estimator integrates
//     all prior charge in order;
//   - the next tap continues the alternation.
void testLightPressBetweenReplaceTimerWakes(bool wake1Connects,
                                           bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1699.75f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: door open; the timer charge crosses Low -> Replace.
  assert(doorSensorLevel == LOW && !lockSwitchClosed && !allowLockServo);
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Replace);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // A single released tap between the wakes: upper press, runs once.
  network = StubNetwork();
  startLightWake();
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  runLightWake(true);
  const float chargeAfterHeld = chargeAfterWake1 + MAH_PER_LIGHT_PUSH;
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterWake1);
  assert(g_consumedMah == chargeAfterHeld);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(wakeTrace.nextUpperAtLightDetach == 1 && wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_lockCycleCount == 7 && ledBlinks == blinksBefore);
  assertNoNetworkCalls();

  // Wake 2 (timer): still Replace; own timer charge and notification.
  const float chargeAtWake2 = chargeAfterHeld + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Replace);
  assert(pctAtWake2 <= pctAfterWake1);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         wakeTrace.lightAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // The light path continues the alternation: next tap is lower.
  network = StubNetwork();
  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 2u && g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assertNoNetworkCalls();
}

// Light press between two Low-level timer wakes (#563). At 1400 mAh the
// fixture reads Low with margin, so both timer wakes start and end at Low (no
// level crossing). The door stays open throughout so the lock path is never
// taken. Pins, in both notification configurations:
//   - wake 1 charges MAH_PER_TIMER_WAKE before its first ADC sample, reads the
//     door once, skips servo/rail/LED work and, when configured, attempts its
//     Low notification (MAH_PER_NOTIFY only if the stub connects); the shipped
//     disabled default makes no network call;
//   - a single released light tap then runs exactly one upper press: it adds
//     MAH_PER_LIGHT_PUSH only, flips the retained light state once, and does
//     no ADC, door read, LED blink, notification or percentage update;
//   - the following timer wake still behaves as documented at Low: own
//     MAH_PER_TIMER_WAKE before its first ADC sample, own notification when
//     configured, one door read, no lock path, the flipped light state
//     retained, and the estimator integrating all prior charge in order;
//   - the next tap continues the alternation (lower).
void testLightPressBetweenLowTimerWakes(bool wake1Connects,
                                           bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1400.0f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: door open; timer wake stays at Low.
  assert(doorSensorLevel == LOW && !lockSwitchClosed && !allowLockServo);
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Low);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // A single released tap between the wakes: upper press, runs once.
  network = StubNetwork();
  startLightWake();
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  runLightWake(true);
  const float chargeAfterHeld = chargeAfterWake1 + MAH_PER_LIGHT_PUSH;
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtLightAttach == chargeAfterWake1);
  assert(g_consumedMah == chargeAfterHeld);
  assert(g_lastBatteryPct == pctAfterWake1);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(wakeTrace.nextUpperAtLightDetach == 1 && wakeTrace.nextUpperAtLightPowerOff == 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_lockCycleCount == 7 && ledBlinks == blinksBefore);
  assertNoNetworkCalls();

  // Wake 2 (timer): still Low; own timer charge and notification.
  const float chargeAtWake2 = chargeAfterHeld + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Low);
  assert(pctAtWake2 < pctAfterWake1);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         wakeTrace.lightAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // The light path continues the alternation: next tap is lower.
  network = StubNetwork();
  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == 2u && g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assertNoNetworkCalls();
}

// Lock-button short press between two Low-level timer wakes with the door
// closed (#565). At 1409.5 mAh the fixture reads Low with margin, so both timer
// wakes start and end at Low (no level crossing). Pins, in both notification
// configurations (this adds no lock functionality; it pins existing behaviour):
//   - wake 1 (closed door, lock released) charges MAH_PER_TIMER_WAKE before its
//     first ADC sample, attempts its Low notification before the door read
//     (MAH_PER_NOTIFY only if the stub connects), reads the door once, runs one
//     lock cycle (loaded ADC sees the pre-lock charge, MAH_PER_LOCK_CYCLE lands
//     before the rest ADC), blinks two Low blinks and, when configured,
//     makes a second notification attempt carrying the post-lock percentage;
//   - a released lock-button short press then wakes on EXT1 and falls through
//     the (not completed) reset gesture to the lock path: it adds no timer
//     charge, reads the door once, finds the lock already engaged and so
//     attaches no servo, charges nothing, samples no ADC, blinks nothing,
//     notifies nothing, leaves the cached percentage alone and is not a
//     battery-reset gesture;
//   - the following timer wake still behaves as documented at Low: own
//     MAH_PER_TIMER_WAKE before its first ADC sample on top of everything
//     before it, own notification (not suppressed) when configured, one door
//     read and an already-engaged lock, with no servo actuation or lock charge;
//   - the light path is unaffected by the lock press.
void testLockPressBetweenLowTimerWakes(bool wake1Connects,
                                           bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && PIN_LOCK_BUTTON == 32);
  assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1409.5f;
  g_consumedMah = chargeBefore;
  runWake();  // Cold boot with the door open: nothing is driven.
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: door closed, lock released; the timer wake stays at Low.
  doorSensorLevel = HIGH;
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  const float pct1 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake1, LOAD_CELL_MIN_V);
  assert(batteryLevel(pct1) == battery::Level::Low && pct1 < pctBefore);
  const float notify1 =
      (LIGHT_FAULTS_NOTIFY_CONFIGURED && wake1Connects) ? MAH_PER_NOTIFY : 0.0f;
  const float chargeAtDoorRead1 = chargeAtWake1 + notify1;
  const float chargeAfterLock = chargeAtDoorRead1 + MAH_PER_LOCK_CYCLE;
  // The loaded ADC sample stays at the rest voltage (a sag below the load
  // floor would read as end-of-life, not Low). The start charge is chosen so
  // the lock-cycle charge moves the percentage across a rounding boundary,
  // keeping the two notification payloads distinct.
  const float pct2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAfterLock, LOAD_CELL_MIN_V);
  assert(batteryLevel(pct2) == battery::Level::Low && pct2 < pct1);
  const float chargeAfterWake1 = chargeAfterLock + notify1;

#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  expectNotification(battery::Level::Low, pct2, wake1Connects,
                     wake1Connects, wake1Connects ? 200 : 0);
  const std::string payload2 = network.expectedPayload;
  expectNotification(battery::Level::Low, pct1, wake1Connects,
                     wake1Connects, wake1Connects ? 200 : 0);
  assert(payload2 != network.expectedPayload);
  network.expectSecondAttempt = true;
  network.expectedPayload2 = payload2;
#endif

  allowLockServo = true;
  lockSwitchCloses = true;
  const int adcBeforeWake1 = adcReads;
  wakeCause = ESP_SLEEP_WAKEUP_TIMER;
  wakeExt1Status = 0;
  wakeDeadlineMs = nowMs + 60000u + 2u * WIFI_TIMEOUT_MS;
  runWake();
  wakeDeadlineMs = 0;
  allowLockServo = false;
  loadedBatteryAdcMilliVolts = -1;

  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == HIGH);
  assert(wakeTrace.chargeAtDoorSensorRead == chargeAtDoorRead1);
  assert(wakeTrace.cachedPctAtDoorSensorRead == pct1);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBeforeWake1 + 16);
  assert(wakeTrace.lockAttachCount == 1);
  assert(wakeTrace.chargeAtLockAttach == chargeAtDoorRead1);
  assert(wakeTrace.cachedPctAtLockAttach == pct1);
  assert(lockSwitchClosed && g_lockCycleCount == 8);
  assert(wakeTrace.chargeAtLoadedAdc == chargeAtDoorRead1);
  assert(wakeTrace.chargeAtRestAdc == chargeAfterLock);
  assert(adcReads == adcBeforeWake1 + 48);
  assert(wakeTrace.chargeAtFirstLedBlink == chargeAfterLock);
  assert(wakeTrace.cachedPctAtFirstLedBlink == pct2);
  assert(ledBlinks == blinksBefore + 2);
  assert(g_consumedMah == chargeAfterWake1);
  assert(g_lastBatteryPct == pct2);
  assert(!powered && !attached && commands.empty());
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(wakeTrace.wifiOffCallsAtDoorSensorRead == 1);
  assert(network.modeStaCalls == 2 && network.modeOffCalls == 2);
  assert(network.beginCalls == 2);
  assert(network.firstChargeAtWifiStart == chargeAtWake1);
  assert(network.firstCachedPctAtWifiStart == pct1);
  assert(network.firstLedBlinksAtWifiStart == blinksBefore);
  assert(network.chargeAtWifiStart == chargeAfterLock);
  assert(network.cachedPctAtWifiStart == pct2);
  assert(network.ledBlinksAtWifiStart == blinksBefore + 2);
  if (wake1Connects) {
    assert(network.postCalls == 2 && network.disconnectCalls == 2);
  } else {
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  assertNoNetworkCalls();
#endif

  // Between the wakes: a lock-button short press, released before the 5 s
  // reset gesture completes. The lock is already engaged and the door closed.
  network = StubNetwork();
  const int adcBeforePress = adcReads;
  const int blinksBeforePress = ledBlinks;
  const int doorReadsBeforePress = doorSensorReads;
  lockButtonReleaseMs = nowMs + kWakeStartupMs + 200u;
  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = lockWakeBit;
  runWake();
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.lockButtonReads > 0 && wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.doorSensorReads == 1 &&
         doorSensorReads == doorReadsBeforePress + 1);
  assert(wakeTrace.chargeAtDoorSensorRead == chargeAfterWake1);
  assert(wakeTrace.cachedPctAtDoorSensorRead == pct2);
  assert(wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         wakeTrace.lightAttachCount == 0 && !railEnabledThisWake &&
         commands.empty());
  assert(adcReads == adcBeforePress && ledBlinks == blinksBeforePress);
  assert(g_consumedMah == chargeAfterWake1 && g_lastBatteryPct == pct2);
  assert(g_lockCycleCount == 8 && lockSwitchClosed);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assertNoNetworkCalls();

  // Wake 2 (timer): still Low; own timer charge and notification, the
  // door is read once and the engaged lock is left alone.
  const float chargeAtWake2 = chargeAfterWake1 + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Low);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == HIGH);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBeforePress);
  assert(g_lockCycleCount == 8 && lockSwitchClosed);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // The light path is unaffected: first tap is upper, next is lower.
  network = StubNetwork();
  tapLightButton(true);
  assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assertNoNetworkCalls();
}

// Lock-button short press between two Replace-level timer wakes with the door
// closed (#547). At 1699.75 mAh the fixture reads Low, so wake 1's own
// MAH_PER_TIMER_WAKE crosses into Replace. Pins, in both notification
// configurations (this adds no lock functionality; it pins existing behaviour):
//   - wake 1 (closed door, lock released) charges MAH_PER_TIMER_WAKE before its
//     first ADC sample, attempts its Replace notification before the door read
//     (MAH_PER_NOTIFY only if the stub connects), reads the door once, runs one
//     lock cycle (loaded ADC sees the pre-lock charge, MAH_PER_LOCK_CYCLE lands
//     before the rest ADC), blinks three Replace blinks and, when configured,
//     makes a second notification attempt carrying the post-lock percentage;
//   - a released lock-button short press then wakes on EXT1 and falls through
//     the (not completed) reset gesture to the lock path: it adds no timer
//     charge, reads the door once, finds the lock already engaged and so
//     attaches no servo, charges nothing, samples no ADC, blinks nothing,
//     notifies nothing, leaves the cached percentage alone and is not a
//     battery-reset gesture;
//   - the following timer wake still behaves as documented at Replace: own
//     MAH_PER_TIMER_WAKE before its first ADC sample on top of everything
//     before it, own notification (not suppressed) when configured, one door
//     read and an already-engaged lock, with no servo actuation or lock charge;
//   - the light path is unaffected by the lock press.
void testLockPressBetweenReplaceTimerWakes(bool wake1Connects,
                                           bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && PIN_LOCK_BUTTON == 32);
  assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1699.75f;
  g_consumedMah = chargeBefore;
  runWake();  // Cold boot with the door open: nothing is driven.
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: door closed, lock released; the timer charge crosses Low -> Replace.
  doorSensorLevel = HIGH;
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  const float pct1 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake1, LOAD_CELL_MIN_V);
  assert(batteryLevel(pct1) == battery::Level::Replace && pct1 < pctBefore);
  const float notify1 =
      (LIGHT_FAULTS_NOTIFY_CONFIGURED && wake1Connects) ? MAH_PER_NOTIFY : 0.0f;
  const float chargeAtDoorRead1 = chargeAtWake1 + notify1;
  const float chargeAfterLock = chargeAtDoorRead1 + MAH_PER_LOCK_CYCLE;
  // Sag under lock load makes the two Replace percentages distinct even
  // after rounding for the notification payload.
  loadedBatteryAdcMilliVolts = 1700;
  const float loadedCellVolts =
      loadedBatteryAdcMilliVolts / 1000.0f * DIVIDER_RATIO * ADC_CAL / cellCount();
  assert(loadedCellVolts < LOAD_CELL_MIN_V);
  const float pct2 = battery::estimatePercent(
      activeProfile(), restVolts, loadedCellVolts, chargeAfterLock,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(pct2) == battery::Level::Replace);
  const float chargeAfterWake1 = chargeAfterLock + notify1;

#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  expectNotification(battery::Level::Replace, pct2, wake1Connects,
                     wake1Connects, wake1Connects ? 200 : 0);
  const std::string payload2 = network.expectedPayload;
  expectNotification(battery::Level::Replace, pct1, wake1Connects,
                     wake1Connects, wake1Connects ? 200 : 0);
  assert(payload2 != network.expectedPayload);
  network.expectSecondAttempt = true;
  network.expectedPayload2 = payload2;
#endif

  allowLockServo = true;
  lockSwitchCloses = true;
  const int adcBeforeWake1 = adcReads;
  wakeCause = ESP_SLEEP_WAKEUP_TIMER;
  wakeExt1Status = 0;
  wakeDeadlineMs = nowMs + 60000u + 2u * WIFI_TIMEOUT_MS;
  runWake();
  wakeDeadlineMs = 0;
  allowLockServo = false;
  loadedBatteryAdcMilliVolts = -1;

  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == HIGH);
  assert(wakeTrace.chargeAtDoorSensorRead == chargeAtDoorRead1);
  assert(wakeTrace.cachedPctAtDoorSensorRead == pct1);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBeforeWake1 + 16);
  assert(wakeTrace.lockAttachCount == 1);
  assert(wakeTrace.chargeAtLockAttach == chargeAtDoorRead1);
  assert(wakeTrace.cachedPctAtLockAttach == pct1);
  assert(lockSwitchClosed && g_lockCycleCount == 8);
  assert(wakeTrace.chargeAtLoadedAdc == chargeAtDoorRead1);
  assert(wakeTrace.chargeAtRestAdc == chargeAfterLock);
  assert(adcReads == adcBeforeWake1 + 48);
  assert(wakeTrace.chargeAtFirstLedBlink == chargeAfterLock);
  assert(wakeTrace.cachedPctAtFirstLedBlink == pct2);
  assert(ledBlinks == blinksBefore + 3);
  assert(g_consumedMah == chargeAfterWake1);
  assert(g_lastBatteryPct == pct2);
  assert(!powered && !attached && commands.empty());
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(wakeTrace.wifiOffCallsAtDoorSensorRead == 1);
  assert(network.modeStaCalls == 2 && network.modeOffCalls == 2);
  assert(network.beginCalls == 2);
  assert(network.firstChargeAtWifiStart == chargeAtWake1);
  assert(network.firstCachedPctAtWifiStart == pct1);
  assert(network.firstLedBlinksAtWifiStart == blinksBefore);
  assert(network.chargeAtWifiStart == chargeAfterLock);
  assert(network.cachedPctAtWifiStart == pct2);
  assert(network.ledBlinksAtWifiStart == blinksBefore + 3);
  if (wake1Connects) {
    assert(network.postCalls == 2 && network.disconnectCalls == 2);
  } else {
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  assertNoNetworkCalls();
#endif

  // Between the wakes: a lock-button short press, released before the 5 s
  // reset gesture completes. The lock is already engaged and the door closed.
  network = StubNetwork();
  const int adcBeforePress = adcReads;
  const int blinksBeforePress = ledBlinks;
  const int doorReadsBeforePress = doorSensorReads;
  lockButtonReleaseMs = nowMs + kWakeStartupMs + 200u;
  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = lockWakeBit;
  runWake();
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.lockButtonReads > 0 && wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.doorSensorReads == 1 &&
         doorSensorReads == doorReadsBeforePress + 1);
  assert(wakeTrace.chargeAtDoorSensorRead == chargeAfterWake1);
  assert(wakeTrace.cachedPctAtDoorSensorRead == pct2);
  assert(wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         wakeTrace.lightAttachCount == 0 && !railEnabledThisWake &&
         commands.empty());
  assert(adcReads == adcBeforePress && ledBlinks == blinksBeforePress);
  assert(g_consumedMah == chargeAfterWake1 && g_lastBatteryPct == pct2);
  assert(g_lockCycleCount == 8 && lockSwitchClosed);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(digitalRead(PIN_LOCK_BUTTON) == LOW);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(rtcPulldownMask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(ext1Mode == ESP_EXT1_WAKEUP_ANY_HIGH);
  assert(ext1Mask == ((1ULL << 32) | (1ULL << 33) | (1ULL << 35)));
  assert(timerWakeUs == TIMER_WAKEUP_US);
  assertNoNetworkCalls();

  // Wake 2 (timer): still Replace; own timer charge and notification, the
  // door is read once and the engaged lock is left alone.
  const float chargeAtWake2 = chargeAfterWake1 + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Replace);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 3);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == HIGH);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBeforePress);
  assert(g_lockCycleCount == 8 && lockSwitchClosed);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);

  // The light path is unaffected: first tap is upper, next is lower.
  network = StubNetwork();
  tapLightButton(true);
  assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2);
  assertNoNetworkCalls();
}

// Manual light toggle between two Low-level timer wakes (#551). At 1400 mAh
// the fixture reads Low with margin, so both wakes start and end at Low (no
// level crossing). Run for both initial physical rocker positions, in both
// notification configurations. Pins:
//   - each wake charges MAH_PER_TIMER_WAKE before its first ADC sample, reads
//     the door once, skips lock/servo/rail/LED work, and when configured
//     attempts its own Low notification (wake 2 is not suppressed by wake 1;
//     MAH_PER_NOTIFY only if the stub connects); the shipped disabled default
//     makes no network call;
//   - the manual toggle changes no estimator state (charge, cached percentage,
//     boot count) and leaves g_lightNextUpper untouched;
//   - the next light press behaves per docs/LIGHT_SWITCH.md: a miss that flips
//     the tracked side when the toggle left the pending half already in, a
//     clean toggle otherwise, and the following press converges.
void testManualToggleBetweenLowTimerWakes(bool upperAlreadyIn,
                                          bool wake1Connects,
                                          bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  rockerUpperIn = upperAlreadyIn;
  g_lockCycleCount = 7;
  const float chargeBefore = 1400.0f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1 (timer, Low).
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Low);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7 && g_lightNextUpper);
  assert(rockerUpperIn == upperAlreadyIn && rockerChanges == 0);

  // Manual toggle: moves only the rocker.
  network = StubNetwork();
  const int adcAfterWake1 = adcReads;
  toggleRockerByHand();
  assert(rockerUpperIn == !upperAlreadyIn && rockerChanges == 1u);
  assert(g_bootCount == bootAfterCold + 1 && adcReads == adcAfterWake1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_consumedMah == chargeAfterWake1 && g_lastBatteryPct == pctAfterWake1);
  assert(g_lightNextUpper && g_lockCycleCount == 7 && ledBlinks == blinksBefore);
  assertNoNetworkCalls();

  // Wake 2 (timer, still Low): own timer charge and own notification.
  const float chargeAtWake2 = chargeAfterWake1 + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Low);
  assert(pctAtWake2 < pctAfterWake1);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lightAttachCount == 0 &&
         !railEnabledThisWake && commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7 && g_lightNextUpper);
  assert(rockerUpperIn == !upperAlreadyIn && rockerChanges == 1u);

  // Press 1 is an upper press: misses if the toggle put upper in, else toggles.
  network = StubNetwork();
  tapLightButton(upperAlreadyIn);
  assert(g_bootCount == bootAfterCold + 3);
  assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 2u : 1u));
  assert(!g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2 && ledBlinks == blinksBefore);
  assertNoNetworkCalls();

  // Press 2 always toggles on the lower side: converged.
  tapLightButton(true);
  assert(!rockerUpperIn && rockerChanges == (upperAlreadyIn ? 3u : 2u));
  assert(g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake2 + 2 * MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctAtWake2 && g_lockCycleCount == 7);
  assertNoNetworkCalls();
}

// Battery reset between two Low-level timer wakes (#553). At 1400 mAh the
// fixture reads Low with margin. A light press first leaves the light state
// non-default (next = lower). Run in both notification configurations. Pins:
//   - wake 1 (timer, Low) charges MAH_PER_TIMER_WAKE before its first ADC
//     sample, reads the door once, skips lock/servo/rail/LED work, and when
//     configured attempts its own Low notification (MAH_PER_NOTIFY only if the
//     stub connects); the shipped disabled default makes no network call;
//   - the reset wake zeroes consumption and caches 100% before any LED blink,
//     skips the lock path and sends no notification, and leaves the RTC light
//     state alone (docs/LIGHT_SWITCH.md: it defaults only after RTC loss);
//   - wake 2 (timer) runs on the fresh estimator: it charges only
//     MAH_PER_TIMER_WAKE from zero, reads Ok, and makes no notification in
//     either configuration, even though wake 1 was Low;
//   - the next light press follows the preserved light state, and after RTC
//     loss the light state returns to the documented default (next = upper).
void testBatteryResetBetweenLowTimerWakes(bool wake1Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1400.0f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Low);
  assertNoNetworkCalls();

  // A light press leaves the light state non-default.
  tapLightButton(true);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1u);
  const float chargeAfterPress = chargeBefore + MAH_PER_LIGHT_PUSH;
  assert(g_consumedMah == chargeAfterPress);
  assertNoNetworkCalls();

  const uint32_t bootAfterPress = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1 (timer, Low).
  const float chargeAtWake1 = chargeAfterPress + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterPress + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake1);
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Low);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7 && !g_lightNextUpper);

  // Reset gesture: zero consumption, cache 100%, no notification, light state
  // untouched.
  network = StubNetwork();
  runBatteryResetWake(8000, 8000);
  assert(g_bootCount == bootAfterPress + 2);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0 &&
         wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(g_lockCycleCount == 7 && !g_lightNextUpper);
  assert(rockerUpperIn && rockerChanges == 1u);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 2 (timer): fresh estimator, Ok, no notification in either config.
  const float chargeAtWake2 = MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Ok);
  assert(pctAtWake2 < 100.0f);
  const int blinksAfterReset = ledBlinks;
  runBatteryTimerWake(restVolts, battery::Level::Ok);
  assert(g_bootCount == bootAfterPress + 3);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(g_consumedMah == chargeAtWake2 && g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(!railEnabledThisWake && commands.empty() &&
         ledBlinks == blinksAfterReset);
  assert(g_lockCycleCount == 7 && !g_lightNextUpper);
  assert(rockerUpperIn && rockerChanges == 1u);
  assertNoNetworkCalls();

  // The next press follows the preserved light state: lower side, toggles.
  tapLightButton(true);
  assert(!rockerUpperIn && g_lightNextUpper && rockerChanges == 2u);
  assert(g_consumedMah == chargeAtWake2 + MAH_PER_LIGHT_PUSH);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();

  // After RTC loss the light state defaults to upper.
  simulateColdBoot();
  runWake();
  assert(g_lightNextUpper && g_consumedMah == 0.0f && g_bootCount == 1);
  assertNoNetworkCalls();
}

// Power loss between two Low-level timer wakes (#555). At 1400 mAh the fixture
// reads Low with margin. A light press first moves the tracked side off its
// default. Run in both notification configurations. Pins:
//   - wake 1 (timer, Low) charges MAH_PER_TIMER_WAKE before its first ADC
//     sample, reads the door once, skips lock/servo/rail/LED work, and when
//     configured attempts its own Low notification (MAH_PER_NOTIFY only if the
//     stub connects); the shipped disabled default makes no network call;
//   - after the power loss (RTC state lost) the cold-boot wake has boot count
//     1, no charge before its first ADC sample, no carried-over consumption,
//     and reads Ok with no notification even though wake 1 was Low;
//   - the following timer wake runs on the restarted estimator: only
//     MAH_PER_TIMER_WAKE from zero, Ok, no notification in either configuration;
//   - the light state returns to the documented upper default
//     (docs/LIGHT_SWITCH.md) while the physical rocker stays in, so the first
//     press afterwards is an upper press that misses and the next converges.
void testPowerLossBetweenLowTimerWakes(bool wake1Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects);
#endif
  g_lockCycleCount = 7;
  const float chargeBefore = 1400.0f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assertNoNetworkCalls();

  // Move the tracked side off the default so the later default is observable.
  const uint32_t bootAfterCold = g_bootCount;
  startLightWake();
  runLightWake(true);
  const float chargeAfterPress = chargeBefore + MAH_PER_LIGHT_PUSH;
  assert(g_bootCount == bootAfterCold + 1);
  assert(g_consumedMah == chargeAfterPress);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assertNoNetworkCalls();

  // Wake 1: timer wake at Low.
  const int blinksBefore = ledBlinks;
  const float chargeAtWake1 = chargeAfterPress + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake1);
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Low);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_lockCycleCount == 7);

  // Power loss: RTC state returns to power-on values; the rocker stays in.
  network = StubNetwork();
  simulateColdBoot();
  assert(g_bootCount == 0 && g_consumedMah == 0.0f &&
         g_lastBatteryPct == 100.0f && g_lockCycleCount == 0);
  assert(g_lightNextUpper && rockerUpperIn && rockerChanges == 1);

  // Cold-boot wake: fresh estimator, Ok, no notification.
  runWake();
  assert(g_bootCount == 1 && wakeTrace.chargeAtFirstAdc == 0.0f);
  assert(g_consumedMah == 0.0f);
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Ok);
  assert(g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_lockCycleCount == 0);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksBefore + 1);  // One Ok blink.
  assertNoNetworkCalls();

  // Following timer wake: only its own charge from zero, Ok, no notification.
  const int blinksAfterBoot = ledBlinks;
  const float chargeAtWake2 = MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Ok);
  runBatteryTimerWake(restVolts, battery::Level::Ok);
  assert(g_bootCount == 2);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(g_consumedMah == chargeAtWake2 && g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(wakeTrace.lockAttachCount == 0 && !railEnabledThisWake &&
         commands.empty() && ledBlinks == blinksAfterBoot);
  assert(g_lightNextUpper && g_lockCycleCount == 0);
  assert(rockerUpperIn && rockerChanges == 1);
  assertNoNetworkCalls();

  // First press is upper: misses on the half already in; the next toggles.
  startLightWake();
  runLightWake(true);
  assert(g_consumedMah == chargeAtWake2 + MAH_PER_LIGHT_PUSH);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assertNoNetworkCalls();
  startLightWake();
  runLightWake(false);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2);
  assert(g_consumedMah == chargeAtWake2 + 2 * MAH_PER_LIGHT_PUSH);
  assertNoNetworkCalls();
}

// Door opening between two Low-level timer wakes (#557). At 1400 mAh the
// fixture reads Low with margin, so both wakes start and end at Low (no level
// crossing). The door starts closed (GPIO35 HIGH) with the lock already
// engaged, then opens (GPIO35 LOW). Run in both notification configurations.
// Pins:
//   - wake 1 (timer, Low, door closed, already locked) charges
//     MAH_PER_TIMER_WAKE before its first ADC sample, reads the door once, makes
//     no lock attempt (no servo, rail, command, LED blink or lock-cycle charge),
//     and when configured attempts its own Low notification (MAH_PER_NOTIFY
//     only if the stub connects); the shipped disabled default makes no network
//     call;
//   - the door opening itself wakes nothing: GPIO35 falling is not an EXT1
//     ANY_HIGH wake source, so boot count, charge, cached percentage, ADC reads
//     and LED state are unchanged;
//   - wake 2 (timer, still Low, bolt retracted) charges its own
//     MAH_PER_TIMER_WAKE, reads the door open once, skips the lock sequence
//     (no servo attach even though the lock is unlatched), and makes its own Low
//     notification attempt (not suppressed by wake 1) when configured.
void testDoorOpensBetweenLowTimerWakes(bool wake1Connects, bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  doorSensorLevel = HIGH;
  lockSwitchClosed = true;
  allowLockServo = false;  // Any lock attach in either wake would assert.
  g_lockCycleCount = 7;
  const float chargeBefore = 1400.0f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(wakeTrace.doorSensorReads == 0 && g_lockCycleCount == 7);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1 (timer, Low, door closed, already locked).
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == HIGH);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Low);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         !railEnabledThisWake && commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7 && lockSwitchClosed);

  // The door opens: nothing wakes, nothing is charged or sampled.
  network = StubNetwork();
  const int adcAfterWake1 = adcReads;
  const int readsAfterWake1 = doorSensorReads;
  doorSensorLevel = LOW;
  lockSwitchClosed = false;  // Opening the door means the bolt was retracted,
                             // so a lock attempt on wake 2 would be visible.
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_bootCount == bootAfterCold + 1 && adcReads == adcAfterWake1);
  assert(doorSensorReads == readsAfterWake1);
  assert(g_consumedMah == chargeAfterWake1 && g_lastBatteryPct == pctAfterWake1);
  assert(g_lockCycleCount == 7 && ledBlinks == blinksBefore);
  assertNoNetworkCalls();

  // Wake 2 (timer, still Low, door open): own charge, skips lock, own notify.
  const float chargeAtWake2 = chargeAfterWake1 + MAH_PER_TIMER_WAKE;
  const float pctAtWake2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAtWake2) == battery::Level::Low);
  assert(pctAtWake2 < pctAfterWake1);
  float chargeAfterWake2 = chargeAtWake2;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake2Connects,
                               wake2Connects, wake2Connects ? 200 : 0);
  if (wake2Connects) {
    assertSuccessfulNotification();
    chargeAfterWake2 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pctAtWake2);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         !railEnabledThisWake && commands.empty() && ledBlinks == blinksBefore);
  assert(g_lockCycleCount == 7 && !lockSwitchClosed);
  assert(wakeCause == 0 && wakeExt1Status == 0);
}

// Door closing between two Low-level timer wakes (#567). The fixture reads
// Low throughout both wakes. Wake 1 runs with the door open (GPIO35 LOW) and
// the bolt retracted. The door is then closed by hand with door EXT1 wake
// modeling disabled, so wake 2 stays a timer wake. The bolt is deliberately left
// retracted so that a lock attempt on either wake would be visible. Run in
// both notification configurations. Pins:
//   - wake 1 (timer, Low, door open) charges MAH_PER_TIMER_WAKE before its first
//     ADC sample, reads the door once after any notification, skips the lock
//     sequence (no servo, rail, command, LED blink or lock-cycle charge) and,
//     when configured, attempts its own Low notification (MAH_PER_NOTIFY only
//     if the stub connects); the shipped disabled default makes no network
//     call;
//   - the door closing itself wakes nothing: boot count, charge, cached
//     percentage, ADC reads and LED state are unchanged;
//   - wake 2 (timer, still Low, door closed, bolt retracted) charges its own
//     MAH_PER_TIMER_WAKE before its first ADC sample, attempts its own
//     notification (not suppressed by wake 1) before the door read, reads the
//     door closed once, runs one lock cycle (loaded ADC sees the pre-lock
//     charge, MAH_PER_LOCK_CYCLE lands before the rest ADC), blinks two Low
//     blinks and, when configured, makes a second notification attempt
//     carrying the post-lock percentage.
void testDoorClosesBetweenLowTimerWakes(bool wake1Connects,
                                        bool wake2Connects) {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
#if !LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(!wake1Connects && !wake2Connects);
#endif
  g_lockCycleCount = 7;
  // The start charge is chosen so that, whatever the notification charges
  // were, the door-read charge is 1409.25 mAh and MAH_PER_LOCK_CYCLE moves the
  // percentage across a rounding boundary, keeping the two notification
  // payloads of wake 2 distinct.
  const float notifyBefore =
      (LIGHT_FAULTS_NOTIFY_CONFIGURED ? 1.0f : 0.0f) *
      ((wake1Connects ? MAH_PER_NOTIFY : 0.0f) +
       (wake2Connects ? MAH_PER_NOTIFY : 0.0f));
  const float chargeBefore =
      1409.25f - 2.0f * MAH_PER_TIMER_WAKE - notifyBefore;
  g_consumedMah = chargeBefore;
  runWake();  // Cold boot with the door open: nothing is driven.
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(g_lightNextUpper == powerOnNextUpper && g_lightNextUpper);
  assert(!rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  const uint32_t bootAfterCold = g_bootCount;
  const int blinksBefore = ledBlinks;

  // Wake 1: door open, bolt retracted. The lock servo is not allowed, so any
  // lock attempt would fail the run.
  assert(doorSensorLevel == LOW && !lockSwitchClosed && !allowLockServo);
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  float chargeAfterWake1 = chargeAtWake1;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, wake1Connects,
                               wake1Connects, wake1Connects ? 200 : 0);
  if (wake1Connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
#endif
  const float pctAfterWake1 = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == LOW);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctAfterWake1 < pctBefore &&
         batteryLevel(pctAfterWake1) == battery::Level::Low);
  assert(wakeTrace.lockAttachCount == 0 && wakeTrace.lockCommands.empty() &&
         !railEnabledThisWake && commands.empty() && ledBlinks == blinksBefore);
  assert(!lockSwitchClosed && g_lockCycleCount == 7);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);

  // Close the door while asleep and evaluate the armed inputs. Door EXT1
  // wake modeling is disabled for this timer-only scenario.
  network = StubNetwork();
  const int adcAfterWake1 = adcReads;
  const int readsAfterWake1 = doorSensorReads;
  doorSensorLevel = HIGH;
  latchExt1WakeFromInputs();
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_bootCount == bootAfterCold + 1 && adcReads == adcAfterWake1);
  assert(doorSensorReads == readsAfterWake1);
  assert(g_consumedMah == chargeAfterWake1 && g_lastBatteryPct == pctAfterWake1);
  assert(g_lockCycleCount == 7 && ledBlinks == blinksBefore);
  assert(!lockSwitchClosed);
  assertNoNetworkCalls();

  // Wake 2: door closed, bolt retracted. Timer charge and notification first,
  // then the lock cycle, then the post-lock indication and notification.
  const float chargeAtWake2 = chargeAfterWake1 + MAH_PER_TIMER_WAKE;
  const float pct1 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtWake2, LOAD_CELL_MIN_V);
  assert(batteryLevel(pct1) == battery::Level::Low && pct1 < pctAfterWake1);
  const float notify1 =
      (LIGHT_FAULTS_NOTIFY_CONFIGURED && wake2Connects) ? MAH_PER_NOTIFY : 0.0f;
  const float chargeAtDoorRead = chargeAtWake2 + notify1;
  const float chargeAfterLock = chargeAtDoorRead + MAH_PER_LOCK_CYCLE;
  // The loaded ADC sample stays at the rest voltage (a sag below the load
  // floor would read as end-of-life, not Low).
  const float pct2 = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAfterLock, LOAD_CELL_MIN_V);
  assert(batteryLevel(pct2) == battery::Level::Low && pct2 < pct1);
  const float chargeAfterWake2 = chargeAfterLock + notify1;

#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  expectNotification(battery::Level::Low, pct2, wake2Connects,
                     wake2Connects, wake2Connects ? 200 : 0);
  const std::string payload2 = network.expectedPayload;
  expectNotification(battery::Level::Low, pct1, wake2Connects,
                     wake2Connects, wake2Connects ? 200 : 0);
  assert(payload2 != network.expectedPayload);
  network.expectSecondAttempt = true;
  network.expectedPayload2 = payload2;
#endif

  allowLockServo = true;
  lockSwitchCloses = true;
  const int adcBefore = adcReads;
  wakeCause = ESP_SLEEP_WAKEUP_TIMER;
  wakeExt1Status = 0;
  wakeDeadlineMs = nowMs + 60000u + 2u * WIFI_TIMEOUT_MS;
  runWake();
  wakeDeadlineMs = 0;
  allowLockServo = false;
  loadedBatteryAdcMilliVolts = -1;

  assert(g_bootCount == bootAfterCold + 2);
  assert(wakeTrace.lightButtonReads == 0 && wakeTrace.lockButtonReads == 0);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake2);
  assert(wakeTrace.doorSensorReads == 1 && doorSensorLevel == HIGH);
  assert(wakeTrace.chargeAtDoorSensorRead == chargeAtDoorRead);
  assert(wakeTrace.cachedPctAtDoorSensorRead == pct1);
  assert(wakeTrace.adcReadsAtDoorSensorRead == adcBefore + 16);
  assert(wakeTrace.wifiOffCallsAtDoorSensorRead ==
         (LIGHT_FAULTS_NOTIFY_CONFIGURED ? 1 : 0));
  assert(wakeTrace.lockAttachCount == 1);
  assert(wakeTrace.chargeAtLockAttach == chargeAtDoorRead);
  assert(wakeTrace.cachedPctAtLockAttach == pct1);
  assert(wakeTrace.adcReadsAtLockAttach == adcBefore + 16);
  assert(wakeTrace.ledBlinksAtLockAttach == blinksBefore);
  assert(!wakeTrace.lockCommands.empty() &&
         wakeTrace.lockCommands.front().angle == LOCK_SERVO_PARK_ANGLE &&
         wakeTrace.lockCommands.back().angle == LOCK_SERVO_PARK_ANGLE);
  assert(lockSwitchClosed && g_lockCycleCount == 8);
  assert(wakeTrace.chargeAtLoadedAdc == chargeAtDoorRead);
  assert(wakeTrace.chargeAtRestAdc == chargeAfterLock);
  assert(adcReads == adcBefore + 48);
  assert(wakeTrace.chargeAtFirstLedBlink == chargeAfterLock);
  assert(wakeTrace.cachedPctAtFirstLedBlink == pct2);
  assert(ledBlinks == blinksBefore + 2);
  assert(g_consumedMah == chargeAfterWake2);
  assert(g_lastBatteryPct == pct2);
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Low);
  assert(!powered && !attached && commands.empty());
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(network.modeStaCalls == 2 && network.modeOffCalls == 2);
  assert(network.beginCalls == 2);
  assert(network.firstChargeAtWifiStart == chargeAtWake2);
  assert(network.firstCachedPctAtWifiStart == pct1);
  assert(network.firstLedBlinksAtWifiStart == blinksBefore);
  assert(network.chargeAtWifiStart == chargeAfterLock);
  assert(network.cachedPctAtWifiStart == pct2);
  assert(network.ledBlinksAtWifiStart == blinksBefore + 2);
  if (wake2Connects) {
    assert(network.postCalls == 2 && network.disconnectCalls == 2);
  } else {
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  assertNoNetworkCalls();
#endif
}

// Timer wake that crosses Ok -> Low on its own charge while the light button
// (GPIO33) is held HIGH through the wake and the following re-wakes (#510).
// Pins, in both notification configurations:
//   - the held-button timer wake never reads GPIO33 or moves the light; it
//     charges MAH_PER_TIMER_WAKE before the first ADC sample, then classifies
//     (the pre-charge estimate would still read Ok), and only then notifies
//     (charge after classification, only when the stub connects);
//   - the latched EXT1 re-wakes press the pending sides in order while the
//     button stays held, charge only MAH_PER_LIGHT_PUSH each, and neither
//     reclassify nor notify: the cached Low percentage is unchanged;
//   - once released, the next timer wake stays Low and classifies again.
void testTimerWakeLowCrossingHeldLightButtonChain(bool connects) {
  resetFixture();
  assert(PIN_LIGHT_BUTTON == 33 && PIN_DOOR_SENSOR == 35);
  assert(digitalRead(PIN_DOOR_SENSOR) == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  const float chargeBefore = 1199.875f;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeBefore, LOAD_CELL_MIN_V);
  assert(g_consumedMah == chargeBefore && g_lastBatteryPct == pctBefore);
  assert(batteryLevel(pctBefore) == battery::Level::Ok);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assertNoNetworkCalls();

  // Wake 1: timer wake, GPIO33 held. The charge alone crosses into Low.
  const uint32_t bootAfterCold = g_bootCount;
  const float chargeAtWake1 = chargeBefore + MAH_PER_TIMER_WAKE;
  assert(batteryLevel(battery::estimatePercent(
             activeProfile(), restVolts, -1.0f, chargeAtWake1,
             LOAD_CELL_MIN_V)) == battery::Level::Low);
  float chargeAfterWake1 = chargeAtWake1;
  lightButtonHeld = true;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, connects, connects,
                               connects ? 200 : 0, lightWakeBit);
  if (connects) {
    assertSuccessfulNotification();
    chargeAfterWake1 += MAH_PER_NOTIFY;
  } else {
    assert(network.modeStaCalls == 1 && network.modeOffCalls == 1);
    assert(network.beginCalls == 1);
    assert(network.disconnectCalls == 0 && network.postCalls == 0);
  }
#else
  assert(!connects);
  runBatteryTimerWake(restVolts, battery::Level::Low, lightWakeBit);
  assertNoNetworkCalls();
#endif
  const float pctLow = g_lastBatteryPct;
  assert(g_bootCount == bootAfterCold + 1);
  assert(wakeTrace.chargeAtFirstAdc == chargeAtWake1);
  assert(g_consumedMah == chargeAfterWake1);
  assert(pctLow < pctBefore && batteryLevel(pctLow) == battery::Level::Low);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 0);
  assert(g_lockCycleCount == 7);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);

  // Wake 2: latched re-wake, still held: presses upper, re-latches.
  network = StubNetwork();
  runLightWake(true);
  assert(g_bootCount == bootAfterCold + 2);
  assert(rockerUpperIn && rockerChanges == 1u && !g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake1 + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctLow);
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
  assertNoNetworkCalls();

  // Wake 3: released before sleep: presses lower, nothing re-latched.
  lightButtonHeld = false;
  runLightWake(false);
  const float chargeAfterChain = chargeAfterWake1 + 2 * MAH_PER_LIGHT_PUSH;
  assert(g_bootCount == bootAfterCold + 3);
  assert(!rockerUpperIn && rockerChanges == 2u && g_lightNextUpper);
  assert(g_consumedMah == chargeAfterChain);
  assert(g_lastBatteryPct == pctLow);
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Low);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assert(g_lockCycleCount == 7);
  assertNoNetworkCalls();

  // The next timer wake charges first, still classifies Low and (when
  // configured) notifies again; the light state is untouched.
  const float chargeAtNext = chargeAfterChain + MAH_PER_TIMER_WAKE;
  const float pctNext = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAtNext, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctNext) == battery::Level::Low && pctNext < pctLow);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Low, connects, connects,
                               connects ? 200 : 0);
  assert(g_consumedMah ==
         chargeAtNext + (connects ? MAH_PER_NOTIFY : 0.0f));
#else
  runBatteryTimerWake(restVolts, battery::Level::Low);
  assertNoNetworkCalls();
  assert(g_consumedMah == chargeAtNext);
#endif
  assert(wakeTrace.chargeAtFirstAdc == chargeAtNext);
  assert(g_lastBatteryPct == pctNext);
  assert(g_lightNextUpper && !rockerUpperIn && rockerChanges == 2u);
  assert(g_lockCycleCount == 7);
}

// Light press that crosses the estimator into Replace while the door reads
// open (GPIO35 low) (#512). At 1699.875 mAh the fixture reads Low; the press
// charge (MAH_PER_LIGHT_PUSH, applied after the stroke) lifts the accumulator
// to Replace. Mirrors testLightPressCrossesIntoLowDoorOpen(). Pins, in both
// notification configurations:
//   - the light-only wake runs the press exactly once and skips the lock path
//     (no door read, servo, ADC, LED or Wi-Fi) and leaves the cache at Low;
//   - the following open-door timer wake charges MAH_PER_TIMER_WAKE before the
//     first ADC sample, classifies and caches Replace without LED blinks, and
//     (configured) POSTs that estimate before MAH_PER_NOTIFY is charged;
//   - the Replace crossing is not notified a second time by the next press.
void testLightPressCrossesIntoReplaceDoorOpen(bool connects) {
  const float chargeBefore = 1699.875f;
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && doorSensorLevel == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = g_lastBatteryPct;
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(ledBlinks == 2);
  assertNoNetworkCalls();

  const float chargeAfterLight = chargeBefore + MAH_PER_LIGHT_PUSH;
  const float pctAfterLight = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAfterLight, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterLight) == battery::Level::Replace);
  assert(batteryLevel(battery::estimatePercent(
             activeProfile(), restVolts, -1.0f, chargeBefore,
             LOAD_CELL_MIN_V)) == battery::Level::Low);

  // Wake 1: light-only EXT1 wake with the door open; the lock path must not run
  // and the crossing is not classified.
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const uint32_t bootBefore = g_bootCount;
  const unsigned changesBefore = rockerChanges;
  allowLockServo = false;  // The servo stub rejects any lock attach.
  startLightWake();
  assert(wakeExt1Status == lightWakeBit);
  runLightWake(true);
  assert(g_bootCount == bootBefore + 1);
  assert(wakeTrace.lightAttachCount == 1);
  assert(wakeTrace.chargeAtLightPowerOff == chargeBefore);
  assert(rockerUpperIn && rockerChanges == changesBefore + 1u);
  assert(!g_lightNextUpper);
  assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0 &&
         wakeTrace.lockCommands.empty());
  assert(doorSensorLevel == LOW && !lockSwitchClosed && g_lockCycleCount == 7);
  assert(adcReads == adcBefore && ledBlinks == blinksBefore);
  assert(wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(g_consumedMah == chargeAfterLight);
  assert(g_lastBatteryPct == pctBefore &&
         batteryLevel(g_lastBatteryPct) == battery::Level::Low);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 2: the open-door timer wake surfaces the Replace crossing.
  const float chargeAfterTimer = chargeAfterLight + MAH_PER_TIMER_WAKE;
  const int blinksBeforeTimer = ledBlinks;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, connects, connects,
                               connects ? 200 : 0);
  assert(network.chargeAtWifiStart == chargeAfterTimer);
  assert(g_consumedMah == chargeAfterTimer + (connects ? MAH_PER_NOTIFY : 0.0f));
  if (connects) {
    assertSuccessfulNotification();
  }
#else
  assert(!connects);
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assert(g_consumedMah == chargeAfterTimer);
  assertNoNetworkCalls();
#endif
  assert(wakeTrace.chargeAtFirstAdc == chargeAfterTimer);
  assert(ledBlinks == blinksBeforeTimer);
  assert(g_lastBatteryPct < pctBefore &&
         batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
  assert(g_lockCycleCount == 7 && !lockSwitchClosed);

  // The next press still alternates cleanly with no unexpected network calls.
  network = StubNetwork();
  doorSensorLevel = LOW;
  assertNextLightPressStillWorks();
}

// Light press that crosses the estimator into Replace while the door reads
// open (GPIO35 low) (#512) with a manual rocker toggle landing mid-stroke
// (#518). At 1699.875 mAh the fixture reads Low; the press charge
// (MAH_PER_LIGHT_PUSH, applied after the stroke) lifts the accumulator to
// Replace. Mirrors testLightPressCrossesIntoReplaceDoorOpen(). Pins, in both
// notification configurations:
//   - a hand toggle halfway through the outbound sweep does not abort the press:
//     it completes once, the press adds no rocker change of its own (the
//     side was already in), the tracked state still flips only after the
//     stroke completes and the charge is applied after it;
//   - the light-only wake runs the press exactly once and skips the lock path
//     (no door read, servo, ADC, LED or Wi-Fi) and leaves the cache at Low;
//   - the following open-door timer wake charges MAH_PER_TIMER_WAKE before the
//     first ADC sample, classifies and caches Replace without LED blinks, and
//     (configured) POSTs that estimate before MAH_PER_NOTIFY is charged;
//   - the Replace crossing is not notified a second time by the next press.
void testLightPressCrossesIntoReplaceDoorOpenManualToggleInStroke(bool connects) {
  const float chargeBefore = 1699.875f;
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && doorSensorLevel == LOW);
  assert(digitalRead(PIN_LOCK_STATE) == HIGH);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = g_lastBatteryPct;
  assert(batteryLevel(pctBefore) == battery::Level::Low);
  assert(ledBlinks == 2);
  assertNoNetworkCalls();

  const float chargeAfterLight = chargeBefore + MAH_PER_LIGHT_PUSH;
  const float pctAfterLight = battery::estimatePercent(
      activeProfile(), restVolts, -1.0f, chargeAfterLight, LOAD_CELL_MIN_V);
  assert(batteryLevel(pctAfterLight) == battery::Level::Replace);
  assert(batteryLevel(battery::estimatePercent(
             activeProfile(), restVolts, -1.0f, chargeBefore,
             LOAD_CELL_MIN_V)) == battery::Level::Low);

  // Wake 1: light-only EXT1 wake with the door open; the lock path must not run
  // and the crossing is not classified.
  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const uint32_t bootBefore = g_bootCount;
  const unsigned changesBefore = rockerChanges;
  allowLockServo = false;  // The servo stub rejects any lock attach.
  startLightWake();
  assert(wakeExt1Status == lightWakeBit);
  assert(!rockerUpperIn);
  toggleRockerMidOutbound = true;  // Hand flips the rocker mid-outbound.
  runLightWake(true);
  assert(!toggleRockerMidOutbound);
  assert(g_bootCount == bootBefore + 1);
  assert(wakeTrace.lightAttachCount == 1);
  assert(wakeTrace.chargeAtLightPowerOff == chargeBefore);
  assert(wakeTrace.nextUpperAtLightPowerOff == 1);  // Not flipped at stroke end.
  assert(rockerUpperIn && rockerChanges == changesBefore + 1u);
  assert(!g_lightNextUpper);
  assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0 &&
         wakeTrace.lockCommands.empty());
  assert(doorSensorLevel == LOW && !lockSwitchClosed && g_lockCycleCount == 7);
  assert(adcReads == adcBefore && ledBlinks == blinksBefore);
  assert(wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(g_consumedMah == chargeAfterLight);
  assert(g_lastBatteryPct == pctBefore &&
         batteryLevel(g_lastBatteryPct) == battery::Level::Low);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // Wake 2: the open-door timer wake surfaces the Replace crossing.
  const float chargeAfterTimer = chargeAfterLight + MAH_PER_TIMER_WAKE;
  const int blinksBeforeTimer = ledBlinks;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  runTimerWakeWithNotification(battery::Level::Replace, connects, connects,
                               connects ? 200 : 0);
  assert(network.chargeAtWifiStart == chargeAfterTimer);
  assert(g_consumedMah == chargeAfterTimer + (connects ? MAH_PER_NOTIFY : 0.0f));
  if (connects) {
    assertSuccessfulNotification();
  }
#else
  assert(!connects);
  runBatteryTimerWake(restVolts, battery::Level::Replace);
  assert(g_consumedMah == chargeAfterTimer);
  assertNoNetworkCalls();
#endif
  assert(wakeTrace.chargeAtFirstAdc == chargeAfterTimer);
  assert(ledBlinks == blinksBeforeTimer);
  assert(g_lastBatteryPct < pctBefore &&
         batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
  assert(g_lockCycleCount == 7 && !lockSwitchClosed);

  // The next press still alternates cleanly with no unexpected network calls.
  network = StubNetwork();
  doorSensorLevel = LOW;
  assertNextLightPressStillWorks();
}

// Power loss during the stroke of a light press that would have crossed the
// estimator into Replace (#520). At 1699.875 mAh the fixture reads Low; the
// press charge is applied only after a completed stroke, so a cut press never
// reaches Replace. Cut outbound (peak not reached) and returning (peak reached,
// rocker already moved) in both notification configurations. Pins:
//   - the interrupted press neither charges nor flips the pending side;
//   - after the loss the RTC state defaults as documented (pending upper,
//     zero charge, 100% cached, boot count 0), not the pre-loss lower/1699.875;
//   - the first boot only measures and shows the level: no stroke, no lock path
//     and no network call, even with a connectable stub;
//   - the first tap misses at most once (only when the upper half is already
//     in) and the following tap always toggles: re-convergence within one tap;
//   - the Replace crossing is not notified (the charge was lost with the RTC).
void testPowerLossDuringReplaceCrossingStroke(bool connects) {
  for (const CutAt interruption : {CutAt::Outbound, CutAt::Returning}) {
    const float chargeBefore = 1699.875f;
    resetFixture();
    assert(PIN_DOOR_SENSOR == 35 && doorSensorLevel == LOW);
    assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
    assert(connects ? notifyConfigured() : true);
    g_lockCycleCount = 7;
    runWake();
    tapLightButton(true);  // Upper in, lower pending (non-default state).
    g_consumedMah = chargeBefore;
    network = StubNetwork();
    network.connects = connects;
    network.httpBeginOk = connects;
    network.postCode = connects ? 200 : 0;
    assert(rockerUpperIn && !g_lightNextUpper);
    assert(batteryLevel(battery::estimatePercent(
               activeProfile(), fixtureRestVolts(), -1.0f, chargeBefore,
               LOAD_CELL_MIN_V)) == battery::Level::Low);
    assert(batteryLevel(battery::estimatePercent(
               activeProfile(), fixtureRestVolts(), -1.0f,
               chargeBefore + MAH_PER_LIGHT_PUSH, LOAD_CELL_MIN_V)) ==
           battery::Level::Replace);

    // The lower press is cut mid-stroke: nothing is charged or flipped.
    const unsigned changesBefore = rockerChanges;
    startLightWake();
    runLightWake(false, interruption);
    assert(g_consumedMah == chargeBefore && !g_lightNextUpper);
    assert(rockerChanges == changesBefore + (interruption == CutAt::Returning ? 1u : 0u));
    assert(rockerUpperIn == (interruption == CutAt::Outbound));
    assertNoNetworkCalls();

    // Power returns with RTC state lost: documented defaults, nothing else.
    simulateColdBoot();
    const unsigned changesAtLoss = rockerChanges;
    const bool upperInAtLoss = rockerUpperIn;
    runWake();
    assert(g_lightNextUpper && g_consumedMah == 0.0f);
    assert(g_bootCount == 1 && g_lockCycleCount == 0);
    assert(wakeTrace.chargeAtFirstAdc == 0.0f);
    assert(batteryLevel(g_lastBatteryPct) != battery::Level::Replace);
    assert(!railEnabledThisWake && commands.empty());
    assert(rockerChanges == changesAtLoss && rockerUpperIn == upperInAtLoss);
    assertNoNetworkCalls();

    // At most one harmless miss, then the next tap toggles.
    const bool miss = upperInAtLoss;  // Default side is upper.
    assert(miss == (interruption == CutAt::Outbound));
    tapLightButton(!miss);
    if (miss) {
      assert(g_lightNextUpper == false && rockerUpperIn);
      tapLightButton(true);
    }
    assert(g_lightNextUpper == !rockerUpperIn);
    tapLightButton(true);  // Alternation continues cleanly.
    assert(g_consumedMah == (miss ? 3.0f : 2.0f) * MAH_PER_LIGHT_PUSH);
    assertNoNetworkCalls();
  }
}

// Door closing during the stroke of a light press that crosses the estimator
// into Replace (#523). At 1699.875 mAh the fixture reads Low; the press charge
// (MAH_PER_LIGHT_PUSH, applied after the stroke) lifts it to Replace. The door
// (GPIO35) rises during the outbound sweep, the peak hold or the return sweep,
// for an upper and a lower press. Pins, in both notification configurations:
//   - the press completes once and alternates the pending side; its charge
//     lands after the stroke and the door-close moment still sees the old one;
//   - the lock path is skipped for that wake (no door read, servo, ADC, LED or
//     Wi-Fi), the cache stays at Low and the Replace crossing is not notified;
//   - the latched door wake locks (or not) with the loaded ADC seeing the press
//     charge, classifies Replace with 3 blinks and (configured) POSTs that
//     estimate before MAH_PER_NOTIFY is charged;
//   - when locked, the next wake hits the already-locked guard and does nothing;
//   - the next light press alternates cleanly with no further notification.
void testReplaceCrossingPressDoorClosesInStroke(bool connects) {
  const float chargeBefore = 1699.875f;
  for (const CloseDoorAt phase :
       {CloseDoorAt::Outbound, CloseDoorAt::Hold, CloseDoorAt::Returning}) {
    for (const bool pressUpper : {true, false}) {
      for (const bool lockCloses : {true, false}) {
        resetFixture();
        assert(PIN_DOOR_SENSOR == 35 && digitalRead(PIN_DOOR_SENSOR) == LOW);
        assert(digitalRead(PIN_LOCK_STATE) == HIGH);
        assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
        assert(connects ? notifyConfigured() : true);
        g_lockCycleCount = 7;
        g_consumedMah = chargeBefore;
        runWake();
        if (!pressUpper) {
          tapLightButton(true);  // Leave lower pending while open.
          g_consumedMah = chargeBefore;
        }
        const float restVolts = fixtureRestVolts();
        const float pctBefore = g_lastBatteryPct;
        assert(batteryLevel(pctBefore) == battery::Level::Low);
        const float chargeAfterLight = chargeBefore + MAH_PER_LIGHT_PUSH;
        assert(batteryLevel(battery::estimatePercent(
                   activeProfile(), restVolts, -1.0f, chargeAfterLight,
                   LOAD_CELL_MIN_V)) == battery::Level::Replace);
        network = StubNetwork();
        assertNoNetworkCalls();

        const int adcBefore = adcReads;
        const int blinksBefore = ledBlinks;
        const unsigned changesBefore = rockerChanges;
        const uint32_t bootBefore = g_bootCount;
        assert(g_lightNextUpper == pressUpper);

        // Wake 1: light-only EXT1 wake; GPIO35 rises HIGH mid-stroke.
        modelDoorExt1Wake = true;
        allowLockServo = false;  // The servo stub rejects any lock attach.
        closeDoorAt = phase;
        startLightWake();
        assert(wakeExt1Status == lightWakeBit);
        runLightWake(pressUpper);
        assert(closeDoorAt == CloseDoorAt::None && wakeTrace.doorClosedMidStroke);
        assert(wakeTrace.chargeAtDoorClose == chargeBefore);
        assert(wakeTrace.lightAttachCount == 1);
        assert(wakeTrace.chargeAtLightPowerOff == chargeBefore);
        assert(doorSensorLevel == HIGH);
        assert(g_bootCount == bootBefore + 1);
        assert(rockerUpperIn == pressUpper && rockerChanges == changesBefore + 1u);
        assert(g_lightNextUpper == !pressUpper);
        assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0 &&
               wakeTrace.lockCommands.empty());
        assert(g_lockCycleCount == 7 && !lockSwitchClosed);
        assert(adcReads == adcBefore && ledBlinks == blinksBefore);
        assert(wakeTrace.chargeAtFirstAdc < 0.0f);
        assert(g_consumedMah == chargeAfterLight);
        assert(g_lastBatteryPct == pctBefore &&
               batteryLevel(g_lastBatteryPct) == battery::Level::Low);
        assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == doorWakeBit);
        assertNoNetworkCalls();

        // Wake 2: latched door wake surfaces and (configured) notifies Replace.
        runLatchedDoorLockWake(lockCloses, battery::Level::Replace, connects,
                               connects, connects ? 200 : 0);
        assert(g_bootCount == bootBefore + 2);
        const float chargeAtEstimate =
            chargeAfterLight + (lockCloses ? MAH_PER_LOCK_CYCLE : 0.0f);
        const float chargeAfterWake2 =
            chargeAtEstimate + (connects ? MAH_PER_NOTIFY : 0.0f);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
        assert(network.chargeAtWifiStart == chargeAtEstimate);
        if (connects) {
          assertSuccessfulNotification();
        }
#else
        assertNoNetworkCalls();
#endif
        assert(g_consumedMah == chargeAfterWake2);
        assert(g_lastBatteryPct < pctBefore &&
               batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
        assert(g_lockCycleCount == (lockCloses ? 8u : 7u));
        assert(rockerUpperIn == pressUpper && g_lightNextUpper == !pressUpper);
        const float pctAfterWake2 = g_lastBatteryPct;

        // Wake 3 (when locked): the already-locked guard skips everything.
        if (lockCloses) {
          const int adcBeforeWake3 = adcReads;
          const int blinksBeforeWake3 = ledBlinks;
          const uint32_t wake3StartMs = nowMs;
          network = StubNetwork();
          wakeDeadlineMs = wake3StartMs + kWakeStartupMs + 500u;
          runWake();
          assert(nowMs == wakeDeadlineMs);
          wakeDeadlineMs = 0;
          assert(g_bootCount == bootBefore + 3);
          assert(wakeTrace.doorSensorReads == 1 && wakeTrace.lockAttachCount == 0);
          assert(!railEnabledThisWake && commands.empty() &&
                 wakeTrace.lockCommands.empty());
          assert(lockSwitchClosed && g_lockCycleCount == 8);
          assert(g_consumedMah == chargeAfterWake2 &&
                 g_lastBatteryPct == pctAfterWake2);
          assert(adcReads == adcBeforeWake3 && ledBlinks == blinksBeforeWake3);
          assertNoNetworkCalls();
        }

        // Next light press alternates to the opposite side, no notification.
        network = StubNetwork();
        allowLockServo = false;
        startLightWake();
        runLightWake(!pressUpper);
        assert(rockerUpperIn == !pressUpper &&
               rockerChanges == changesBefore + 2u);
        assert(g_lightNextUpper == pressUpper);
        assert(g_consumedMah == chargeAfterWake2 + MAH_PER_LIGHT_PUSH);
        assert(g_lastBatteryPct == pctAfterWake2);
        assertNoNetworkCalls();
      }
    }
  }
}

// First-boot light press (no RTC state) whose battery estimate is already Low
// (#525). The cold-booted RTC has zero charge, a 100% cache and the default
// upper-first side; the fixture voltage (2240 mV) reads Low by itself, so the
// first wake that measures moves the estimator from the cached Ok into Low.
// Pins, for an upper-in and a lower-in rocker, in both notification
// configurations:
//   - the first press behaves as a first press: upper stroke from the RTC
//     default, one attach, nothing measured, blinked or notified, the 100%
//     cache survives and only MAH_PER_LIGHT_PUSH is charged after the stroke;
//   - the next wake (timer, or latched door wake with or without a closing
//     lock) surfaces Low: the ADC sees the press charge (plus lock charge),
//     Low is 2 blinks (door wake) and the (configured) POST precedes
//     MAH_PER_NOTIFY;
//   - the following light press alternates to the lower side with no further
//     notification.
void testFirstBootLightPressCrossesIntoLow(bool viaDoor, bool lockCloses,
                                           bool connects) {
  for (const bool upperAlreadyIn : {false, true}) {
    resetFixture();
    batteryAdcMilliVolts = 2240;  // Rest voltage alone gives Low.
    rockerUpperIn = upperAlreadyIn;
    assert(PIN_DOOR_SENSOR == 35 && doorSensorLevel == LOW);
    assert(digitalRead(PIN_LOCK_STATE) == HIGH);
    assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
    assert(g_bootCount == 0 && g_consumedMah == 0.0f &&
           g_lastBatteryPct == 100.0f && g_lightNextUpper);
    const float restVolts = fixtureRestVolts();
    assert(batteryLevel(battery::estimatePercent(
               activeProfile(), restVolts, -1.0f, MAH_PER_LIGHT_PUSH,
               LOAD_CELL_MIN_V)) == battery::Level::Low);
    assertNoNetworkCalls();

    // Wake 1: the very first wake is a light press; no RTC state exists.
    allowLockServo = false;  // The servo stub rejects any lock attach.
    startLightWake();
    assert(wakeExt1Status == lightWakeBit);
    runLightWake(true);
    assert(g_bootCount == 1);
    assert(wakeTrace.lightAttachCount == 1);
    assert(rockerUpperIn && rockerChanges == (upperAlreadyIn ? 0u : 1u));
    assert(!g_lightNextUpper);
    assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0 &&
           wakeTrace.lockCommands.empty());
    assert(g_lockCycleCount == 0 && !lockSwitchClosed);
    assert(adcReads == 0 && ledBlinks == 0);
    assert(wakeTrace.chargeAtFirstAdc < 0.0f);
    assert(g_consumedMah == MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == 100.0f);
    assert(wakeCause == 0 && wakeExt1Status == 0);
    assertNoNetworkCalls();

    // Wake 2: the first measurement surfaces Low.
    const unsigned changesAfterPress = rockerChanges;
    if (!viaDoor) {
      const float chargeAtEstimate = MAH_PER_LIGHT_PUSH + MAH_PER_TIMER_WAKE;
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
      // The estimate is voltage-limited here, so the notification charge does
      // not move the percentage; the shared timer helper cannot be used.
      const float expectedPct = battery::estimatePercent(
          activeProfile(), restVolts, -1.0f, chargeAtEstimate, LOAD_CELL_MIN_V);
      assert(batteryLevel(expectedPct) == battery::Level::Low);
      expectNotification(battery::Level::Low, expectedPct, connects, connects,
                         connects ? 200 : 0);
      const int adcBeforeTimer = adcReads;
      const uint32_t timerStartMs = nowMs;
      wakeCause = ESP_SLEEP_WAKEUP_TIMER;
      wakeExt1Status = 0;
      wakeDeadlineMs = timerStartMs + WIFI_TIMEOUT_MS + 200u;
      runWake();
      wakeDeadlineMs = 0;
      assert(adcReads == adcBeforeTimer + 16);
      assert(wakeTrace.chargeAtFirstAdc == chargeAtEstimate);
      assert(wakeTrace.lightAttachCount == 0 && wakeTrace.lockAttachCount == 0);
      assert(network.chargeAtWifiStart == chargeAtEstimate);
      assert(network.cachedPctAtWifiStart == expectedPct);
      if (connects) {
        assertSuccessfulNotification();
        assert(network.chargeAtPost == chargeAtEstimate);
        assert(network.cachedPctAtPost == expectedPct);
        assert(nowMs - timerStartMs < WIFI_TIMEOUT_MS);
      } else {
        assert(nowMs - timerStartMs >= WIFI_TIMEOUT_MS);
      }
      assert(g_lastBatteryPct == expectedPct);
      assert(g_consumedMah ==
             chargeAtEstimate + (connects ? MAH_PER_NOTIFY : 0.0f));
#else
      assert(!connects);
      runBatteryTimerWake(restVolts, battery::Level::Low);
      assert(g_consumedMah == chargeAtEstimate);
      assertNoNetworkCalls();
#endif
      assert(ledBlinks == 0);
    } else {
      const int blinksBefore = ledBlinks;
      modelDoorExt1Wake = true;
      doorSensorLevel = HIGH;
      wakeCause = ESP_SLEEP_WAKEUP_EXT1;
      wakeExt1Status = doorWakeBit;
      runLatchedDoorLockWake(lockCloses, battery::Level::Low, connects,
                             connects, connects ? 200 : 0);
      assert(ledBlinks == blinksBefore + 2);
      assert(g_lockCycleCount == (lockCloses ? 1u : 0u));
      const float chargeAtEstimate =
          MAH_PER_LIGHT_PUSH + (lockCloses ? MAH_PER_LOCK_CYCLE : 0.0f);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
      assert(network.chargeAtWifiStart == chargeAtEstimate);
      if (connects) assertSuccessfulNotification();
      assert(g_consumedMah ==
             chargeAtEstimate + (connects ? MAH_PER_NOTIFY : 0.0f));
#else
      assert(g_consumedMah == chargeAtEstimate);
      assertNoNetworkCalls();
#endif
    }
    assert(g_lastBatteryPct < 100.0f &&
           batteryLevel(g_lastBatteryPct) == battery::Level::Low);
    assert(rockerUpperIn && rockerChanges == changesAfterPress);
    assert(!g_lightNextUpper);

    // The following press alternates to the lower side, nothing notified.
    allowLockServo = false;
    const float chargeBeforeNext = g_consumedMah;
    const float pctBeforeNext = g_lastBatteryPct;
    network = StubNetwork();
    startLightWake();
    runLightWake(false);
    assert(!rockerUpperIn && rockerChanges == changesAfterPress + 1u);
    assert(g_lightNextUpper);
    assert(g_consumedMah == chargeBeforeNext + MAH_PER_LIGHT_PUSH);
    assert(g_lastBatteryPct == pctBeforeNext);
    assertNoNetworkCalls();
  }
}

// Light press that crosses the estimator into Low while GPIO33 stays held HIGH
// through the same wake as a door-closed lock sequence (#514). Pins, in both
// notification configurations:
//   - the press runs exactly once, first, charging MAH_PER_LIGHT_PUSH only
//     after the stroke, and never reads GPIO33 (held-button limitation #117);
//   - the lock sequence then charges the lock cycle, estimates Low, blinks the
//     Low indication, and only afterwards (configured, connected) charges
//     MAH_PER_NOTIFY;
//   - sleep entry re-latches the still-held button, and that re-wake presses
//     the other side once, charges only MAH_PER_LIGHT_PUSH, and neither blinks
//     nor notifies again.
void testLightPressCrossesIntoLowHeldButton(bool connects) {
  const float chargeBefore = 1199.875f;
  resetFixture();
  doorSensorLevel = HIGH;
  allowLockServo = true;
  lockSwitchCloses = true;
  assert(PIN_LIGHT_BUTTON == 33 && PIN_DOOR_SENSOR == 35);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  g_lockCycleCount = 7;
  g_consumedMah = chargeBefore;
  runWake();
  const float restVolts = fixtureRestVolts();
  const float pctBefore = g_lastBatteryPct;
  assert(batteryLevel(pctBefore) == battery::Level::Ok);
  assert(g_consumedMah == chargeBefore);
  assertNoNetworkCalls();

  const float chargeAfterLight = chargeBefore + MAH_PER_LIGHT_PUSH;
  const float chargeBeforeEstimate = chargeAfterLight + MAH_PER_LOCK_CYCLE;
  const float expectedPct = battery::estimatePercent(
      activeProfile(), restVolts, restVolts / cellCount(), chargeBeforeEstimate,
      LOAD_CELL_MIN_V);
  assert(batteryLevel(battery::estimatePercent(
             activeProfile(), restVolts, -1.0f, chargeAfterLight,
             LOAD_CELL_MIN_V)) == battery::Level::Low);
  assert(batteryLevel(expectedPct) == battery::Level::Low);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  expectNotification(battery::Level::Low, expectedPct, connects, connects,
                     connects ? 200 : 0);
#else
  assert(!connects);
#endif

  const int adcBefore = adcReads;
  const int blinksBefore = ledBlinks;
  const uint32_t bootBefore = g_bootCount;
  const unsigned changesBefore = rockerChanges;
  lightButtonHeld = true;
  wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  wakeExt1Status = lightWakeBit | doorWakeBit;
  runWake();

  assert(g_bootCount == bootBefore + 1);
  assert(wakeTrace.lightAttachCount == 1);
  assert(wakeTrace.chargeAtLightPowerOff == chargeBefore);
  assert(rockerUpperIn && rockerChanges == changesBefore + 1u &&
         !g_lightNextUpper);
  assert(wakeTrace.lightButtonReads == 0);
  assert(wakeTrace.lockAttachCount == 1 && lockSwitchClosed);
  assert(g_lockCycleCount == 8);
  assert(wakeTrace.chargeAtLockAttach == chargeAfterLight);
  assert(wakeTrace.cachedPctAtLockAttach == pctBefore);
  assert(wakeTrace.chargeAtFirstAdc == chargeAfterLight);
  assert(wakeTrace.chargeAtRestAdc == chargeBeforeEstimate);
  assert(adcReads == adcBefore + 32);
  assert(wakeTrace.chargeAtFirstLedBlink == chargeBeforeEstimate);
  assert(wakeTrace.cachedPctAtFirstLedBlink == expectedPct);
  assert(ledBlinks == blinksBefore + 2);
  const float chargeAfterWake =
      chargeBeforeEstimate + (connects ? MAH_PER_NOTIFY : 0.0f);
  assert(g_consumedMah == chargeAfterWake);
  assert(g_lastBatteryPct == expectedPct &&
         batteryLevel(g_lastBatteryPct) == battery::Level::Low);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  assert(network.chargeAtWifiStart == chargeBeforeEstimate);
  assert(network.cachedPctAtWifiStart == expectedPct);
  assert(network.ledBlinksAtWifiStart == blinksBefore + 2);
  if (connects) {
    assert(network.chargeAtPost == chargeBeforeEstimate);
    assertSuccessfulNotification();
  }
#else
  assertNoNetworkCalls();
#endif
  // The held button re-latches; the door wake is not modelled as latched.
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);

  // Wake 2: re-wake while still held presses the other side once; no
  // classification, indication or notification.
  network = StubNetwork();
  doorSensorLevel = LOW;
  const int blinksAfterWake1 = ledBlinks;
  const float pctLow = g_lastBatteryPct;
  runLightWake(false);
  assert(g_bootCount == bootBefore + 2);
  assert(!rockerUpperIn && rockerChanges == changesBefore + 2u &&
         g_lightNextUpper);
  assert(g_consumedMah == chargeAfterWake + MAH_PER_LIGHT_PUSH);
  assert(g_lastBatteryPct == pctLow && ledBlinks == blinksAfterWake1);
  assert(g_lockCycleCount == 8);
  assertNoNetworkCalls();
  assert(wakeCause == ESP_SLEEP_WAKEUP_EXT1 && wakeExt1Status == lightWakeBit);
}

// Battery-reset gesture performed while the estimator reads Replace and the
// door reads open (GPIO35 low) (#516). A prior light press leaves the light
// state non-default (g_lightNextUpper false). Pins, in both notification
// configurations:
//   - the reset wake zeroes consumption and caches 100% before any LED blink,
//     skips the lock path (no door read, servo, ADC or Wi-Fi) and sends no
//     Replace notification even though the pre-reset level was Replace;
//   - the reset leaves the RTC light state alone; after RTC loss (battery
//     change) the light state returns to the documented default (next = upper);
//   - the next press is a first press on a fresh estimator.
void testBatteryResetAtReplaceDoorOpen() {
  resetFixture();
  assert(PIN_DOOR_SENSOR == 35 && doorSensorLevel == LOW);
  assert(notifyConfigured() == (LIGHT_FAULTS_NOTIFY_CONFIGURED != 0));
  batteryAdcMilliVolts = 3000;
  g_lockCycleCount = 7;
  g_consumedMah = activeProfile().capacityMah * 0.9f;
  runWake();
  assert(batteryLevel(g_lastBatteryPct) == battery::Level::Replace);
  assertNoNetworkCalls();

  // Wake 1: a light press leaves the light state non-default.
  startLightWake();
  runLightWake(true);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(g_consumedMah ==
         activeProfile().capacityMah * 0.9f + MAH_PER_LIGHT_PUSH);
  assertNoNetworkCalls();

  // Wake 2: reset gesture with the door open at Replace.
  const uint32_t bootBefore = g_bootCount;
  runBatteryResetWake(8000, 8000);
  assert(doorSensorLevel == LOW && g_bootCount == bootBefore + 1);
  assert(g_consumedMah == 0.0f && g_lastBatteryPct == 100.0f);
  assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0 &&
         wakeTrace.lockCommands.empty() && wakeTrace.chargeAtFirstAdc < 0.0f);
  assert(g_lockCycleCount == 7 && !lockSwitchClosed);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();

  // RTC loss: light state returns to the documented default; the next press is
  // a first press on a fresh estimator (upper already in, so no rocker change).
  simulateColdBoot();
  runWake();
  assert(g_bootCount == 1 && g_lightNextUpper && g_consumedMah == 0.0f);
  assert(!railEnabledThisWake && commands.empty());
  assertNoNetworkCalls();
  startLightWake();
  runLightWake(true);
  assert(g_bootCount == 2 && g_consumedMah == MAH_PER_LIGHT_PUSH);
  assert(!g_lightNextUpper && rockerUpperIn && rockerChanges == 1);
  assert(wakeTrace.doorSensorReads == 0 && wakeTrace.lockAttachCount == 0);
  assert(wakeCause == 0 && wakeExt1Status == 0);
  assertNoNetworkCalls();
}

void testPowerCutMidPress() {
  // docs/LIGHT_SWITCH.md, an interrupted attempt leaves its side pending.
  resetFixture();
  startLightWake();
  runLightWake(true, CutAt::Outbound);
  startLightWake();
  runLightWake(true);

  // The state must still be pending after reaching the press angle.
  startLightWake();
  runLightWake(false, CutAt::Returning);
  startLightWake();
  runLightWake(false);
}

}  // namespace

int main() {
  assert(powerOnNextUpper);  // Check the sketch's actual static initializer.
  assert(WIFI_NOTIFY_ENABLED == bool(LIGHT_FAULTS_NOTIFY_CONFIGURED));
  assert(notifyConfigured() == bool(LIGHT_FAULTS_NOTIFY_CONFIGURED));
  testMixedManualAndButtonSequence();
  testManualBurstsBetweenTaps();
  testManualToggleDuringOutboundStroke();
  testFirstBootLightWake(LOW);   // GPIO35 tied to GND: door open.
  testFirstBootLightWake(HIGH);  // GPIO35 tied high: door closed.
  testLightPressDoorClosesMidStroke();
  testLightPressCrossesIntoLowDoorOpen();
  testLightPressDoorClosesMidStrokeAlreadyLocked();
  testLightPressDoorClosesAndReopensMidStroke();
  testTimerWakeWithDoorOpenThenLightPress();
  testTimerWakeThenImmediateLightPress();
  testTimerWakeThenInterruptedLightPress();
  testTimerWakeWithHeldLightButton();
  testTimerWakeWithLightButtonReleasedBeforeSleep();
  testTimerWakeThenHeldLightButton();
  testTimerWakeThenHeldLightButtonInterrupted();
  testTimerWakeThenManualToggleThenLightPress();
  testTwoTimerWakesWithManualToggleBetween();
  testTwoLightPressesWithManualToggleBetween();
  testTwoLightPressesWithManualToggleInterrupted();
  testLockShortPressWithDoorOpenThenTimerWake();
  testLockShortPressWithDoorOpenThenLightPress();
  testLockShortPressAtLowBatteryThenLightPress();
  testHeldLightButtonAcrossWakes();
  testRtcStateLossMidSequence();
  testManualToggleDuringPowerLossBetweenTaps();
  testBatteryResetWithDoorOpen();
  testBatteryResetDuringLightSequence();
  testBatteryEstimateAfterReset();
  testHeldLockButtonAcrossWakesDoorClosed();
  testHeldLockButtonReleasedDuringWaitDoorClosed();
  testHeldLockButtonReleasedBeforeResetOnLaterWakeDoorClosed();
  testBatteryResetThenLightPress();
  testTwoBatteryResetsThenLightPress();
  testTimerWakeThenBatteryReset();
  testTimerWakeWithHeldLockButtonLatchesBatteryReset();
  testBatteryResetThenTimerWakeThenLightPress();
  testBatteryResetThenTimerWakeThenInterruptedLightPress();
  testBatteryResetWithHeldLightButton();
  testBatteryResetWithLightButtonReleasedBeforeSleep();
  testBatteryResetReleaseCapWithHeldLightButton();
  testBatteryResetWithHeldLightButtonThenPressAfterRelease();
  testLightPressesWithStoredBatteryLevel(2240, battery::Level::Low, 2);
  testLightPressesWithStoredBatteryLevel(2100, battery::Level::Replace, 3);
  testLightPressesAcrossBatteryThresholds();
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testNotificationAfterCompletedBatteryResetWake();
  testBatteryResetThenLightPressBeforeLowNotification();
  testBatteryResetWithHeldLightButtonLowVoltageNotify(true);
  testBatteryResetWithHeldLightButtonLowVoltageNotify(false);
  testTimerWakeLowVoltageReplaceThenBatteryResetThenLowNotification();
  testHeldLockButtonAtLowVoltageThenReleaseLocksAndNotifies();
  testNotificationAttemptAtLowStubSuccess();
  testNotificationAttemptAtLowPostFailure();
  testNotificationAttemptAtLowHttpBeginFailure();
  testNotificationAttemptAtLowConnectTimeout();
  // The 2000 mAh pack reaches 40% at 1200 mAh and 15% at 1700 mAh.
  testTimerWakeCrossesBatteryThreshold(1199.875f, battery::Level::Ok, battery::Level::Low);
  testTimerWakeCrossesBatteryThreshold(1699.875f, battery::Level::Low, battery::Level::Replace);
  testTimerWakeCrossingThenBatteryReset(1199.875f, battery::Level::Ok, battery::Level::Low, true);
  testTimerWakeCrossingThenBatteryReset(1699.875f, battery::Level::Low, battery::Level::Replace, true);
  testTimerWakeCrossingThenBatteryReset(1699.875f, battery::Level::Low, battery::Level::Replace, false);
  testTimerWakeCrossingWithHeldLightButton(1199.875f, battery::Level::Ok, battery::Level::Low, true);
  testTimerWakeCrossingWithHeldLightButton(1699.875f, battery::Level::Low, battery::Level::Replace, true);
  testTimerWakeCrossingWithHeldLightButton(1699.875f, battery::Level::Low, battery::Level::Replace, false);
  testLockShortPressWithDoorOpenThenTimerWakeCrossing(1199.875f, battery::Level::Ok, battery::Level::Low, true);
  testLockShortPressWithDoorOpenThenTimerWakeCrossing(1699.875f, battery::Level::Low, battery::Level::Replace, true);
  testLockShortPressWithDoorOpenThenTimerWakeCrossing(1699.875f, battery::Level::Low, battery::Level::Replace, false);
  testLightCrossesIntoLowSameWakeNotifySuccess();
  testLightCrossesIntoLowSameWakePostFailure();
  testLightCrossesIntoLowSameWakeHttpBeginFailure();
  testLightCrossesIntoLowSameWakeConnectTimeout();
  testLightCrossesIntoReplaceSameWakeNotifySuccess();
  testLightCrossesIntoReplaceSameWakePostFailure();
  testLightCrossesIntoReplaceSameWakeHttpBeginFailure();
  testLightCrossesIntoReplaceSameWakeConnectTimeout();
  // At 1199.0 mAh, neither +0.4 mAh nor +1.0 mAh alone crosses 40% (1200 mAh);
  // both charges must land before Wake 2's estimate to cross into Low.
  testLightPressDoorClosesMidStrokeCrossing(1199.0f, battery::Level::Ok,
                                            battery::Level::Ok,
                                            battery::Level::Low, true, true,
                                            true, 200);
  testLightPressDoorClosesMidStrokeCrossing(1699.875f, battery::Level::Low,
                                            battery::Level::Replace,
                                            battery::Level::Replace, true, true,
                                            true, 200);
  testLightPressDoorClosesMidStrokeCrossing(1699.875f, battery::Level::Low,
                                            battery::Level::Replace,
                                            battery::Level::Replace, false,
                                            true, true, 200);
  testLightPressDoorClosesMidStrokeCrossing(1699.875f, battery::Level::Low,
                                            battery::Level::Replace,
                                            battery::Level::Replace, true,
                                            false, false, 0);
  // At 1199.5 mAh, +0.3 mAh alone stays Ok (1199.8 mAh); two consecutive timer
  // wakes (+0.6 mAh -> 1200.1 mAh) cross into Low on Wake 2.
  testTwoTimerWakesWithManualToggleCrossing(1199.5f, battery::Level::Ok,
                                            battery::Level::Ok,
                                            battery::Level::Low, false, true);
  testTwoTimerWakesWithManualToggleCrossing(1199.5f, battery::Level::Ok,
                                            battery::Level::Ok,
                                            battery::Level::Low, false, false);
  // At 1698.0 mAh, Wake 1 (+0.3 mAh) notifies Low and adds +1.5 mAh -> 1699.8 mAh;
  // Wake 2 (+0.3 mAh -> 1700.1 mAh) crosses into Replace.
  testTwoTimerWakesWithManualToggleCrossing(1698.0f, battery::Level::Low,
                                            battery::Level::Low,
                                            battery::Level::Replace, true, true);
  // At 1699.5 mAh, Wake 1 connect timeout charges only +0.3 mAh -> 1699.8 mAh (Low);
  // Wake 2 (+0.3 mAh -> 1700.1 mAh) crosses into Replace.
  testTwoTimerWakesWithManualToggleCrossing(1699.5f, battery::Level::Low,
                                            battery::Level::Low,
                                            battery::Level::Replace, false, true);
  // Charge-order sensitive boundaries (#433): at 1199.625 mAh (1699.625 mAh),
  // timer charge (+0.3 mAh) stays Ok (Low) while press charge (+0.4 mAh)
  // crosses into Low (Replace) on Wake 2 without notifying on the light wake.
  testTimerWakeThenLightPressCrossing(1199.625f, battery::Level::Ok,
                                      battery::Level::Ok, battery::Level::Low,
                                      battery::Level::Low, false, false, 0,
                                      true);
  testTimerWakeThenLightPressCrossing(1199.625f, battery::Level::Ok,
                                      battery::Level::Ok, battery::Level::Low,
                                      battery::Level::Low, false, false, 0,
                                      false);
  testTimerWakeThenLightPressCrossing(1199.875f, battery::Level::Ok,
                                      battery::Level::Low, battery::Level::Low,
                                      battery::Level::Low, true, true, 200,
                                      true);
  testTimerWakeThenLightPressCrossing(1199.875f, battery::Level::Ok,
                                      battery::Level::Low, battery::Level::Low,
                                      battery::Level::Low, true, true, 500,
                                      true);
  testTimerWakeThenLightPressCrossing(1199.875f, battery::Level::Ok,
                                      battery::Level::Low, battery::Level::Low,
                                      battery::Level::Low, true, false, 0,
                                      true);
  testTimerWakeThenLightPressCrossing(1199.875f, battery::Level::Ok,
                                      battery::Level::Low, battery::Level::Low,
                                      battery::Level::Low, false, false, 0,
                                      true);
  testTimerWakeThenLightPressCrossing(1699.625f, battery::Level::Low,
                                      battery::Level::Low,
                                      battery::Level::Replace,
                                      battery::Level::Replace, true, true, 200,
                                      true);
  testTimerWakeThenLightPressCrossing(1699.625f, battery::Level::Low,
                                      battery::Level::Low,
                                      battery::Level::Replace,
                                      battery::Level::Replace, false, false, 0,
                                      true);
  testTimerWakeThenLightPressCrossing(1699.875f, battery::Level::Low,
                                      battery::Level::Replace,
                                      battery::Level::Replace,
                                      battery::Level::Replace, true, true, 200,
                                      true);
  testTimerWakeThenLightPressCrossing(1699.875f, battery::Level::Low,
                                      battery::Level::Replace,
                                      battery::Level::Replace,
                                      battery::Level::Replace, false, false, 0,
                                      false);
  // Two consecutive light presses with a manual toggle between (#441):
  // at 1199.25 mAh (1699.25 mAh), Press 1 (+0.4 mAh) stays Ok (Low) while
  // Press 2 (+0.4 mAh -> 1200.05 / 1700.05 mAh) crosses into Low (Replace)
  // without notifying on the light wakes. At 1198.75 mAh (1698.75 mAh), all
  // three press charges (+1.2 mAh) plus the post-sequence timer wake (+0.3 mAh)
  // are required to cross into Low (Replace); dropping any press stays Ok (Low).
  testTwoLightPressesWithManualToggleCrossing(
      1199.25f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, true, true, 200);
  testTwoLightPressesWithManualToggleCrossing(
      1199.25f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, true, true, 500);
  testTwoLightPressesWithManualToggleCrossing(
      1199.25f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, true, false, 0);
  testTwoLightPressesWithManualToggleCrossing(
      1199.25f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, false, false, 0);
  testTwoLightPressesWithManualToggleCrossing(
      1699.25f, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace, battery::Level::Replace,
      true, true, 200);
  testTwoLightPressesWithManualToggleCrossing(
      1699.25f, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace, battery::Level::Replace,
      false, false, 0);
  testTwoLightPressesWithManualToggleCrossing(
      1198.75f, battery::Level::Ok, battery::Level::Ok, battery::Level::Ok,
      battery::Level::Ok, battery::Level::Low, true, true, 200);
  testTwoLightPressesWithManualToggleCrossing(
      1698.75f, battery::Level::Low, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Replace, true, true, 200);
  // Timer wake immediately followed by a held light button (#457):
  //   - 1199.625 / 1699.625 mAh: timer charge (+0.3 mAh) stays Ok / Low while
  //     swapping press charge (+0.4 mAh) ahead of timer would prematurely cross
  //     on Wake 1; first held press crosses into Low / Replace without Wi-Fi.
  //   - 1199.25 / 1699.25 / 1697.75 mAh: timer + first held press stay Ok / Low
  //     and the latched second held press (#117) crosses into Low / Replace.
  //   - 1198.75 / 1698.75 / 1697.25 mAh: all 4 wakes (timer + 2 held presses +
  //     follow-up timer) are required to cross; dropping any timer or press
  //     charge fails to cross.
  //   - 1199.875 / 1699.875 mAh: Wake 1 itself crosses and notifies while the
  //     following held presses alternate without re-notifying.
  testTimerWakeThenHeldLightButtonCrossing(
      1199.625f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, false, false, 0, true, true,
      200);
  testTimerWakeThenHeldLightButtonCrossing(
      1199.625f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, false, false, 0, true, true,
      500);
  testTimerWakeThenHeldLightButtonCrossing(
      1199.625f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, false, false, 0, true, false,
      0);
  testTimerWakeThenHeldLightButtonCrossing(
      1199.625f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, false, false, 0, false, false,
      0);
  testTimerWakeThenHeldLightButtonCrossing(
      1199.25f, battery::Level::Ok, battery::Level::Ok, battery::Level::Ok,
      battery::Level::Low, battery::Level::Low, false, false, 0, true, true,
      200);
  testTimerWakeThenHeldLightButtonCrossing(
      1199.25f, battery::Level::Ok, battery::Level::Ok, battery::Level::Ok,
      battery::Level::Low, battery::Level::Low, false, false, 0, false, false,
      0);
  testTimerWakeThenHeldLightButtonCrossing(
      1198.75f, battery::Level::Ok, battery::Level::Ok, battery::Level::Ok,
      battery::Level::Ok, battery::Level::Low, false, false, 0, true, true,
      200);
  testTimerWakeThenHeldLightButtonCrossing(
      1199.875f, battery::Level::Ok, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, true, true, 200, true, true,
      200);
  testTimerWakeThenHeldLightButtonCrossing(
      1199.875f, battery::Level::Ok, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, true, true, 500, true, true,
      200);
  testTimerWakeThenHeldLightButtonCrossing(
      1199.875f, battery::Level::Ok, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, true, false, 0, true, true,
      200);
  testTimerWakeThenHeldLightButtonCrossing(
      1199.875f, battery::Level::Ok, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Low, false, false, 0, true, true,
      200);
  testTimerWakeThenHeldLightButtonCrossing(
      1699.625f, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace,
      battery::Level::Replace, true, true, 200, true, true, 200);
  testTimerWakeThenHeldLightButtonCrossing(
      1699.625f, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace,
      battery::Level::Replace, false, false, 0, true, true, 200);
  testTimerWakeThenHeldLightButtonCrossing(
      1697.75f, battery::Level::Low, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace, true, true, 200, true,
      true, 200);
  testTimerWakeThenHeldLightButtonCrossing(
      1699.25f, battery::Level::Low, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace, false, false, 0, true,
      true, 200);
  testTimerWakeThenHeldLightButtonCrossing(
      1697.25f, battery::Level::Low, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Replace, true, true, 200, true, true,
      200);
  testTimerWakeThenHeldLightButtonCrossing(
      1698.75f, battery::Level::Low, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Replace, false, false, 0, true, true,
      200);
  testTimerWakeThenHeldLightButtonCrossing(
      1699.875f, battery::Level::Low, battery::Level::Replace,
      battery::Level::Replace, battery::Level::Replace,
      battery::Level::Replace, true, true, 200, true, true, 200);
  testTimerWakeThenHeldLightButtonCrossing(
      1699.875f, battery::Level::Low, battery::Level::Replace,
      battery::Level::Replace, battery::Level::Replace,
      battery::Level::Replace, false, false, 0, false, false, 0);
  // Three-wake sequence: battery reset -> timer wake -> light press (#465).
  testBatteryResetThenTimerWakeNotifyThenLightPress(
      2240, battery::Level::Low, true, true, 200);
  testBatteryResetThenTimerWakeNotifyThenLightPress(
      2240, battery::Level::Low, true, true, 500);
  testBatteryResetThenTimerWakeNotifyThenLightPress(
      2240, battery::Level::Low, true, false, 0);
  testBatteryResetThenTimerWakeNotifyThenLightPress(
      2240, battery::Level::Low, false, false, 0);
  testBatteryResetThenTimerWakeNotifyThenLightPress(
      2100, battery::Level::Replace, true, true, 200);
  testBatteryResetThenTimerWakeNotifyThenLightPress(
      2100, battery::Level::Replace, false, false, 0);
#else
  testLockShortPressWithDoorOpenThenTimerWakeCrossingDisabled(1199.875f, battery::Level::Ok, battery::Level::Low);
  testLockShortPressWithDoorOpenThenTimerWakeCrossingDisabled(1699.875f, battery::Level::Low, battery::Level::Replace);
  testTimerWakeCrossingThenBatteryResetDisabled(1199.875f, battery::Level::Ok, battery::Level::Low);
  testTimerWakeCrossingThenBatteryResetDisabled(1699.875f, battery::Level::Low, battery::Level::Replace);
  testBatteryResetWithHeldLightButtonLowVoltageDisabled();
  testTimerWakeCrossingWithHeldLightButtonDisabled(1199.875f, battery::Level::Ok, battery::Level::Low);
  testTimerWakeCrossingWithHeldLightButtonDisabled(1699.875f, battery::Level::Low, battery::Level::Replace);
  testNotificationAttemptAtLowDisabled();
  testLightCrossesIntoLowSameWakeNotifyDisabled();
  testLightCrossesIntoReplaceSameWakeNotifyDisabled();
  testLightPressDoorClosesMidStrokeCrossingDisabled(
      1199.0f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      true);
  testLightPressDoorClosesMidStrokeCrossingDisabled(
      1699.875f, battery::Level::Low, battery::Level::Replace,
      battery::Level::Replace, true);
  testLightPressDoorClosesMidStrokeCrossingDisabled(
      1699.875f, battery::Level::Low, battery::Level::Replace,
      battery::Level::Replace, false);
  testTwoTimerWakesWithManualToggleCrossingDisabled(
      1199.5f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low);
  testTwoTimerWakesWithManualToggleCrossingDisabled(
      1699.5f, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace);
  testTimerWakeThenLightPressCrossingDisabled(
      1199.625f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low);
  testTimerWakeThenLightPressCrossingDisabled(
      1199.875f, battery::Level::Ok, battery::Level::Low, battery::Level::Low,
      battery::Level::Low);
  testTimerWakeThenLightPressCrossingDisabled(
      1699.625f, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace);
  testTimerWakeThenLightPressCrossingDisabled(
      1699.875f, battery::Level::Low, battery::Level::Replace,
      battery::Level::Replace, battery::Level::Replace);
  testTwoLightPressesWithManualToggleCrossingDisabled(
      1199.25f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low);
  testTwoLightPressesWithManualToggleCrossingDisabled(
      1699.25f, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace,
      battery::Level::Replace);
  testTwoLightPressesWithManualToggleCrossingDisabled(
      1198.75f, battery::Level::Ok, battery::Level::Ok, battery::Level::Ok,
      battery::Level::Ok, battery::Level::Low);
  testTwoLightPressesWithManualToggleCrossingDisabled(
      1698.75f, battery::Level::Low, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Replace);
  testTimerWakeThenHeldLightButtonCrossingDisabled(
      1199.625f, battery::Level::Ok, battery::Level::Ok, battery::Level::Low,
      battery::Level::Low, battery::Level::Low);
  testTimerWakeThenHeldLightButtonCrossingDisabled(
      1199.25f, battery::Level::Ok, battery::Level::Ok, battery::Level::Ok,
      battery::Level::Low, battery::Level::Low);
  testTimerWakeThenHeldLightButtonCrossingDisabled(
      1198.75f, battery::Level::Ok, battery::Level::Ok, battery::Level::Ok,
      battery::Level::Ok, battery::Level::Low);
  testTimerWakeThenHeldLightButtonCrossingDisabled(
      1199.875f, battery::Level::Ok, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Low);
  testTimerWakeThenHeldLightButtonCrossingDisabled(
      1699.625f, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace,
      battery::Level::Replace);
  testTimerWakeThenHeldLightButtonCrossingDisabled(
      1699.25f, battery::Level::Low, battery::Level::Low, battery::Level::Low,
      battery::Level::Replace, battery::Level::Replace);
  testTimerWakeThenHeldLightButtonCrossingDisabled(
      1698.75f, battery::Level::Low, battery::Level::Low, battery::Level::Low,
      battery::Level::Low, battery::Level::Replace);
  testTimerWakeThenHeldLightButtonCrossingDisabled(
      1699.875f, battery::Level::Low, battery::Level::Replace,
      battery::Level::Replace, battery::Level::Replace,
      battery::Level::Replace);
  testBatteryResetThenTimerWakeLowVoltageThenLightPressDisabled(
      2240, battery::Level::Low);
  testBatteryResetThenTimerWakeLowVoltageThenLightPressDisabled(
      2100, battery::Level::Replace);
#endif
  testTimerWakeReplaceCrossingDoorOpenThenLightPress(false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testTimerWakeReplaceCrossingDoorOpenThenLightPress(true);
#endif
  testTimerWakeLowCrossingDoorOpenThenLightPress(false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testTimerWakeLowCrossingDoorOpenThenLightPress(true);
#endif
  testLockShortPressLowCrossingDoorClosedThenLightPress(false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testLockShortPressLowCrossingDoorClosedThenLightPress(true);
#endif
  for (const bool releaseDuringWait : {false, true}) {
    testHeldLockButtonLowCrossingDoorClosed(false, releaseDuringWait);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
    testHeldLockButtonLowCrossingDoorClosed(true, releaseDuringWait);
#endif
  }
  testBatteryResetAfterReplaceCrossingLightPress();
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testLightPressCrossesIntoReplaceDoorOpen(true);
  testLightPressCrossesIntoReplaceDoorOpen(false);
#else
  testLightPressCrossesIntoReplaceDoorOpen(false);
#endif
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testLightPressCrossesIntoReplaceDoorOpenManualToggleInStroke(true);
  testLightPressCrossesIntoReplaceDoorOpenManualToggleInStroke(false);
#else
  testLightPressCrossesIntoReplaceDoorOpenManualToggleInStroke(false);
#endif
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testPowerLossDuringReplaceCrossingStroke(true);
  testPowerLossDuringReplaceCrossingStroke(false);
#else
  testPowerLossDuringReplaceCrossingStroke(false);
#endif
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testReplaceCrossingPressDoorClosesInStroke(true);
  testReplaceCrossingPressDoorClosesInStroke(false);
#else
  testReplaceCrossingPressDoorClosesInStroke(false);
#endif
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testFirstBootLightPressCrossesIntoLow(false, true, true);
  testFirstBootLightPressCrossesIntoLow(false, true, false);
  for (const bool lockCloses : {true, false}) {
    testFirstBootLightPressCrossesIntoLow(true, lockCloses, true);
    testFirstBootLightPressCrossesIntoLow(true, lockCloses, false);
  }
#else
  testFirstBootLightPressCrossesIntoLow(false, true, false);
  for (const bool lockCloses : {true, false}) {
    testFirstBootLightPressCrossesIntoLow(true, lockCloses, false);
  }
#endif
  testTwoTimerWakesLowThenReplaceWithManualToggle(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  // Wake 2 stays voltage-limited, so a successful notify charge would not move
  // its estimate (runTimerWakeWithNotification expects it to); Wake 2 therefore
  // only runs the connect-timeout branch here.
  testTwoTimerWakesLowThenReplaceWithManualToggle(true, false);
#endif
  testTwoTimerWakesBothReplaceWithManualToggle(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testTwoTimerWakesBothReplaceWithManualToggle(true, true);
  testTwoTimerWakesBothReplaceWithManualToggle(true, false);
  testTwoTimerWakesBothReplaceWithManualToggle(false, true);
#endif
  testBatteryResetBetweenReplaceTimerWakes(false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testBatteryResetBetweenReplaceTimerWakes(true);
#endif
  testPowerLossBetweenReplaceTimerWakes(false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testPowerLossBetweenReplaceTimerWakes(true);
#endif
  testDoorOpensBetweenReplaceTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testDoorOpensBetweenReplaceTimerWakes(true, true);
  testDoorOpensBetweenReplaceTimerWakes(true, false);
  testDoorOpensBetweenReplaceTimerWakes(false, true);
#endif
  testDoorClosesBetweenReplaceTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testDoorClosesBetweenReplaceTimerWakes(true, true);
  testDoorClosesBetweenReplaceTimerWakes(true, false);
  testDoorClosesBetweenReplaceTimerWakes(false, true);
#endif
  testHeldLightBetweenReplaceTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testHeldLightBetweenReplaceTimerWakes(true, true);
  testHeldLightBetweenReplaceTimerWakes(true, false);
  testHeldLightBetweenReplaceTimerWakes(false, true);
#endif
  testLightPressBetweenReplaceTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testLightPressBetweenReplaceTimerWakes(true, true);
  testLightPressBetweenReplaceTimerWakes(true, false);
  testLightPressBetweenReplaceTimerWakes(false, true);
#endif
  for (const bool upperAlreadyIn : {false, true}) {
    testManualToggleBetweenLowTimerWakes(upperAlreadyIn, false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
    testManualToggleBetweenLowTimerWakes(upperAlreadyIn, true, true);
    testManualToggleBetweenLowTimerWakes(upperAlreadyIn, true, false);
    testManualToggleBetweenLowTimerWakes(upperAlreadyIn, false, true);
#endif
  }
  testBatteryResetBetweenLowTimerWakes(false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testBatteryResetBetweenLowTimerWakes(true);
#endif
  testPowerLossBetweenLowTimerWakes(false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testPowerLossBetweenLowTimerWakes(true);
#endif
  testDoorOpensBetweenLowTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testDoorOpensBetweenLowTimerWakes(true, true);
  testDoorOpensBetweenLowTimerWakes(true, false);
  testDoorOpensBetweenLowTimerWakes(false, true);
#endif
  testDoorClosesBetweenLowTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testDoorClosesBetweenLowTimerWakes(true, true);
  testDoorClosesBetweenLowTimerWakes(true, false);
  testDoorClosesBetweenLowTimerWakes(false, true);
#endif
  testHeldLightBetweenLowTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testHeldLightBetweenLowTimerWakes(true, true);
  testHeldLightBetweenLowTimerWakes(true, false);
  testHeldLightBetweenLowTimerWakes(false, true);
#endif
  testLightPressBetweenLowTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testLightPressBetweenLowTimerWakes(true, true);
  testLightPressBetweenLowTimerWakes(true, false);
  testLightPressBetweenLowTimerWakes(false, true);
#endif
  testLockPressBetweenLowTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testLockPressBetweenLowTimerWakes(true, true);
  testLockPressBetweenLowTimerWakes(true, false);
  testLockPressBetweenLowTimerWakes(false, true);
#endif
  testLockPressBetweenReplaceTimerWakes(false, false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testLockPressBetweenReplaceTimerWakes(true, true);
  testLockPressBetweenReplaceTimerWakes(true, false);
  testLockPressBetweenReplaceTimerWakes(false, true);
#endif
  testTimerWakeLowCrossingHeldLightButtonChain(false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testTimerWakeLowCrossingHeldLightButtonChain(true);
#endif
  testLightPressCrossesIntoLowHeldButton(false);
#if LIGHT_FAULTS_NOTIFY_CONFIGURED
  testLightPressCrossesIntoLowHeldButton(true);
#endif
  testBatteryResetAtReplaceDoorOpen();
  testPowerCutMidPress();
  std::printf("PASS: light fault scenario tests\n");
}
