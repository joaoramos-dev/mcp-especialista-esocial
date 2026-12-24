# Rodar no próprio computador (Windows)

A MCP inteira roda no seu PC pelo Docker: banco, Ollama (busca por sentido) e a ingestão diária. O Claude Desktop
abre o servidor MCP por STDIO quando precisa, então não há porta exposta nem token. A MCP responde enquanto o PC
estiver ligado, e só para quem usa esse PC.

## 1. O que instalar

- **Docker Desktop**, com o backend WSL 2 (o padrão). Em *Settings → General*, marque *Start Docker Desktop when you
  sign in*: é isso que traz o banco e a ingestão de volta depois de reiniciar o PC.
- **Git for Windows**.
- **Claude Desktop** (ou Claude Code).

Espaço em disco: cerca de 10 GB (imagens, banco de 2,2 GB, originais de 1,3 GB e o modelo de embeddings).

## 2. Baixar o projeto

No PowerShell, na pasta onde quer guardar o projeto (por exemplo, `C:\Users\<você>`):

```powershell
git clone https://github.com/joaoramos-dev/mcp-especialista-esocial.git
```

```powershell
cd mcp-especialista-esocial
```

```powershell
copy .env.example .env
```

No `.env`, troque `INGESTAO_HORARIO` por um horário em que o PC costuma estar ligado (por exemplo `12:17`). Se o PC
estiver desligado ou suspenso no horário, a ingestão do dia roda assim que ele voltar. `MCP_TOKEN` fica vazio: ele só
vale para o servidor em HTTP.

## 3. Subir o banco e a ingestão

```powershell
docker compose --profile servidor build
```

```powershell
docker compose --profile servidor up -d postgres ollama ollama-modelo ingestao
```

O serviço `mcp` (HTTP) não sobe aqui: o Claude Desktop abre o servidor por conta própria.

Com a base vazia, a primeira carga começa sozinha. Acompanhe:

```powershell
docker compose logs -f ingestao
```

- A varredura leva cerca de 1 hora (1 requisição por segundo ao gov.br). Depois vêm os XSDs e os anexos do leiaute;
  a partir daí `evento`, `campo`, `regra`, `tabela` e `buscar` (por texto) já respondem.
- Os embeddings levam horas (cerca de 10 numa CPU de 4 núcleos), do S-1.3 para trás. A busca por sentido melhora
  durante a geração. Pode desligar o PC no meio: o que já foi gerado fica, e o resto continua na próxima ingestão.

## 4. Ligar no Claude Desktop

Abra `%APPDATA%\Claude\claude_desktop_config.json` (no Claude Desktop: *Settings → Developer → Edit Config*) e acrescente
o servidor, trocando o caminho pelo da sua pasta. No JSON, cada `\` do caminho vira `\\`:

```json
{
  "mcpServers": {
    "especialista-esocial": {
      "command": "docker",
      "args": [
        "compose", "-f", "C:\\Users\\<você>\\mcp-especialista-esocial\\docker-compose.yml",
        "--profile", "servidor", "run", "--rm", "-T", "mcp",
        "python", "-m", "especialista_esocial"
      ]
    }
  }
}
```

Feche o Claude Desktop pela bandeja do sistema e abra de novo. Peça "qual o status da base do eSocial?": a tool
`status_base` responde com a última varredura e as contagens.

No Claude Code, o equivalente é:

```powershell
claude mcp add especialista-esocial -- docker compose -f C:\Users\<você>\mcp-especialista-esocial\docker-compose.yml --profile servidor run --rm -T mcp python -m especialista_esocial
```

## Operação

| Tarefa | Comando |
|---|---|
| Ver a ingestão | `docker compose logs -f ingestao` |
| Rodar a ingestão agora | `docker compose --profile servidor run --rm ingestao python -m especialista_esocial.ingestao -v` |
| Atualizar o código | `git pull`, depois os dois comandos do passo 3 |
| Parar tudo | `docker compose --profile servidor down` (os dados ficam nos volumes) |
| Backup do banco | `docker compose exec postgres pg_dump -U esocial -Fc esocial_knowledge -f /tmp/base.dump` e `docker compose cp postgres:/tmp/base.dump .` |

Os dados ficam nos volumes do Docker (`pgdata`, `originais`, `ollama`). `down -v` apaga a base inteira.
