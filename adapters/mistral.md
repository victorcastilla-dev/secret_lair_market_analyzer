# Adaptador Mistral

Usa `../core/agent_rules.md` como prompt de sistema. Incorpora los documentos de metodología en el contexto/RAG si tu despliegue lo permite. Indica en cada consulta el estado y el PVP que has visto en la tienda oficial europea y adjunta la salida de `tools/analyze_drop.py`. No implementes la lectura automática de la tienda oficial: sus términos la prohíben.
