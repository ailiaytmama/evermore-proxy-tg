# Promo checkout Mini App candidate (not production)

Base: public main `a48f88d28b10077d6530d819adac550897de6870`.

This adds an optional accessible promo field to the existing one/three-month
checkout, gated by the authenticated bot's freshly issued `promo_enabled:true`
fragment plus active checkout and a valid advertised plan price. The static
fragment is not authoritative. The feature flag only avoids exposing an
unimplemented route to older app payloads. Server authorization remains mandatory.

## Backend contract

`https://t.me/EvermoreVPN_bot?start=renew{1|3}_{advertised_price}_promo_{CODE}`

- CODE is normalized from trimmed ASCII input to uppercase, matching
  `[A-Z0-9][A-Z0-9_-]{0,23}`. Validate ASCII before uppercasing.
- Plan is 1 or 3 months, advertised price is only the prior snapshot, and
  the Telegram payload is restricted to ASCII URL-safe chars and <=64 chars.
- User input is never saved in URL, browser storage or a separate external service.
- Mini App displays the original amount labeled “до скидки,” explains that
  eligibility and final price will be checked in the bot, and sends the user
  to the pinned official bot only on explicit review confirmation.
- The bot must authenticate the Telegram sender, validate current tariff,
  code existence, validity, usage and eligibility, and provide an authoritative
  quote with original/discount/final in RUB and explicit confirmation before
  issuing a payment invoice. Invalid/outdated/expired code cannot create an invoice.
- Empty input retains the existing `renew{months}_{price}` route. Extra-device
  purchases and native/HAPP key flows are untouched.

The backend agent will enable `promo_enabled` only with active payments,
configured Yoo provider, owner promo toggle and reviewed issuance helper.
Deploy that handler, verify the official bot route and quote first, then
publish the exact tested Mini App changes. Do not enable promo for unsupported
payment modes. Existing users with old cached payloads simply have no promo
field until refreshing the bot menu.

Tests use synthetic data, isolated local Chromium and mocked Telegram SDK /
OS link opens. They exercise normalized payloads, stale price handoff for
server revalidation, invalid and manipulated inputs, mobile keyboard,
back/cancel, hidden field on disabled/legacy plans, official bot pin and
existing subscription UI/browser regressions. No real accounts, promo codes,
payments, credentials or production services were used.
