# BYMA Arbitrage Monitor

Monitor de arbitraje de plazos para el mercado argentino. Compara exclusivamente:

- **Venta en Contado Inmediato (T0/CI) al mejor BID.**
- **Compra del mismo instrumento en T+1 al mejor OFFER.**

El sistema registra episodios de oportunidad y simula resultados con costos, latencia, liquidez visible, capital y tenencias. **No contiene endpoints ni funciones para enviar órdenes reales.**

## Estado actual

La versión `0.1.0` incluye:

- Market data sintético identificado para probar todo el flujo sin credenciales.
- Login IOL desde el panel; las credenciales se conservan únicamente en memoria.
- OAuth con renovación por `refresh_token`.
- WebSocket oficial `wss://stream-marketdata.invertironline.com`.
- Suscripción simultánea a BBO T0 y T1, con hasta 25 tickers por conexión.
- Heartbeat cada 15 segundos, reconexión y backoff exponencial.
- Cálculos monetarios con `Decimal` y factores de cotización configurables.
- Detección de cotizaciones obsoletas, duplicadas y fuera de orden.
- Máquina de estados para no duplicar una oportunidad persistente.
- Watchlists y configuración persistentes.
- Simulación teórica y operativa bajo cuatro escenarios.
- Consumo conservador de liquidez visible y liquidación T+1 simplificada.
- Historial, estadísticas y exportación CSV.
- Interfaz responsive y oscura orientada a operación.

Las limitaciones y próximas fases están documentadas en [PROJECT_STATUS.md](PROJECT_STATUS.md).

## Ejecutar en Windows

Requiere Python 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
.\run_local.ps1
```

Abrir `http://127.0.0.1:8000`. Para detener el proceso en primer plano, usar `Ctrl+C`.

También se puede iniciar en segundo plano:

```powershell
.\start_local.ps1
.\stop_local.ps1
```

La aplicación arranca en modo sintético. En **Conexión IOL**, ingresar el usuario y la contraseña habituales de IOL para pasar a tiempo real.

## Variables de entorno

Copiar `.env.example` a `.env`. Nunca subir `.env`.

| Variable | Uso |
|---|---|
| `APP_ENV` | `development` o `production` |
| `DATABASE_PATH` | Ruta del archivo SQLite |
| `APP_USERNAME` / `APP_PASSWORD` | Protección HTTP del panel |
| `IOL_USERNAME` / `IOL_PASSWORD` | Reconexión automática opcional; también se ingresan desde el panel |
| `IOL_BASE_URL` | API OAuth/REST oficial |
| `IOL_WS_URL` | WebSocket oficial de market data |

En producción, `APP_PASSWORD` es obligatorio.

## Desplegar en Render

El repositorio incluye `render.yaml`. Crear un Blueprint desde este repositorio y completar los secretos solicitados:

- `APP_PASSWORD`: contraseña para abrir el panel público.
- `IOL_USERNAME` y `IOL_PASSWORD`: opcionales. Si se omiten, se ingresan desde la pantalla de conexión después de abrir el panel.

El Blueprint crea:

- Un único Web Service Starter.
- Un disco persistente de 1 GB montado en `/var/data`.
- SQLite en `/var/data/byma_monitor.db`.
- Health check en `/health`.

La API, el motor de monitoreo y el simulador viven en el mismo proceso. Esto es deliberado: un disco de Render no puede compartirse entre dos servicios y SQLite necesita un único propietario.

## Tests

```powershell
python -m unittest discover -s tests -v
```

Las pruebas cubren el sentido correcto de la estrategia, comisiones, IVA, derechos, bonos por 100 nominales, frescura, desfase temporal, payload WebSocket oficial, renovación de tokens, persistencia, deduplicación y consumo conservador de liquidez.

## Documentación oficial usada

- [Autenticación OAuth 2.0 de IOL](https://developers.iolinversiones.com/docs/auth)
- [WebSocket de market data](https://developers.iolinversiones.com/docs/websocket)
- [Tutorial de streaming en tiempo real](https://developers.iolinversiones.com/docs/quickstart/realtime)

La documentación confirma BBO con precio y cantidad, T0/T1, heartbeat de 15 segundos y límite de 50 suscripciones de `quotes` por conexión. Como cada ticker se solicita en ambos plazos, el monitor limita cada conexión a 25 tickers.
