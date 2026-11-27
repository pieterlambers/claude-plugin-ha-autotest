# Writing tests

## Project file `ha-autotest.json`

```json
{
  "name": "my heating",
  "ha_version": "2026.1.0",
  "config": "config",
  "tests": "tests",
  "time_zone": "Europe/London",
  "location": { "latitude": 51.48, "longitude": 0.0 },
  "step_seconds": 30,
  "jump_seconds": 0
}
```

| Key | Meaning |
|---|---|
| `ha_version` | Version of the live system (required) |
| `config` | Folder with `configuration.yaml`; `!include`, packages and `custom_templates/` work |
| `time_zone`, `location` | For clock and sun. A nearby city is accurate enough; no home address needed |
| `step_seconds` | Normal simulated step: the time resolution of every result |
| `jump_seconds` | Length of jumps through quiet periods; 0 turns them off |
| `load` | Extra domains to set up, for example a custom integration |
| `calm_ignore` | Entities whose changes do not hold back jumps |
| `fake_secrets` | Values for `!secret` names that need a valid format |
| `data` | Files (such as recorded history) to copy into the test, read with `sim.data(name)` |

## What gets loaded

Helpers (`input_*`, `counter`, `timer`, `schedule`, `zone`, `group`), `sun`, `template`, `scene`, `script` and
`automation`. Everything else in the configuration is left out and listed in the risk assessment: real devices and
cloud services never start. Stand in for what they provide with virtual IO.

## A test

```python
from ha_autotest.io import Device


async def test_light_goes_off_after_five_minutes(sim):
    sim.io.sensor("binary_sensor.motion", "off")
    sim.io.actuator("light.hall")
    await sim.start("2026-01-15 20:00")
    await sim.set("binary_sensor.motion", "on")
    assert sim.state("light.hall") == "on"
    await sim.set("binary_sensor.motion", "off")
    await sim.run_for(minutes=6)
    assert sim.state("light.hall") == "off"
```

Declare devices before `sim.start()`, so the configuration sees them from the beginning.

## Virtual IO (`sim.io`)

| Call | Does |
|---|---|
| `sensor(id, value, attributes=None, noise=0)` | An input; `value` may be `function(local_time)`. Noise is seeded, so repeatable |
| `actuator(id, state="off", attributes=None)` | An output; commands are recorded and change its state. With a function as `state`, a device model holds it |
| `refresh()` | Publish all virtual entities again after changing a model |
| `record("notify.phone")` | A service that is only recorded |
| `set(id, value)` | Outside change, also an unexpected one (use `await sim.set()` to let it take effect) |
| `unavailable(id, True/False)` | Device gone and back; commands meanwhile are lost |
| `fault(id_or_service, "lost" / "ignored" / "error", count=None)` | Break commands; `repair()` ends it |
| `delay(id, seconds)` | Commands take effect later |
| `device(model)` | Adds a device model |
| `commands(id_or_service=None)` | The command timeline: `.when`, `.service`, `.entity`, `.data` |

Only `entity_id` targets are supported (no area, device or label targets). A command to an entity that was not
declared is an error.

## Device models

```python
class Tank(Device):
    def __init__(self):
        self.litres = 100.0

    def on_command(self, io, command):   # return True to replace the default reaction
        return False

    def step(self, io, local, seconds):  # advance the physics
        if io.get("switch.pump") == "on":
            self.litres -= 0.5 * seconds / 60
```

Keep models small, and declare every figure they rely on:
`sim.assume("the pump moves 0.5 litres a minute", measured=False)`.

## Time and actions (`sim`)

| Call | Does |
|---|---|
| `start(when, restore=None, helpers=None)` | Loads the configuration at that local time; `helpers` sets helper values before automations load |
| `run_until("07:00")`, `run_until("2026-01-16 07:00")`, `run_for(minutes=5)` | Moves the clock |
| `call("input_boolean.turn_on", "input_boolean.x")` | What a person does in the interface |
| `state(id)`, `number(id)`, `local()` | Questions |
| `sample(function)` | Called as `function(local_time, seconds)` after each step, for totals |
| `calm_when(rule)`, `moments(rule)` | Limit time jumps |
| `allow_log(regex)` | An expected logged error |

Without time simulation, call `start()` and use `sim.set()` and `sim.call()` only.

## Restarts

A restart is a new test that starts with what the previous run left behind:

```python
await sim.start("2026-01-15 02:00", restore={"input_boolean.holding": "on"})
```

Home Assistant then starts as after a restart and `homeassistant: start` triggers fire. Give virtual devices the
state a real device would have kept (`actuator("switch.x", state="on")`). A test for an upgrade is the same: restore
the states the previous version of the configuration left.

## Recorded history

```python
import json
from ha_autotest.sim import history

rows = json.loads(sim.data("history.json").read_text())      # {"sensor.x": [["2026-01-01T00:00:00+00:00", 1.2], ...]}
sim.io.sensor("sensor.x", history(rows["sensor.x"]))
```

Fetch history from the live system with read-only requests. It describes the household: keep it in a folder that
git ignores.

## Failing on logged errors

A test fails when Home Assistant logs an error or a template warning, even if its assertions pass. Fix the cause,
or use `sim.allow_log()` when the error is the point of the test.

## Expected failures

Mark a known gap with `@pytest.mark.xfail(strict=True, reason="...")`. It shows as "expected failure", and an
unexpected pass fails the run.
