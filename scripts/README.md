# Scripts de Migração

## Pré-requisitos

1. Docker instalado e rodando
2. Python 3.11+ com dependências (`uv sync`)
3. Node.js 18+ (para verify_counts.mjs)

## Passos para Migração

### 1. Iniciar PostgreSQL

```bash
cd cli/mcps/esocial-knowledge-py
docker-compose up -d
```

Aguarde o container ficar healthy:
```bash
docker-compose ps
```

### 2. Verificar contagens dos JSONs fonte

```bash
node scripts/verify_counts.mjs
```

Saída esperada:
```
eventos.json: 50 registros
xsd.json: 50 eventos, 10148 campos total
regras.json: 118 registros
tabelas.json: 29 registros
enums.json: 146 registros
tipos.json: 211 tipos
mos.json: 9 partes, 498 seções total
nts.json: 1 registros
```

### 3. Executar ingestão

```bash
uv run python scripts/ingest.py
```

Ou com venv ativado:
```bash
python scripts/ingest.py
```

### 4. Verificar migração

```bash
uv run python scripts/verify_migration.py
```

Verifica:
- Contagens em cada tabela vs JSONs fonte
- Busca ILIKE funciona
- Busca FTS (to_tsquery) funciona
- Índices tsv estão populados

## Contagens Esperadas

| Tabela | Count |
|--------|-------|
| eventos | 50 |
| campos_xsd | 10148 |
| regras | 118 |
| tabelas_dominio | 29 |
| enums | 146 |
| tipos | 211 |
| mos_secoes | 498 |
| nts | 1 |

## Troubleshooting

### Container não inicia
```bash
docker-compose down -v
docker-compose up -d
```

### Erro de conexão
Verificar se DATABASE_URL está no .env:
```
DATABASE_URL=postgresql://esocial:esocial@localhost:5434/esocial_knowledge
```

### Dados duplicados
O script ingest.py é idempotente (usa UPSERT). Pode ser executado múltiplas vezes.
