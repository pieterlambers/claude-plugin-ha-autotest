"""Loads the configuration under test into a test Home Assistant and drives simulated time."""
import asyncio
import bisect
import datetime as dt
import os
import re
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

from homeassistant.config import load_yaml_config_file, merge_packages_config
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import CoreState, State, callback
from homeassistant.helpers import restore_state
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.helpers.template import async_load_custom_templates
from homeassistant.util.yaml import Secrets
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_fire_time_changed, mock_restore_cache

from .analyze import analyze
from .io import VirtualIO

UTC = dt.timezone.utc
# Domains that are safe to load offline. Anything else (real devices, cloud services) is left out and reported;
# a project can add domains with "load".
FIRST = ("input_boolean", "input_number", "input_select", "input_text", "input_datetime", "input_button",
         "counter", "timer", "schedule", "zone", "group", "sun", "template")
LAST = ("scene", "script", "automation")  # loaded once virtual IO answers their commands
QUIET_AFTER = dt.timedelta(minutes=10)
MARGIN = dt.timedelta(minutes=15)


def history(points):
    """Recorded values as an input: [(iso time with offset, value), ...] gives a function of the local time."""
    rows = sorted((dt.datetime.fromisoformat(t), v) for t, v in points)
    times = [t for t, _ in rows]

    def at(local):
        index = bisect.bisect_right(times, local) - 1
        return rows[max(index, 0)][1]

    return at


