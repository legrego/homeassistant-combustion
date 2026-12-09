"""Repair issue for prediction connections without an adapter that can make them."""

from collections.abc import Generator
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.combustion.const import (
    CONF_ENABLE_PREDICTIONS,
    CONNECTABLE_GRACE,
    DOMAIN,
    ISSUE_NO_CONNECTABLE_ADAPTER,
    MEATNET_UNIQUE_ID,
    NO_CONNECTABLE_ADAPTER_URL,
)


class Scanners:
    """How many connection-capable scanners Home Assistant reports."""

    def __init__(self) -> None:
        """Start with none: only passive adapters and proxies."""
        self.connectable = 0

    def count(self, hass: HomeAssistant, connectable: bool = True) -> int:
        """Stand in for ``bluetooth.async_scanner_count``."""
        assert connectable
        return self.connectable


@pytest.fixture
def scanners() -> Generator[Scanners]:
    """Control how many scanners can make connections."""
    fake = Scanners()
    with patch.object(bluetooth, "async_scanner_count", fake.count):
        yield fake


async def setup_entry(hass: HomeAssistant, *, predictions: bool) -> MockConfigEntry:
    """Set up the integration, with or without prediction connections."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=MEATNET_UNIQUE_ID,
        title="Combustion MeatNet",
        options={CONF_ENABLE_PREDICTIONS: predictions},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def after(hass: HomeAssistant, seconds: float) -> None:
    """Run timers due ``seconds`` from now, including the once-per-second tick."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


def issue(hass: HomeAssistant) -> ir.IssueEntry | None:
    """Return the issue about having no adapter that can make connections, if raised."""
    return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_NO_CONNECTABLE_ADAPTER)


async def test_raised_after_grace_without_connectable_adapter(
    hass: HomeAssistant, scanners: Scanners
) -> None:
    """Proxies get time to connect at startup before the issue is raised."""
    await setup_entry(hass, predictions=True)

    await after(hass, CONNECTABLE_GRACE - 1)
    assert issue(hass) is None

    await after(hass, CONNECTABLE_GRACE + 1)
    raised = issue(hass)
    assert raised is not None
    assert raised.translation_key == ISSUE_NO_CONNECTABLE_ADAPTER
    assert raised.severity is ir.IssueSeverity.WARNING
    assert not raised.is_fixable
    assert raised.learn_more_url == NO_CONNECTABLE_ADAPTER_URL


async def test_clears_when_adapter_connects(
    hass: HomeAssistant, scanners: Scanners
) -> None:
    """The issue goes away on the next tick once an adapter can make connections."""
    await setup_entry(hass, predictions=True)
    await after(hass, CONNECTABLE_GRACE + 1)
    assert issue(hass) is not None

    scanners.connectable = 1
    await after(hass, CONNECTABLE_GRACE + 3)
    assert issue(hass) is None

    # And comes back if it disconnects again.
    scanners.connectable = 0
    await after(hass, CONNECTABLE_GRACE + 5)
    assert issue(hass) is not None


async def test_not_raised_with_connectable_adapter(
    hass: HomeAssistant, scanners: Scanners
) -> None:
    """Nothing is raised while an adapter can make connections."""
    scanners.connectable = 1
    await setup_entry(hass, predictions=True)
    await after(hass, CONNECTABLE_GRACE + 1)
    assert issue(hass) is None


async def test_not_raised_without_predictions(
    hass: HomeAssistant, scanners: Scanners
) -> None:
    """Passive adapters are enough when predictions are off."""
    await setup_entry(hass, predictions=False)
    await after(hass, CONNECTABLE_GRACE + 1)
    await after(hass, CONNECTABLE_GRACE + 3)
    assert issue(hass) is None


async def test_turning_predictions_off_clears_issue(
    hass: HomeAssistant, scanners: Scanners
) -> None:
    """Following the issue's advice to turn predictions off resolves it."""
    entry = await setup_entry(hass, predictions=True)
    await after(hass, CONNECTABLE_GRACE + 1)
    assert issue(hass) is not None

    hass.config_entries.async_update_entry(
        entry, options={CONF_ENABLE_PREDICTIONS: False}
    )
    await hass.async_block_till_done()
    assert issue(hass) is None

    await after(hass, 2 * CONNECTABLE_GRACE + 1)
    assert issue(hass) is None


async def test_unload_clears_issue(hass: HomeAssistant, scanners: Scanners) -> None:
    """An unloaded entry leaves no issue behind, and its grace timer doesn't raise one."""
    entry = await setup_entry(hass, predictions=True)
    await after(hass, CONNECTABLE_GRACE + 1)
    assert issue(hass) is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert issue(hass) is None

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    await after(hass, 3 * CONNECTABLE_GRACE)
    assert issue(hass) is None
