"""Test the config flow."""

import json
from pathlib import Path

import pytest
from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.combustion.const import DOMAIN, MEATNET_UNIQUE_ID
from tests.utils.bt_utils import NODE_ADDRESS, node_payload, probe_payload, service_info


async def test_bluetooth_discovery(hass: HomeAssistant) -> None:
    """A discovered probe offers to set up the MeatNet."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=service_info(probe_payload()),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm"
    assert result["description_placeholders"] == {"name": "Combustion MeatNet"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Combustion MeatNet"
    assert result["data"] == {}
    assert result["result"].unique_id == MEATNET_UNIQUE_ID


async def test_bluetooth_discovery_of_repeater(hass: HomeAssistant) -> None:
    """A repeater with no probes is enough to offer setup."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=service_info(node_payload(), address=NODE_ADDRESS),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm"


async def test_bluetooth_discovery_already_setup(hass: HomeAssistant) -> None:
    """Discovery aborts when the MeatNet is already set up."""
    MockConfigEntry(domain=DOMAIN, unique_id=MEATNET_UNIQUE_ID).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=service_info(probe_payload()),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    "payload",
    [None, b"", b"\x01", bytes([0x07]) + bytes(22)],
    ids=["missing_manufacturer_data", "empty", "truncated", "unsupported_product"],
)
async def test_bluetooth_discovery_unsupported(
    hass: HomeAssistant, payload: bytes | None
) -> None:
    """Reject missing, malformed, and unsupported advertisements without creating an entry."""
    discovery_info = service_info(payload if payload is not None else b"")
    if payload is None:
        discovery_info.manufacturer_data.clear()
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=discovery_info,
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_user_setup(hass: HomeAssistant) -> None:
    """The MeatNet can be set up by hand."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Combustion MeatNet"
    assert result["data"] == {}
    assert result["result"].unique_id == MEATNET_UNIQUE_ID


async def test_user_setup_while_discovered(hass: HomeAssistant) -> None:
    """Manual setup works while a discovered device waits to be set up."""
    await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=service_info(probe_payload()),
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # The discovery has nothing left to offer.
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_user_setup_already_setup(hass: HomeAssistant) -> None:
    """Manual setup aborts when the MeatNet is already set up."""
    MockConfigEntry(domain=DOMAIN, unique_id=MEATNET_UNIQUE_ID).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


def test_fields_are_described() -> None:
    """Every form field has a label and a description."""
    translations = json.loads(
        Path("custom_components/combustion/translations/en.json").read_text()
    )
    for flow in ("config", "options"):
        for step_id, step in translations[flow]["step"].items():
            assert step.get("data_description", {}).keys() == (
                step.get("data", {}).keys()
            ), step_id