class Sim:
    def __init__(self, hass, freezer, tmp_path, project):
        self.hass, self.freezer, self.tmp, self.project = hass, freezer, tmp_path, project
        self.tz = ZoneInfo(project.get("time_zone", "UTC"))
        self.step = float(project.get("step_seconds", 30))
        self.jump = float(project.get("jump_seconds", 0))
        if os.environ.get("HA_AUTOTEST_JUMPS", "1") == "0":
            self.jump = 0
        self.work = Path(project.get("work", "."))
        self.now = None
        self.started = False
        self.active_at = None  # last command or outside change
        self.steps = self.jumps = 0
        self.late_timers = []  # (callback name, seconds late) caused by jumps
        self.assumptions = []
        self.analysis = []
        self.skipped_domains = []
        self.allowed_logs = []
        self._clock_times = []
        self._calm_rules = []
        self._moment_rules = []
        self._samplers = []
        self.io = VirtualIO(self, seed=int(project.get("seed", 0)))

    # ------------------------------------------------------------ setup
    async def start(self, when="2026-01-15 00:00", restore=None, helpers=None):
        """Load the configuration at local time `when`.

        restore: {entity_id: state} left by an earlier run; Home Assistant then starts as after a restart
        and `homeassistant: start` triggers fire. Give virtual devices the state they would have kept.
        helpers: {entity_id: value} to set on helpers before automations are loaded, so that this
        setup does not trigger them."""
        hass = self.hass
        self.now = self._parse(when, base=None).astimezone(UTC)
        self.freezer.move_to(self.now)
        await hass.config.async_set_time_zone(str(self.tz))
        location = self.project.get("location", {})
        hass.config.latitude = location.get("latitude", 51.48)
        hass.config.longitude = location.get("longitude", 0.0)
        hass.config.elevation = location.get("elevation", 0)

        config_dir = self.tmp / "config"
        shutil.copytree(self.work / "config", config_dir)
        hass.config.config_dir = str(config_dir)
        await async_load_custom_templates(hass)
        self.io.step(self.local(), 0)

        extra = tuple(self.project.get("load", ()))
        wanted = set(FIRST + LAST + extra) | {"homeassistant"}
        config, left_out = await self._read_config(config_dir, wanted)
        self.analysis, self._clock_times = analyze(config)
        present = {str(key).split(" ")[0] for key in config}
        self.skipped_domains = sorted((present | left_out) - wanted - {"default_config"})

        if restore is not None:
            await self._seed_restore(restore)
        for domain in FIRST + extra:
            if domain in present or domain == "sun":
                assert await async_setup_component(hass, domain, config), f"{domain} did not load"
        await hass.async_block_till_done()
        if restore is not None:
            self._check_restore(restore)
        for entity, value in (helpers or {}).items():
            await self._set_helper(entity, value)
        await hass.async_block_till_done()
        self.io.attach()
        if restore is not None:
            hass.set_state(CoreState.not_running)  # so that start triggers fire, as after a restart
        for domain in LAST:
            if domain in present:
                assert await async_setup_component(hass, domain, config), f"{domain} did not load"
        await self.settle()
        if restore is not None:
            await hass.async_start()
            await self.settle()
        broken = [s.entity_id for s in hass.states.async_all("automation") if s.state == "unavailable"]
        assert not broken, f"automations did not load: {broken}"

        @callback
        def changed(event):
            entity = event.data["entity_id"]
            old, new = event.data.get("old_state"), event.data.get("new_state")
            if self.io.owns(entity) or entity.startswith("sun.") or entity in self.project.get("calm_ignore", []):
                return
            if old is not None and new is not None and old.state != new.state:
                self.touch()

        hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
        self.started = True
        self.touch()  # loading is activity: automations and devices need some small steps to settle

    async def _read_config(self, config_dir, wanted):
        """configuration.yaml with its packages merged. Parts of packages that will not be loaded are removed
        first, so that Home Assistant does not try to load those integrations and their requirements."""
        config = await self.hass.async_add_executor_job(
            load_yaml_config_file, str(config_dir / "configuration.yaml"), Secrets(config_dir))
        core = config.get("homeassistant") or {}
        left_out = set()
        packages = {}
        for name, package in (core.get("packages") or {}).items():
            if isinstance(package, dict):
                unwanted = [key for key in package if str(key).split(" ")[0] not in wanted]
                left_out.update(str(key).split(" ")[0] for key in unwanted)
                package = {key: value for key, value in package.items() if key not in unwanted}
            packages[name] = package
        await merge_packages_config(self.hass, config, packages)
        return config, left_out

    async def _seed_restore(self, restore):
        """Give Home Assistant the states of the "previous run"."""
        states = [State(entity, str(value)) for entity, value in restore.items()]
        data = restore_state.async_get(self.hass)
        if not hasattr(data, "last_states_by_entity_id"):
            mock_restore_cache(self.hass, states)
            return
        # Newer versions than the test helper knows about: let Home Assistant load the states itself.
        rows = [{"state": state.as_dict(), "last_seen": self.now.isoformat()} for state in states]

        async def stored():
            return rows

        data.store.async_load = stored
        await restore_state.async_load(self.hass)

    def _check_restore(self, restore):
        """Without this check a version difference would silently turn a restart test into a first start."""
        data = restore_state.async_get(self.hass)
        lookup = getattr(data, "async_get_stored_state", None) or data.last_states.get
        missing = [entity for entity in restore if lookup(entity) is None]
        assert not missing, f"cannot restore states in this Home Assistant version: {missing}"

    async def _set_helper(self, entity, value):
        domain = entity.split(".")[0]
        data = {"entity_id": entity}
        if domain == "input_boolean":
            service = "turn_on" if value in (True, "on") else "turn_off"
        elif domain == "input_select":
            service, data["option"] = "select_option", value
        elif domain in ("input_number", "input_text", "counter"):
            service, data["value"] = "set_value", value
        else:
            raise ValueError(f"cannot set {entity} as a helper")
        await self.hass.services.async_call(domain, service, data, blocking=True)

    # ------------------------------------------------------------ time
    def local(self):
        return self.now.astimezone(self.tz)

    def _parse(self, when, base):
        """A datetime, "YYYY-MM-DD HH:MM", or "HH:MM" meaning the next time the clock shows that."""
        if isinstance(when, str) and re.match(r"^\d{1,2}:\d{2}(:\d{2})?$", when):
            clock = dt.time(*map(int, when.split(":")))
            candidate = dt.datetime.combine(base.date(), clock, self.tz)
            if candidate <= base:
                candidate = dt.datetime.combine(base.date() + dt.timedelta(days=1), clock, self.tz)
            return candidate
        if isinstance(when, str):
            when = dt.datetime.fromisoformat(when)
        return when if when.tzinfo else when.replace(tzinfo=self.tz)

    async def run_until(self, when):
        assert self.started, "call sim.start() first"
        end = self._parse(when, self.local()).astimezone(UTC)
        while self.now < end:
            seconds = self.step
            if self.jump > self.step and self._calm():
                seconds = max(self.step, self.jump - self.now.timestamp() % self.jump)
            seconds = min(seconds, (end - self.now).total_seconds())
            jumped = seconds > self.step
            self.now += dt.timedelta(seconds=seconds)
            self.freezer.move_to(self.now)
            if jumped:
                self.jumps += 1
                self._note_late_timers()
            self.steps += 1
            self.io.step(self.local(), seconds)
            async_fire_time_changed(self.hass, self.now)
            await self.settle()
            for sample in self._samplers:
                sample(self.local(), seconds)

    async def run_for(self, **delta):
        await self.run_until(self.now + dt.timedelta(**delta))

    async def settle(self):
        """Let everything that can run now, run. Never use async_block_till_done while stepping the clock:
        it waits for delays, which only end when the clock moves."""
        ready = asyncio.get_running_loop()._ready
        for i in range(200):
            await asyncio.sleep(0)
            if i >= 2 and not ready:
                break

    def touch(self):
        if self.now is not None:
            self.active_at = self.now

    def calm_when(self, rule):
        """Add a condition for jumping: `rule(local_time)` must be true now and at the end of the jump."""
        self._calm_rules.append(rule)

    def moments(self, rule):
        """Add times a jump must not cross: `rule(date)` returns local datetimes."""
        self._moment_rules.append(rule)

    def _moments_on(self, day):
        found = []
        for text in self._clock_times:
            if "." in text:  # an input_datetime or timestamp sensor
                state = self.hass.states.get(text)
                text = "" if state is None else state.state.split(" ")[-1].split("T")[-1][:8]
            if re.match(r"^\d{1,2}:\d{2}(:\d{2})?$", text):
                found.append(dt.datetime.combine(day, dt.time(*map(int, text.split(":"))), self.tz))
        for event in ("sunrise", "sunset"):
            moment = get_astral_event_date(self.hass, event, day)
            if moment:
                found.append(moment)
        for rule in self._moment_rules:
            found.extend(self._parse(m, None) for m in rule(day))
        return found

    def _calm(self):
        """True when nothing known could be hidden by a jump."""
        if self.io.outputs_changed():
            self.touch()  # a test or model changed a device directly
        if self.io.busy or (self.active_at is not None and self.now - self.active_at < QUIET_AFTER):
            return False
        for domain in ("automation", "script"):
            if any(s.attributes.get("current") for s in self.hass.states.async_all(domain)):
                return False  # something is running, probably waiting in a delay
        ahead = self.now + dt.timedelta(seconds=self.jump)
        if not all(rule(t.astimezone(self.tz)) for rule in self._calm_rules for t in (self.now, ahead)):
            return False
        days = {self.local().date(), ahead.astimezone(self.tz).date()}
        return not any(self.now - MARGIN < m < ahead + MARGIN for day in days for m in self._moments_on(day))

    def _note_late_timers(self):
        """Timers that were due inside the jump fire only at its end: record how late."""
        loop = self.hass.loop
        for handle in list(getattr(loop, "_scheduled", [])):
            late = loop.time() - handle.when()
            if not handle.cancelled() and late > self.step:
                name = getattr(handle._callback, "__qualname__", None) or type(handle._callback).__name__
                self.late_timers.append((name, round(late)))

    # ------------------------------------------------------------ actions and questions
    async def call(self, service, entity_id=None, **data):
        """The person using the test calls a service, for example sim.call("input_boolean.turn_on", ...)."""
        domain, name = service.split(".", 1)
        self.touch()
        if entity_id is not None:
            data["entity_id"] = entity_id
        await self.hass.services.async_call(domain, name, data, blocking=True)
        await self.settle()

    async def set(self, entity_id, value, **attributes):
        """An outside change, followed by everything it triggers."""
        self.io.set(entity_id, value, **attributes)
        await self.settle()

    def state(self, entity_id):
        return self.io.get(entity_id)

    def number(self, entity_id):
        return self.io.number(entity_id)

    def sample(self, function):
        """Call `function(local_time, seconds)` after every step, for example to add up energy."""
        self._samplers.append(function)

    def data(self, name):
        """A file the project lists under "data" (kept out of any repository)."""
        return self.work / "data" / name

    def assume(self, text, measured=False):
        """State a value or behaviour the test relies on; it appears in the risk assessment."""
        self.assumptions.append({"text": text, "measured": measured})

    def allow_log(self, pattern):
        """A logged error matching this regular expression is expected and does not fail the test."""
        self.allowed_logs.append(pattern)

    def summary(self):
        return {
            "steps": self.steps, "jumps": self.jumps, "jump_seconds": self.jump, "step_seconds": self.step,
            "late_timers": self.late_timers[:200], "assumptions": self.assumptions,
            "analysis": self.analysis, "skipped_domains": self.skipped_domains,
            "timeline": [str(c) for c in self.io.timeline][:2000],
        }
