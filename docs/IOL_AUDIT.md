# Auditoría IOL

Revisión realizada el 26 de noviembre de 2026 contra documentación oficial.

## Verificado

- OAuth: `POST https://api.iolinversiones.com/auth/token` con `grant_type=password`.
- El access token dura 15 minutos y el refresh token 30 días.
- El mismo access token autentica REST y WebSocket.
- Market data: `wss://stream-marketdata.invertironline.com`.
- Autenticación WS recomendada: `{ "action": "auth_token", "token": "..." }`.
- Suscripción: deben enviarse siempre `trades`, `quotes` y `order_book`, aun cuando estén vacíos.
- Identificador: `SYMBOL|MARKET|TERM`, por ejemplo `AL30|BCBA|T0`.
- `T0` representa contado inmediato y `T1` representa 24 horas.
- `quotes` entrega BBO actualizado con precio (`P`) y cantidad (`X`) para BID y OFFER.
- Cada quote incluye timestamp ISO 8601 (`D`) con offset.
- Límite: 50 títulos por conexión en `quotes`; 1 en `order_book`.
- El cliente debe enviar ping cada 15 segundos.

## Decisión

Se suscriben `T0` y `T1` por ticker usando `quotes`. Por lo tanto, una conexión se limita a 25 tickers y el monitor divide listas más grandes en varias conexiones. `order_book` no se habilita por defecto para evitar una conexión adicional por instrumento.

## Fuentes

- https://developers.iolinversiones.com/docs/auth
- https://developers.iolinversiones.com/docs/websocket
- https://developers.iolinversiones.com/docs/quickstart/realtime
