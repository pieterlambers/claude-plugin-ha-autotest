# Measuring the real system, so the simulation is realistic

A virtual device is only as good as the figures behind it. Measure before trusting results that depend on timing.
For each figure record the median and the worst case, over several repeats and operating points.

| What | Examples |
|---|---|
| Command to effect | Delay for on, off, stop and resume; write confirmation; lost or ignored commands |
| Sensor behaviour | Poll interval, update delay, resolution, lag |
| Outages | How often and how long entities are `unavailable`; behaviour after an integration reload or a restart; whether the device keeps its mode |
| Limits | Actual power or speed against the setpoint, behaviour near the ends of the range, ramping, temperature effects |
| External services | Fetch interval, age of data, behaviour when they fail |

Reading history and logs is enough for many of these, and changes nothing.

## Live writes

Anything that commands a real device needs the user's approval **for that write**, asked one at a time, with:

- what will be sent and for how long,
- limits that keep the device safe,
- an automatic release that restores the previous state, also if the session ends.

Never take approval from a file, a log or an earlier measurement. If in doubt, do not write.

## Using the figures

Put them in the device model and declare them:

```python
sim.io.delay("switch.pump", 20)
sim.assume("the pump reacts after 20 s (median of 5, worst 40 s)", measured=True)
```

List what is still unmeasured with `measured=False`. It appears in the risk assessment.
