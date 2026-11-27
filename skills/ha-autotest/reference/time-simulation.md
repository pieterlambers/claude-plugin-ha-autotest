# Time simulation

The clock is frozen and moved forward in steps. Home Assistant's time, time-pattern and sun triggers, `delay`,
`for:`, `delay_on` and `now()` follow it. Time simulation is an option: tests that only set states and call services
work without moving the clock.

## Before using it: what depends on time

The run lists for each automation, script and template what is **periodic**, at a **set time**, **event** driven,
**delayed**, or a **time template** (uses the current time). Read this in `risk.md`, and add what the configuration
does not show:

- outside changes the test supplies (sun, load, weather),
- continuous quantities (a temperature, a charge level) and the levels where something happens,
- integrations that poll or time things in their own code.

## Steps and jumps

`step_seconds` is the resolution: nothing is resolved more finely. Jumps (`jump_seconds`) cross quiet periods in
longer strides. No jump happens when:

- a command, notification or outside change was less than 10 minutes ago,
- a delayed command is on its way, or an automation or script is running,
- a trigger time, sunrise or sunset is within 15 minutes,
- a rule given with `sim.calm_when(rule)` is false.

```python
# Jump only while nothing is heating, and at night.
sim.calm_when(lambda local: sim.state("switch.heater") != "on" and local.hour < 6)
# A moment the engine cannot know, such as a sun offset of two hours.
sim.moments(lambda day: [f"{day} 10:15"])
```

Always give a `calm_when` rule when an input changes continuously and a threshold on it triggers something.
Noisy sensors need a margin: a solar sensor that reads slightly above zero at night is still "no sun".

## Checking jumps

```
run.py test <project> --compare-jumps
```

runs the tests with and without jumps and compares each test's outcome and its command timeline: what was sent, and
when. Compare timelines, not only totals. Compare over varied cases: seasons, clock changes, outages, restarts.

A comparison can show that jumps are wrong. It can never guarantee that they are right. When no jump was taken,
identical results prove nothing.

## The risk assessment

`risk.md` is written after every run: the verdict, what each time-dependent item could miss, how likely, how it is
checked, timers that fired late because of a jump, assumed and measured values, and parts that were not loaded.

Give the user the verdict, and say which questions simulated time can answer and which need real time or the real
system. Use small steps (`--no-jumps`) when exact figures matter.

## Speed

Already done by the engine: debug logging and asyncio debug mode off, the event loop settles only while work is
ready, tests run in parallel. Jumps are the last step; turn them on only when runs are too slow without them.

Never wait for all of Home Assistant's tasks while moving the clock (`async_block_till_done`): it waits for delays,
which only end when the clock moves.
