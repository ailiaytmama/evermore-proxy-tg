# Mini App destination hardening candidate (not production)

Base: public main `e913d7897bf77de4aecd35d3baaa4eea6e7301e4`.
This branch must **not** be merged or published with blank deployment constants.
It does not change subscription tokens, fallback, payment provider, Xray, bot or account state.

The base page accepts unsigned URL fragment `D.a` (APK), `D.s` (support) and
`D.b` (Telegram bot); an attacker can craft a branded URL that sends visitors
to a malicious APK, fake support or a different payment bot. The existing
backend validates real prices/entitlements, but the wrong destination
can bypass the legitimate flow entirely. This candidate replaces those
fields with exact deployment-owned constants and ignores their fragment values.
It also normalizes null/array fragments and disables referrer/opener leakage
from links opened outside Telegram.

## Required release configuration

In `docs/app/index.html`, the static `TRUSTED_DESTINATIONS` object deliberately
defaults to blank values:

- `bot`: independently verified official Telegram bot username (not @prefix).
- `support`: independently verified official support username (not @prefix).
- `apk`: exact verified signed release asset URL, e.g.
  `https://github.com/ailiaytmama/evermore-proxy-tg/releases/download/vpn-v<version>/<asset>.apk`.
  **Keep this blank until APK signing-key rotation and safe release review
  are complete.** Never use an old release or arbitrary latest/download URL.

Blank values do not fall back to unsigned fragment input. Bot actions fail
closed, payment review cannot send a request, support shows refresh hint,
and native APK download is hidden while existing native users can still
obtain their key once the verified bot is configured. HAPP install and
subscription routes continue to work.

The real Chromium tests substitute synthetic constants in the local test
server only (not the branch HTML). The test verifies both configured and
unconfigured behavior without opening third-party destinations, accounts or
actual payment. Do not copy fixture handles or APK URLs to production.

This is destination pinning, not a signature for the whole fragment:
prices/referral/expiry display can still be tampered with in a crafted URL.
For complete integrity and freshness, use a backend-verified signed payload
or API session bound to verified Telegram init data. Real HAPP Provider ID,
cross-origin fallback, real webview/OS protocol registration, app store
availability by region and signing-key verification remain separate launch gates.
