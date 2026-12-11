# Aera Custom Integration for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)

Home Assistant custom integration for **Prolitec Aera** smart fragrance diffusers (`Aera 1`, `Aera 2`, `Aera 3`, `Aera 3.1`, and `Aera Mini`) via the Ayla Networks IoT Cloud API.

## Features

- **Model-agnostic**: Automatically detects model capabilities (`1–10` intensity for Full Aera / unknown models, `1–5` intensity for `Aera Mini`, and timed sessions where supported).
- **Combined `fan` entity**: Controls On/Off state and scent intensity percentage slider in a single Home Assistant `fan` entity.
- **Timed Session selector**: `Off`, `2 Hours`, `4 Hours`, and `8 Hours` on session-capable diffusers (`Aera 3`, `Aera 3.1`, `Aera Mini`, or any device reporting session properties).
- **Sensors & Binary Sensors**:
  - Current Fragrance ID/Name (`sensor`)
  - Fragrance Remaining % (`sensor`, when reported by firmware)
  - Session Time Remaining (`sensor`, minutes)
  - Cartridge Present (`binary_sensor`)
  - Session Active (`binary_sensor`)
  - Schedule Interrupted (`binary_sensor`, diagnostic)
  - Error Condition & Pump Life Time (`sensor`, diagnostic)
- **Simple Sign-In**: Pre-configured with Aera's mobile app client defaults so you only need your **Email & Password**, **Sign in with Apple**, **Sign in with Google**, or an **Ayla Refresh Token**.

## Installation

### HACS / Home Assistant Marketplace (Custom Repository)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=itanne99&repository=aera&category=integration)

Or add manually:
1. **HA 2026.11+ (Marketplace):** Go to **Settings** -> **Marketplace** -> **Add from link** and paste this repository URL.
2. **HA 2026.10 and older (HACS):** Open **HACS** -> **Integrations** -> three-dots menu -> **Custom repositories**, add this repository URL with category **Integration**, install **Aera**, and restart Home Assistant.

### Manual

1. Copy `custom_components/aera` into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.
3. Go to **Settings** -> **Devices & services** -> **Add integration** -> search for **Aera**.

## Authentication Setup

When adding the integration, choose one of four methods:

1. **Email & Password**:
   - Enter your Aera email and password.
2. **Sign in with Apple**:
   - Click the generated **Sign in with Apple** link in the setup dialog, complete sign-in, and paste the callback URL (or `code`) back into the field.
3. **Sign in with Google**:
   - Click the generated **Sign in with Google** link in the setup dialog and paste the `localhost:9000` redirect URL back into the field.
   - *Note:* If Google blocks the browser redirect due to Android-only client restrictions, tap **Forgot Password** in the Aera app using your Google-linked email to set a password and sign in with **Email & Password** instead (or use **Ayla Refresh Token**).
4. **Ayla Refresh Token (Advanced)**:
   - Paste an Ayla `refresh_token`. The integration automatically persists rotated refresh tokens as they renew.
