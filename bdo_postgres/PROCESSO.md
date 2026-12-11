# Processo do projeto `bdo_postgres` — MySQL → PostgreSQL (camada raw)

Documento de registro e **retomada** do projeto. Serve para que uma pessoa (ou uma IA
nova) entenda o estado atual e continue sem perder contexto. Leia do início ao fim.

Atualizado em: 11/12/2026.

---

## 0. Como retomar este projeto (handoff para IA/pessoa)

**Onde fica tudo**
- Projeto: `C:\Alexandre\Repositorios\DaVita\bdo_postgres`
- Repositório Git (raiz): `C:\Alexandre\Repositorios\DaVita`
  - Remoto: `https://github.com/alle-net/DaVita.git`
  - Branch: `master`
  - Último commit relevante: `8b8c826` — "bdo_postgres: ETL MySQL->PostgreSQL (raw)
    com backup, reconciliacao e documentacao"
- Python: `.venv` (Python 3.14.2). Rodar sempre com `.\.venv\Scripts\python.exe`.
- PostgreSQL 18.6: binários em `C:\Program Files\PostgreSQL\18\bin`.

**Credenciais**
- Ficam no `config.json` **local** (NÃO versionado; está no `.gitignore`). Contém a
  conexão MySQL de origem e a conexão PostgreSQL (`davita`).
- O superusuário do cluster é a role `alle-net@live.com` (senha gerenciada pelo
  usuário; não está no repositório). Usar só para administração.
- `config.example.json` mostra a estrutura, sem segredos.

**Estado atual (já concluído)**
- Banco `davita` com schema `raw` criado (dono `davita`).
- `raw.status_conta` carregada com **2.337.439 linhas** (espelho do MySQL) — `batch_id=5`.
- `raw.etl_carga` contém apenas o `batch_id=5` (`SUCESSO`); batches de teste foram limpos.
- Backup funcionando (pasta do SharePoint), rotação `keep=1`.
- Conexão do Excel/Power BI validada com login somente leitura (ver
  `TUTORIAL_OUTRA_MAQUINA.md` e `TUTORIAL_BACKUP.md`).

**Como validar rapidamente que está tudo de pé**
```powershell
$env:PGPASSWORD='<senha do davita>'
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U davita -h 127.0.0.1 -d davita `
  -c "select count(*) from raw.status_conta;" `
  -c "select batch_id,status,linhas_origem,linhas_destino from raw.etl_carga;"
Remove-Item Env:PGPASSWORD
```
Ou, sem gravar nada (só lê a origem MySQL):
```powershell
& ".\.venv\Scripts\python.exe" etl_status_conta.py --dry-run
```

**O que falta / próximo passo**
- Modelo estrela **definido** (dimensões + `fato_status_conta`, cobertura 62/62 colunas):
  ver `sql/modelo_dw.md`. Próxima etapa: criar as **views** sobre `raw.status_conta`.

**Regras de trabalho combinadas com o usuário**
- O usuário pediu para **não criar/alterar nada sem pedido expresso**; aguardar a ordem.
- Preferir mostrar o código/plano antes de executar quando não for pedido explícito.
- Nunca commitar segredos (`config.json` já é ignorado).

**Leitura recomendada antes de mexer**: este documento inteiro +
`TUTORIAL_BACKUP.md` + `TUTORIAL_OUTRA_MAQUINA.md` + `sql/ddl_raw.sql` +
`etl_status_conta.py` + `config.json`.

---

## 1. Objetivo

Extrair a tabela `status_conta` do MySQL (produção) e gravá-la no PostgreSQL como
**cópia espelho** (todas as 62 colunas), acrescentando apenas colunas de controle de
carga (`batch_id` e `insert_em`). A tabela de destino **não guarda histórico**: a cada
execução é esvaziada e recarregada. Antes de cada carga é gerado um **backup de
segurança** do banco, mantendo apenas o mais recente.

Essa camada `raw` é o dado bruto para posterior normalização em um Data Warehouse
(modelo estrela) no schema `dw`.

---

## 2. Ambiente

- Windows 11, Python 3.14.2 em `.venv`.
- PostgreSQL 18.6 (serviço `postgresql-x64-18`, porta 5432).
  - Binários: `C:\Program Files\PostgreSQL\18\bin`.
