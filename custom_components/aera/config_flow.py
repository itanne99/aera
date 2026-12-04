"""Config flow for the Aera integration."""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    AeraApiClient,
    AeraApiError,
    AeraAuthError,
    AeraConnectionError,
    AeraTokens,
    build_apple_auth_url,
    build_google_auth_url,
    extract_oauth_callback,
)
from .const import (
    AUTH_TYPE_APPLE,
    AUTH_TYPE_GOOGLE,
    AUTH_TYPE_PASSWORD,
    AUTH_TYPE_REFRESH_TOKEN,
    CONF_ACCESS_TOKEN,
    CONF_AUTH_RESPONSE,
    CONF_AUTH_TYPE,
    CONF_REFRESH_TOKEN,
    CONF_REGION,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN_EXPIRES_AT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    REGION_US,
)

_LOGGER = logging.getLogger(__name__)

_PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class AeraConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Aera diffusers."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose authentication method."""
        return self.async_show_menu(
            step_id="user",
            menu_options=[
                "email_password",
                "apple_auth",
                "google_auth",
                "refresh_token",
            ],
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication when stored credentials/tokens are invalid."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Present authentication method choices for reauthentication."""
        return await self.async_step_user(user_input)

    async def _async_finish_auth(
        self,
        *,
        client: AeraApiClient,
        tokens: AeraTokens,
        auth_data: dict[str, Any],
        fallback_label: str = "Aera",
    ) -> ConfigFlowResult:
        profile = await client.async_get_user_profile()
        profile_email = str(profile.get("email") or "").strip()
        profile_uuid = str(profile.get("uuid") or "").strip()

        if profile_uuid:
            unique_id = profile_uuid
        elif profile_email:
            unique_id = profile_email.lower()
        else:
            token_seed = tokens.refresh_token or tokens.access_token
            unique_id = f"token_{hashlib.sha256(token_seed.encode()).hexdigest()[:16]}"

        entry_data: dict[str, Any] = {
            **auth_data,
            CONF_ACCESS_TOKEN: tokens.access_token,
            CONF_REFRESH_TOKEN: tokens.refresh_token,
            CONF_TOKEN_EXPIRES_AT: tokens.expires_at,
        }
        if profile_email and CONF_EMAIL not in entry_data:
            entry_data[CONF_EMAIL] = profile_email

        await self.async_set_unique_id(unique_id)
        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(),
                data_updates=entry_data,
            )

        self._abort_if_unique_id_configured()
        label = profile_email or fallback_label
        return self.async_create_entry(title=f"Aera ({label})", data=entry_data)

    async def async_step_email_password(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Authenticate using Aera email and password."""
        errors: dict[str, str] = {}

        if user_input is not None:
            email = str(user_input[CONF_EMAIL]).strip()
            password = str(user_input[CONF_PASSWORD])

            session = aiohttp_client.async_get_clientsession(self.hass)
            client = AeraApiClient(session=session, region=REGION_US)

            try:
                tokens = await client.async_sign_in_password(
                    email=email,
                    password=password,
                )
                return await self._async_finish_auth(
                    client=client,
                    tokens=tokens,
                    auth_data={
                        CONF_AUTH_TYPE: AUTH_TYPE_PASSWORD,
                        CONF_REGION: REGION_US,
                        CONF_EMAIL: email,
                        CONF_PASSWORD: password,
                    },
                    fallback_label=email,
                )
            except AeraAuthError:
                errors["base"] = "invalid_auth"
            except AeraConnectionError:
                errors["base"] = "cannot_connect"
            except AeraApiError:
                errors["base"] = "unknown"
            except Exception:
                _LOGGER.exception("Unexpected error during Aera email/password sign-in")
                errors["base"] = "unknown"

        default_email = ""
        if self.source == SOURCE_REAUTH:
            default_email = str(self._get_reauth_entry().data.get(CONF_EMAIL, ""))

        return self.async_show_form(
            step_id="email_password",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_EMAIL, default=default_email): str,
                    vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
                }
            ),
            errors=errors,
        )

    async def async_step_apple_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Authenticate using Apple Sign-In."""
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_response = str(user_input.get(CONF_AUTH_RESPONSE) or "")
            try:
                code, first_name, last_name = extract_oauth_callback(raw_response)
            except ValueError:
                errors[CONF_AUTH_RESPONSE] = "invalid_callback"
            else:
                session = aiohttp_client.async_get_clientsession(self.hass)
                client = AeraApiClient(session=session, region=REGION_US)
                try:
                    tokens = await client.async_sign_in_apple(
                        code,
                        first_name=first_name,
                        last_name=last_name,
                    )
                    return await self._async_finish_auth(
                        client=client,
                        tokens=tokens,
                        auth_data={
                            CONF_AUTH_TYPE: AUTH_TYPE_APPLE,
                            CONF_REGION: REGION_US,
                        },
                        fallback_label="Apple",
                    )
                except AeraAuthError:
                    errors["base"] = "invalid_auth"
                except AeraConnectionError:
                    errors["base"] = "cannot_connect"
                except AeraApiError:
                    errors["base"] = "unknown"
                except Exception:
                    _LOGGER.exception("Unexpected error during Aera Apple sign-in")
                    errors["base"] = "unknown"

        return self.async_show_form(
            step_id="apple_auth",
            data_schema=vol.Schema({vol.Required(CONF_AUTH_RESPONSE): str}),
            description_placeholders={"auth_url": build_apple_auth_url(REGION_US)},
            errors=errors,
        )

    async def async_step_google_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Authenticate using Google Sign-In."""
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_response = str(user_input.get(CONF_AUTH_RESPONSE) or "")
            try:
                code, _, _ = extract_oauth_callback(raw_response)
            except ValueError:
                errors[CONF_AUTH_RESPONSE] = "invalid_callback"
            else:
                session = aiohttp_client.async_get_clientsession(self.hass)
                client = AeraApiClient(session=session, region=REGION_US)
                try:
                    tokens = await client.async_sign_in_google(code)
                    return await self._async_finish_auth(
                        client=client,
                        tokens=tokens,
                        auth_data={
                            CONF_AUTH_TYPE: AUTH_TYPE_GOOGLE,
                            CONF_REGION: REGION_US,
                        },
                        fallback_label="Google",
                    )
                except AeraAuthError:
                    errors["base"] = "invalid_auth"
                except AeraConnectionError:
                    errors["base"] = "cannot_connect"
                except AeraApiError:
                    errors["base"] = "unknown"
                except Exception:
                    _LOGGER.exception("Unexpected error during Aera Google sign-in")
                    errors["base"] = "unknown"

        return self.async_show_form(
            step_id="google_auth",
            data_schema=vol.Schema({vol.Required(CONF_AUTH_RESPONSE): str}),
            description_placeholders={"auth_url": build_google_auth_url()},
            errors=errors,
        )

    async def async_step_refresh_token(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Authenticate directly with an Ayla refresh token."""
        errors: dict[str, str] = {}

        if user_input is not None:
            refresh_token = str(user_input[CONF_REFRESH_TOKEN]).strip()

            session = aiohttp_client.async_get_clientsession(self.hass)
            client = AeraApiClient(session=session, region=REGION_US)

            try:
                tokens = await client.async_refresh_tokens(refresh_token)
                return await self._async_finish_auth(
                    client=client,
                    tokens=tokens,
                    auth_data={
                        CONF_AUTH_TYPE: AUTH_TYPE_REFRESH_TOKEN,
                        CONF_REGION: REGION_US,
                    },
                    fallback_label="Token",
                )
            except AeraAuthError:
                errors["base"] = "invalid_auth"
            except AeraConnectionError:
                errors["base"] = "cannot_connect"
            except AeraApiError:
                errors["base"] = "unknown"
            except Exception:
                _LOGGER.exception("Unexpected error during Aera refresh token sign-in")
                errors["base"] = "unknown"

        return self.async_show_form(
            step_id="refresh_token",
            data_schema=vol.Schema({vol.Required(CONF_REFRESH_TOKEN): _PASSWORD_SELECTOR}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return AeraOptionsFlow()


class AeraOptionsFlow(OptionsFlow):
    """Handle options for the Aera integration."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage polling interval option."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current_interval = int(
            self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=current_interval,
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    )
                }
            ),
        )
