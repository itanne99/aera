"""Unit tests for the Aera custom integration."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import time
import types
import unittest
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "custom_components" / "aera"


def _load_submodule(name: str):
    """Load const/api submodules without requiring full Home Assistant installed."""
    if "custom_components" not in sys.modules:
        cc = types.ModuleType("custom_components")
        cc.__path__ = [str(ROOT / "custom_components")]
        sys.modules["custom_components"] = cc
    if "custom_components.aera" not in sys.modules:
        pkg = types.ModuleType("custom_components.aera")
        pkg.__path__ = [str(PKG_DIR)]
        sys.modules["custom_components.aera"] = pkg
    full_name = f"custom_components.aera.{name}"
    if full_name in sys.modules:
        return sys.modules[full_name]
    spec = importlib.util.spec_from_file_location(full_name, PKG_DIR / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load_submodule("const")
api = _load_submodule("api")


class _FakeResponse:
    def __init__(self, status: int, body: object) -> None:
        self.status = status
        self._text = body if isinstance(body, str) else json.dumps(body)

    async def text(self) -> str:
        return self._text

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakeSession:
    def __init__(self, responder) -> None:
        self._responder = responder
        self.calls: list[dict] = []

    def request(self, method: str, url: str, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return self._responder(method, url, **kwargs)


class TestAeraApiAndModels(unittest.IsolatedAsyncioTestCase):
    """Test Aera API client, auth flows, token refresh, and model mapping."""

    async def test_password_sign_in_uses_default_app_creds(self) -> None:
        persisted: list[api.AeraTokens] = []

        def responder(method, url, **kwargs):
            if url.endswith("/users/sign_in.json"):
                body = kwargs["json"]
                self.assertEqual(body["user"]["email"], "user@example.com")
                self.assertEqual(
                    body["user"]["application"]["app_id"], const.DEFAULT_AYLA_APP_ID
                )
                self.assertEqual(
                    body["user"]["application"]["app_secret"],
                    const.DEFAULT_AYLA_APP_SECRET,
                )
                return _FakeResponse(
                    200,
                    {
                        "access_token": "acc-1",
                        "refresh_token": "ref-1",
                        "expires_in": 3600,
                    },
                )
            raise AssertionError(f"Unexpected call {method} {url}")

        session = _FakeSession(responder)
        client = api.AeraApiClient(
            session,
            on_token_update=lambda tokens: persisted.append(tokens),
        )
        tokens = await client.async_sign_in_password("user@example.com", "secret-pw")
        self.assertEqual(tokens.access_token, "acc-1")
        self.assertEqual(tokens.refresh_token, "ref-1")
        self.assertEqual(len(persisted), 1)
        self.assertEqual(persisted[0].access_token, "acc-1")

    def test_oauth_url_builders_and_callback_parser(self) -> None:
        apple_url = api.build_apple_auth_url(state="st1")
        apple_parsed = urlparse(apple_url)
        apple_qs = parse_qs(apple_parsed.query)
        self.assertEqual(apple_qs["client_id"], [const.APPLE_SERVICE_ID])
        self.assertEqual(
            apple_qs["redirect_uri"],
            ["https://user-field.aylanetworks.com/users/apple_callback"],
        )
        self.assertEqual(apple_qs["state"], ["st1"])

        google_url = api.build_google_auth_url(state="st2")
        google_qs = parse_qs(urlparse(google_url).query)
        self.assertEqual(google_qs["client_id"], [const.GOOGLE_OAUTH_CLIENT_ID])
        self.assertEqual(google_qs["redirect_uri"], [const.GOOGLE_OAUTH_REDIRECT_URI])
        self.assertEqual(google_qs["state"], ["st2"])

        code, fn, ln = api.extract_oauth_callback(
            'https://user-field.aylanetworks.com/users/apple_callback?success=true&code=abc123&user={"name":{"firstName":"Ada","lastName":"Lovelace"}}'
        )
        self.assertEqual((code, fn, ln), ("abc123", "Ada", "Lovelace"))

        code_g, fn_g, ln_g = api.extract_oauth_callback(
            "http://localhost:9000/?code=4%2F0AfJohX&scope=email"
        )
        self.assertEqual((code_g, fn_g, ln_g), ("4/0AfJohX", None, None))

        code_raw, fn_r, ln_r = api.extract_oauth_callback("plain-auth-code")
        self.assertEqual((code_raw, fn_r, ln_r), ("plain-auth-code", None, None))

        with self.assertRaises(ValueError):
            api.extract_oauth_callback("")
        with self.assertRaises(ValueError):
            api.extract_oauth_callback("http://localhost:9000/?error=access_denied")
        with self.assertRaises(ValueError):
            api.extract_oauth_callback(
                "https://user-field.aylanetworks.com/users/apple_callback?success=false"
            )

    async def test_apple_google_and_refresh_sign_in(self) -> None:
        calls: list[dict] = []

        def responder(method, url, **kwargs):
            calls.append({"url": url, "json": kwargs.get("json")})
            if url.endswith("/users/provider_auth.json"):
                body = kwargs["json"]
                if body["provider"] == const.PROVIDER_APPLE:
                    self.assertEqual(body["code"], "apple-code")
                    self.assertEqual(body["app_id"], const.DEFAULT_AYLA_APP_ID)
                    self.assertEqual(
                        body["redirect_url"],
                        "https://user-field.aylanetworks.com/users/apple_callback",
                    )
                    self.assertEqual(body["service_id"], "true")
                    self.assertEqual(body["first_name"], "Ada")
                    self.assertEqual(body["last_name"], "Lovelace")
                    return _FakeResponse(
                        200,
                        {"access_token": "acc-apple", "refresh_token": "ref-apple", "expires_in": 3600},
                    )
                if body["provider"] == const.PROVIDER_GOOGLE:
                    self.assertEqual(body["code"], "google-code")
                    self.assertEqual(body["app_id"], const.DEFAULT_AYLA_APP_ID)
                    self.assertEqual(body["app_secret"], const.DEFAULT_AYLA_APP_SECRET)
                    return _FakeResponse(
                        200,
                        {"access_token": "acc-google", "refresh_token": "ref-google", "expires_in": 3600},
                    )
            if url.endswith("/users/refresh_token.json"):
                self.assertEqual(kwargs["json"]["user"]["refresh_token"], "ref-manual")
                return _FakeResponse(
                    200,
                    {"access_token": "acc-ref", "refresh_token": "ref-new", "expires_in": 7200},
                )
            raise AssertionError(f"Unexpected call {method} {url}")

        session = _FakeSession(responder)
        client = api.AeraApiClient(session)

        t1 = await client.async_sign_in_apple(
            "apple-code", first_name="Ada", last_name="Lovelace"
        )
        self.assertEqual(t1.access_token, "acc-apple")

        t2 = await client.async_sign_in_google("google-code")
        self.assertEqual(t2.access_token, "acc-google")

        t3 = await client.async_refresh_tokens("ref-manual")
        self.assertEqual(t3.access_token, "acc-ref")
        self.assertEqual(t3.refresh_token, "ref-new")

    async def test_401_refresh_and_password_fallback(self) -> None:
        state = {"stage": 0}
        persisted: list[str] = []

        def responder(method, url, **kwargs):
            if url.endswith("/apiv1/devices.json"):
                auth = kwargs["headers"]["Authorization"]
                if auth == "auth_token expired-acc":
                    return _FakeResponse(401, {"error": "expired"})
                if auth == "auth_token fresh-acc":
                    return _FakeResponse(200, [])
                if auth == "auth_token relogin-acc":
                    return _FakeResponse(200, [])
            if url.endswith("/users/refresh_token.json"):
                if state["stage"] == 0:
                    state["stage"] = 1
                    return _FakeResponse(
                        200,
                        {"access_token": "fresh-acc", "refresh_token": "ref-2", "expires_in": 3600},
                    )
                return _FakeResponse(401, {"error": "refresh expired"})
            if url.endswith("/users/sign_in.json"):
                return _FakeResponse(
                    200,
                    {"access_token": "relogin-acc", "refresh_token": "ref-3", "expires_in": 3600},
                )
            raise AssertionError(f"Unexpected call {method} {url}")

        async def on_update(tokens: api.AeraTokens) -> None:
            persisted.append(tokens.access_token)

        session = _FakeSession(responder)
        client = api.AeraApiClient(
            session,
            email="user@example.com",
            password="pw",
            access_token="expired-acc",
            refresh_token="ref-1",
            expires_at=time.time() + 3600,
            on_token_update=on_update,
        )

        # First call: 401 -> refresh_token -> retry succeeds
        devices = await client.async_get_devices()
        self.assertEqual(devices, [])
        self.assertEqual(persisted[-1], "fresh-acc")

        # Simulate expired token where refresh fails -> password fallback
        client._access_token = "expired-acc"
        devices2 = await client.async_get_devices()
        self.assertEqual(devices2, [])
        self.assertEqual(persisted[-1], "relogin-acc")

    async def test_fetch_state_all_models_and_unknown_model(self) -> None:
        devices_payload = [
            {
                "device": {
                    "dsn": "AC000W0001",
                    "oem_model": "aera1",
                    "product_name": "Living Room",
                    "sw_version": "1.2.3",
                    "lan_ip": "192.168.1.20",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "connection_status": "Online",
                }
            },
            {
                "device": {
                    "dsn": "AC000W0002",
                    "oem_model": "aera3",
                    "product_name": "",
                    "sw_version": "2.0.1",
                    "connection_status": "Online",
                }
            },
            {
                "device": {
                    "dsn": "AC000W0003",
                    "oem_model": "aeraMini",
                    "product_name": "Bath",
                    "sw_version": "aeraMini 0_05",
                    "connection_status": "Offline",
                }
            },
            {
                "device": {
                    "dsn": "AC000W0004",
                    "oem_model": "aera4",
                    "product_name": "Future Unit",
                    "connection_status": "Online",
                }
            },
        ]
        props_by_dsn = {
            "AC000W0001": [
                {"property": {"name": "power_state", "value": 1}},
                {"property": {"name": "intensity_state", "value": 7}},
                {"property": {"name": "cartridge_present", "value": 1}},
                {"property": {"name": "cartridge_usage", "value": 25}},
                {"property": {"name": "fragrance_name", "value": "Citrus"}},
                {"property": {"name": "error_condition", "value": 0}},
                {"property": {"name": "pump_life_time", "value": 1234}},
                {"property": {"name": "interrupt_schedule", "value": 0}},
            ],
            "AC000W0002": [
                {"property": {"name": "power_state", "value": 1}},
                {"property": {"name": "intensity_state", "value": 5}},
                {"property": {"name": "session_state", "value": 1}},
                {"property": {"name": "session_time_left", "value": 115}},
                {"property": {"name": "fragrance_name", "value": "Vanilla"}},
            ],
            "AC000W0003": [
                {"property": {"name": "power_state", "value": 0}},
                {"property": {"name": "intensity_state", "value": 4}},
                {"property": {"name": "fragrance_name", "value": "Lavender"}},
                {"property": {"name": "cartridge_usage", "value": 60}},
            ],
            "AC000W0004": [
                {"property": {"name": "power_state", "value": 1}},
                {"property": {"name": "intensity_state", "value": 8}},
                {"property": {"name": "session_state", "value": 0}},
                {"property": {"name": "session_time_left", "value": 0}},
            ],
        }
        datums_payload = {
            "datum": {
                "key": "device_data_table",
                "value": json.dumps([{"dsn": "AC000W0002", "roomName": "Bedroom"}]),
            }
        }

        def responder(method, url, **kwargs):
            if url.endswith("/apiv1/devices.json"):
                return _FakeResponse(200, devices_payload)
            if url.endswith("/api/v1/users/data/device_data_table.json"):
                return _FakeResponse(200, datums_payload)
            for dsn, props in props_by_dsn.items():
                if url.endswith(f"/apiv1/dsns/{dsn}/properties.json"):
                    return _FakeResponse(200, props)
            raise AssertionError(f"Unexpected call {method} {url}")

        session = _FakeSession(responder)
        client = api.AeraApiClient(
            session,
            access_token="valid",
            expires_at=time.time() + 3600,
        )
        state = await client.async_fetch_state()

        # Aera 1: full scale, no session
        d1 = state.devices["AC000W0001"]
        self.assertEqual(d1.model_display, "Aera 1")
        self.assertEqual(d1.max_intensity, 10)
        self.assertFalse(d1.has_session_feature)
        self.assertTrue(d1.is_on)
        self.assertEqual(d1.intensity, 7)
        self.assertTrue(d1.cartridge_present)
        self.assertEqual(d1.fragrance_remaining, 75)
        self.assertFalse(d1.interrupt_schedule)

        # Aera 3: room name fallback from datum, session capable
        d2 = state.devices["AC000W0002"]
        self.assertEqual(d2.name, "Bedroom")
        self.assertEqual(d2.room_name, "Bedroom")
        self.assertTrue(d2.has_session_feature)
        self.assertTrue(d2.session_active)
        self.assertEqual(d2.session_time_left, 115)

        # Aera Mini: 5-step scale, cartridge_present inferred from fragrance_name, offline
        d3 = state.devices["AC000W0003"]
        self.assertEqual(d3.model_display, "Aera Mini")
        self.assertTrue(d3.is_mini)
        self.assertEqual(d3.max_intensity, 5)
        self.assertTrue(d3.has_session_feature)
        self.assertFalse(d3.online)
        self.assertFalse(d3.is_on)
        self.assertTrue(d3.cartridge_present)
        self.assertEqual(d3.fragrance_remaining, 40)

        # Unknown future model: defaults to 10 steps, detects session dynamically
        d4 = state.devices["AC000W0004"]
        self.assertEqual(d4.model_display, "aera4")
        self.assertEqual(d4.max_intensity, 10)
        self.assertTrue(d4.has_session_feature)

    async def test_control_commands_and_validation(self) -> None:
        recorded: list[tuple[str, dict]] = []

        def responder(method, url, **kwargs):
            recorded.append((url, kwargs["json"]))
            return _FakeResponse(201, {"datapoint": kwargs["json"]["datapoint"]})

        session = _FakeSession(responder)
        client = api.AeraApiClient(
            session, access_token="valid", expires_at=time.time() + 3600
        )

        await client.async_set_power("DSN1", True)
        await client.async_set_intensity("DSN1", 4, max_intensity=5)
        await client.async_set_session_length("DSN1", 240)

        self.assertEqual(
            recorded[0],
            (
                "https://ads-field.aylanetworks.com/apiv1/dsns/DSN1/properties/set_power_state/datapoints.json",
                {"datapoint": {"value": 1}},
            ),
        )
        self.assertEqual(
            recorded[1],
            (
                "https://ads-field.aylanetworks.com/apiv1/dsns/DSN1/properties/set_intensity_manual/datapoints.json",
                {"datapoint": {"value": 4}},
            ),
        )
        self.assertEqual(
            recorded[2],
            (
                "https://ads-field.aylanetworks.com/apiv1/dsns/DSN1/properties/set_session_length/datapoints.json",
                {"datapoint": {"value": 240}},
            ),
        )

        with self.assertRaises(ValueError):
            await client.async_set_intensity("DSN1", 6, max_intensity=5)
        with self.assertRaises(ValueError):
            await client.async_set_intensity("DSN1", 0, max_intensity=10)
        with self.assertRaises(ValueError):
            await client.async_set_session_length("DSN1", -10)

    def test_percentage_scaling(self) -> None:
        self.assertEqual(api.intensity_to_percentage(0, 10), 0)
        self.assertEqual(api.intensity_to_percentage(5, 10), 50)
        self.assertEqual(api.intensity_to_percentage(10, 10), 100)
        self.assertEqual(api.intensity_to_percentage(3, 5), 60)

        self.assertEqual(api.percentage_to_intensity(0, 10), 0)
        self.assertEqual(api.percentage_to_intensity(1, 10), 1)
        self.assertEqual(api.percentage_to_intensity(10, 10), 1)
        self.assertEqual(api.percentage_to_intensity(50, 10), 5)
        self.assertEqual(api.percentage_to_intensity(100, 10), 10)
        self.assertEqual(api.percentage_to_intensity(20, 5), 1)
        self.assertEqual(api.percentage_to_intensity(50, 5), 3)
        self.assertEqual(api.percentage_to_intensity(100, 5), 5)

    def test_json_metadata_files(self) -> None:
        json_files = [
            ROOT / "hacs.json",
            PKG_DIR / "manifest.json",
            PKG_DIR / "icons.json",
            PKG_DIR / "strings.json",
            PKG_DIR / "translations" / "en.json",
        ]
        parsed = {}
        for path in json_files:
            with path.open(encoding="utf-8") as fh:
                parsed[path.name] = json.load(fh)

        self.assertEqual(parsed["manifest.json"]["domain"], "aera")
        self.assertEqual(parsed["manifest.json"]["requirements"], [])
        self.assertEqual(parsed["manifest.json"]["version"], "0.2.2")
        self.assertEqual(
            json.loads((PKG_DIR / "strings.json").read_text(encoding="utf-8")),
            json.loads((PKG_DIR / "translations" / "en.json").read_text(encoding="utf-8")),
        )

    async def test_transient_retry_and_room_cache_and_dsn_name_fallback(self) -> None:
        counts = {"devices": 0, "data": 0, "props": 0}

        def responder(method, url, **kwargs):
            if url.endswith("/apiv1/devices.json"):
                counts["devices"] += 1
                if counts["devices"] == 1:
                    raise TimeoutError("timed out")
                if counts["devices"] == 2:
                    return _FakeResponse(503, {"error": "service unavailable"})
                return _FakeResponse(
                    200,
                    [
                        {
                            "device": {
                                "dsn": "AC000W028882070",
                                "oem_model": "aera31",
                                "product_name": "AC000W028882070",
                                "sw_version": "ADA 1.13-dcert esp-idf",
                                "connection_status": "Online",
                            }
                        }
                    ],
                )
            if url.endswith("/api/v1/users/data/device_data_table.json"):
                counts["data"] += 1
                return _FakeResponse(
                    200,
                    {
                        "datum": {
                            "key": "device_data_table",
                            "value": json.dumps(
                                [{"dsn": "AC000W028882070", "roomName": "Office"}]
                            ),
                        }
                    },
                )
            if url.endswith("/apiv1/dsns/AC000W028882070/properties.json"):
                counts["props"] += 1
                return _FakeResponse(
                    200,
                    [
                        {"property": {"name": "power_state", "value": 0}},
                        {"property": {"name": "device_fw_version", "value": "3.1.4"}},
                        {"property": {"name": "cartridge_present", "value": 0}},
                        {"property": {"name": "cartridge_usage", "value": 80}},
                    ],
                )
            raise AssertionError(f"Unexpected call {method} {url}")

        session = _FakeSession(responder)
        client = api.AeraApiClient(
            session,
            access_token="valid",
            expires_at=time.time() + 3600,
            retry_delays=(0.0, 0.0),
        )

        # First fetch: recovers from TimeoutError + HTTP 503, fetches room metadata once
        state1 = await client.async_fetch_state()
        dev = state1.devices["AC000W028882070"]
        self.assertEqual(dev.name, "Office")
        self.assertEqual(dev.room_name, "Office")
        self.assertEqual(dev.sw_version, "3.1.4")
        self.assertIsNone(dev.fragrance_remaining)

        # Second fetch: room metadata is cached (counts["data"] stays 1)
        await client.async_fetch_state()
        self.assertEqual(counts["data"], 1)
        self.assertEqual(counts["props"], 2)

    async def test_room_metadata_404_is_cached_without_error(self) -> None:
        counts = {"data": 0}

        def responder(method, url, **kwargs):
            if url.endswith("/apiv1/devices.json"):
                return _FakeResponse(
                    200,
                    [
                        {
                            "device": {
                                "dsn": "AC000W028882070",
                                "oem_model": "aera31",
                                "product_name": "AC000W028882070",
                                "connection_status": "Online",
                            }
                        }
                    ],
                )
            if url.endswith("/api/v1/users/data/device_data_table.json"):
                counts["data"] += 1
                return _FakeResponse(404, {"error": "Not found"})
            if url.endswith("/apiv1/dsns/AC000W028882070/properties.json"):
                return _FakeResponse(200, [])
            raise AssertionError(f"Unexpected call {method} {url}")

        session = _FakeSession(responder)
        client = api.AeraApiClient(
            session,
            access_token="valid",
            expires_at=time.time() + 3600,
        )

        state1 = await client.async_fetch_state()
        self.assertEqual(state1.devices["AC000W028882070"].name, "Aera 3.1 (2070)")
        await client.async_fetch_state()
        self.assertEqual(counts["data"], 1)

    async def test_timeout_error_message_and_all_props_failed_raises(self) -> None:
        def responder(method, url, **kwargs):
            if url.endswith("/apiv1/devices.json"):
                return _FakeResponse(
                    200,
                    [
                        {
                            "device": {
                                "dsn": "AC000W028882070",
                                "oem_model": "aera31",
                                "connection_status": "Online",
                            }
                        }
                    ],
                )
            if url.endswith("/api/v1/users/data/device_data_table.json"):
                return _FakeResponse(404, {"error": "Not found"})
            if url.endswith("/apiv1/dsns/AC000W028882070/properties.json"):
                raise TimeoutError()
            raise AssertionError(f"Unexpected call {method} {url}")

        session = _FakeSession(responder)
        client = api.AeraApiClient(
            session,
            access_token="valid",
            expires_at=time.time() + 3600,
            retry_delays=(0.0,),
        )

        with self.assertRaises(api.AeraConnectionError) as ctx:
            await client.async_fetch_state()
        self.assertIn("TimeoutError", str(ctx.exception))

    def test_brand_assets(self) -> None:
        brand_dir = PKG_DIR / "brand"
        expected = {
            "icon.png": (256, 256),
            "icon@2x.png": (512, 512),
            "dark_icon.png": (256, 256),
            "dark_icon@2x.png": (512, 512),
            "logo.png": (256, 128),
            "logo@2x.png": (512, 256),
            "dark_logo.png": (256, 128),
            "dark_logo@2x.png": (512, 256),
        }
        try:
            from PIL import Image
        except ImportError:
            Image = None  # type: ignore[assignment]

        for filename, dims in expected.items():
            path = brand_dir / filename
            self.assertTrue(path.is_file(), f"Missing brand file {path}")
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
            if Image is not None:
                with Image.open(path) as im:
                    self.assertEqual(im.size, dims)
                    self.assertEqual(im.mode, "RGBA")


if __name__ == "__main__":
    unittest.main()
