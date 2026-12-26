"""The Eclipse LED ring (#188): animation as one sensor (with animation,
color, brightness and status text as attributes), brightness as a second."""

from homeassistant.helpers import entity_registry as er

from .helpers import refresh, sensor_id, setup_battery, state

SERIAL = "100000"


def led(battery) -> dict:
    return battery.endpoints["v2/latestdata"]["data"]["ic_status"]["Eclipse Led"]


def set_flag(battery, flag: str | None) -> None:
    for key, value in led(battery).items():
        if isinstance(value, bool):
            led(battery)[key] = key == flag


async def test_led_animation(hass, make_battery):
    battery = await make_battery("single")
    set_flag(battery, "Pulsing White")
    led(battery)["Eclipse Status"] = "0x01 - ONGRID_READY"
    entry = await setup_battery(hass, battery)
    eid = sensor_id(hass, SERIAL, "led_animation")
    assert state(hass, eid) == "pulsing_white"
    attrs = hass.states.get(eid).attributes
    assert attrs["animation"] == "pulsing"
    assert attrs["color"] == "white"
    assert attrs["brightness"] == led(battery)["Brightness"]
    assert attrs["status"] == "0x01 - ONGRID_READY"

    # e.g. during a software update
    set_flag(battery, "Blinking purple")
    await refresh(hass, entry, slow=True)
    assert state(hass, eid) == "blinking_purple"
    assert hass.states.get(eid).attributes["color"] == "purple"

    set_flag(battery, "Rotating sonnenGradient")
    await refresh(hass, entry, slow=True)
    assert state(hass, eid) == "rotating_sonnengradient"

    set_flag(battery, None)
    await refresh(hass, entry, slow=True)
    assert state(hass, eid) == "off"
    attrs = hass.states.get(eid).attributes
    assert attrs["animation"] == "off"
    assert attrs["color"] is None


async def test_led_brightness_disabled_by_default(hass, make_battery):
    battery = await make_battery("single")
    await setup_battery(hass, battery)
    eid = sensor_id(hass, SERIAL, "led_brightness")
    assert eid
    assert er.async_get(hass).async_get(eid).disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_without_led(hass, make_battery):
    """Firmware without the LED data: no LED sensors."""
    battery = await make_battery("single")
    del battery.endpoints["v2/latestdata"]["data"]["ic_status"]["Eclipse Led"]
    await setup_battery(hass, battery)
    assert sensor_id(hass, SERIAL, "led_animation") is None
    assert sensor_id(hass, SERIAL, "led_brightness") is None


async def test_unknown_flag(hass, make_battery):
    """A flag newer firmware may add: 'other', details in the attributes."""
    battery = await make_battery("single")
    set_flag(battery, None)
    led(battery)["Pulsing Yellow"] = True
    await setup_battery(hass, battery)
    eid = sensor_id(hass, SERIAL, "led_animation")
    assert state(hass, eid) == "other"
    attrs = hass.states.get(eid).attributes
    assert (attrs["animation"], attrs["color"]) == ("pulsing", "yellow")
