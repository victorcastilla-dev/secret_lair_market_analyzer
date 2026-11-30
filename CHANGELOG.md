## 2.2.0
- La aplicación local puede usarse en español o en inglés, y recuerda el idioma elegido.
- Mensajes del lanzador en los dos idiomas e inicio rápido en inglés en el README.

## 2.1.0
- Aplicación local con botones que se abre con doble clic en Windows.
- Enlace guardado por drop para abrir directamente su página en la tienda oficial.
- Comprobación de que las cartas indicadas por el usuario existen, con sugerencias de nombres parecidos.
- Aviso de drops nuevos, lista de cartas vigiladas y ranking de candidatos con `tools/watch_drops.py`.
- Registro manual del estado de la tienda con caducidad de 24 horas.
- Comparación del valor actual de cada drop con su PVP mediante `tools/backtest_pvp.py`.
- PVP base de 34,99 € en no foil y 44,99 € en foil cuando no se conoce el precio del drop.
- Licencia cambiada de MIT a PolyForm Noncommercial 1.0.0: el uso comercial requiere consentimiento previo por escrito.
- Detección automática de cartas y producto sellado de cada drop con MTGJSON.
- Estimación calibrada que combina Secret Lair anteriores e impresión normal, con prueba de su error.
- Comparación entre abrir para vender singles y mantener sellado.
- Valoración subjetiva del arte con `art_view`, sin multiplicadores por artista.
- Histórico semanal de precios, con registro diario durante 30 días tras el lanzamiento.
- Análisis prioritario de Secret Lair anteriores por carta y acabado, con prima frente a la impresión normal.
- Precios de Cardmarket sin API mediante `tools/update_prices.py`.
- Cálculo económico reproducible mediante `tools/analyze_drop.py`.
- Estados normalizados unificados en reglas, procedimiento y plantilla.
- Plantilla de informe con ranking, preventas y varias variantes.
- CSV con precios separados, acabado, idioma y estado.

## 2.0.0
- Núcleo neutral y adaptadores para ChatGPT, Claude, Gemini, Mistral y modelos locales.
- Reglas reforzadas de disponibilidad y elegibilidad.
- Metodología de valoración y rentabilidad.
- Plantilla común de informe y CSV.
