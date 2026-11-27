"""Tests for the made-up heater. One fails on purpose (a bug in the automations), one is a known gap."""
import pytest

from ha_autotest.io import Device

ROOM = "sensor.room_temperature"
WINDOW = "binary_sensor.window"
HEATER = "switch.heater"


class Room(Device):
    """The room warms while the heater is on and leaks heat to outside."""

    def __init__(self, temperature=17.0, outside=5.0):
        self.temperature, self.outside = temperature, outside

    def step(self, io, local, seconds):
        heating = 2.0 if io.get(HEATER) == "on" else 0.0
        self.temperature += (heating - (self.temperature - self.outside) * 0.08) * seconds / 3600


@pytest.fixture
def room(sim):
    room = sim.io.device(Room())
    sim.io.sensor(ROOM, lambda local: round(room.temperature, 1))
    sim.io.sensor(WINDOW, "off")
    sim.io.actuator(HEATER)
    sim.io.record("notify.phone")
    sim.assume("the heater warms the room by about 2 °C an hour")
    sim.assume("heat leaks at 0.08 per hour of the difference with outside")
    # Jumps only in the quiet of the night: by day a threshold may be crossed at any moment.
    sim.calm_when(lambda local: sim.state(HEATER) != "on" and (local.hour >= 22 or local.hour < 6))
    return room


def switched_on(sim):
    return sim.io.commands("switch.turn_on")


async def test_heats_from_six_when_cold(sim, room):
    await sim.start("2026-01-15 03:00")
    await sim.run_until("05:59")
    assert not switched_on(sim)
    await sim.run_until("06:05")
    assert sim.state(HEATER) == "on"
    assert switched_on(sim)[0].when.strftime("%H:%M") == "06:00"


async def test_keeps_the_room_near_the_target_by_day(sim, room):
    await sim.start("2026-01-15 05:00")
    await sim.run_until("11:00")
    seen = []
    sim.sample(lambda local, seconds: seen.append(room.temperature))
    await sim.run_until("21:00")
    assert 18.5 < min(seen) and max(seen) < 21.5, (min(seen), max(seen))
    assert len(switched_on(sim)) < 20, "the heater switches too often"


async def test_off_all_night(sim, room):
    await sim.start("2026-01-15 20:00")
    await sim.run_until("2026-01-16 05:55")
    assert sim.state(HEATER) == "off"
    assert not [c for c in switched_on(sim) if c.when.hour >= 22 or c.when.hour < 6]


async def test_open_window_switches_off_and_notifies(sim, room):
    await sim.start("2026-01-15 07:00")
    await sim.run_for(minutes=10)
    assert sim.state(HEATER) == "on"
    await sim.set(WINDOW, "on")
    assert sim.state(HEATER) == "off"
    assert sim.io.commands("notify.phone")[0].data["message"] == "Window open, heating off"


async def test_heating_resumes_after_the_window_closes(sim, room):
    await sim.start("2026-01-15 07:00")
    await sim.run_for(minutes=10)
    await sim.set(WINDOW, "on")
    await sim.run_for(minutes=20)
    await sim.set(WINDOW, "off")
    await sim.run_for(minutes=30)
    assert sim.state(HEATER) == "on", f"still off, room at {room.temperature:.1f} °C"


async def test_no_heating_without_a_temperature(sim, room):
    await sim.start("2026-01-15 05:00")
    sim.io.unavailable(ROOM)
    await sim.run_until("08:00")
    assert not switched_on(sim)


async def test_heats_after_a_restart_by_day(sim, room):
    await sim.start("2026-01-15 10:00", restore={HEATER: "off"})
    await sim.run_for(minutes=5)
    assert sim.state(HEATER) == "on"


@pytest.mark.xfail(strict=True, reason="known gap: a lost command is not sent again")
async def test_lost_command_is_sent_again(sim, room):
    await sim.start("2026-01-15 05:55")
    sim.io.fault(HEATER, "lost", count=1)
    await sim.run_until("07:00")
    assert sim.state(HEATER) == "on"
