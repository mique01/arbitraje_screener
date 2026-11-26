# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Delegated by the user: Python, FastAPI, SQLite WAL and a dependency-light browser frontend, deployed as one Render web service with a persistent disk. React remains an optional later migration; deployment reliability and auditability take priority for the first production-ready release.

## Users

The primary user is the repository owner, monitoring Argentine market sessions and reviewing whether a CI/T+1 settlement arbitrage is empirically executable after fees, latency, holdings and liquidity constraints.

## Product Purpose

BYMA Arbitrage Monitor continuously compares executable order-book prices to sell a security in CI/T+0 at the best bid and buy the same security in T+1 at the best offer. It records non-duplicated opportunity episodes and conservative paper-trading outcomes. It never sends real orders.

## Positioning

The product separates visible theoretical spread from operationally executable profit. Its mechanism preserves quote timestamps, liquidity consumption, holdings, scenario parameters and a configuration snapshot so historical results cannot be improved retroactively by changing assumptions.

## Operating Context

The monitor runs during BYMA trading sessions, independently of the browser. The user maintains watchlists, configures costs and simulation limits, observes a dense screener, and later studies opportunity and paper-trading history. Real IOL data requires API access and credentials; synthetic data is available for safe testing and is always labelled.

## Capabilities and Constraints

- Strategy direction is fixed: sell CI at BID and buy T+1 at OFFER.
- Monitoring and paper trading only; the codebase must not contain order-submission functionality.
- IOL's official market-data WebSocket is the primary real-time path. It supplies BBO prices and quantities for T0 and T1; authenticated REST is the fallback and token source.
- Monetary calculations use `Decimal`; timestamps are stored in UTC and displayed in America/Argentina/Buenos_Aires.
- SQLite WAL is the initial datastore. Render persistence requires the configured persistent disk.
- A single service owns both the engine and API so SQLite is never split across isolated instances.
- Public Render access must be protected with an application password.

## Brand Commitments

Product name: BYMA Arbitrage Monitor. The interface is a professional, compact, dark financial workspace. Green is reserved for gains, red for losses and neutral tones for structure. Density and scan speed outrank decorative motion.

## Evidence on Hand

- Original IOL CI/T+1 screener: `panel_arbitraje_iol.py`.
- User specification: attached document titled “Proyecto: BYMA Arbitrage Monitor — IOL API”.
- Official IOL authentication, REST and WebSocket documentation were reviewed in November 2026, including `wss://stream-marketdata.invertironline.com`, 15-second heartbeat and BBO payload shape.
- No authenticated live-market session has been executed in this workspace; the product must label connection state honestly until the user's Render credentials are configured.

## Product Principles

- Prefer conservative underestimation over fictitious profitability.
- Preserve provenance: synthetic and real observations never mix silently.
- Treat timestamps, holdings and visible liquidity as hard constraints.
- Keep assumptions editable but snapshot them into every simulated result.
- Make connection health and data freshness impossible to overlook.

## Accessibility & Inclusion

Keyboard-visible focus, semantic controls, responsive layouts, non-colour status labels and WCAG-readable contrast are required.
