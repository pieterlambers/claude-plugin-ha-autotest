"""Compares two runs and writes the risk assessment of the time simulation."""
from collections import defaultdict

# Per kind of item: what a jump could skip or delay, how likely, and how it is checked.
RISKS = {
    "periodic": ("Fires once at the end of a jump; missed ticks are not repeated.", "high",
                 "no-jump comparison"),
    "time template": ("Refreshes only at the end of a jump, not each minute.", "high", "no-jump comparison"),
    "event": ("A virtual input is read only at the end of a jump: a threshold is seen up to one jump late and a "
              "short spike is missed.", "medium", "no-jump comparison; calm_when() around thresholds"),
    "delayed": ("No jump while an automation or script runs, but a `for:`, delay_on or delay_off timer can fire "
                "up to one jump late.", "medium", "late timers below; no-jump comparison"),
    "set time": ("Jumps keep 15 minutes away from trigger times, sunrise and sunset. A sun offset beyond that "
                 "margin is not protected.", "low", "no-jump comparison; moments() for other times"),
}


def compare(first, second):
    """Differences between two runs, as lines. Each run: {"states": {test: state}, "sim": {test: summary}}."""
    differences = []
    for test in sorted(set(first["states"]) | set(second["states"])):
        a, b = first["states"].get(test, "missing"), second["states"].get(test, "missing")
        if a != b:
            differences.append(f"{test}: {a} against {b}")
        one = first["sim"].get(test, {}).get("timeline", [])
        two = second["sim"].get(test, {}).get("timeline", [])
        if one != two:
            index = next((i for i, pair in enumerate(zip(one, two)) if pair[0] != pair[1]), min(len(one), len(two)))
            left = one[index] if index < len(one) else "(no command)"
            right = two[index] if index < len(two) else "(no command)"
            differences.append(f"{test}: command {index + 1} differs: [{left}] against [{right}] "
                               f"({len(one)} and {len(two)} commands)")
    return differences


def risk_assessment(version, runs, compared=None, differences=None):
    """runs: [(label, run)]. compared: "jumps" or "variant" when the two runs were compared."""
    first = runs[0][1]
    summaries = list(first["sim"].values())
    jumps = sum(s["jumps"] for s in summaries)
    steps = sum(s["steps"] for s in summaries)
    jump = max((s["jump_seconds"] for s in summaries), default=0)
    step = max((s["step_seconds"] for s in summaries), default=0)

    out = ["# Risk assessment of the time simulation", "", version, "", "## Verdict", ""]
    if not summaries:
        out.append("No test used the simulation, so there is nothing to assess.")
    elif jumps == 0:
        out.append(f"No time jumps were taken: every result comes from steps of at most {step:.0f} s.")
        if compared == "jumps":
            out.append("The comparison proves nothing about jumps, because none happened.")
    elif compared != "jumps":
        out.append(f"{jumps} jumps were taken and **not checked** against a run without jumps. "
                   "Run with `--compare-jumps` before relying on them.")
    elif differences:
        out.append(f"**Jumps change the results** ({len(differences)} differences, listed below). "
                   "Turn them off or narrow when they happen.")
    else:
        out.append(f"With and without jumps, all {len(first['states'])} tests ended the same and made the same "
                   f"commands at the same times ({jumps} jumps). This shows the jumps changed nothing in these "
                   "cases. It cannot guarantee that for other cases.")
    out += ["",
            f"- Simulated time can answer: what the configuration decides and in which order, to within {step:.0f} s.",
            "- It cannot answer: how a real device or integration behaves (delays, polling, lost writes), anything "
            "finer than the step, or whether an assumed value below is true. Those need real time or the real system.",
            "", "## Run", ""]
    for label, run in runs:
        sims = run["sim"].values()
        out.append(f"- {label or 'run'}: {len(run['states'])} tests, {sum(s['steps'] for s in sims)} steps, "
                   f"{sum(s['jumps'] for s in sims)} jumps")
    if differences is not None:
        out += ["", "## Differences between the runs", ""]
        out += [f"- {line}" for line in differences] or ["None."]

    items = {(i["name"], i["kind"], i["detail"]) for s in summaries for i in s["analysis"]}
    out += ["", "## What time affects", ""]
    if items:
        out += ["| Item | Kind | Detail | What a jump could do | Likelihood | Checked by |", "|---|---|---|---|---|---|"]
        for name, kind, detail in sorted(items):
            effect, likelihood, check = RISKS.get(kind, ("", "", ""))
            if not jump:
                effect, likelihood = "Jumps are off.", "none"
            cell = lambda text: str(text).replace("|", "\\|").replace("\n", " ")
            out.append(f"| {cell(name)} | {kind} | {cell(detail)} | {effect} | {likelihood} | {check} |")
    else:
        out.append("No time-dependent items found in the loaded configuration.")

    late = defaultdict(list)
    for s in summaries:
        for name, seconds in s["late_timers"]:
            late[name].append(seconds)
    out += ["", "## Timers that fired late because of a jump", ""]
    out += [f"- `{name}`: {len(values)} times, at most {max(values)} s late" for name, values in sorted(late.items())] \
        or ["None seen."]

    assumptions = {(a["text"], a["measured"]) for s in summaries for a in s["assumptions"]}
    out += ["", "## Assumed and measured values", ""]
    out += [f"- {'measured' if measured else '**assumed**'}: {text}" for text, measured in sorted(assumptions)] \
        or ["None declared. Declare them with `sim.assume()`."]

    skipped = sorted({d for s in summaries for d in s["skipped_domains"]})
    out += ["", "## Not tested", "",
            f"- Parts of the configuration that were not loaded: {', '.join(skipped) or 'none'}.",
            "- Jumps also assume that an input which changes smoothly between two jump ends does not matter."]
    return "\n".join(out) + "\n"
