# BYMA Arbitrage Monitor — design system

The product is a compact operating surface for a live BYMA session. Its reading order is provenance and freshness first, executable CI/T+1 economics second, and accumulated evidence third. It deliberately avoids decorative dashboard cards and order-entry affordances.

## Visual language

- Ink-blue shell (`#07131d`), graphite canvas (`#050b10`) and slate rules establish a low-glare financial workspace.
- Cyan is reserved for selection, focus and live freshness. Green means profitable or genuinely connected to IOL; red means loss or failure; amber means synthetic, reconnecting or caution.
- Segoe UI Variable/Aptos/Segoe UI is used with tabular numerals. Dense tables are the primary information surface.
- Corners are restrained (9–14px). Shadows appear only on elevated working panels and the mobile navigation drawer.

## Layout and interaction

- Desktop uses a left navigation rail, sticky operational header, six-column metric strip and a full-width screener.
- Mobile keeps strategy direction, source, connection state and latest timestamp visible. Screener rows surface net return, quote age and state next to the ticker; less-critical columns collapse while BID CI and OFFER T+1 remain available.
- The freshness rail decays from cyan and becomes red when stale. Every state also has text, so colour is never the only signal.
- Sortable headers expose `aria-sort`, keyboard activation and a visible direction arrow. The mobile drawer supports focus entry, Escape and a dismissible backdrop.

## Product safeguards

- “IOL conectado” and green connection treatment are used only for a real authenticated IOL session.
- Synthetic data uses amber and explicitly states “Motor activo · IOL desconectado”. Synthetic and real history retain their provenance.
- The UI has no real-order controls. All executions are simulations.
- Credentials are submitted over the application connection and retained only in backend memory.

## Responsive and accessibility rules

- Primary mobile controls target at least 44px.
- Keyboard focus is a 2px cyan outline, and the document includes a skip link.
- Labels remain programmatic even when visual economy calls for placeholders.
- Dynamic settings and IOL messages use polite live regions.
- Muted and placeholder colours are chosen to meet readable dark-theme contrast.

## Review provenance

The independent finish review used local screenshots generated from the running FastAPI application at desktop and mobile sizes. The screenshots under `.impeccable/review/` are ignored QA artifacts rather than production assets.
