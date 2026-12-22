# Scripts

A fonte de verdade da base é a varredura do gov.br:

```bash
uv run python -m especialista_esocial.ingestao
```

Os scripts abaixo são legados e saem quando as fases F2–F4 da `docs/arquitetura.md` estiverem prontas.

| Script | O que faz | Sai em |
|---|---|---|
| `setup_db.py` | Cria role e banco locais (porta 5434) e aplica `db/schema.sql` do zero | F5 (deploy) |
| `ingest.py` | Popula as tabelas estruturadas (eventos, campos, regras, tabelas, enums, tipos) a partir de JSONs de outro projeto | F3/F4 |
| `generate_embeddings_ollama.py` | Gera embeddings das tabelas estruturadas via Ollama | F2 |
| `sync_to_fly.py` | Copia dados para um banco no Fly.io | F5 |
