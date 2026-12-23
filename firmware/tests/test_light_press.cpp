// test_light_press.cpp — Host-side tests for light_press.h.
//
// Build and run (from the firmware/ directory):
//   g++ -std=c++11 -Wall -Wextra -I . tests/test_light_press.cpp -o /tmp/test_light_press
//   /tmp/test_light_press
//
// Uses plain assert(); do not compile with -DNDEBUG.

#include <cassert>
#include <cstdio>

#include "light_press.h"

namespace {

// Models the sketch: the tracked state plus the physical switch position
// (true = upper side is in / pressed down, i.e. the next useful press is lower).
struct Sim {
  bool tracked = lightpress::kInitialNextUpper;
  // Physical: which side the *next correct* press is on.
  bool physicalNextUpper = true;

  // Performs one press; returns the side pressed.
  bool press(bool completes = true) {
    const bool side = lightpress::sideToPress(tracked);
    if (completes) {
      // Pressing the side that is "out" toggles the switch; pressing the
      // already-in side changes nothing.
      if (side == physicalNextUpper) physicalNextUpper = !physicalNextUpper;
    }
    tracked = lightpress::nextStateAfterPress(side, completes);
    return side;
  }
  void powerLoss() { tracked = lightpress::kInitialNextUpper; }
  void manualToggle() { physicalNextUpper = !physicalNextUpper; }
};

void testInitialIsUpper() {
  assert(lightpress::kInitialNextUpper);
  Sim s;
  assert(s.press() == true);
}

void testNormalAlternation() {
  Sim s;
  for (int i = 0; i < 10; ++i) {
    const bool expectUpper = (i % 2 == 0);
    const bool physicalBefore = s.physicalNextUpper;
    assert(s.press() == expectUpper);
    assert(physicalBefore == expectUpper);  // every press was effective
  }
}

void testManualToggleDesyncSelfCorrects() {
  Sim s;
  assert(s.press() == true);   // upper pressed; light on; next should be lower
  s.manualToggle();            // user flips the switch by hand; now next is upper
  assert(s.physicalNextUpper == true);
  const bool before = s.physicalNextUpper;
  assert(s.press() == false);  // tracked says lower -> already in: missed toggle
  assert(s.physicalNextUpper == before);
  // Now back in sync.
  for (int i = 0; i < 6; ++i) {
    const bool physicalBefore = s.physicalNextUpper;
    const bool side = s.press();
    assert(side == physicalBefore);
  }
}

void testPowerLossResetsToUpper() {
  Sim s;
  s.press();                   // tracked -> lower
  assert(s.tracked == false);
  s.powerLoss();
  assert(s.tracked == true);
  assert(s.press() == true);   // first press after power return is upper
}

void testIncompletePressDoesNotFlip() {
  assert(lightpress::nextStateAfterPress(true, false) == true);
  assert(lightpress::nextStateAfterPress(false, false) == false);
  assert(lightpress::nextStateAfterPress(true, true) == false);
  assert(lightpress::nextStateAfterPress(false, true) == true);
  Sim s;
  assert(s.press(false) == true);
  assert(s.tracked == true);   // unchanged; retry presses same side
  assert(s.press(false) == true);
  assert(s.press() == true);
  assert(s.tracked == false);
}

}  // namespace

int main() {
  testInitialIsUpper();
  testNormalAlternation();
  testManualToggleDesyncSelfCorrects();
  testPowerLossResetsToUpper();
  testIncompletePressDoesNotFlip();
  std::printf("PASS: light press tests\n");
  return 0;
}
