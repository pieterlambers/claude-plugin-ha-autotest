"""Pre-analysis for time simulation: what in a configuration is periodic, set-time, event driven or delayed."""
import re

TIME_TEMPLATE = re.compile(r"\b(now|utcnow|today_at|relative_time|time_since|time_until)\s*\(")
CLOCK = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")
DELAY_KEYS = ("delay", "wait_template", "wait_for_trigger", "timeout", "for", "delay_on", "delay_off", "auto_off")


def _list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _sections(config, domain):
    """The values of `domain:` and labelled keys such as `domain manual:`."""
    for key, value in config.items():
        if str(key).split(" ")[0] == domain:
            yield value


def _walk(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield str(key), value
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)
    elif isinstance(node, str):
        yield "", node


def _triggers(name, triggers, items, times):
    for trigger in _list(triggers):
        if not isinstance(trigger, dict):
            continue
        if "triggers" in trigger:  # a nested list of triggers
            _triggers(name, trigger["triggers"], items, times)
            continue
        kind = str(trigger.get("trigger") or trigger.get("platform") or "unknown")
        if kind == "time":
            for at in _list(trigger.get("at")):
                at = str(at.get("entity_id", at) if isinstance(at, dict) else at)
                items.append({"name": name, "kind": "set time", "detail": f"time at {at}"})
                times.append(at)
        elif kind == "time_pattern":
            pattern = {k: str(v) for k, v in trigger.items() if k in ("hours", "minutes", "seconds")}
            items.append({"name": name, "kind": "periodic", "detail": f"time pattern {pattern}"})
        elif kind == "sun":
            offset = trigger.get("offset", "")
            items.append({"name": name, "kind": "set time", "detail": f"sun {trigger.get('event')} {offset}".strip()})
        else:
            target = trigger.get("entity_id") or trigger.get("event_type") or ""
            items.append({"name": name, "kind": "event", "detail": f"{kind} {target}".strip()})


def _delays_and_templates(name, node, items):
    seen = set()
    for key, value in _walk(node):
        if key in DELAY_KEYS:
            entry = (name, "delayed", f"{key}: {value}"[:120])
        elif not key and TIME_TEMPLATE.search(value):
            entry = (name, "time template", "uses the current time; refreshes at most each minute")
        else:
            continue
        if entry not in seen:
            seen.add(entry)
            items.append(dict(zip(("name", "kind", "detail"), entry)))


def analyze(config):
    """Returns (items, clock_times): items to assess, and the times of day that triggers name."""
    items, times = [], []
    for section in _sections(config, "automation"):
        for number, automation in enumerate(_list(section)):
            if not isinstance(automation, dict):
                continue
            name = str(automation.get("alias") or automation.get("id") or f"automation {number}")
            _triggers(name, automation.get("triggers", automation.get("trigger")), items, times)
            _delays_and_templates(name, automation, items)
    for section in _sections(config, "script"):
        for key, script in (section or {}).items():
            _delays_and_templates(f"script.{key}", script, items)
    for section in _sections(config, "template"):
        for number, block in enumerate(_list(section)):
            if not isinstance(block, dict):
                continue
            entities = [e for k, v in block.items() if k not in ("trigger", "triggers", "action", "actions")
                        for e in _list(v) if isinstance(e, dict)]
            name = ", ".join(str(e.get("name") or e.get("unique_id")) for e in entities) or f"template {number}"
            _triggers(name, block.get("triggers", block.get("trigger")), items, times)
            _delays_and_templates(name, block, items)
    return items, [t for t in times if CLOCK.match(t) or t.startswith(("input_datetime.", "sensor."))]
