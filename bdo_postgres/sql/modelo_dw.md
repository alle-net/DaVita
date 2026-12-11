# Modelo DW — Dimensões e Fato (`raw.status_conta`)

Documento de trabalho do modelo estrela no schema `dw`.
Fonte: `raw.status_conta` — espelho **full replace** do MySQL (**62 colunas originais** +
2 de controle de carga = **64 colunas** no banco).

- Linhas de origem: **2.337.439**
- Cardinalidades: **`COUNT(DISTINCT ...)` exato** (não usar `pg_stats`, que está desatualizado)
- Cobertura: **62/62 colunas originais** — mapa completo na seção 4
- PostgreSQL 18

**Decisão de implementação:** a carga é **full replace** e **atômica** (`TRUNCATE` + `COPY`
numa única transação), então as dimensões e a fato serão **views sobre `raw.status_conta`**.
A integridade é garantida por construção e não há surrogate a persistir entre cargas.
Se o consumo pesar, materializar (`MATERIALIZED VIEW` + `REFRESH` ao fim da carga).

Convenções:
- `nk_*` = chave de negócio (conjunto de colunas que identifica a linha da dimensão).
- `sk_*` = surrogate gerada na view com `dense_rank() OVER (ORDER BY ...)` determinístico.
- Dimensões *role-playing* (usuário, setor, tempo) são **uma única dimensão** referenciada
  por vários papéis na fato.

---

## 1. Dimensões

### `dw.dim_estabelecimento`
- **Grão (NK):** `(id_empresa, cd_estabelecimento, ds_estabelecimento)` — **83** linhas
- Colunas: `id_empresa`, `cd_estabelecimento`, `ds_estabelecimento`
- Obs.: `id_empresa` isolado = 82, mas o `101` cobre "DaVita Perdizes" e "DaVita Pompeia";
  `cd_estabelecimento` = 81 (cd 268 cobre os dois). O grão composto é 83.

### `dw.dim_convenio`
- **Grão (NK):** `(id_convenio, cd_convenio, ds_convenio, cnpj_convenio, faturamento_convenio)` — **2.398** linhas
- Colunas: `id_convenio`, `cd_convenio`, `ds_convenio`, `cnpj_convenio`, `faturamento_convenio`
- Obs.: `id_convenio` isolado = 677, mas não determina nome (1.174) nem cnpj (655);
  `cd_convenio` é 100% nulo (mantido para cobertura).

### `dw.dim_plano`
- **Grão (NK):** `(cd_plano, ds_plano)` — **726** linhas (725 planos + 1 "não informado")
- Colunas: `cd_plano`, `ds_plano`
- Obs.: `cd_plano` é 100% nulo; `ds_plano` tem 2.138.260 nulos → membro "não informado".

### `dw.dim_hospital`
- **Grão (NK):** `(id_hospital, ds_hospital, tipo_hospital)` — **792** linhas
- Colunas: `id_hospital`, `ds_hospital`, `tipo_hospital`
- Obs.: `id_hospital` isolado = 689 (não determina nome/tipo).

### `dw.dim_paciente`
- **Grão (NK):** `(cd_paciente, nm_paciente, matricula_paciente, dt_nascimento_paciente, cpf_paciente)` — **199.439** linhas
- Colunas: `cd_paciente`, `nm_paciente`, `matricula_paciente`, `dt_nascimento_paciente`, `cpf_paciente`
- Obs.: `cd_paciente` isolado = 44.379 (não determina nome 179.359 / cpf 87.185 / matrícula 121.802).
  `dt_nascimento_paciente` fica **aqui** (não vai para `dim_tempo`).

### `dw.dim_status_conta`
- **Grão (NK):** `status_conta` — **3** linhas
- Colunas: `status_conta`

### `dw.dim_status_autorizacao`
- **Grão (NK):** `status_autorizacao` — **5** linhas
- Colunas: `status_autorizacao`

### `dw.dim_etapa`
- **Grão (NK):** `(ds_etapa, obs_etapa)` — **8** linhas
- Colunas: `ds_etapa`, `obs_etapa`
- Obs.: `obs_etapa` é 100% nula (mantida para cobertura).

### `dw.dim_procedimento`
- **Grão (NK):** `procedimento` — **134** linhas
- Colunas: `procedimento`

### `dw.dim_medico`
- **Grão (NK):** `nm_medico` — **1.155** linhas
- Colunas: `nm_medico`