- Banco do projeto: **`davita`** (o nome antigo `davita_postgres` foi substituído).
- Origem MySQL remota: host `149.28.212.92:3306`, base `nefrolco_davita_panel`,
  tabela `status_conta` (2.337.439 linhas, 62 colunas).
- Pasta de backup sincronizada com o SharePoint:
  `C:\Users\alexandresilva3\OneDrive - DaVita\Ciclo da Receita - Backups`.
- IP desta máquina na rede: `10.235.4.20` (para acesso de outra máquina).

---

## 3. Decisões de arquitetura

### 3.1 Python em vez de Pentaho
Optou-se por **Python** (PyMySQL + psycopg) em vez do Pentaho PDI: o ambiente já
estava preparado, o volume é tranquilo para `COPY`, e o Pentaho adicionaria
JVM/peso e complexidade sem ganho.

### 3.2 Estratégia de carga (espelho com full replace)
Inicialmente cogitou-se manter histórico por carga (append). O requisito final foi
ser um **espelho**: esvaziar (`TRUNCATE`) e recarregar todos os dados a cada execução.
- Falha na carga = **rollback transacional** (dados antigos preservados).
- Reexecução gera novo `batch_id` e novo `insert_em`.
- Sem retenção de dados no banco; o histórico fica nos arquivos de backup.
- A extração é **sem filtro** (`SELECT * FROM status_conta` → tabela inteira, ~2,3 mi).

### 3.3 Backup
Antes de truncar, é gerado um `pg_dump` (formato custom `-Fc`) do banco, validado com
`pg_restore --list` e movido para a pasta do SharePoint. A rotação mantém **1** backup
(o mais novo). O backup representa o estado **imediatamente anterior** à última carga.
Detalhes em `TUTORIAL_BACKUP.md`.

---

## 4. Banco de dados (PostgreSQL)

### 4.1 Papéis e permissões
- `davita`: login dono do projeto (não é superusuário); dono dos schemas `raw` e `dw`
  e das tabelas. É o usuário do ETL e do `pg_dump`.
- `alle-net@live.com`: superusuário usado para administração (criar schema, conceder).
- `bruno.medeiros@davita.com`: login **somente leitura** com acesso apenas à view
  `dw.vw_teste` (teste de Excel). Padrão a repetir para os demais usuários.
- Concedido `pg_read_all_data` a `davita` (necessário para o `pg_dump` ler objetos de
  outros donos, ex.: sequências de tabelas de teste).

### 4.2 Objetos criados (schema `raw`)
Arquivo: `sql/ddl_raw.sql` (idempotente, rodar como `davita`).

- `raw.seq_batch`: sequência para o `batch_id` (um valor por carga).
- `raw.status_conta`: 62 colunas espelho do MySQL + `batch_id bigint NOT NULL` +
  `insert_em timestamptz NOT NULL`. Todas as colunas de origem são anuláveis (camada
  tolerante).
- `raw.etl_carga`: log de cargas:
  `batch_id` (PK), `iniciado_em`, `finalizado_em`, `linhas_origem`, `linhas_destino`,
  `status` (`INICIADO`/`SUCESSO`/`ERRO`), `mensagem`, `backup_arquivo`.
- Índices: `ix_status_conta_batch_id`, `ix_status_conta_insert_em`.

### 4.3 Mapeamento de tipos MySQL → PostgreSQL
Gerado a partir do `information_schema` do MySQL:
- `int unsigned` → `bigint`; `bigint` → `bigint`.
- `decimal(p,s)` → `numeric(p,s)`.
- `varchar(n)`/`char(n)` → `varchar(n)`/`char(n)`.
- `date` → `date`; `datetime`/`timestamp` → `timestamp`.
- `enum`/`set` → `text`.
- Nomes de coluna sempre entre aspas (ex.: `"update"`, palavra reservada no Postgres).
- Datas inválidas do MySQL (`0000-00-00`, `0000-01-01`, meses/dias `00`) são
  convertidas para `NULL` na extração.

### 4.4 Objetos de teste (schema `dw`)
- `dw.teste` (tabela de teste) e `dw.vw_teste` (view) criados durante testes iniciais de
  conexão/Excel. Não fazem parte do ETL de produção; podem ser removidos quando não forem
  mais úteis (a view é usada como exemplo de acesso somente leitura).

---

## 5. Arquivos do projeto

