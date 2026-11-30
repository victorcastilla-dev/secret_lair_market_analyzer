# Metodología de valoración

## Variables
- `P`: PVP oficial de la variante. Si se desconoce, se usa el PVP base de `templates/pvp_tiers.json` (34,99 € en no foil y 44,99 € en foil), marcado como supuesto.
- `S`: envío confirmado.
- `T`: impuestos/cargos adicionales confirmados.
- `C`: coste total puesto en casa = `P + S + T`.
- `G`: valor bruto indicativo de singles.
- `F`: comisiones de venta verificadas.
- `E`: embalaje y otros costes de venta.
- `N`: ingreso neto estimado = `G - F - E`.
- `B`: beneficio neto estimado = `N - C`.

## Reglas
1. No rellenar variables desconocidas con cero sin avisar.
2. Si no se conocen las comisiones, mostrar el cálculo antes de comisiones y explicar que no es beneficio neto.
3. Separar el valor de cada carta por impresión, idioma, condición y acabado.
4. No sumar proxies heterogéneos como si fueran equivalentes.
5. El precio mínimo listado no equivale a precio de venta realizado.
6. La suma de precios individuales no garantiza que todas las cartas se vendan a ese precio ni con rapidez.
7. Incluir escenario conservador cuando sea posible: descuento por venta rápida, comisiones y costes de envío.
8. No inferir prima foil sin datos de la versión foil concreta.

## Referencia de Secret Lair anteriores
Es el primer indicador que se revisa en cada carta. Compara solo impresiones Secret Lair publicadas antes, de la misma carta y el mismo acabado, usando su tendencia de Cardmarket.

- `Prima SLD = mediana de Secret Lair anteriores / mediana de impresiones normales`.
- La impresión normal cuenta solo productos no Secret Lair con tendencia positiva y media de 30 días.
- La referencia del drop suma los mínimos y las medianas de sus cartas, multiplicados por su cantidad, solo si todas tienen versiones anteriores.
- Esta referencia orienta la demanda, pero no es `G` ni entra en `N` o `B`.

### Arte y artista
El arte se trata como incertidumbre, no como multiplicador. En una prueba con los precios de noviembre de 2026, usar el historial del artista empeoró la estimación del precio relativo de cada versión, por lo que no se aplica ningún índice por artista.

| `art_view` | Significado | Referencia usada |
|---|---|---|
| `low` | El arte parece menos deseable que el de versiones anteriores | Estimación baja |
| `mid` | Sin opinión o arte comparable | Estimación central |
| `high` | El arte parece más deseable que el de versiones anteriores | Estimación alta |

## Estimación calibrada
`tools/estimator.py` estima cada carta en escala logarítmica:

`estimación = w × Secret Lair anteriores + (1 - w) × modelo de impresión normal`

- `w = n / (n + k)`, donde `n` es el número de versiones anteriores y `k` se ajusta con los datos por separado para cartas con 1-3 y con 4 o más versiones.
- Sin versiones anteriores se usa solo el modelo de impresión normal.
- El rango bajo-alto contiene el 50 % central de los errores reales del modelo, por separado según las versiones anteriores disponibles.
- `update_prices.py` ajusta el modelo con impresiones anteriores a 2025 y publica su error en las posteriores.
- Las tierras básicas, incluidas las nevadas, no se estiman porque su precio sigue una lógica distinta.
- La estimación no es `G` ni entra en `N` o `B`.

## Abrir o mantener sellado
Compara dos salidas con el mismo producto:

| Escenario | Singles | Sellado |
|---|---|---|
| Conservador | Suma de mínimos | Mínimo sellado |
| Base | Suma de tendencias | Tendencia sellada |

Con comisiones conocidas, el valor neto del sellado es `precio × (1 - r) - sealed_fixed_costs_eur`, y el de singles es `N`. Sin esos costes, la comparación es en bruto y debe indicarse.

| Resultado | Condición |
|---|---|
| `ABRIR` | Los singles ganan en ambos escenarios |
| `MANTENER_SELLADO` | El sellado gana en ambos escenarios |
| `ZONA_GRIS` | Cada escenario indica una salida distinta o hay empate |
| `SIN_DATOS` | Falta algún precio de singles o sellado |

## Histórico de precios
`tools/update_prices.py` añade filas a `data/price_history.csv`: una vez por semana para cada carta y en cada guía nueva durante los 30 días posteriores al lanzamiento, incluidas las preventas ya catalogadas.

## Escenarios de `tools/analyze_drop.py`
| Escenario | Precio por carta | Ajuste |
|---|---|---|
| `conservador` | Mínimo anunciado (`low`) | Descuento por venta rápida, si se declara |
| `base` | Tendencia (`trend`) | Ninguno |
| `media_30d` | Media de 30 días (`avg30`) | Ninguno |

Las comisiones se calculan como `F = G × r` y los costes fijos como `E = K`. Si falta el precio de una carta, `G` queda vacío para ese escenario. Un coste confirmado de 0 € debe escribirse como `0`; `null` significa desconocido.

## Punto de equilibrio
El ingreso bruto necesario depende de las comisiones y costes de venta. Si se conocen como porcentaje `r` y coste fijo `K`, puede estimarse:

`Ingreso bruto de equilibrio = (C + K) / (1 - r)`

Solo usar esta fórmula cuando `r` y `K` estén verificados o claramente marcados como supuestos.

## Confianza
- Alta: estado oficial y precios de la impresión exacta con suficiente profundidad.
- Media: disponibilidad oficial confirmada, pero cotización nueva limitada o liquidez incierta.
- Baja: acceso parcial, datos proxy, pocos anuncios o discrepancias entre fuentes.
