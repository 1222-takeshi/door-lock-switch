// light_press.h — Light-press side and state rules extracted from the sketch.
//
// Pure C++ (C++11), header-only, no Arduino dependencies, so the light-press
// state rules are host-testable. The sketch keeps the servo power, sweep and
// timing I/O; this header owns which side is next, the press angle/sign and
// the completion flip documented in docs/LIGHT_SWITCH.md ("Light-press state
// behaviour (design v1)").

#pragma once

namespace light_press {

// After a full power loss (battery change, brown-out reset of RTC memory), the
// state initialises to "upper"; the first press after power returns is upper.
inline bool initialNextUpper() { return true; }

// The side to press is the tracked side in RTC memory.
inline bool pressUpper(bool nextUpper) { return nextUpper; }

inline int pressSign(bool upper, int upperPressSign) {
  return upper ? upperPressSign : -upperPressSign;
}

inline int pressAngle(bool upper, int restAngle, int pressDeltaDeg,
                      int upperPressSign) {
  return restAngle + pressSign(upper, upperPressSign) * pressDeltaDeg;
}

// The tracked side flips only after a press completes. An interrupted press
// keeps the same side pending, retrying the intended toggle.
inline bool nextUpperAfterCompletedPress(bool pressedUpper) {
  return !pressedUpper;
}

}  // namespace light_press
