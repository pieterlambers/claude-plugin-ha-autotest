"""Virtual IO: fake sensors and actuators, a command timeline, device models and repeatable faults."""
import datetime as dt
import random
from dataclasses import dataclass

from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError

UNAVAILABLE = "unavailable"
FAULTS = ("lost", "ignored", "error")

# The services a virtual actuator answers, per domain.
SERVICES = {
    "switch": ("turn_on", "turn_off", "toggle"),
    "light": ("turn_on", "turn_off", "toggle"),
    "fan": ("turn_on", "turn_off", "toggle", "set_percentage"),
    "siren": ("turn_on", "turn_off"),
    "climate": ("turn_on", "turn_off", "set_temperature", "set_hvac_mode", "set_preset_mode"),
    "number": ("set_value",),
    "select": ("select_option",),
    "cover": ("open_cover", "close_cover", "stop_cover", "set_cover_position"),
    "lock": ("lock", "unlock"),
    "valve": ("open_valve", "close_valve", "set_valve_position"),
    "button": ("press",),
    "humidifier": ("turn_on", "turn_off", "set_humidity"),
    "water_heater": ("set_temperature", "set_operation_mode"),
    "vacuum": ("start", "stop", "return_to_base"),
    "media_player": ("turn_on", "turn_off", "media_play", "media_pause", "volume_set"),
}


@dataclass
class Command:
    """One service call the configuration made."""

    when: dt.datetime  # local simulated time
    service: str  # "switch.turn_on"
    entity: str | None
    data: dict

    def __str__(self):
        extra = f" {self.data}" if self.data else ""
        return f"{self.when:%d %H:%M:%S} {self.service} {self.entity or ''}{extra}"


@dataclass
class _Entity:
    value: object  # a value, or a function of the local time
    attributes: dict
    noise: float = 0.0
    current: object = None
    available: bool = True


class Device:
    """Subclass to say how a device behaves. All methods are optional."""

    def on_command(self, io, command):
        """A command reached the device. Return True when the default reaction must not happen."""

    def step(self, io, local, seconds):
        """`seconds` of simulated time have passed."""