### `dw.dim_usuario` — role-playing (×6)
- **Grão (NK):** `nm_usuario` (união dos 6 campos) — **1.338** linhas
- Colunas de origem → papéis: `usuario_etapa` (1.289), `usuario_autorizacao` (182),
  `usuario_guia` (274), `usuario_remessa` (168), `usuario_titulo` (175), `usuario_nf` (114)
- Obs.: a mesma pessoa pode aparecer como login e como nome completo → normalizar.

### `dw.dim_setor` — role-playing (×6)
- **Grão (NK):** `ds_setor` (união dos 6 campos) — **19** linhas
- Colunas de origem → papéis: `ds_setor_atendimento_etapa` (15), `ds_setor_autorizacao` (13),
  `ds_setor_guia` (15), `ds_setor_remessa` (8), `ds_setor_titulo` (9), `ds_setor_nf` (7)

### `dw.dim_tempo` — role-playing (×9)
- **Grão (NK):** `data` — **2.158** datas (união das 9 datas de negócio)
- Colunas de origem → papéis: `dt_mesano_referencia`, `dt_periodo_inicial`, `dt_periodo_final`,
  `dt_etapa`, `dt_autorizacao`, `dt_guia`, `dt_remessa`, `dt_titulo`, `dt_emissao_nf`
- Atributos da dim: `data`, `ano`, `trimestre`, `mes`, `nome_mes`, `dia`, `dia_semana`,
  `semana_iso`, `ano_mes`
- Obs.: `dt_nascimento_paciente` **não** entra aqui (fica em `dim_paciente`).

---

## 2. Fato

### `dw.fato_status_conta`
- **Grão:** 1 linha por `id` — **2.337.439** linhas

**Medida:** `vl_conta` (numeric(12,2))

**Chaves degeneradas (IDs/números de negócio, sem dimensão própria):**
`id_atendimento` (694.370), `nr_atendimento` (694.370), `nr_interno_conta` (694.370),
`id_faturamento` (4.884), `nr_autorizacao` (129.757), `nr_guia` (274.861),
`nr_remessa` (8.330), `lote` (8.331), `protocolo` (3.152), `nr_titulo` (30.514),
`nota_fiscal` (7.144), `tem_anexo` (2), `update` (2)

**Auditoria / controle:**
`criado_em` (30.424), `atualizado_em` (31.360), `charge`, `insert_in`

**FKs → dimensões (role-playing onde indicado):**
```
sk_estabelecimento
sk_convenio
sk_plano
sk_hospital
sk_paciente
sk_status_conta
sk_status_autorizacao
sk_etapa
sk_procedimento
sk_medico
sk_tempo_referencia          (dt_mesano_referencia)
sk_tempo_periodo_inicial     (dt_periodo_inicial)
sk_tempo_periodo_final       (dt_periodo_final)
sk_tempo_etapa               (dt_etapa)
sk_tempo_autorizacao         (dt_autorizacao)
sk_tempo_guia                (dt_guia)
sk_tempo_remessa             (dt_remessa)
sk_tempo_titulo              (dt_titulo)
sk_tempo_emissao_nf          (dt_emissao_nf)
sk_usuario_etapa             (usuario_etapa)
sk_usuario_autorizacao       (usuario_autorizacao)
sk_usuario_guia              (usuario_guia)
sk_usuario_remessa           (usuario_remessa)
sk_usuario_titulo            (usuario_titulo)
sk_usuario_nf                (usuario_nf)
sk_setor_atendimento_etapa   (ds_setor_atendimento_etapa)
sk_setor_autorizacao         (ds_setor_autorizacao)
sk_setor_guia                (ds_setor_guia)
sk_setor_remessa             (ds_setor_remessa)
sk_setor_titulo              (ds_setor_titulo)
sk_setor_nf                  (ds_setor_nf)
```

---

## 3. Redundâncias e membros especiais
- `id_atendimento` = `nr_atendimento` = `nr_interno_conta` (0 diferenças) — os 3 mantidos para cobertura.
- `dt_mesano_referencia` = `dt_periodo_inicial` = `dt_periodo_final` (0 diferenças) — os 3 papéis mantidos.
- `lote` ≠ `nr_remessa` (1.523 linhas diferem) — ambos na fato.
- **100% nulos** (mantidos para cobertura): `cd_convenio`, `cd_plano`, `obs_etapa`.
- `ds_plano`: 2.138.260 nulos → membro "não informado" na `dim_plano`.

---

## 4. Mapa de cobertura 62/62

