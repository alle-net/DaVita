# Tutorial: preparar outra máquina para acessar o PostgreSQL (Excel / Power BI)

Este guia explica como liberar o servidor PostgreSQL que está nesta máquina e como
preparar uma **outra máquina** (cliente) para consultar o banco `davita`.

> Resumo: as configurações de **servidor** (`pg_hba.conf` e firewall) são feitas
> **uma única vez na máquina do servidor**. Na máquina cliente basta instalar o
> **Npgsql** (para Excel) e conectar.

## Dados de conexão

| Item        | Valor                                  |
|-------------|----------------------------------------|
| Servidor    | `10.235.4.20` (na mesma máquina: `127.0.0.1`) |
| Porta       | `5432`                                 |
| Banco       | `davita`                               |
| Objeto      | view `dw.vw_teste`                     |
| Login       | individual, somente leitura (criar por pessoa) |

> Nunca grave senhas neste arquivo nem no Git. Cada pessoa deve ter o **seu próprio
> login somente leitura** e receber a senha por canal seguro.

---

## Parte 1 — Configurações no SERVIDOR (máquina 10.235.4.20)

Faça esta parte apenas uma vez, com uma conta de Administrador do Windows.

### 1.1 Confirmar `listen_addresses`

Arquivo: `C:\Program Files\PostgreSQL\18\data\postgresql.conf`

Deve conter:

```conf
listen_addresses = '*'
```

Se alterar, recarregue o serviço (ver 1.3).

### 1.2 Liberar o acesso no `pg_hba.conf`

Arquivo: `C:\Program Files\PostgreSQL\18\data\pg_hba.conf`
(abrir com Notepad **Executar como administrador**).

Adicione uma linha liberando a rede/IP do cliente. Exemplo liberando a sub-rede:

```conf
host    davita    all    10.235.4.0/23    scram-sha-256
```

Ou liberando apenas a máquina cliente específica (mais seguro):

```conf
host    davita    all    10.235.4.50/32    scram-sha-256
```

> Prefira o IP/`/32` da máquina cliente. Evite liberar para todos.

### 1.3 Recarregar a configuração

Via psql (como superusuário):

```sql
SELECT pg_reload_conf();
```

Ou reiniciando o serviço:

```powershell
Restart-Service postgresql-x64-18
```

### 1.4 Abrir a porta no Firewall do Windows

PowerShell **como Administrador**:

```powershell
New-NetFirewallRule -DisplayName "PostgreSQL 5432" `
  -Direction Inbound -Protocol TCP -LocalPort 5432 `
  -Action Allow -Profile Domain,Private
```

Ou pela interface: `wf.msc` → Regras de Entrada → Nova Regra → Porta → TCP `5432`
→ Permitir → Perfis Domain/Private.

> Evite liberar o perfil "Público".

---

## Parte 2 — Preparar a MÁQUINA CLIENTE

### 2.1 Para Excel: instalar o Npgsql 4.0.17

O Excel só consegue usar o conector nativo "Banco de dados PostgreSQL" com o
**Npgsql 4.0.17** instalado no GAC. Versões 4.1+ não são suportadas pelo Excel.

