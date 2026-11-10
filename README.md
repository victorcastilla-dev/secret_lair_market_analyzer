# Secret Lair Market Analyst

Agente de análisis de oportunidades de compra y valoración de drops individuales de **Magic: The Gathering Secret Lair**, con foco en el mercado europeo y Cardmarket.

## Qué incluye
- `core/agent_rules.md`: prompt principal y reglas operativas del agente.
- `core/valuation_methodology.md`: metodología de valoración, costes y rentabilidad.
- `core/market_analysis.md`: procedimiento de investigación y análisis.
- `adapters/`: instrucciones de adaptación a distintas plataformas.
- `templates/report_template.md`: plantilla de informe.
- `templates/market_data.csv`: estructura para registrar datos observados.

## Instalación
Copia las instrucciones de `core/agent_rules.md` en las instrucciones del agente de tu plataforma. Añade los documentos de `core/` como archivos de conocimiento si la plataforma lo permite. Usa el adaptador correspondiente como guía.

## Importante
Este repositorio contiene instrucciones y plantillas; no es una aplicación ejecutable ni realiza consultas automáticas por sí solo. El agente debe disponer de navegación web para verificar la tienda oficial y las fuentes de mercado. Los datos de disponibilidad y precios deben comprobarse de nuevo en cada análisis.

## Principios
- La tienda oficial europea determina disponibilidad, variante y PVP.
- Cardmarket es la referencia principal de mercado europeo.
- No mezclar precios de impresiones anteriores con precios de la nueva impresión Secret Lair.
- No presentar agotados o no comprables como oportunidades actuales.
- No prometer rentabilidad.
