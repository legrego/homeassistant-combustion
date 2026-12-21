"""Config flow for Combustion."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, override

import probatio
from combustion_ble import COMBUSTION_MANUFACTURER_ID, parse_advertisement
from combustion_cloud import (
    AuthenticationError,
    CloudConnectionError,
    CombustionCloudError,
    RateLimitError,
)
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .cloud import async_sign_in
from .const import (
    CONF_ACCOUNT_ID,
    CONF_CLOUD,
    CONF_ENABLE_PREDICTIONS,
    DOMAIN,
    LOGGER,
    MEATNET_UNIQUE_ID,
    NAME,
)
from .coordinator import CombustionConfigEntry


def _sign_in_schema(email: str = "") -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required(CONF_EMAIL, default=email): TextSelector(
                TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
            ),
            probatio.Required(CONF_PASSWORD): TextSelector(
                TextSelectorConfig(
                    type=TextSelectorType.PASSWORD, autocomplete="current-password"
                )
            ),
        }
    )


async def _async_try_sign_in(
    hass: HomeAssistant, user_input: Mapping[str, str]
) -> tuple[dict[str, str] | None, str | None]:
    """Sign in to MeatNet Cloud. Return what to store for the account, or an error key."""
    email = user_input[CONF_EMAIL].strip()
    password = user_input[CONF_PASSWORD]
    if not email or not password:
        return None, "invalid_auth"
    try:
        return await async_sign_in(hass, email, password), None
    except AuthenticationError:
        return None, "invalid_auth"
    except RateLimitError:
        return None, "rate_limited"
    except CloudConnectionError:
        return None, "cannot_connect"
    except CombustionCloudError as err:
        LOGGER.warning("MeatNet Cloud sign-in failed: %s: %s", type(err).__name__, err)
        return None, "service_error"
    except Exception:
        LOGGER.exception("Unexpected error signing in to MeatNet Cloud")
        return None, "unknown"


class CombustionFlowHandler(ConfigFlow, domain=DOMAIN):
    """Config flow for Combustion.

    A single entry covers every Combustion device in range. A probe can be heard through any MeatNet
    repeater, so devices are not configured individually.
    """

    VERSION = 1

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: CombustionConfigEntry,
    ) -> CombustionOptionsFlow:
        """Offer optional prediction connections."""
        return CombustionOptionsFlow()

    @override
    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a Combustion device discovered over Bluetooth."""
        await self.async_set_unique_id(MEATNET_UNIQUE_ID)
        self._abort_if_unique_id_configured()

        payload = discovery_info.manufacturer_data.get(COMBUSTION_MANUFACTURER_ID)
        if payload is None or parse_advertisement(payload) is None:
            return self.async_abort(reason="not_supported")

        self.context["title_placeholders"] = {"name": NAME}
        return await self.async_step_confirm()

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle setup started by the user."""
        # A discovered device waiting to be set up doesn't prevent it.
        await self.async_set_unique_id(MEATNET_UNIQUE_ID, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm setup."""
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={})

        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm", description_placeholders={"name": NAME}
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle a MeatNet Cloud session that is no longer accepted."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sign in to the linked account again."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            account, error = await _async_try_sign_in(self.hass, user_input)
            # Signing in took a while, so the account may have been unlinked since.
            if (linked := entry.data.get(CONF_CLOUD)) is None:
                return self.async_abort(reason="cloud_unlinked")
            if account is None:
                errors["base"] = error or "unknown"
            elif account[CONF_ACCOUNT_ID] != linked[CONF_ACCOUNT_ID]:
                errors["base"] = "wrong_account"
            else:
                # The update listener reconnects without reloading, which would drop Bluetooth
                # connections.
                return self.async_update_and_abort(
                    entry, data_updates={CONF_CLOUD: account}
                )
        email = (user_input or entry.data.get(CONF_CLOUD, {})).get(CONF_EMAIL, "")
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_sign_in_schema(email),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Link a MeatNet Cloud account, or unlink the one that is linked."""
        if CONF_CLOUD in self._get_reconfigure_entry().data:
            return await self.async_step_unlink_cloud()
        return await self.async_step_link_cloud()

    async def async_step_link_cloud(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sign in to a MeatNet Cloud account. Only its session is stored."""
        errors: dict[str, str] = {}
        if user_input is not None:
            account, error = await _async_try_sign_in(self.hass, user_input)
            if account is not None:
                # The update listener reloads the entry if the linked account changed, and
                # otherwise replaces the session. Home Assistant doesn't ask to sign in again while
                # this dialog is open, so no such request is left behind.
                return self.async_update_and_abort(
                    self._get_reconfigure_entry(),
                    data_updates={CONF_CLOUD: account},
                    reason="cloud_linked",
                )
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="link_cloud",
            data_schema=_sign_in_schema((user_input or {}).get(CONF_EMAIL, "")),
            errors=errors,
        )

    async def async_step_unlink_cloud(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm unlinking the account."""
        entry = self._get_reconfigure_entry()
        if (linked := entry.data.get(CONF_CLOUD)) is None:  # By another dialog.
            return self.async_abort(reason="cloud_unlinked")
        if user_input is None:
            return self.async_show_form(
                step_id="unlink_cloud",
                description_placeholders={"email": linked[CONF_EMAIL]},
            )
        # The update listener reloads the entry, which also withdraws any request to sign in
        # again.
        return self.async_update_and_abort(
            entry,
            data={key: value for key, value in entry.data.items() if key != CONF_CLOUD},
            reason="cloud_unlinked",
        )


class CombustionOptionsFlow(OptionsFlow):
    """Turn prediction connections on or off."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enable or disable prediction connections."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Optional(
                        CONF_ENABLE_PREDICTIONS,
                        default=self.config_entry.options.get(
                            CONF_ENABLE_PREDICTIONS, False
                        ),
                    ): bool,
                }
            ),
        )
