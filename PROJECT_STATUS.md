# Project status

Última actualización: 2026-11-26.

## Decisiones técnicas

- Estrategia fija: vender T0/CI al BID y comprar T1 al OFFER.
- `Decimal` para todo cálculo monetario.
- UTC en persistencia y America/Argentina/Buenos_Aires en presentación.
- WebSocket oficial de IOL como fuente real-time; OAuth REST para token y refresh.
- Proveedor sintético separado y marcado en cada quote, oportunidad y trade.
- Un servicio FastAPI mantiene motor, API y frontend. SQLite usa WAL y disco persistente.
- Las credenciales ingresadas desde el navegador solo viven en memoria del backend.
- No existe código de envío, validación ni cancelación de órdenes reales.

## Fases

| Fase | Estado | Alcance |
|---|---|---|
| 1. Auditoría | Completa | Proyecto anterior y documentación oficial IOL revisados |
| 2. Market data | Completa para BBO | OAuth, refresh, WebSocket T0/T1, heartbeat, reconexión, sintético |
| 3. Cálculo y detección | Completa | Costos, factores, frescura, desfase y episodios sin duplicación |
| 4. Watchlists y configuración | Completa | CRUD, importación de texto, persistencia y actualización en caliente |
| 5. Historial | Completa | Oportunidades, eventos, quotes relevantes y CSV |
| 6. Paper trading | Base funcional | Escenarios, latencia, modo teórico/operativo, rechazos y parciales conservadores |
| 7. Liquidez/capital/liquidación | Base funcional | Consumo visible, tenencias y reposición T+1 de lunes a viernes |
| 8. Estadísticas | Base funcional | PnL, win rate, ejecución, ranking y curva diaria |
| 9. Replay | Pendiente | El event store existe; falta el controlador de reproducción |
| 10. Auditoría final | En curso | Tests core completos; falta prueba autenticada durante una rueda real |

## Limitaciones deliberadas

- No se probó una sesión autenticada de IOL en este entorno porque las credenciales no se incorporan al repositorio.
- El calendario de liquidación solo excluye sábados y domingos; falta incorporar feriados BYMA.
- El motor inicial consume BBO. La profundidad de cinco niveles queda para una fase posterior porque IOL limita `order_book` a un título por conexión.
- Una actualización al mismo precio solo repone la diferencia positiva de cantidad visible. Es una política conservadora, pero no prueba que la liquidez sea una orden nueva.
- Los estados de una sola punta y el cierre de exposición necesitan un replay de microeventos para modelarse sin inventar fills. En esta versión, si no hay liquidez simultánea verificable, la operación se rechaza.
- La base guarda quotes relevantes sin compactación automática. Antes de meses de operación continua debe agregarse retención/particionado.
- La interfaz usa JavaScript nativo para minimizar la superficie de dependencias en Render. React/TypeScript puede incorporarse sin cambiar las APIs.

## Próximo control de calidad con mercado abierto

1. Conectar desde el panel con una cuenta IOL habilitada.
2. Confirmar recepción de T0 y T1 para cada clase de instrumento.
3. Validar factores de precio, especialmente bonos y letras.
4. Comparar cantidades y timestamps contra la pantalla oficial de IOL.
5. Dejar una rueda completa en modo monitor y revisar desconexiones, gaps y episodios.
6. Ajustar retención de eventos antes de acumular varias ruedas.
