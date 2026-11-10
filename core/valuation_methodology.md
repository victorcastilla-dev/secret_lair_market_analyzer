# Metodología de valoración

## Variables
- `P`: PVP oficial de la variante.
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

## Punto de equilibrio
El ingreso bruto necesario depende de las comisiones y costes de venta. Si se conocen como porcentaje `r` y coste fijo `K`, puede estimarse:

`Ingreso bruto de equilibrio = (C + K) / (1 - r)`

Solo usar esta fórmula cuando `r` y `K` estén verificados o claramente marcados como supuestos.

## Confianza
- Alta: estado oficial y precios de la impresión exacta con suficiente profundidad.
- Media: disponibilidad oficial confirmada, pero cotización nueva limitada o liquidez incierta.
- Baja: acceso parcial, datos proxy, pocos anuncios o discrepancias entre fuentes.
