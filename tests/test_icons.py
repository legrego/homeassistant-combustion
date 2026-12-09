"""Icon translations match the entities and actions they are for."""

import json
from pathlib import Path

import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers.icon import async_get_icons

from custom_components.combustion.const import DOMAIN

INTEGRATION = Path(__file__).parent.parent / "custom_components" / DOMAIN
ICONS = json.loads((INTEGRATION / "icons.json").read_text())
STRINGS = json.loads((INTEGRATION / "translations" / "en.json").read_text())


async def test_home_assistant_loads_icons(hass: HomeAssistant) -> None:
    """Home Assistant finds the integration's icons."""
    entity = await async_get_icons(hass, "entity", [DOMAIN])
    services = await async_get_icons(hass, "services", [DOMAIN])

    assert entity[DOMAIN] == ICONS["entity"]
    assert services[DOMAIN] == ICONS["services"]


def test_icons_are_for_translated_entities() -> None:
    """Each icon belongs to an entity translation key, and each state icon to a state."""
    for platform, entities in ICONS["entity"].items():
        for key, icons in entities.items():
            translation = STRINGS["entity"][platform][key]
            assert icons["default"].startswith("mdi:")
            assert set(icons.get("state", {})) <= set(translation.get("state", {}))


def test_every_state_has_an_icon() -> None:
    """Entities with translated states have an icon for each of them."""
    for platform, entities in STRINGS["entity"].items():
        for key, translation in entities.items():
            if states := translation.get("state"):
                assert set(ICONS["entity"][platform][key]["state"]) == set(states)


def test_every_action_has_an_icon() -> None:
    """Each action has an icon, and every action icon has an action."""
    services = yaml.safe_load((INTEGRATION / "services.yaml").read_text())

    assert set(ICONS["services"]) == set(services)
