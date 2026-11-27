# ha-autotest

A Claude Code plugin that tests Home Assistant configuration: automations, scripts, templates, macros and helpers.

- **Isolated:** a test Home Assistant in a container without network, working on copies of your files. It cannot
  reach your live system or devices. Your `secrets.yaml` is never read.
- **Virtual IO:** virtual sensors and devices, a timeline of every command, device models, and repeatable faults
  (lost commands, unavailable devices, restarts).
- **Simulated time:** hours of automation in seconds, with an optional check and risk assessment of time jumps.
- **Live side panel:** every test shown as waiting, running, OK, failed or expected failure.
- **Strict:** a logged error or template warning fails the test.

## Install

In the Claude desktop app: **+** next to the prompt box, **Plugins**, **Add marketplace** with
`pieterlambers/claude-plugin-ha-autotest`, then **Add plugin**.

At the prompt of a Claude Code terminal session:

```
/plugin install ha-autotest --marketplace pieterlambers/claude-plugin-ha-autotest
```

The repository is private: installing it needs access to it on GitHub and a computer where git is signed in to
GitHub (an SSH key, or `gh auth login` followed by `gh auth setup-git`). No licence is granted.

## Requirements

- macOS with [Homebrew](https://brew.sh), or Linux with Docker Engine.
- Python 3.9 or newer on your computer (standard library only).

## Install the tools

The plugin includes an installer. It checks what is present and changes nothing:

```bash
python3 engine/run.py setup example
```

With `--yes` it installs what is missing: on macOS the Docker command and
[Colima](https://github.com/abiosoft/colima) through Homebrew, a container VM without access to your folders, and
the test image for the project's Home Assistant version (an image of about 2 GB).

```bash
python3 engine/run.py setup example --yes
```

It does not install Homebrew, use administrator rights or change security software. Asking Claude to set up
ha-autotest does the same, and Claude asks before installing.

## Use

Ask Claude, for example: *"Test my hallway light automations before I change them."*

Or try the made-up example yourself, from the plugin folder:

```bash
python3 engine/run.py test example
```

It should report six passing tests, one failure (a deliberate bug: the heater stays off after a window closes) and
one expected failure (a known gap). `/ha-autotest <project folder>` opens the side panel.

## What it cannot tell you

It tests what your configuration decides. It does not test real devices or integrations, which are replaced by
virtual ones, and nothing finer than the simulated step. Results that depend on device behaviour are only as good as
the figures in the device model.

Only helpers, `sun`, `template`, `scene`, `script` and `automation` are loaded unless a project adds more. Service
calls to virtual devices must target entities, not areas, devices or labels.

## Privacy

Test projects live in your own folders, not in this plugin. Results stay in the project's
`ha-autotest-results/` folder, which git ignores. Keep recorded history out of any repository.

## Develop

```bash
claude plugin validate .
```

```bash
claude plugin test .
```
