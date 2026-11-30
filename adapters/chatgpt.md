# Adaptador ChatGPT

1. Crea un GPT o agente.
2. Copia `../core/agent_rules.md` en las instrucciones principales.
3. Añade `../core/valuation_methodology.md` y `../core/market_analysis.md` como conocimiento, si está disponible.
4. En cada consulta, indica el estado y el PVP que has visto en la tienda oficial europea y adjunta la salida de `tools/analyze_drop.py` con los precios de Cardmarket.
5. No dejes que el agente navegue por la tienda oficial: sus términos prohíben leerla con robots o programas automáticos.
6. No afirmes que el agente actualiza automáticamente el repositorio o los datos: debe ejecutarse una nueva consulta.
