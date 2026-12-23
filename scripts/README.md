# Scripts

A fonte de verdade da base é a varredura do gov.br:

```bash
uv run python -m especialista_esocial.ingestao
```

| Script | O que faz | Sai em |
|---|---|---|
| `setup_db.py` | Cria role e banco locais (porta 5434) e aplica `db/schema.sql` do zero | F5 (deploy) |