| # | Coluna de origem | Destino |
|---|---|---|
| 1 | `id` | Fato — grão |
| 2 | `id_empresa` | `dim_estabelecimento` |
| 3 | `id_atendimento` | Fato — degenerada |
| 4 | `id_faturamento` | Fato — degenerada |
| 5 | `id_hospital` | `dim_hospital` |
| 6 | `id_convenio` | `dim_convenio` |
| 7 | `cd_estabelecimento` | `dim_estabelecimento` |
| 8 | `ds_estabelecimento` | `dim_estabelecimento` |
| 9 | `cd_convenio` | `dim_convenio` |
| 10 | `ds_convenio` | `dim_convenio` |
| 11 | `cnpj_convenio` | `dim_convenio` |
| 12 | `faturamento_convenio` | `dim_convenio` |
| 13 | `cd_plano` | `dim_plano` |
| 14 | `ds_plano` | `dim_plano` |
| 15 | `ds_hospital` | `dim_hospital` |
| 16 | `tipo_hospital` | `dim_hospital` |
| 17 | `procedimento` | `dim_procedimento` |
| 18 | `nm_medico` | `dim_medico` |
| 19 | `nr_interno_conta` | Fato — degenerada |
| 20 | `status_conta` | `dim_status_conta` |
| 21 | `vl_conta` | Fato — medida |
| 22 | `dt_mesano_referencia` | `dim_tempo` (referência) |
| 23 | `dt_periodo_inicial` | `dim_tempo` (período inicial) |
| 24 | `dt_periodo_final` | `dim_tempo` (período final) |
| 25 | `nr_atendimento` | Fato — degenerada |
| 26 | `ds_etapa` | `dim_etapa` |
| 27 | `usuario_etapa` | `dim_usuario` (etapa) |
| 28 | `ds_setor_atendimento_etapa` | `dim_setor` (etapa) |
| 29 | `dt_etapa` | `dim_tempo` (etapa) |
| 30 | `obs_etapa` | `dim_etapa` |
| 31 | `cd_paciente` | `dim_paciente` |
| 32 | `nm_paciente` | `dim_paciente` |
| 33 | `matricula_paciente` | `dim_paciente` |
| 34 | `dt_nascimento_paciente` | `dim_paciente` |
| 35 | `cpf_paciente` | `dim_paciente` |
| 36 | `nr_autorizacao` | Fato — degenerada |
| 37 | `status_autorizacao` | `dim_status_autorizacao` |
| 38 | `dt_autorizacao` | `dim_tempo` (autorização) |
| 39 | `usuario_autorizacao` | `dim_usuario` (autorização) |
| 40 | `ds_setor_autorizacao` | `dim_setor` (autorização) |
| 41 | `nr_guia` | Fato — degenerada |
| 42 | `dt_guia` | `dim_tempo` (guia) |
| 43 | `usuario_guia` | `dim_usuario` (guia) |
| 44 | `ds_setor_guia` | `dim_setor` (guia) |
| 45 | `nr_remessa` | Fato — degenerada |
| 46 | `dt_remessa` | `dim_tempo` (remessa) |
| 47 | `usuario_remessa` | `dim_usuario` (remessa) |
| 48 | `ds_setor_remessa` | `dim_setor` (remessa) |
| 49 | `nr_titulo` | Fato — degenerada |
| 50 | `dt_titulo` | `dim_tempo` (título) |
| 51 | `usuario_titulo` | `dim_usuario` (título) |
| 52 | `ds_setor_titulo` | `dim_setor` (título) |
| 53 | `lote` | Fato — degenerada |
| 54 | `protocolo` | Fato — degenerada |
| 55 | `nota_fiscal` | Fato — degenerada |
| 56 | `dt_emissao_nf` | `dim_tempo` (emissão NF) |
| 57 | `usuario_nf` | `dim_usuario` (NF) |
| 58 | `ds_setor_nf` | `dim_setor` (NF) |
| 59 | `tem_anexo` | Fato — atributo |
| 60 | `update` | Fato — atributo |
| 61 | `criado_em` | Fato — auditoria/origem |
| 62 | `atualizado_em` | Fato — auditoria/origem |

> As 2 colunas de controle (`charge`, `insert_in`) também permanecem na fato.

---

## 5. Pendências
1. `dim_usuario`: normalizar login × nome completo antes de unificar (1.338 brutos).
2. `tem_anexo` e `update` têm só 2 valores — avaliar se viram mini-dimensões ou ficam na fato.
3. `faturamento_convenio` (2 valores) está em `dim_convenio`; validar se deveria ser dim própria.
