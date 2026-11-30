# Adaptador para modelos locales

Usa `../core/agent_rules.md` como system prompt. Indexa los documentos restantes en tu sistema RAG. El modelo no debe leer la tienda oficial: pide al usuario el estado y el PVP que ha visto, y adjunta la salida de `tools/analyze_drop.py` para los precios de Cardmarket. Nunca simules una consulta actual.
