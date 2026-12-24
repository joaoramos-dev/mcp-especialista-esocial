# Deploy gratuito na Oracle Cloud (Always Free)

Uma VM ARM do plano Always Free da Oracle Cloud roda o `docker-compose` do projeto como está: Postgres com
pgvector, Ollama, servidor MCP em HTTPS e ingestão diária. O plano dá até 4 núcleos Ampere, 24 GB de RAM e
200 GB de disco, sem prazo. A base atual ocupa cerca de 2,2 GB no Postgres e 1,3 GB de originais.

Tempo estimado: 1 hora, mais a espera da Oracle liberar a VM.

## 1. Conta

1. Crie a conta em <https://www.oracle.com/cloud/free/>. Pedem cartão só para verificação. A conta não é
   cobrada enquanto ficar dentro dos limites do Always Free.
2. Escolha a **região principal** com cuidado: ela não muda depois, e as VMs Always Free só podem ser criadas
   nela. São Paulo (`sa-saopaulo-1`) ou Vinhedo (`sa-vinhedo-1`) dão menos latência para o gov.br. Regiões
   concorridas às vezes ficam sem VM ARM ("Out of host capacity"); nesse caso, tente de novo em outro horário.
3. Recomendado: passe a conta para **Pay As You Go** (Billing → Upgrade). Continua sem custo dentro dos
   limites gratuitos, e a Oracle deixa de recuperar VMs que ficam muito tempo ociosas, o que pode acontecer com
   conta só gratuita.

## 2. VM

Em **Compute → Instances → Create instance**:

| Campo | Valor |
|---|---|
| Image | Canonical Ubuntu 24.04 (aarch64) |
| Shape | `VM.Standard.A1.Flex` (Ampere), **4 OCPU, 24 GB** |
| Rede | VCN padrão, sub-rede pública, com IP público |
| SSH | Envie sua chave pública (ou baixe a gerada) |
| Boot volume | 100 GB (o limite gratuito é 200 GB no total) |

Anote o **IP público**.

## 3. Portas 80 e 443

São duas camadas de firewall, e as duas precisam liberar as portas.

1. Na Oracle: **Networking → Virtual Cloud Networks → (sua VCN) → Security Lists → Default** →
   **Add Ingress Rules**: origem `0.0.0.0/0`, TCP, portas de destino `80,443`.
2. Na VM: as imagens Ubuntu da Oracle bloqueiam tudo além do SSH no `iptables`.

```bash
ssh ubuntu@<IP>
```

```bash
sudo iptables -I INPUT 6 -m state --state NEW -p tcp -m multiport --dports 80,443 -j ACCEPT && sudo netfilter-persistent save
```

A porta 8000 do MCP não é aberta: o HTTPS (Caddy) fala com ela por dentro do Docker.

## 4. Docker e projeto

```bash
curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker ubuntu
```

Saia e entre de novo no SSH para o grupo `docker` valer, e então:

```bash
git clone https://github.com/joaoramos-dev/mcp-especialista-esocial.git && cd mcp-especialista-esocial
```

```bash
cp .env.example .env && python3 -c "import secrets; print('MCP_TOKEN=' + secrets.token_urlsafe(32)); print('POSTGRES_PASSWORD=' + secrets.token_urlsafe(24))"
```

Edite o `.env` (`nano .env`):

| Variável | Valor |
|---|---|
| `MCP_TOKEN` | o gerado acima (guarde: é o que o cliente MCP usa) |
| `POSTGRES_PASSWORD` | o gerado acima |
| `MCP_PORTA` | `127.0.0.1:8000` |
| `DOMINIO` | IP com hífens + `.sslip.io`, ex.: `203-0-113-7.sslip.io` (ou um domínio seu apontado para o IP) |

As linhas `DATABASE_URL`, `OLLAMA_HOST` e `ORIGINAIS_DIR` do `.env` são para rodar fora do Docker; o compose
usa os próprios valores.

## 5. Subir tudo

```bash
docker compose --profile servidor --profile https up -d --build
```

O primeiro build no ARM leva alguns minutos, e o `ollama-modelo` baixa o `nomic-embed-text` (cerca de 270 MB).
Confira o HTTPS (o certificado sai na primeira requisição, pode levar alguns segundos):

```bash
curl -s https://<DOMINIO>/health
```

O `restart: unless-stopped` religa tudo se a VM reiniciar.

## 6. Primeira carga da base

A VM sobe com a base vazia, e a ingestão agendada só roda às `INGESTAO_HORARIO` (padrão 03:17, fuso
`America/Sao_Paulo`). Para não esperar, dispare a primeira carga:

```bash
docker compose --profile servidor run -d --name primeira-carga ingestao python -m especialista_esocial.ingestao -v
```

```bash
docker logs -f primeira-carga
```

- A varredura leva cerca de 1 hora (1 requisição por segundo ao gov.br). Em seguida vêm os XSDs e os anexos
  do leiaute; a partir daí `evento`, `campo`, `regra`, `tabela` e `buscar` (por texto) já respondem.
- Os embeddings levam mais tempo. Numa máquina de 4 núcleos x86 foram cerca de 10 horas para a base inteira.
  Saem do mais atual para o mais antigo (S-1.3 primeiro), e a busca por sentido melhora durante a geração.
- Se a ingestão agendada cair no meio dessa carga, a trava no banco impede que as duas rodem juntas.

Quando terminar, remova o container:

```bash
docker rm primeira-carga
```

### Restaurar de um dump (em vez da primeira carga)

Para mudar de servidor sem refazer a carga: gere o dump no servidor antigo (comando de backup em **Operação**, no fim), copie para
a VM com `scp` e, antes do passo 5, suba só o banco e restaure. O `--clean` troca o schema vazio que o compose
cria na primeira subida pelo do dump:

```bash
docker compose up -d --wait postgres
```

```bash
docker compose cp base.dump postgres:/tmp/base.dump && docker compose exec postgres pg_restore -U esocial -d esocial_knowledge --clean --if-exists --no-owner /tmp/base.dump && docker compose exec postgres rm /tmp/base.dump
```

A base de 24/12/2026 dá um dump de 1,1 GB e restaura em uns 4 minutos. Os originais não vão no dump: a
varredura seguinte baixa tudo de novo e guarda os originais do que mudar dali em diante.

## 7. Cliente MCP

```json
{
  "mcpServers": {
    "especialista-esocial": {
      "type": "http",
      "url": "https://<DOMINIO>/mcp",
      "headers": { "Authorization": "Bearer <MCP_TOKEN>" }
    }
  }
}
```

## Operação

| O quê | Comando |
|---|---|
| Acompanhar a ingestão agendada | `docker compose --profile servidor logs -f ingestao` |
| Ver a última varredura | `docker compose exec postgres psql -U esocial -d esocial_knowledge -c "SELECT id, iniciada_em, status, novos, alterados, retirados, falhas FROM varreduras ORDER BY id DESC LIMIT 5"` |
| Rodar a ingestão agora | `docker compose --profile servidor run --rm ingestao python -m especialista_esocial.ingestao -v` |
| Atualizar o código | `git pull && docker compose --profile servidor --profile https up -d --build` |
| Backup da base | `docker compose exec postgres pg_dump -U esocial -d esocial_knowledge -Fc -f /tmp/b.dump && docker compose cp postgres:/tmp/b.dump ./backup-$(date +%F).dump` |