class VirtualIO:
    def __init__(self, sim, seed=0):
        self.sim, self.hass = sim, sim.hass
        self.timeline: list[Command] = []
        self.received: list[Command] = []  # what actually reached a device
        self.devices: list[Device] = []
        self._entities: dict[str, _Entity] = {}
        self._actuators: set[str] = set()
        self._faults: dict[str, list] = {}
        self._delays: dict[str, float] = {}
        self._pending: list = []  # (due, command)
        self._random = random.Random(seed)
        self._services: set[tuple] = set()
        self._attached = False

    # ------------------------------------------------------------ describing the world
    def sensor(self, entity_id, value, attributes=None, noise=0.0):
        """An input. `value` is a value, or a function of the local time. `noise` adds +/- that much."""
        self._entities[entity_id] = _Entity(value, dict(attributes or {}), noise)
        self._refresh(entity_id, self._local())

    def actuator(self, entity_id, state="off", attributes=None):
        """An output: the configuration's commands to it are recorded and applied to its state.
        `state` may be a function of the local time, for a device model that holds the state."""
        domain = entity_id.split(".")[0]
        if domain not in SERVICES:
            raise ValueError(f"no virtual services for domain '{domain}'")
        self._actuators.add(entity_id)
        self._entities[entity_id] = _Entity(state, dict(attributes or {}))
        self._refresh(entity_id, self._local())
        for service in SERVICES[domain]:
            self._register(domain, service)

    def record(self, service):
        """A service such as `notify.phone` that is only recorded, never sent."""
        domain, name = service.split(".", 1)
        self._register(domain, name)

    def device(self, model):
        self.devices.append(model)
        return model

    # ------------------------------------------------------------ changing the world
    def set(self, entity_id, value, **attributes):
        """Something outside the configuration changes an entity (also: an unexpected state change)."""
        self.sim.touch()
        entity = self._entities.setdefault(entity_id, _Entity(value, {}))
        entity.value = value
        entity.attributes.update(attributes)
        self._refresh(entity_id, self._local())

    def unavailable(self, entity_id, gone=True):
        """A device drops off (or comes back). Commands to it are lost while it is gone."""
        self.sim.touch()
        self._entities[entity_id].available = not gone
        self._publish(entity_id)

    def fault(self, entity_id_or_service, kind, count=None):
        """Break commands: "lost" never arrives, "ignored" arrives but does nothing, "error" raises.
        `count` limits how many commands are affected; None lasts until `repair`."""
        if kind not in FAULTS:
            raise ValueError(f"fault must be one of {FAULTS}")
        self._faults[entity_id_or_service] = [kind, count]

    def repair(self, entity_id_or_service):
        self._faults.pop(entity_id_or_service, None)

    def delay(self, entity_id, seconds):
        """Commands to this entity take effect this many seconds later."""
        self._delays[entity_id] = seconds

    # ------------------------------------------------------------ questions
    def refresh(self):
        """Publish every virtual entity again, after a test or model changed what stands behind them."""
        for entity_id in self._entities:
            self._refresh(entity_id, self._local())

    def outputs_changed(self):
        """Publish actuators whose state was changed behind Home Assistant's back; True if there were any."""
        local, found = self._local(), False
        for entity_id in self._actuators:
            entity = self._entities[entity_id]
            value = entity.value(local) if callable(entity.value) else entity.value
            if value != entity.current:
                self._refresh(entity_id, local)
                found = True
        return found

    def get(self, entity_id):
        state = self.hass.states.get(entity_id)
        return None if state is None else state.state

    def number(self, entity_id):
        return float(self.get(entity_id))

    def commands(self, entity_or_service=None):
        want = entity_or_service
        return [c for c in self.timeline if want is None or want in (c.entity, c.service)]

    # ------------------------------------------------------------ used by the clock
    def attach(self):
        """Answer the declared services from now on."""
        self._attached = True
        for domain, service in sorted(self._services):
            self._install(domain, service)

    def owns(self, entity_id):
        return entity_id in self._entities

    def step(self, local, seconds):
        for model in self.devices:
            model.step(self, local, seconds)
        due = [p for p in self._pending if p[0] <= self.sim.now]
        self._pending = [p for p in self._pending if p[0] > self.sim.now]
        for _, command in due:
            self._arrive(command)
        for entity_id in self._entities:
            self._refresh(entity_id, local)

    @property
    def busy(self):
        return bool(self._pending)

    # ------------------------------------------------------------ internals
    def _local(self):
        return None if self.sim.now is None else self.sim.local()

    def _refresh(self, entity_id, local):
        if self.sim.now is None:
            return  # declared before the start: published when the clock exists
        entity = self._entities[entity_id]
        value = entity.value(local) if callable(entity.value) else entity.value
        if entity.noise and isinstance(value, (int, float)):
            value = round(value + self._random.uniform(-entity.noise, entity.noise), 4)
        entity.current = value
        self._publish(entity_id)

    def _publish(self, entity_id):
        entity = self._entities[entity_id]
        value = entity.current if entity.available else UNAVAILABLE
        if isinstance(value, bool):
            value = "on" if value else "off"
        self.hass.states.async_set(entity_id, str(value), entity.attributes)

    def _register(self, domain, service):
        if (domain, service) in self._services:
            return
        self._services.add((domain, service))
        if self._attached:
            self._install(domain, service)

    def _install(self, domain, service):
        # Home Assistant may already provide this service, for example for a template switch.
        original = None
        if self.hass.services.has_service(domain, service):
            original = self.hass.services.async_services_for_domain(domain)[service]

        async def handle(call: ServiceCall):
            if any(key in call.data for key in ("area_id", "device_id", "label_id", "floor_id")):
                raise HomeAssistantError(f"virtual IO supports entity_id targets only, got {dict(call.data)}")
            ids = call.data.get("entity_id")
            ids = [ids] if isinstance(ids, str) else list(ids or [])
            if original is not None and not any(i in self._actuators for i in ids):
                await self.hass.async_run_hass_job(original.job, call)
                return
            if original is not None and not all(i in self._actuators for i in ids):
                raise HomeAssistantError(f"one call targets both virtual and real entities: {ids}")
            data = {k: v for k, v in call.data.items() if k != "entity_id"}
            for entity_id in ids or [None]:
                self._command(Command(self._local(), f"{domain}.{service}", entity_id, data))

        self.hass.services.async_register(domain, service, handle)

    def _command(self, command):
        self.sim.touch()
        self.timeline.append(command)
        if command.entity is not None and command.entity not in self._actuators:
            if command.entity.split(".")[0] in SERVICES:
                raise HomeAssistantError(f"command to {command.entity}, which the test did not declare")
        key = command.entity if command.entity in self._faults else command.service
        fault = self._faults.get(key)
        if fault:
            kind = fault[0]
            if fault[1] is not None:
                fault[1] -= 1
                if fault[1] <= 0:
                    del self._faults[key]
            if kind == "error":
                raise HomeAssistantError(f"simulated failure of {command.service} on {command.entity}")
            if kind == "ignored":
                self.received.append(command)
            return
        if command.entity is not None and not self._entities[command.entity].available:
            return
        if self._delays.get(command.entity):
            due = self.sim.now + dt.timedelta(seconds=self._delays[command.entity])
            self._pending.append((due, command))
        else:
            self._arrive(command)

    def _arrive(self, command):
        self.received.append(command)
        handled = [model.on_command(self, command) for model in self.devices]
        if any(handled) or command.entity is None:
            return
        entity = self._entities[command.entity]
        name, data = command.service.split(".")[1], command.data
        state = None
        if name in ("turn_on", "turn_off"):
            state = name.removeprefix("turn_")
            entity.attributes.update(data)
        elif name == "toggle":
            state = "off" if entity.value == "on" else "on"
        elif name == "set_value":
            state = data["value"]
        elif name == "select_option":
            state = data["option"]
        elif name == "set_hvac_mode":
            state = data["hvac_mode"]
        elif name in ("lock", "unlock"):
            state = "locked" if name == "lock" else "unlocked"
        elif name in ("open_cover", "open_valve"):
            state = "open"
        elif name in ("close_cover", "close_valve"):
            state = "closed"
        elif name.startswith("set_"):
            entity.attributes.update(data)
        if state is not None:
            entity.value = state
        self._refresh(command.entity, self._local())
