# Procedimiento de análisis de mercado

1. Identifica el nombre exacto del drop y la variante.
2. Pide al usuario lo que ve en la tienda oficial europea o usa `data/store_status.csv` si la ha comprobado en las últimas 24 horas. No visites la tienda tú, ni con scripts ni con tareas automáticas.
3. Verifica si el producto es individual o bundle.
4. Registra el estado literal que indique el usuario: compra inmediata, “Pre-order now”, “Coming soon”, agotado o retirado.
5. Registra PVP EUR, variante y cualquier fecha oficial.
6. Si está agotado/no comprable, exclúyelo del ranking actual y muévelo a sección informativa.
7. Obtén la lista oficial de cartas y compárala con la detectada por `tools/analyze_drop.py`. Si no coinciden, manda la lista oficial e indica `cards` manualmente.
8. **Paso prioritario:** revisa los Secret Lair anteriores de cada carta en el mismo acabado: número de versiones, rango P25-P75, mínimo, mediana, máximo, versiones más y menos valiosas, cuántas cotizan bajo la impresión normal y prima frente a ella. Compara el arte nuevo con esas versiones y registra `art_view` como opinión. Si la carta aún no tiene número de coleccionista, búscala por `card_name`.
9. Busca la impresión exacta en `data/sld_prices.csv` por número de coleccionista y acabado. Usa solo filas con `price_status` igual a `OK`; en cualquier otro caso, registra “sin cotización verificable”.
10. Consulta otras impresiones únicamente como proxies, con set, idioma, condición y acabado visibles.
11. Contrasta catálogo/estimaciones de SecretLair.gg, indicando moneda y proveedor.
12. Evalúa jugabilidad, demanda, oferta, liquidez, concentración y riesgos.
13. Calcula con `tools/analyze_drop.py` la estimación calibrada, los escenarios económicos y la comparación entre abrir y mantener sellado, usando costes confirmados.
14. Emite veredictos separados para abrir/vender y mantener sellado, empezando por la evidencia del paso 8.
15. Cita cada dato de disponibilidad y mercado.
16. Revisa que no haya contradicciones entre el estado oficial y el veredicto.

## Tabla prioritaria de Secret Lair anteriores
| Carta | Acabado | Nº previos | Mínimo | P25 | Mediana | P75 | Máximo | Bajo impresión normal | Impresión normal | Prima SLD |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|

## Tabla recomendada por carta
| Carta | Nº | Acabado | Rol / demanda | Mínimo | Tendencia | Media 30 días | Proxy anterior | Liquidez / riesgo |
|---|---|---|---|---:|---:|---:|---:|---|

## Estados normalizados
- `IN_STOCK`: compra inmediata con stock confirmado.
- `PREORDER`: la tienda ofrece explícitamente preventa.
- `COMING_SOON`: anunciado, sin compra/preventa.
- `SOLD_OUT`: agotado.
- `RETIRED`: retirado.
- `UNVERIFIED`: no se pudo confirmar.
