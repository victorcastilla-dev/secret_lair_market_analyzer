# Secret Lair Market Analyst

Herramientas e instrucciones para analizar drops individuales de **Magic: The Gathering Secret Lair** desde la perspectiva de un comprador europeo. Ayudan a decidir si comprar, vigilar o descartar un drop, y si conviene abrirlo para vender las cartas o mantenerlo sellado.

Proyecto no oficial, sin relación con Wizards of the Coast, Cardmarket, Scryfall ni MTGJSON. No es asesoramiento financiero y no promete rentabilidad.

## Qué hace
- **Detecta el drop:** obtiene sus cartas, acabados, cantidades y producto sellado a partir del nombre.
- **Revisa versiones anteriores:** compara cada carta con sus Secret Lair anteriores y con su impresión normal.
- **Estima el valor:** da un rango bajo, central y alto por carta, también cuando aún no existe precio de la impresión exacta.
- **Calcula la economía:** coste total, comisiones, beneficio y punto de equilibrio en tres escenarios.
- **Compara salidas:** indica si los precios favorecen abrir el drop o mantenerlo sellado.
- **Guarda un histórico:** registra precios semanales y sigue de cerca los primeros 30 días de cada lanzamiento.
- **Vigila novedades:** avisa de drops nuevos y de las cartas que quieres seguir.

