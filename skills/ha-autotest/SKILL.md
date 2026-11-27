---
name: ha-autotest
description: Test Home Assistant configuration (automations, scripts, templates, macros, helpers) in an isolated test instance with a simulated clock and virtual devices, with live results in a side panel. Use when the user wants to test, simulate or verify Home Assistant automations, check a change before deploying it, reproduce a timing or restart problem, compare two versions of a configuration, or replay recorded history.
---

# Testing Home Assistant with ha-autotest

The tests run in a container **without network**, on copies of the files. They cannot reach the live Home Assistant
or any device.

The engine is in `engine/` at the plugin root, two folders above this skill's base directory. Below,
`<plugin>` is that root and `<project>` is the user's test folder. Use absolute paths for both: the side panel
follows a run by reading the project path from the command.

## Rules

- **Never write to the live Home Assistant or a device.** Reading files, states, history and the version is fine.
  A measurement that needs a live write needs the user's explicit approval for that write (see
  [measuring](reference/measuring.md)).
- **Ask before downloading anything**: building a test image, `resolve`, creating a container VM.
- **Same version as the live system.** Read the live Home Assistant version (for example `ha core info`, or
  `GET /api/config`). Never switch to another version silently; if no matching image can be built, stop and ask.
- **Keep private data private.** Projects may hold the user's configuration and history. Do not put them in a
  repository or share them unless the user asks. Never copy `secrets.yaml`, tokens or `.storage`; the runner makes
  stand-in secrets itself.
- **Report results as they are**, including what was not tested and any version mismatch.

## Workflow

1. **Make a project folder** (outside the plugin) with `ha-autotest.json`, `config/` and `tests/`. Copy the files
   under test into `config/` (read only from the live system, or from the user's own repository).
2. **Check they are what runs live**: copy the live files to a temporary folder and run
   `python3 <plugin>/engine/run.py drift <project> --live <folder>`. Say what differs.
3. **Install what is missing** (once per computer and version): run
   `python3 <plugin>/engine/run.py setup <project>`, which only reports. If something is missing, say what will be
   installed and downloaded, ask, and only then add `--yes`. If no test package matches the version, add
   `--force-version` after asking; report that the combination is not an official one.
4. **Write tests** with [writing tests](reference/writing-tests.md). Read [pitfalls](reference/pitfalls.md) first.
   Declare every device the configuration reads or commands, and every assumption with `sim.assume()`.
5. **Run**: `python3 <plugin>/engine/run.py test <project>`. The side panel opens during the run;
   `/ha-autotest <project>` opens it at any time. Run commands that take over two minutes in the background.
6. **Explain each failure**: is it a fault in the configuration, or a wrong expectation or unrealistic virtual
   device in the test? Check before calling it a bug.
7. **If time jumps are on**, run with `--compare-jumps` and give the user the verdict from
   `<project>/ha-autotest-results/risk.md`. See [time simulation](reference/time-simulation.md).

## Commands

| Command | Does |
|---|---|
| `run.py test <project>` | Runs all tests |
| `run.py test <project> -- -k name` | Runs some tests (arguments after `--` go to pytest) |
| `run.py test <project> --no-jumps` | Small steps only |
| `run.py test <project> --compare-jumps` | Runs twice and compares outcomes and command timelines |
| `run.py test <project> --against <config folder>` | Same tests on a second configuration, compared |
| `run.py setup [<project>]` | Checks the needed tools; with `--yes` installs what is missing |
| `run.py drift <project> --live <folder>` | Lists differences from a copy of the live files |
| `run.py resolve <version>` | Looks up the matching test package (asks pypi.org) |
| `run.py build <project> --yes` | Builds the test image (downloads) |

`--image <name>` uses an existing image. `--ha-version <v>` states the live version. `--allow-version-mismatch`
only after the user agreed.

A working made-up example is in `<plugin>/example/`: one test fails on purpose and one is a known gap.

## Results

In `<project>/ha-autotest-results/`: `status.jsonl` (live states), `run-*.log` (full output), `sim.json` (command
timelines) and `risk.md` (risk assessment of the time simulation).
