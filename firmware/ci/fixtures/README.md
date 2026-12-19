# Price-response fixtures

`coinbase-required-high-precision.json` contains the exact 20 required rate
strings extracted from a public response to
<https://api.coinbase.com/v2/exchange-rates?currency=BTC> on 2026-12-19, after
[CI run 50516305595](https://github.com/lebanesehodl/bwatch/actions/runs/50516305595)
refused a 27,547-byte Coinbase body. Twelve of these strings have 33–36 decoded
characters; all are finite, positive and below the existing rate bound. This
is an extracted subset, **not the original complete response**, and is not
current market data.

`pxObservedRatesFixture()` in `price_rates_fixture.h` preserves those strings
and adds synthetic unrelated asset entries to construct responses at the
observed 27,547/28,242-byte sizes and the configured ceiling. Only the small
remainder after whole entries is whitespace. These are explicitly constructed
size fixtures, not archived provider responses.

The runtime and live-check tests consume the same extracted JSON fixture so
that their compatibility regression does not drift through numeric formatting
or a second copy of the prices.
