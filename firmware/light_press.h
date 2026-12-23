// light_press.h — Light-switch press alternation logic for the
// door-lock-switch project.
//
// Pure C++ (C++11), header-only, no Arduino or platform dependencies, so the
// logic can be unit-tested on a host machine. The ESP32 sketch (door_lock.ino)
// owns the RTC_DATA_ATTR storage and the servo motion; this header only
// decides which side to press and what the tracked state becomes afterwards.
//
// Behaviour (see docs/LIGHT_SWITCH.md, state behaviour):
//   - The tracked state is "the next side to press" (true = upper).
//   - After a full power loss the RTC state is lost and starts at upper.
//   - The state flips only after a press completes. A press that does not
//     complete leaves it unchanged.
//   - A press on the already-in side changes nothing physically, but the
//     tracked state still flips, so the following press is correct
//     (worst case one missed toggle, self-correcting).

#pragma once

namespace lightpress {

// Initial tracked state at power-on reset (RTC memory lost): upper.
constexpr bool kInitialNextUpper = true;

// Side to press now, given the tracked state. true = upper.
inline bool sideToPress(bool nextUpper) { return nextUpper; }

// Tracked state after a press attempt on `pressedUpper`.
// `completed` is true only if the press sequence ran to completion.
inline bool nextStateAfterPress(bool pressedUpper, bool completed) {
  return completed ? !pressedUpper : pressedUpper;
}

}  // namespace lightpress
