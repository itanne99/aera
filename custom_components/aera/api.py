"""Async Ayla Networks cloud API client for Aera diffusers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import inspect
import json
import logging
import math
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse
import uuid

import aiohttp

from .const import (
    APPLE_AUTH_URL,
    APPLE_CALLBACK_PATH,
    APPLE_SERVICE_ID,
    AYLA_ADS_URLS,
    AYLA_USER_URLS,
    DEFAULT_AYLA_APP_ID,
    DEFAULT_AYLA_APP_SECRET,
    DEVICE_METADATA_DATUM_KEY,
    GOOGLE_AUTH_URL,
    GOOGLE_OAUTH_CLIENT_ID,
    GOOGLE_OAUTH_REDIRECT_URI,
    INTENSITY_MAX_FULL,
    INTENSITY_MAX_MINI,
    MODEL_DISPLAY_NAMES,
    PROP_CARTRIDGE_PRESENT,
    PROP_CARTRIDGE_USAGE,
    PROP_DEVICE_FW_VERSION,
    PROP_ERROR_CONDITION,
    PROP_FRAGRANCE_NAME,
    PROP_INTENSITY_STATE,
    PROP_INTERRUPT_SCHEDULE,
    PROP_POWER_STATE,
    PROP_PUMP_LIFE_TIME,
    PROP_SESSION_STATE,
    PROP_SESSION_TIME_LEFT,
    PROVIDER_APPLE,
    PROVIDER_GOOGLE,
    REGION_US,
    ROOM_METADATA_CACHE_TTL,
    ROOM_METADATA_ERROR_RETRY_TTL,
    SESSION_CAPABLE_MODELS,
    WRITE_PROP_INTENSITY_MANUAL,
    WRITE_PROP_POWER_STATE,
    WRITE_PROP_SESSION_LENGTH,
)

_LOGGER = logging.getLogger(__name__)

_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10)
_TOKEN_REFRESH_BUFFER_SECONDS = 60
_TRANSIENT_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})


class AeraApiError(Exception):
    """Base error for Aera API failures."""


class AeraAuthError(AeraApiError):
    """Authentication or token error."""


class AeraConnectionError(AeraApiError):
    """Network or connectivity error."""


@dataclass(slots=True)
class AeraTokens:
    """Ayla OAuth/session tokens."""

    access_token: str
    refresh_token: str
    expires_at: float


def build_apple_auth_url(
    region: str = REGION_US, state: str | None = None
) -> str:
    """Build the Apple OAuth authorization URL used by Aera."""
    user_url = AYLA_USER_URLS.get(region.lower(), AYLA_USER_URLS[REGION_US])
    params = urlencode(
        {
            "response_type": "code id_token",
            "response_mode": "form_post",
            "client_id": APPLE_SERVICE_ID,
            "scope": "name email",
            "state": state or uuid.uuid4().hex,
            "redirect_uri": f"{user_url}{APPLE_CALLBACK_PATH}",
        }
    )
    return f"{APPLE_AUTH_URL}?{params}"


def build_google_auth_url(state: str | None = None) -> str:
    """Build the Google OAuth authorization URL used by Aera."""
    params = urlencode(
        {
            "client_id": GOOGLE_OAUTH_CLIENT_ID,
            "redirect_uri": GOOGLE_OAUTH_REDIRECT_URI,
            "response_type": "code",
            "scope": "openid email profile",
            "access_type": "offline",
            "prompt": "consent",
            "state": state or uuid.uuid4().hex,
        }
    )
    return f"{GOOGLE_AUTH_URL}?{params}"


def extract_oauth_callback(raw_input: str) -> tuple[str, str | None, str | None]:
    """Extract (code, first_name, last_name) from a callback URL or bare code."""
    text = raw_input.strip()
    if not text:
        raise ValueError("Authorization response cannot be empty")

    if "://" not in text and "?" not in text and "&" not in text and "=" not in text:
        return text, None, None

    parsed = urlparse(text)
    query_str = parsed.query or (text.lstrip("?") if "=" in text and not parsed.scheme else "")
    params = parse_qs(query_str)
    if not params and parsed.fragment:
        params = parse_qs(parsed.fragment)

    if params.get("error"):
        raise ValueError(f"OAuth sign-in returned error: {params['error'][0]}")

    success_vals = params.get("success")
    if success_vals and success_vals[0].strip().lower() == "false":
        raise ValueError("Sign-in did not succeed")

    code_vals = params.get("code")
    code = code_vals[0].strip() if code_vals and code_vals[0].strip() else ""
    if not code:
        raise ValueError("No authorization code found in callback URL")

    first_name: str | None = None
    last_name: str | None = None
    user_vals = params.get("user")
    if user_vals and user_vals[0].strip():
        try:
            user_obj = json.loads(user_vals[0])
            if isinstance(user_obj, dict):
                name_obj = user_obj.get("name")
                if isinstance(name_obj, dict):
                    fn = str(name_obj.get("firstName") or "").strip()
                    ln = str(name_obj.get("lastName") or "").strip()
                    first_name = fn or None
                    last_name = ln or None
        except json.JSONDecodeError:
            pass

    return code, first_name, last_name


def _parse_bool(value: Any) -> bool | None:
    """Parse Ayla boolean/int/string values cleanly."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
    return None