| Arquivo | Função |
|---|---|
| `etl_status_conta.py` | Script ETL (extração, backup, carga, conciliação, rotação). |
| `config.json` | Configuração local (credenciais) — **ignorado pelo Git**. |
| `config.example.json` | Modelo de configuração (sem segredos), versionado. |
| `queries/ecc.sql` | Query de extração: `SELECT * FROM status_conta` (sem filtro). |
| `sql/ddl_raw.sql` | DDL do schema `raw` (sequência, tabelas, índices). |
| `requirements.txt` | Dependências: `PyMySQL`, `psycopg[binary]`. |
| `TUTORIAL_OUTRA_MAQUINA.md` | Preparar outra máquina (Excel/Power BI, Npgsql, firewall). |
| `TUTORIAL_BACKUP.md` | Backup/restauração do banco (manual e automático). |
| `PROCESSO.md` | Este documento (registro e retomada). |

> Segredos **não** vão para o Git: `config.json` está no `.gitignore`.

---

## 6. Configuração (`config.json` / `config.example.json`)

Estrutura:
```json
{
  "mysql":   { "host": "...", "port": 3306, "user": "...", "password": "...",
               "database": "...", "charset": "utf8mb4", "query_file": "queries/ecc.sql" },
  "postgres":{ "host": "127.0.0.1", "port": 5432, "database": "davita",
               "user": "davita", "password": "...", "schema": "raw" },
  "backup":  { "dir": "<pasta sincronizada>", "pg_bin": "<...\\PostgreSQL\\18\\bin>",
               "keep": 1 },
  "etl":     { "batch_size": 20000 }
}
```

---

## 7. Fluxo do ETL (`etl_status_conta.py`)

1. Lê `config.json` e a query (`queries/ecc.sql`).
2. Conecta no MySQL e obtém a lista/ordem/tipos das 62 colunas via `information_schema`.
3. Conecta no PostgreSQL; valida a existência dos objetos do schema `raw`.
4. Reserva um `batch_id` (`nextval('raw.seq_batch')`) e registra linha `INICIADO` em
   `raw.etl_carga`.
5. **Backup** (se não for `--no-backup`): `pg_dump -Fc` do banco → arquivo temporário →
   validação (`pg_restore --list` + tamanho > 0) → move para a pasta sincronizada com o
   nome `backup_yyyyMMdd-hhmm.dump`.
6. Abre **transação**:
   - `TRUNCATE raw.status_conta`;
   - lê o MySQL em lotes (`SSCursor`, `batch_size`) e grava via `COPY` (`write_row`);
   - sanitiza datas inválidas para `NULL`;
   - define `batch_id` e `insert_em` (mesmos para toda a carga);
   - conta as linhas no destino e **concilia** com as linhas lidas (igual? senão erro);
   - atualiza `raw.etl_carga` como `SUCESSO`.
7. `COMMIT`. Em qualquer erro antes do commit → **rollback** e `raw.etl_carga` recebe
   `ERRO` (em transação separada).
8. Após sucesso: **rotação de backup** (mantém o mais novo, apaga os antigos).

### Como executar
```powershell
& ".\.venv\Scripts\python.exe" etl_status_conta.py
```
Opções:
- `--dry-run`: só lê o MySQL (conta linhas/colunas), sem gravar.
- `--limit N`: carga de teste com N linhas.
- `--no-backup`: não gera/rotaciona backup.

> Observação de desempenho: a leitura depende da banda até o MySQL remoto. A carga
> completa levou ~13 min. O PyMySQL deste ambiente **não** suporta compressão
> (`NotImplementedError`), então não há ganho por aí.

---

## 8. Backup e rotação

Resumo (detalhes e comandos em `TUTORIAL_BACKUP.md`):
- `pg_dump -Fc` do banco `davita`; nome `backup_yyyyMMdd-hhmm.dump`; pasta do SharePoint.
- Validação com `pg_restore --list` antes de mover.
- Rotação `keep=1` após sucesso da carga.
- Para recuperação em máquina nova, guardar também `pg_dumpall --globals-only` (roles),
  `postgresql.conf`, `pg_hba.conf` e o `config.json`.

---

## 9. Validação / resultados da carga real

Carga executada com sucesso (`batch_id=5`), conciliada com a origem:

