# MCP Especialista eSocial

Servidor MCP que dá a agentes de IA acesso a toda a documentação oficial do eSocial, de todas as versões, com o histórico do que mudou.

## Documentos e captura

**Documento**:
Tudo o que tem URL própria no site do eSocial (página, PDF, ZIP, XSD, planilha) ou está dentro de um ZIP capturado.
_Avoid_: fonte, arquivo, página (para o caso geral)

**Captura**:
Uma cópia do conteúdo de um documento, identificada pelo SHA-256. Conteúdo diferente gera uma captura nova, e as anteriores ficam guardadas.
_Avoid_: versão (do documento), snapshot

**Retirado**:
Situação do documento que sumiu do site: continua na base com todas as suas capturas.
_Avoid_: excluído, apagado, removido

**Varredura**:
Uma passada completa pelo site do eSocial que baixa cada documento e compara o SHA-256 com a última captura.
_Avoid_: crawl, scraping, sincronização

**Ingestão**:
A varredura mais as etapas que estruturam o que ela capturou (pacotes, anexos, trechos). É o único caminho pelo qual algo entra na base.
_Avoid_: importação, carga

**Trecho**:
Pedaço do texto de uma captura usado na busca, com a seção de onde veio.
_Avoid_: chunk, fragmento

## A norma

**Leiaute**:
A especificação dos eventos do eSocial numa versão, identificada pelo número (2.0, 2.5, S-1.0, S-1.3). Sempre "leiaute S-1.3", nunca só "versão".
_Avoid_: layout, versão (sozinha)

**NT (Nota Técnica)**:
Alteração oficial de um leiaute, numerada NN/AAAA. Um leiaute acumula NTs ao longo da vida.
_Avoid_: nota (sozinha)

**NO (Nota Orientativa)**:
Alteração oficial do MOS, numerada NN/AAAA.
_Avoid_: nota (sozinha)

**MOS (Manual de Orientação do eSocial)**:
O manual das regras de negócio para preencher os eventos, publicado por leiaute e consolidado até uma NO.
_Avoid_: manual (sozinho), manual de orientação

**Manual do Desenvolvedor**:
O manual técnico de transmissão (web services, assinatura, lotes), com numeração própria (1.0 a 1.16), independente da do leiaute.
_Avoid_: MOS, MOD, manual (sozinho)

**Pacote**:
O conjunto de XSDs publicado para um leiaute até uma NT, com data de produção.
_Avoid_: esquema, versão do XSD, schema

**Data de produção**:
Data a partir da qual o ambiente de produção do eSocial aceita um pacote.
_Avoid_: data de vigência, data de publicação

**Republicação**:
O mesmo pacote (mesmo leiaute e data de produção) publicado de novo, com outra NT ou só com correções. A publicação mais recente substitui as anteriores, que continuam no site.
_Avoid_: nova versão do pacote

**Cadeia**:
A sequência de pacotes da norma, um por leiaute e data de produção (a publicação mais recente), em ordem de leiaute e data. É o eixo da linha do tempo.
_Avoid_: histórico de pacotes, lista de versões

**Pacote programado**:
Pacote já publicado cuja data de produção ainda não chegou.
_Avoid_: próxima versão, pacote futuro

**Vigência**:
A norma em vigor numa data: o pacote em produção naquela data e os anexos do mesmo leiaute até a NT desse pacote. Toda resposta sobre eventos, campos, regras e tabelas vem de uma única vigência.
_Avoid_: foto da norma, versão vigente

**Anexo**:
Documento publicado com um leiaute até uma NT: Anexo I (Tabelas) ou Anexo II (Regras), em HTML ou PDF.
_Avoid_: apêndice

**Evento**:
Um tipo de mensagem do eSocial, identificado pelo código S-NNNN (S-1200, S-2230).
_Avoid_: registro, mensagem, leiaute (para o evento)

**Campo**:
Um elemento ou atributo do XML de um evento, identificado pelo caminho.
_Avoid_: tag, elemento, nó

**Grupo**:
Campo que contém outros campos.
_Avoid_: bloco, seção

**Caminho**:
A sequência de grupos da raiz do evento até o campo (`evtMonit/exMedOcup/aso/medico/nisMed`). Dois campos com o mesmo nome em grupos diferentes são campos diferentes.
_Avoid_: xpath, path

**Tipo**:
Tipo simples nomeado no `tipos.xsd`, com sua restrição (tamanho, padrão, valores permitidos).
_Avoid_: domínio, enum

**Regra**:
Regra de validação do Anexo II, nomeada `REGRA_...`, aplicada a um ou mais eventos.
_Avoid_: validação (para a regra)

**Validação**:
O texto que acompanha um campo no leiaute sob "Validação:", com as condições do próprio campo.
_Avoid_: regra (para esse texto)

**Tabela**:
Tabela do Anexo I, numerada (Tabela 01 – Categorias de Trabalhadores), com códigos e descrições.
_Avoid_: tabela de domínio, domínio

## Mudanças

**Mudança no site**:
Documento novo, com captura nova ou retirado desde uma data.
_Avoid_: atualização, novidade

**Mudança na norma**:
Diferença entre dois pacotes (e seus anexos): eventos, campos, regras e tabelas que entraram, saíram ou mudaram.
_Avoid_: diff de versão, alteração de leiaute

**Linha do tempo**:
O histórico de um campo ou evento ao longo da cadeia: em que pacote apareceu, o que mudou e em que pacote saiu.
_Avoid_: histórico de versões, changelog

**Campo movido**:
Campo que muda de grupo entre dois pacotes mantendo o nome: uma mudança só, não a saída de um campo e a entrada de outro.
_Avoid_: campo renomeado (quando só o grupo mudou)