def _parse_int(value: Any) -> int | None:
    """Parse an integer property value if possible."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            return int(float(stripped))
        except ValueError:
            return None
    return None


def intensity_to_percentage(level: int, max_intensity: int) -> int:
    """Convert a 1..max_intensity level into a 0..100 percentage."""
    if max_intensity <= 0 or level <= 0:
        return 0
    clamped = min(level, max_intensity)
    return int(round((clamped * 100) / max_intensity))


def percentage_to_intensity(percentage: int, max_intensity: int) -> int:
    """Convert a 0..100 percentage into a 0..max_intensity level."""
    if max_intensity <= 0 or percentage <= 0:
        return 0
    level = math.ceil((percentage * max_intensity) / 100)
    return max(1, min(max_intensity, level))


@dataclass(slots=True)
class AeraDeviceState:
    """Normalized state for an Aera diffuser."""

    dsn: str
    name: str
    oem_model: str
    model_display: str
    sw_version: str | None
    lan_ip: str | None
    mac: str | None
    online: bool
    room_name: str | None = None
    properties: dict[str, Any] = field(default_factory=dict)

    @property
    def is_mini(self) -> bool:
        """Return True when the device is an Aera Mini."""
        return "mini" in self.oem_model.lower()

    @property
    def max_intensity(self) -> int:
        """Return maximum intensity step count for this model."""
        return INTENSITY_MAX_MINI if self.is_mini else INTENSITY_MAX_FULL

    @property
    def has_session_feature(self) -> bool:
        """Return True if the model or reported properties support timed sessions."""
        if self.oem_model.lower() in SESSION_CAPABLE_MODELS:
            return True
        return any(
            prop in self.properties
            for prop in (
                WRITE_PROP_SESSION_LENGTH,
                PROP_SESSION_STATE,
                PROP_SESSION_TIME_LEFT,
            )
        )

    @property
    def is_on(self) -> bool:
        """Return True if the diffuser power state is on."""
        parsed = _parse_bool(self.properties.get(PROP_POWER_STATE))
        return bool(parsed)

    @property
    def intensity(self) -> int:
        """Return current intensity level clamped to 0..max_intensity."""
        val = _parse_int(self.properties.get(PROP_INTENSITY_STATE))
        if val is None:
            return 0
        return max(0, min(self.max_intensity, val))

    @property
    def fragrance_name(self) -> str | None:
        """Return the active fragrance identifier/name if present."""
        raw = self.properties.get(PROP_FRAGRANCE_NAME)
        if raw is None:
            return None
        text = str(raw).strip()
        return text if text else None

    @property
    def cartridge_present(self) -> bool | None:
        """Return cartridge presence (direct boolean or inferred from fragrance_name)."""
        if PROP_CARTRIDGE_PRESENT in self.properties:
            parsed = _parse_bool(self.properties.get(PROP_CARTRIDGE_PRESENT))
            if parsed is not None:
                return parsed
        if PROP_FRAGRANCE_NAME in self.properties:
            name = self.fragrance_name
            if name is None:
                return False
            return name.lower() not in {"none", "unknown", "empty"}
        return None

    @property
    def cartridge_usage(self) -> int | None:
        """Return raw cartridge_usage percentage if reported."""
        return _parse_int(self.properties.get(PROP_CARTRIDGE_USAGE))

    @property
    def fragrance_remaining(self) -> int | None:
        """Return remaining fragrance percentage (100 - cartridge_usage) when valid."""
        if self.cartridge_present is False:
            return None
        usage = self.cartridge_usage
        if usage is None or usage < 0 or usage > 100:
            return None
        return max(0, min(100, 100 - usage))

    @property
    def session_active(self) -> bool:
        """Return True if a timed session is active."""
        return bool(_parse_bool(self.properties.get(PROP_SESSION_STATE)))

    @property
    def session_time_left(self) -> int | None:
        """Return remaining session time in minutes if available."""
        return _parse_int(self.properties.get(PROP_SESSION_TIME_LEFT))

    @property
    def error_condition(self) -> int | str | None:
        """Return device error condition value if reported."""
        if PROP_ERROR_CONDITION not in self.properties:
            return None
        val = self.properties.get(PROP_ERROR_CONDITION)
        if val is None:
            return None
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return int(val)
        text = str(val).strip()
        return text if text else None

    @property
    def pump_life_time(self) -> int | None:
        """Return cumulative pump lifetime if reported."""
        return _parse_int(self.properties.get(PROP_PUMP_LIFE_TIME))

    @property
    def interrupt_schedule(self) -> bool | None:
        """Return whether a schedule is currently overridden/interrupted."""
        if PROP_INTERRUPT_SCHEDULE not in self.properties:
            return None
        return _parse_bool(self.properties.get(PROP_INTERRUPT_SCHEDULE))


@dataclass(slots=True)
class AeraState:
    """Snapshot of all Aera devices on the account."""

    devices: dict[str, AeraDeviceState] = field(default_factory=dict)


TokenCallback = Callable[[AeraTokens], Awaitable[None] | None]


class AeraApiClient:
    """Async REST client for Aera devices on the Ayla Networks cloud."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        region: str = REGION_US,
        email: str | None = None,
        password: str | None = None,
        app_id: str | None = None,
        app_secret: str | None = None,
        access_token: str | None = None,
        refresh_token: str | None = None,
        expires_at: float = 0.0,
        on_token_update: TokenCallback | None = None,
        retry_delays: tuple[float, ...] = (1.0, 2.0),
    ) -> None:
        """Initialize the Aera API client."""
        self._session = session
        normalized_region = region.lower() if region else REGION_US
        if normalized_region not in AYLA_USER_URLS:
            normalized_region = REGION_US
        self._region = normalized_region
        self._user_url = AYLA_USER_URLS[normalized_region]
        self._ads_url = AYLA_ADS_URLS[normalized_region]

        self._email = email
        self._password = password
        self._app_id = app_id or DEFAULT_AYLA_APP_ID
        self._app_secret = app_secret or DEFAULT_AYLA_APP_SECRET
        self._access_token = access_token or ""
        self._refresh_token = refresh_token or ""
        self._expires_at = float(expires_at or 0.0)
        self._on_token_update = on_token_update
        self._retry_delays = retry_delays
        self._auth_lock = asyncio.Lock()
        self._room_cache: dict[str, str] = {}
        self._room_cache_expires_at: float = 0.0

    @property
    def tokens(self) -> AeraTokens:
        """Return current stored tokens."""
        return AeraTokens(
            access_token=self._access_token,
            refresh_token=self._refresh_token,
            expires_at=self._expires_at,
        )

    def set_token_update_callback(self, callback: TokenCallback | None) -> None:
        """Register or clear callback invoked whenever tokens are updated."""
        self._on_token_update = callback

    async def _notify_token_update(self) -> None:
        if self._on_token_update is None:
            return
        result = self._on_token_update(self.tokens)
        if inspect.isawaitable(result):
            await result

    def _apply_token_payload(
        self, data: Any, *, fallback_refresh_token: str | None = None
    ) -> AeraTokens:
        if not isinstance(data, dict):
            raise AeraAuthError("Unexpected token response format from Ayla")

        access_token = str(data.get("access_token") or "").strip()
        refresh_token = str(
            data.get("refresh_token") or fallback_refresh_token or self._refresh_token or ""
        ).strip()
        if not access_token:
            raise AeraAuthError("Ayla response did not include an access_token")

        expires_in_raw = data.get("expires_in", 86400)
        try:
            expires_in = float(expires_in_raw)
        except (TypeError, ValueError):
            expires_in = 86400.0
        expires_at = time.time() + max(0.0, expires_in)

        self._access_token = access_token
        self._refresh_token = refresh_token
        self._expires_at = expires_at
        return self.tokens

    async def _request_json(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
    ) -> tuple[int, Any]:
        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        if json_body is not None:
            req_headers.setdefault("Content-Type", "application/json")

        attempts = len(self._retry_delays) + 1
        for attempt in range(attempts):
            try:
                async with self._session.request(
                    method,
                    url,
                    headers=req_headers,
                    json=json_body,
                    timeout=_REQUEST_TIMEOUT,
                ) as resp:
                    text = await resp.text()
                    parsed: Any = None
                    if text:
                        try:
                            parsed = json.loads(text)
                        except json.JSONDecodeError:
                            parsed = text
                    if (
                        resp.status in _TRANSIENT_HTTP_STATUSES
                        and attempt < len(self._retry_delays)
                    ):
                        delay = self._retry_delays[attempt]
                        _LOGGER.debug(
                            "Transient HTTP %s from %s; retrying in %.1fs",
                            resp.status,
                            url,
                            delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    return resp.status, parsed
            except (aiohttp.ClientError, TimeoutError) as err:
                detail = str(err) or type(err).__name__
                if attempt < len(self._retry_delays):
                    delay = self._retry_delays[attempt]
                    _LOGGER.debug(
                        "Network error calling %s (%s); retrying in %.1fs",
                        url,
                        detail,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                raise AeraConnectionError(
                    f"Network error calling {url}: {detail}"
                ) from err
        raise AeraConnectionError(f"Network error calling {url}")

    @staticmethod
    def _extract_error_message(payload: Any, fallback: str) -> str:
        if isinstance(payload, dict):
            for key in ("error", "message", "errors"):
                val = payload.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
                if isinstance(val, list) and val:
                    return str(val[0])
                if isinstance(val, dict) and val:
                    return str(val)
        if isinstance(payload, str) and payload.strip():
            return payload.strip()
        return fallback

    async def async_sign_in_password(
        self,
        email: str,
        password: str,
        app_id: str | None = None,
        app_secret: str | None = None,
    ) -> AeraTokens:
        """Sign in using email, password, and Ayla application credentials."""
        resolved_app_id = app_id or self._app_id or DEFAULT_AYLA_APP_ID
        resolved_app_secret = app_secret or self._app_secret or DEFAULT_AYLA_APP_SECRET
        self._email = email
        self._password = password
        self._app_id = resolved_app_id
        self._app_secret = resolved_app_secret

        status, payload = await self._request_json(
            "POST",
            f"{self._user_url}/users/sign_in.json",
            json_body={
                "user": {
                    "email": email,
                    "password": password,
                    "application": {
                        "app_id": resolved_app_id,
                        "app_secret": resolved_app_secret,
                    },
                }
            },
        )
        if status in (401, 403, 404, 422):
            raise AeraAuthError(
                self._extract_error_message(payload, f"Authentication failed ({status})")
            )
        if status < 200 or status >= 300:
            raise AeraApiError(
                self._extract_error_message(payload, f"Sign-in failed ({status})")
            )

        tokens = self._apply_token_payload(payload)
        await self._notify_token_update()
        return tokens

    async def async_sign_in_apple(
        self,
        code: str,
        *,
        first_name: str | None = None,
        last_name: str | None = None,
        app_id: str | None = None,
    ) -> AeraTokens:
        """Exchange an Apple OAuth authorization code for Ayla tokens."""
        resolved_app_id = app_id or self._app_id or DEFAULT_AYLA_APP_ID
        self._app_id = resolved_app_id

        body: dict[str, str] = {
            "code": code,
            "provider": PROVIDER_APPLE,
            "app_id": resolved_app_id,
            "redirect_url": f"{self._user_url}{APPLE_CALLBACK_PATH}",
            "service_id": "true",
        }
        if first_name:
            body["first_name"] = first_name
        if last_name:
            body["last_name"] = last_name

        status, payload = await self._request_json(
            "POST",
            f"{self._user_url}/users/provider_auth.json",
            json_body=body,
        )
        if status in (401, 403, 404, 422):
            raise AeraAuthError(
                self._extract_error_message(payload, f"Apple sign-in failed ({status})")
            )
        if status < 200 or status >= 300:
            raise AeraApiError(
                self._extract_error_message(payload, f"Apple sign-in failed ({status})")
            )

        tokens = self._apply_token_payload(payload)
        await self._notify_token_update()
        return tokens

    async def async_sign_in_google(
        self,
        code: str,
        *,
        app_id: str | None = None,
        app_secret: str | None = None,
    ) -> AeraTokens:
        """Exchange a Google OAuth server auth code for Ayla tokens."""
        resolved_app_id = app_id or self._app_id or DEFAULT_AYLA_APP_ID
        resolved_app_secret = app_secret or self._app_secret or DEFAULT_AYLA_APP_SECRET
        self._app_id = resolved_app_id
        self._app_secret = resolved_app_secret

        status, payload = await self._request_json(
            "POST",
            f"{self._user_url}/users/provider_auth.json",
            json_body={
                "code": code,
                "provider": PROVIDER_GOOGLE,
                "app_id": resolved_app_id,
                "app_secret": resolved_app_secret,
            },
        )
        if status in (401, 403, 404, 422):
            raise AeraAuthError(
                self._extract_error_message(payload, f"Google sign-in failed ({status})")
            )
        if status < 200 or status >= 300:
            raise AeraApiError(
                self._extract_error_message(payload, f"Google sign-in failed ({status})")
            )

        tokens = self._apply_token_payload(payload)
        await self._notify_token_update()
        return tokens

    async def async_refresh_tokens(self, refresh_token: str | None = None) -> AeraTokens:
        """Refresh the access token using a refresh token."""
        token_to_use = (refresh_token or self._refresh_token).strip()
        if not token_to_use:
            raise AeraAuthError("No refresh token available")

        status, payload = await self._request_json(
            "POST",
            f"{self._user_url}/users/refresh_token.json",
            json_body={"user": {"refresh_token": token_to_use}},
        )
        if status in (401, 403, 404, 422):
            raise AeraAuthError(
                self._extract_error_message(payload, f"Token refresh failed ({status})")
            )
        if status < 200 or status >= 300:
            raise AeraApiError(
                self._extract_error_message(payload, f"Token refresh failed ({status})")
            )

        tokens = self._apply_token_payload(payload, fallback_refresh_token=token_to_use)
        await self._notify_token_update()
        return tokens

    async def _async_reauthenticate(self, *, force: bool = False) -> None:
        async with self._auth_lock:
            now = time.time()
            if (
                not force
                and self._access_token
                and (self._expires_at == 0.0 or now < self._expires_at - _TOKEN_REFRESH_BUFFER_SECONDS)
            ):
                return

            if self._refresh_token:
                try:
                    await self.async_refresh_tokens(self._refresh_token)
                    return
                except AeraAuthError:
                    if not (self._email and self._password and self._app_id and self._app_secret):
                        raise

            if self._email and self._password and self._app_id and self._app_secret:
                await self.async_sign_in_password(
                    self._email,
                    self._password,
                    self._app_id,
                    self._app_secret,
                )
                return

            raise AeraAuthError("Access token expired and no valid refresh/login credentials remain")

    async def _ensure_access_token(self) -> None:
        now = time.time()
        needs_refresh = (
            not self._access_token
            or (self._expires_at > 0.0 and now >= self._expires_at - _TOKEN_REFRESH_BUFFER_SECONDS)
        )
        if needs_refresh:
            await self._async_reauthenticate(force=False)

    async def _async_authed_request(
        self,
        method: str,
        url: str,
        *,
        json_body: Any = None,
        retry_on_401: bool = True,
        allow_404: bool = False,
    ) -> Any:
        await self._ensure_access_token()

        status, payload = await self._request_json(
            method,
            url,
            headers={"Authorization": f"auth_token {self._access_token}"},
            json_body=json_body,
        )

        if status == 401 and retry_on_401:
            await self._async_reauthenticate(force=True)
            status, payload = await self._request_json(
                method,
                url,
                headers={"Authorization": f"auth_token {self._access_token}"},
                json_body=json_body,
            )

        if status == 404 and allow_404:
            return None
        if status in (401, 403):
            raise AeraAuthError(
                self._extract_error_message(payload, f"Unauthorized ({status})")
            )
        if status < 200 or status >= 300:
            raise AeraApiError(
                self._extract_error_message(payload, f"Ayla API error ({status})")
            )
        return payload

    async def async_get_user_profile(self) -> dict[str, Any]:
        """Fetch the authenticated user's Ayla profile."""
        payload = await self._async_authed_request(
            "GET", f"{self._user_url}/users/get_user_profile.json"
        )
        if isinstance(payload, dict):
            return payload
        return {}

    async def async_get_room_metadata(self, *, force: bool = False) -> dict[str, str]:
        """Best-effort cached lookup of room names stored in Ayla user datums."""
        now = time.monotonic()
        if not force and now < self._room_cache_expires_at:
            return dict(self._room_cache)

        try:
            payload = await self._async_authed_request(
                "GET",
                f"{self._user_url}/api/v1/users/data/{DEVICE_METADATA_DATUM_KEY}.json",
                allow_404=True,
            )
        except AeraAuthError:
            raise
        except AeraApiError as err:
            _LOGGER.debug("Skipping optional user datum metadata lookup: %s", err)
            self._room_cache_expires_at = now + ROOM_METADATA_ERROR_RETRY_TTL
            return dict(self._room_cache)

        rooms: dict[str, str] = {}
        entries = payload if isinstance(payload, list) else ([payload] if isinstance(payload, dict) else [])
        for entry in entries:
            datum = (
                entry.get("datum")
                if isinstance(entry, dict) and "datum" in entry
                else entry
            )
            if not isinstance(datum, dict):
                continue
            raw_val = datum.get("value")
            if isinstance(raw_val, str):
                try:
                    raw_val = json.loads(raw_val)
                except json.JSONDecodeError:
                    continue
            items = raw_val if isinstance(raw_val, list) else [raw_val]
            for item in items:
                if not isinstance(item, dict):
                    continue
                dsn = str(item.get("dsn") or "").strip()
                room = str(
                    item.get("roomName") or item.get("room_name") or ""
                ).strip()
                if dsn and room and room.lower() != "unknown room":
                    rooms[dsn] = room

        self._room_cache = rooms
        self._room_cache_expires_at = time.monotonic() + ROOM_METADATA_CACHE_TTL
        return dict(rooms)

    async def async_get_devices(self) -> list[dict[str, Any]]:
        """Fetch all Ayla devices registered to the account."""
        payload = await self._async_authed_request(
            "GET", f"{self._ads_url}/apiv1/devices.json"
        )
        if not isinstance(payload, list):
            return []
        devices: list[dict[str, Any]] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            dev = item.get("device") if isinstance(item.get("device"), dict) else item
            if isinstance(dev, dict) and dev.get("dsn"):
                devices.append(dev)
        return devices

    async def async_get_device_properties(self, dsn: str) -> dict[str, Any]:
        """Fetch all current Ayla properties for a specific device DSN."""
        payload = await self._async_authed_request(
            "GET", f"{self._ads_url}/apiv1/dsns/{dsn}/properties.json"
        )
        props: dict[str, Any] = {}
        if not isinstance(payload, list):
            return props
        for item in payload:
            if not isinstance(item, dict):
                continue
            prop = item.get("property") if isinstance(item.get("property"), dict) else item
            if not isinstance(prop, dict):
                continue
            name = prop.get("name")
            if isinstance(name, str) and name:
                props[name] = prop.get("value")
        return props

    async def async_fetch_state(self) -> AeraState:
        """Fetch all devices, optional room metadata, and per-device properties."""
        devices_raw, room_map = await asyncio.gather(
            self.async_get_devices(),
            self.async_get_room_metadata(),
        )

        prop_results = await asyncio.gather(
            *(self.async_get_device_properties(str(dev["dsn"])) for dev in devices_raw),
            return_exceptions=True,
        )

        if prop_results:
            for prop_result in prop_results:
                if isinstance(prop_result, AeraAuthError):
                    raise prop_result
            if all(isinstance(prop_result, Exception) for prop_result in prop_results):
                raise prop_results[0]

        devices: dict[str, AeraDeviceState] = {}
        for dev, prop_result in zip(devices_raw, prop_results, strict=True):
            dsn = str(dev["dsn"])
            if isinstance(prop_result, Exception):
                _LOGGER.warning("Failed to fetch properties for %s: %s", dsn, prop_result)
                properties: dict[str, Any] = {}
            else:
                properties = prop_result

            oem_model = str(dev.get("oem_model") or dev.get("model") or "").strip()
            model_display = MODEL_DISPLAY_NAMES.get(
                oem_model.lower(), oem_model or "Aera Diffuser"
            )
            product_name = str(dev.get("product_name") or "").strip()
            friendly_product = (
                product_name
                if product_name and product_name.casefold() != dsn.casefold()
                else ""
            )
            room_name = room_map.get(dsn)
            name = friendly_product or room_name or f"{model_display} ({dsn[-4:]})"

            conn_status = str(dev.get("connection_status") or "").strip().lower()
            online = conn_status == "online"

            fw_prop = properties.get(PROP_DEVICE_FW_VERSION)
            fw_clean = str(fw_prop).strip() if fw_prop is not None else ""
            sw_version = fw_clean or dev.get("sw_version")
            lan_ip = dev.get("lan_ip")
            mac = dev.get("mac")

            devices[dsn] = AeraDeviceState(
                dsn=dsn,
                name=name,
                oem_model=oem_model,
                model_display=model_display,
                sw_version=str(sw_version) if sw_version else None,
                lan_ip=str(lan_ip) if lan_ip else None,
                mac=str(mac) if mac else None,
                online=online,
                room_name=room_name,
                properties=properties,
            )

        return AeraState(devices=devices)

    async def async_set_property(self, dsn: str, prop_name: str, value: Any) -> None:
        """Create a datapoint on a device property."""
        await self._async_authed_request(
            "POST",
            f"{self._ads_url}/apiv1/dsns/{dsn}/properties/{prop_name}/datapoints.json",
            json_body={"datapoint": {"value": value}},
        )

    async def async_set_power(self, dsn: str, turn_on: bool) -> None:
        """Turn an Aera diffuser on or off."""
        await self.async_set_property(dsn, WRITE_PROP_POWER_STATE, 1 if turn_on else 0)

    async def async_set_intensity(
        self, dsn: str, level: int, max_intensity: int = INTENSITY_MAX_FULL
    ) -> None:
        """Set manual fragrance intensity level."""
        if level < 1 or level > max_intensity:
            raise ValueError(
                f"Intensity level {level} out of valid range 1..{max_intensity}"
            )
        await self.async_set_property(dsn, WRITE_PROP_INTENSITY_MANUAL, int(level))

    async def async_set_session_length(self, dsn: str, minutes: int) -> None:
        """Set timed session duration in minutes (0 disables)."""
        if minutes < 0:
            raise ValueError(f"Session length must be non-negative, got {minutes}")
        await self.async_set_property(dsn, WRITE_PROP_SESSION_LENGTH, int(minutes))