| Métrica | Origem (MySQL) | Destino (`raw.status_conta`) |
|---|---|---|
| Linhas | 2.337.439 | 2.337.439 |
| Soma `vl_conta` | 1.465.206.944,32 | 1.465.206.944,32 |
| min(id) / max(id) | 1 / 2.366.927 | 1 / 2.366.927 |

- Datas de nascimento inválidas convertidas para `NULL`: 40.259.
- Tamanho: tabela ≈ 1.210 MB; banco ≈ 1.218 MB.
- Tempo da carga completa: ~13 minutos.
- Backup pré-carga gerado (0,4 MB, pois o banco ainda era pequeno); execuções
  seguintes gerarão backup do tamanho atual do banco (comprimido).

---

## 10. Problemas encontrados e soluções

- **`psycopg` ausente**: instalado `psycopg[binary]` (wheel cp314 OK).
- **`pg_dump` sem permissão** em sequência de tabela de outro dono
  (`teste_id_seq`): concedido `pg_read_all_data` à role `davita`.
- **Datas "zero"/inválidas do MySQL** (ex.: `0000-01-01`) quebravam o `COPY`:
  sanitização por tipo de coluna (data/timestamp) convertendo inválidas para `NULL`.
- **Compressão do PyMySQL indisponível** (`NotImplementedError`): removida a opção;
  a transferência depende da banda até o MySQL remoto.
- **Excel: "conector exige componentes"**: instalar **Npgsql 4.0.17** com
  "Npgsql GAC Installation" (ver `TUTORIAL_OUTRA_MAQUINA.md`). Power BI já traz embutido.
- **View não encontrada no Excel** (`vw_teste`): qualificar com o schema
  (`SELECT * FROM dw.vw_teste`), pois o schema padrão não é `dw`.
- **`ALTER ROLE` via PowerShell**: aspas do identificador com `@` são engolidas; usar
  SQL via stdin/arquivo (ver histórico do projeto).

---

## 11. Conexão no Excel / Power BI

- Servidor: `127.0.0.1` (mesma máquina) ou `10.235.4.20` (outra máquina na rede).
- Banco: `davita`; Porta: `5432`.
- Login individual somente leitura (ex.: `bruno.medeiros@davita.com`).
- Objeto: `dw.vw_teste` (ou tabelas/views do `raw`).
- Pré-requisitos para outra máquina: Npgsql 4.0.17 no GAC (Excel), liberação no
  `pg_hba.conf`, firewall TCP 5432 e `listen_addresses='*'` (ver
  `TUTORIAL_OUTRA_MAQUINA.md`).

---

## 12. Modelo estrela (`dw`) — definido

Desenho completo e mapa de cobertura 62/62 em [`sql/modelo_dw.md`](sql/modelo_dw.md). Resumo:

- **Fato** `dw.fato_status_conta`: grão = `id` (2.337.439). Medida `vl_conta`;
  chaves degeneradas (`id_atendimento`, `nr_atendimento`, `nr_interno_conta`,
  `id_faturamento`, `nr_autorizacao`, `nr_guia`, `nr_remessa`, `lote`, `protocolo`,
  `nr_titulo`, `nota_fiscal`, `tem_anexo`, `update`); auditoria (`criado_em`,
  `atualizado_em`, `charge`, `insert_in`).
- **Dimensões (grão composto = cardinalidade exata):** `dim_estabelecimento` (83),
  `dim_convenio` (2.398), `dim_plano` (726), `dim_hospital` (792),
  `dim_paciente` (199.439), `dim_status_conta` (3), `dim_status_autorizacao` (5),
  `dim_etapa` (8), `dim_procedimento` (134), `dim_medico` (1.155),
  `dim_usuario` (1.338, role-playing ×6), `dim_setor` (19, role-playing ×6),
  `dim_tempo` (2.158, role-playing ×9).
- **Cobertura:** 62/62 colunas originais mapeadas (as 2 de controle ficam na fato).
- **Implementação:** views sobre `raw.status_conta` — a carga é full replace e atômica,
  logo a integridade é garantida por construção e não há surrogate a persistir.
  Surrogate determinística (`dense_rank`) na view; opcional materializar para performance.

## 13. Próximos passos

1. Criar as views de dimensão e a view da fato em `dw` (conforme `sql/modelo_dw.md`).
2. Criar views de consumo e os logins somente leitura definitivos (um por pessoa).
3. Opcional: avaliar `MATERIALIZED VIEW`/particionamento se o consumo crescer.
