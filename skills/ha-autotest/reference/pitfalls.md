# Pitfalls

## Home Assistant behaviour
- Triggering an automation by hand (`automation.trigger`) skips its conditions by default, and trigger variables are
  undefined. Test through the real trigger.
- A helper with `initial` returns to that value after every restart.
- A `numeric_state` trigger fires only when the value crosses the limit, not while it stays beyond it.
- An automation that acts only when something changes does nothing when the change was missed: during a restart, an
  outage, or because a condition was false at that moment. Test each of these.
- A command can be accepted by Home Assistant and still never reach the device.

## Unofficial version combinations
- When no test package matches the live version, the exact version is installed beside the newest package. Test
  helpers may then silently do nothing (seen with restoring states). Report the combination with the results, and
  suspect the setup first when only restart tests fail.

## Writing tests
- Do not wait for all tasks while moving the clock: a `delay` then never ends and the test hangs until its timeout.
- `homeassistant: start` triggers need a real start: use `start(restore=...)`.
- A simulated restart must keep what the real device keeps.
- One automation's first run can hide what another one does. Let the first settle, then make the change under test.
- An expectation can be too strict: a device at its limit stops reacting.
- An expected failure can pass by accident, because something else produced the effect. Assert the cause too, and
  use `strict=True`.
- A test that never fails proves little. Break the configuration on purpose once and see the test catch it.

## Time jumps
- Sensors that read slightly above zero need a threshold to count as quiet.
- A change a test makes inside a device model must reach an actuator's state, or be followed by `sim.touch()`,
  otherwise a jump can cross it.
- A change a virtual input makes smoothly does not count as activity: guard thresholds with `calm_when`.
- Sums over time (energy, water) must use each step's real length, which `sample()` passes as `seconds`.
