# Tutorial: backup e restauração do banco `davita` (PostgreSQL)

Guia de como o backup do projeto funciona, como fazer backup manual, como restaurar e
como recuperar em outra máquina.

> Resumo: o próprio ETL (`etl_status_conta.py`) gera o backup automaticamente antes de
> cada carga. Mantém **apenas o backup mais recente** na pasta do SharePoint. Este
> tutorial cobre também o backup manual e a restauração.

## Dados do ambiente

| Item | Valor |
|---|---|
| Banco | `davita` |
| Servidor | `127.0.0.1:5432` |
| Usuário do ETL | `davita` |
| Binários PostgreSQL | `C:\Program Files\PostgreSQL\18\bin` |
| Pasta de backup (sincronizada) | `C:\Users\alexandresilva3\OneDrive - DaVita\Ciclo da Receita - Backups` |
| Padrão de nome | `backup_yyyyMMdd-hhmm.dump` |
| Retenção | 1 (o mais novo) |

> Credenciais ficam no `config.json` local (não versionado). Nunca grave senhas neste
> arquivo.

---

## 1. Backup automático (dentro do ETL)

A cada execução de:

```powershell
& ".\.venv\Scripts\python.exe" etl_status_conta.py
```

o script faz, **antes de truncar a tabela**:

1. `pg_dump -Fc` do banco `davita` para um arquivo temporário local.
2. Valida o arquivo com `pg_restore --list` (e tamanho > 0).
3. Move para a pasta sincronizada com o nome `backup_yyyyMMdd-hhmm.dump`.
4. Após a carga ter sucesso (`COMMIT`), apaga os backups antigos (mantém 1).

Para pular o backup numa execução de teste:
```powershell
& ".\.venv\Scripts\python.exe" etl_status_conta.py --no-backup
```

> O backup é do estado **anterior** à carga. Se a carga falhar, há rollback e a carga
> não altera os dados; o backup permanece intacto.

---

## 2. Backup manual (sob demanda)

Se precisar gerar um backup sem rodar a carga, use o `pg_dump` direto. (Peça a senha
do usuário `davita` ou use `pgpass.conf`.)

```powershell
$ts = Get-Date -Format "yyyyMMdd-HHmm"
$dest = "C:\Users\alexandresilva3\OneDrive - DaVita\Ciclo da Receita - Backups"
$pg   = "C:\Program Files\PostgreSQL\18\bin"

& "$pg\pg_dump.exe" -h 127.0.0.1 -p 5432 -U davita -d davita -Fc -f "$env:TEMP\davita_$ts.dump"

# valida
& "$pg\pg_restore.exe" --list "$env:TEMP\davita_$ts.dump" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Backup invalido" }

# move para a pasta sincronizada
Move-Item -Force "$env:TEMP\davita_$ts.dump" "$dest\backup_$ts.dump"

# (opcional) rotação: manter apenas os 1 mais recentes
Get-ChildItem "$dest\backup_*.dump" | Sort-Object LastWriteTime -Descending |
  Select-Object -Skip 1 | Remove-Item -Force
```

---

## 3. Backup das roles/usuários (globais)

O `pg_dump` do banco **não** inclui logins/roles. Guarde também a definição das roles
(necessário para recuperar em máquina nova). Rodar como superusuário:

```powershell
& "$pg\pg_dumpall.exe" -h 127.0.0.1 -p 5432 -U "alle-net@live.com" --globals-only `
  -f "C:\Users\alexandresilva3\OneDrive - DaVita\Ciclo da Receita - Backups\globals.sql"
```

Guarde junto também `postgresql.conf` e `pg_hba.conf` e o próprio `config.json` (em
local seguro).

---

## 4. Restauração (no mesmo servidor)

Restaurar o banco a partir de um dump para um banco novo (recomendado, para não
sobrescrever o atual):

```powershell
& "$pg\createdb.exe" -h 127.0.0.1 -p 5432 -U "alle-net@live.com" davita_restore
& "$pg\pg_restore.exe" -h 127.0.0.1 -p 5432 -U "alle-net@live.com" `
  -d davita_restore -Fc "C:\Users\alexandresilva3\OneDrive - DaVita\Ciclo da Receita - Backups\backup_XXXX.dump"
```

Verifique a restauração:
```sql
select count(*) from raw.status_conta;
select * from raw.etl_carga order by batch_id;
```

---

## 5. Recuperação em outra máquina (desastre)

1. Instalar **PostgreSQL 18** (mesma major).
2. Recriar as roles executando `globals.sql` como superusuário:
   ```powershell
   & "$pg\psql.exe" -h 127.0.0.1 -U postgres -d postgres -f "globals.sql"
   ```
3. Criar o banco e o schema, e restaurar:
   ```powershell
   & "$pg\createdb.exe" -h 127.0.0.1 -U "alle-net@live.com" davita
   & "$pg\psql.exe" -h 127.0.0.1 -U "alle-net@live.com" -d davita -c "CREATE SCHEMA IF NOT EXISTS raw AUTHORIZATION davita;"
   & "$pg\pg_restore.exe" -h 127.0.0.1 -U "alle-net@live.com" -d davita -Fc "backup_XXXX.dump"
   ```
4. Copiar o `config.json` (ou recriar a partir do `config.example.json`).
5. Copiar o projeto do Git e recriar o `.venv`:
   ```powershell
   py -m venv .venv
   & ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
   ```
6. Testar: `& ".\.venv\Scripts\python.exe" etl_status_conta.py --dry-run`.

---

## 6. Segurança

- Os dumps contêm dados sensíveis (saúde). Restrinja o acesso à pasta/biblioteca do
  SharePoint.
- Prefira manter uma cópia local recente (restauração rápida) + a cópia na nuvem.
- Não versione dumps nem `config.json` no Git (já ignorados).
- Confirme que o OneDrive **sincronizou** o arquivo (só o arquivo local não protege
  contra falha de disco).

---

## 7. Problemas comuns

| Sintoma | Causa | Solução |
|---|---|---|
| `pg_dump` erro de permissão em sequência | usuário sem leitura em objeto de outro dono | conceder `pg_read_all_data` (já concedido a `davita`) |
| `password authentication failed` | senha errada / senha salva | informar a senha correta (ou `pgpass.conf`) |
| Backup não aparece na pasta | .partial não foi movido / falha de sync | verificar log do ETL e status do OneDrive |
| Restauração sem as roles | `pg_dump` não inclui roles | restaurar `globals.sql` antes do dump do banco |