## Empezar en Windows, sin conocimientos técnicos
1. Instala [Python](https://www.python.org/downloads/) si no lo tienes y marca la casilla **Add python.exe to PATH** durante la instalación.
2. Haz doble clic en **Abrir Secret Lair Analyzer.bat**.
3. Se abrirá tu navegador. La primera vez, pulsa **Preparar la aplicación** y espera uno o dos minutos.
4. Consulta **Qué comprar**, añade tus cartas en **Mis cartas** y busca cualquier drop en **Buscar un drop**.

Antes de comprar, pulsa **Buscar en la tienda** en el drop y marca en la aplicación si está a la venta, en preventa o agotado. Cuando encuentres su página, copia la dirección y pulsa **Guardar enlace**: desde entonces, **Ver este drop en la tienda** te llevará directo. La aplicación solo acepta enlaces de la tienda oficial y nunca la visita por su cuenta. La aplicación funciona solo en tu ordenador y debes mantener abierta su ventana negra mientras la uses.

Para usar la aplicación en inglés, elige **English** en el selector de idioma de la parte superior. La aplicación recuerda tu elección.

### English quick start
1. Install [Python](https://www.python.org/downloads/) and tick **Add python.exe to PATH** during installation.
2. Double-click **Abrir Secret Lair Analyzer.bat**.
3. Choose **English** in the language selector at the top, then press **Set up the app** and wait one or two minutes.
4. Check **What to buy**, add cards in **My cards** and look up any drop in **Find a drop**.

Before buying, press **Find it in the store** and mark whether the drop is on sale, on pre-order or sold out. The app runs only on your computer and never visits the official store by itself. The rest of this documentation is in Spanish.

## Requisitos
Python 3.10 o superior. No necesita dependencias externas, claves ni acceso a la API de Cardmarket.

## Uso avanzado desde la terminal
```powershell
# 1. Descargar precios y generar los datos
python tools/update_prices.py

# 2. Buscar un drop
python tools/analyze_drop.py --find-drop "annihilation"

# 3. Analizarlo
python tools/analyze_drop.py templates/drop_input.example.json
```

Para analizar tu propio drop, crea un archivo como `data/mi_drop.json`. Esa carpeta no se sube a Git.

```json
{
  "drop": "Absolute Annihilation",
  "variant": "Foil",
  "status": "IN_STOCK",
  "region": "EU",
  "official_price_eur": 39.99,
  "shipping_eur": null,
  "other_costs_eur": null,
  "selling": {
    "fee_rate": null,
    "fixed_costs_eur": null,
    "sealed_fixed_costs_eur": null,
    "quick_sale_discount": null,
    "verified": false
  }
}
```

```powershell
python tools/analyze_drop.py data/mi_drop.json
python tools/analyze_drop.py data/mi_drop.json --format json --csv data/mi_drop.csv
```

### Campos principales
| Campo | Descripción |
|---|---|
| `drop` y `variant` | Nombre del drop y edición, por ejemplo `Foil` o `Non-foil`. |
| `status` | `IN_STOCK`, `PREORDER`, `COMING_SOON`, `SOLD_OUT`, `RETIRED` o `UNVERIFIED`. Si se omite, se usa `data/store_status.csv`. |
| `official_price_eur` | PVP confirmado. Con `null` se usa el PVP base, marcado como supuesto. |
| `shipping_eur`, `other_costs_eur` | Costes confirmados. `null` significa desconocido y `0` significa 0 € confirmados. |
| `selling` | Comisión, costes fijos de venta de singles y sellado, y descuento por venta rápida. |
| `cards` | Opcional. Lista manual de cartas si el drop aún no está en el catálogo. |
| `sealed_low_eur`, `sealed_trend_eur` | Opcional. Precio sellado manual si no aparece en el catálogo. |

Cada carta de `cards` admite `collector_number` o `card_name`, además de `finish`, `quantity` y `art_view`. El valor `art_view` (`low`, `mid` o `high`) recoge tu opinión sobre el arte: sitúa la carta dentro de su rango estimado y no modifica el beneficio.

## Cómo interpretar el resultado
| Resultado | Significado |
|---|---|
| `ABRIR` | Los singles superan al sellado con precios mínimos y de tendencia. |
| `MANTENER_SELLADO` | El sellado gana en ambos casos. |
| `ZONA_GRIS` | Cada caso apunta a una salida distinta. |
| `SIN_DATOS` | Falta algún precio para comparar. |

Este resultado indica la mejor forma de vender, no si conviene comprar. La decisión de compra depende además del coste total, la liquidez y los riesgos.

## Seguimiento de drops y cartas
`tools/watch_drops.py` resume en un informe los drops nuevos, los candidatos a comprar y las cartas que quieres vigilar:

```powershell
python tools/update_prices.py
python tools/watch_drops.py
```

1. **Drops nuevos:** `update_prices.py` detecta los drops que no estaban en el catálogo. La primera ejecución solo crea la lista inicial.
2. **Cartas vigiladas:** copia `templates/watchlist.csv` a `data/watchlist.csv` y añade una fila por carta, con su nombre en inglés. En `finish` puedes indicar `any`, `nonfoil`, `foil` o `etched`. Si una carta no existe, el informe se detiene y propone los nombres más parecidos.
3. **Estado en la tienda:** visita la tienda oficial, copia `templates/store_status.csv` a `data/store_status.csv` y anota los drops que te interesen.

```csv
drop,status,pvp_eur,checked_at,notes
Star Trek: Lower Decks Foil Edition,PREORDER,44.99,2026-11-18 17:30,
```

Usa el nombre que muestra `--find-drop`. Un drop solo entra en "Comprables confirmados" si lo has comprobado en las últimas 24 horas y está en `IN_STOCK` o `PREORDER`. Pasado ese plazo vuelve a `UNVERIFIED`, aunque conserva el PVP anotado.

## Comparar con el PVP
`tools/backtest_pvp.py` mide cuántos drops valen hoy más que su PVP:

```powershell
python tools/backtest_pvp.py
```

El PVP base es **34,99 € en no foil y 44,99 € en foil**, y se define en `templates/pvp_tiers.json`. El análisis de un drop usa este orden de prioridad:

1. `official_price_eur` del JSON del drop.
2. El PVP anotado en `data/store_status.csv`.
3. El precio de ese drop en `data/pvp_prices.csv`. Para crearlo, copia `templates/pvp_prices.csv` y usa el nombre que muestra `--find-drop`.
4. El PVP base, marcado como supuesto en el informe.

Anota en `data/pvp_prices.csv` los drops con precio propio, como los benéficos o los de acabados especiales.

**No automatices la lectura de la tienda oficial ni de LairTracker:** los términos de Wizards prohíben extraer datos de sus webs con scripts o robots, y los de LairTracker prohíben recopilarlos en bloque sin permiso escrito.

## Datos generados
`update_prices.py` crea estos archivos en `data/`:

| Archivo | Contenido |
|---|---|
| `sld_prices.csv` | Precios actuales por impresión y acabado. |
| `sld_drops.json` | Catálogo de drops, cartas y producto sellado. |
| `estimator_model.json` | Modelo de estimación y resultado de su prueba. |
| `regular_references.csv` | Precio de referencia de las impresiones normales. |
| `price_history.csv` | Histórico de precios. |

La aplicación guarda también `store_status.csv`, con lo que marcas de la tienda, y `store_links.json`, con los enlaces que guardas de cada drop.

**Haz copia de seguridad de `price_history.csv`:** no se sube a Git y los precios pasados no se pueden volver a descargar. Para registrar cada día de los lanzamientos, pulsa **Actualizar precios** o ejecuta `update_prices.py` a diario.

## Usar el agente de IA
Copia `core/agent_rules.md` en las instrucciones de tu plataforma y añade los demás documentos de `core/` como conocimiento. La carpeta `adapters/` incluye guías para ChatGPT, Claude, Gemini, Mistral y modelos locales. El agente no visita la tienda oficial: en cada consulta, indícale el estado y el PVP que has visto tú.

## Estructura
| Ruta | Contenido |
|---|---|
| `core/` | Reglas del agente, metodología de valoración y procedimiento de análisis. |
| `Abrir Secret Lair Analyzer.bat` | Lanzador de la aplicación para Windows. |
| `tools/` | Aplicación local, descarga de datos, catálogo de drops, estimación y análisis. |
| `templates/` | Plantilla de informe, formato CSV y ejemplo de entrada. |
| `adapters/` | Instrucciones por plataforma. |
| `tests/` | Pruebas automáticas. |

Para ejecutar las pruebas:

```powershell
python -m unittest discover -s tests
```

## Limitaciones
- Las herramientas no comprueban la tienda oficial: verifica estado, PVP y envío en cada análisis.
- La guía de Cardmarket se publica una vez al día y no incluye número de ofertas, idioma, estado ni ventas individuales.
- La estimación es orientativa. En la prueba de noviembre de 2026, el error típico fue de x1,64 y el precio real cayó dentro del rango el 53 % de las veces.
- El modelo se calibra con precios actuales, no con los del día de lanzamiento.
- El precio sellado foil de algunos drops se deduce de los campos foil del producto base en Cardmarket, y el informe lo indica.
- Los datos de terceros están sujetos a las condiciones de sus proveedores.

## Principios
- La tienda oficial europea determina disponibilidad, variante y PVP.
- Cardmarket es la referencia principal del mercado europeo.
- El precio de la impresión exacta manda sobre cualquier estimación.
- Las versiones anteriores orientan la demanda, pero no son el valor de la nueva impresión.
- Los productos agotados o no comprables no se presentan como oportunidades actuales.

## Licencia
Este proyecto se distribuye bajo la [PolyForm Noncommercial License 1.0.0](LICENSE). Puedes usarlo, modificarlo y compartirlo con fines no comerciales.

**Cualquier uso comercial requiere el consentimiento previo y por escrito del titular.** Esto incluye venderlo, ofrecerlo como servicio o usarlo en una actividad con ánimo de lucro, como un negocio de compraventa de cartas. Para solicitar permiso, abre una [issue en GitHub](https://github.com/victorcastilla-dev/secret_lair_market_analyzer/issues).