- Instalador: `Npgsql-4.0.17.msi`
  (download: https://github.com/npgsql/npgsql/releases/download/v4.0.17/Npgsql-4.0.17.msi)
- Ao instalar, **marque obrigatoriamente** a opção **"Npgsql GAC Installation"**.
- Feche e reabra o Excel após instalar.
- Confira a arquitetura: o Office desta rede é **x64**, use o MSI correspondente.

> O **Power BI Desktop** já vem com o Npgsql embutido — não precisa instalar nada.

### 2.2 Testar a conectividade de rede

No PowerShell da máquina cliente:

```powershell
Test-NetConnection 10.235.4.20 -Port 5432
```

`TcpTestSucceeded : True` indica que rede/firewall estão OK.

---

## Parte 3 — Conectar no Excel (conector nativo)

1. Excel → **Dados** → **Obter Dados** → **De Banco de Dados** →
   **Banco de dados PostgreSQL**.
2. Preencha:
   - **Servidor:** `10.235.4.20`
   - **Banco de Dados:** `davita`
3. Em **Opções avançadas**, no campo **Instrução SQL (opcional)**, informe
   (sempre com o schema):

   ```sql
   select * from dw.vw_teste
   ```

   > Sem o prefixo `dw.`, o PostgreSQL procura em `public` e retorna
   > "relation vw_teste does not exist".
4. Na autenticação, informe o **usuário individual** (ex.:
   `nome.sobrenome@davita.com`) e a senha.
5. Se aparecer aviso de conexão **não criptografada**, clique **OK** (servidor sem SSL).
6. Carregar a tabela no Excel.

Alternativa: deixar o SQL em branco e usar o **Navegador** (Navigator), escolhendo
o schema `dw` → **Views** → `vw_teste`.

### Alternativa por ODBC

Se não for possível instalar o Npgsql, o driver
**"PostgreSQL ODBC Driver (UNICODE) 64-bit"** já está instalado no servidor; pode
ser usado como plano B. Mas o padrão do projeto é o **conector nativo**.

---

## Parte 4 — Conectar no Power BI

1. Power BI Desktop → **Obter Dados** → **Banco de dados PostgreSQL**.
2. Servidor: `10.235.4.20` | Banco: `davita`.
3. Usuário/senha individuais.
4. Escolher o schema `dw` → view `vw_teste` (ou usar o SQL qualificado).

---

## Parte 5 — Logins somente leitura (criados no servidor)

Cada pessoa deve ter o seu próprio login, somente leitura e com acesso às views.
Modelo de criação (rodar como administrador no servidor):

```sql
CREATE ROLE "nome.sobrenome@davita.com" LOGIN PASSWORD 'SENHA_FORTE'
  NOSUPERUSER NOCREATEDB NOCREATEROLE;

ALTER ROLE "nome.sobrenome@davita.com" SET default_transaction_read_only = on;

GRANT CONNECT ON DATABASE davita TO "nome.sobrenome@davita.com";
GRANT USAGE ON SCHEMA dw TO "nome.sobrenome@davita.com";
GRANT SELECT ON dw.vw_teste TO "nome.sobrenome@davita.com";
```

> Para conceder SELECT em todas as views de `dw` de uma vez, use o bloco `DO`
> que percorre `pg_class` com `relkind = 'v'` no schema `dw`.
>
> Observação: a view executa com os privilégios do **dono** dela. O dono precisa
> de `SELECT` na tabela-base, senão a view retorna "permission denied".

---

## Parte 6 — Solução de problemas

| Sintoma | Causa provável | Solução |
|---|---|---|
| "password authentication failed" | senha errada / senha salva antiga | redigitar a senha; no pgAdmin/Excel limpar senha salva |
| "relation vw_teste does not exist" | falta o schema | usar `dw.vw_teste` ou `SET search_path TO dw, public` |
| "Antes de ser usado, este conector exige componentes" | Npgsql ausente | instalar Npgsql 4.0.17 com "GAC Installation" e reabrir o Excel |
| "connection refused"/timeout | firewall ou `pg_hba.conf` | abrir porta 5432 e liberar o IP no `pg_hba.conf` |
| "permission denied for table ..." | view sem SELECT na base | `GRANT SELECT ON dw.teste TO <dono_da_view>` |
| não aparece a view no Navegador | está em `public` | procurar em `dw` → Views |

---

## Checklist rápido

Servidor (10.235.4.20):
- [ ] `listen_addresses = '*'`
- [ ] linha no `pg_hba.conf` com IP/sub-rede do cliente
- [ ] `SELECT pg_reload_conf();`
- [ ] regra de firewall TCP 5432

Cliente:
- [ ] Npgsql 4.0.17 no GAC (somente Excel)
- [ ] `Test-NetConnection 10.235.4.20 -Port 5432` OK
- [ ] Excel/Power BI conectando com login individual
- [ ] SQL `select * from dw.vw_teste`
