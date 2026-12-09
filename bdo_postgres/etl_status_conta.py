import argparse
import json
import os
import subprocess
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

import pymysql
import psycopg
from psycopg import sql

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
TABLE = "status_conta"
SCHEMA = "raw"


def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def resolve_query_file(mysql_cfg):
    p = Path(mysql_cfg["query_file"])
    if not p.is_absolute():
        p = BASE_DIR / p
    return p


def mysql_connect(mysql_cfg):
    return pymysql.connect(
        host=mysql_cfg["host"],
        port=mysql_cfg["port"],
        user=mysql_cfg["user"],
        password=mysql_cfg["password"],
        database=mysql_cfg["database"],
        charset=mysql_cfg["charset"],
        cursorclass=pymysql.cursors.SSCursor,
    )


def pg_connect(pg_cfg):
    return psycopg.connect(
        host=pg_cfg["host"],
        port=pg_cfg["port"],
        dbname=pg_cfg["database"],
        user=pg_cfg["user"],
        password=pg_cfg["password"],
    )


def build_query(mysql_cfg, limit=None):
    q = resolve_query_file(mysql_cfg).read_text(encoding="utf-8").strip().rstrip(";")
    if limit:
        q = f"SELECT * FROM ({q}) t LIMIT {int(limit)}"
    return q


def get_source_columns(my_cursor, database):
    my_cursor.execute(
        """select column_name, data_type
           from information_schema.columns
           where table_schema = %s and table_name = %s
           order by ordinal_position""",
        (database, TABLE),
    )
    return [(row[0], row[1]) for row in my_cursor.fetchall()]


def sanitize_dt(value, data_type):
    if value is None or isinstance(value, (date, datetime)):
        return value
    if isinstance(value, str):
        s = value.strip()
        if data_type == "date":
            try:
                datetime.strptime(s, "%Y-%m-%d")
                return s
            except ValueError:
                return None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
            try:
                datetime.strptime(s, fmt)
                return s
            except ValueError:
                pass
        return None
    return value


def ensure_tables(pg_conn):
    with pg_conn.cursor() as cur:
        cur.execute(
            "select to_regclass('raw.status_conta'),"
            " to_regclass('raw.etl_carga'),"
            " to_regclass('raw.seq_batch')"
        )
        status_conta, etl_carga, seq_batch = cur.fetchone()
    faltando = []
    if status_conta is None:
        faltando.append("raw.status_conta")
    if etl_carga is None:
        faltando.append("raw.etl_carga")
    if seq_batch is None:
        faltando.append("raw.seq_batch")
    if faltando:
        raise RuntimeError(
            "Objetos ausentes: " + ", ".join(faltando) + ". Rode: psql -f sql/ddl_raw.sql"
        )


def fazer_backup(pg_cfg, backup_cfg):
    pg_bin = Path(backup_cfg["pg_bin"])
    pg_dump = pg_bin / "pg_dump.exe"
    pg_restore = pg_bin / "pg_restore.exe"
    dest_dir = Path(backup_cfg["dir"])
    dest_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    final = dest_dir / f"backup_{stamp}.dump"
    tmp = Path(tempfile.gettempdir()) / f"backup_{stamp}_{os.getpid()}.partial"

    env = os.environ.copy()
    env["PGPASSWORD"] = pg_cfg["password"]

    cmd = [
        str(pg_dump), "-h", str(pg_cfg["host"]), "-p", str(pg_cfg["port"]),
        "-U", pg_cfg["user"], "-d", pg_cfg["database"], "-Fc", "-f", str(tmp),
    ]
    log(f"Gerando backup: {final.name}")
    res = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"pg_dump falhou: {res.stderr.strip()}")

    val = subprocess.run(
        [str(pg_restore), "--list", str(tmp)], env=env, capture_output=True, text=True
    )
    if val.returncode != 0:
        raise RuntimeError(f"Backup invalido: {val.stderr.strip()}")
    if not tmp.exists() or tmp.stat().st_size == 0:
        raise RuntimeError("Backup vazio")

    os.replace(tmp, final)
    mb = final.stat().st_size / 1024 / 1024
    log(f"Backup OK: {final} ({mb:.1f} MB)")
    return final


def rotacionar_backups(backup_cfg, novo):
    dest_dir = Path(backup_cfg["dir"])
    keep = int(backup_cfg.get("keep", 1))
    backups = sorted(
        dest_dir.glob("backup_*.dump"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    manter = set(backups[:keep])
    manter.add(novo)
    for antigo in backups:
        if antigo not in manter:
            try:
                antigo.unlink()
                log(f"Backup antigo removido: {antigo.name}")
            except OSError as e:
                log(f"Falha ao remover {antigo.name}: {e}")


def registrar_batch(pg_conn, batch_id, iniciado):
    with pg_conn.cursor() as cur:
        cur.execute(
            "insert into raw.etl_carga (batch_id, iniciado_em, status, mensagem)"
            " values (%s, %s, 'INICIADO', %s)",
            (batch_id, iniciado, f"batch {batch_id} iniciado"),
        )


def atualizar_erro(pg_conn, batch_id, msg):
    with pg_conn.cursor() as cur:
        cur.execute(
            "update raw.etl_carga set finalizado_em=%s, status='ERRO', mensagem=%s"
            " where batch_id=%s",
            (datetime.now(timezone.utc), msg, batch_id),
        )


def executar_carga(cfg, limit=None, do_backup=True):
    mysql_cfg = cfg["mysql"]
    pg_cfg = cfg["postgres"]
    backup_cfg = cfg["backup"]
    batch_size = int(cfg.get("etl", {}).get("batch_size", 5000))

    query = build_query(mysql_cfg, limit)
    iniciado = datetime.now(timezone.utc)

    my_conn = mysql_connect(mysql_cfg)
    my_cur = my_conn.cursor()
    col_defs = get_source_columns(my_cur, mysql_cfg["database"])
    cols = [name for name, _ in col_defs]
    date_idx = [
        (i, dt) for i, (_, dt) in enumerate(col_defs)
        if dt in ("date", "datetime", "timestamp")
    ]
    log(f"Colunas de origem: {len(cols)} (datas a sanitizar: {len(date_idx)})")

    pg_conn = pg_connect(pg_cfg)
    pg_conn.autocommit = True
    try:
        ensure_tables(pg_conn)
        with pg_conn.cursor() as cur:
            cur.execute("select nextval('raw.seq_batch')")
            batch_id = cur.fetchone()[0]
        registrar_batch(pg_conn, batch_id, iniciado)

        backup_file = None
        try:
            if do_backup:
                backup_file = fazer_backup(pg_cfg, backup_cfg)
                with pg_conn.cursor() as cur:
                    cur.execute(
                        "update raw.etl_carga set backup_arquivo=%s where batch_id=%s",
                        (str(backup_file), batch_id),
                    )
            else:
                log("Backup ignorado (--no-backup)")

            insert_em = datetime.now(timezone.utc)
            copy_cols = [sql.Identifier(c) for c in cols]
            copy_cols += [sql.Identifier("batch_id"), sql.Identifier("insert_em")]
            copy_stmt = sql.SQL("COPY raw.status_conta ({}) FROM STDIN").format(
                sql.SQL(", ").join(copy_cols)
            )

            linhas_origem = 0
            with pg_conn.transaction():
                with pg_conn.cursor() as cur:
                    cur.execute("TRUNCATE TABLE raw.status_conta")
                    with cur.copy(copy_stmt) as copy:
                        my_cur.execute(query)
                        while True:
                            rows = my_cur.fetchmany(batch_size)
                            if not rows:
                                break
                            for row in rows:
                                if date_idx:
                                    row = list(row)
                                    for i, dt in date_idx:
                                        row[i] = sanitize_dt(row[i], dt)
                                copy.write_row(tuple(row) + (batch_id, insert_em))
                                linhas_origem += 1
                                if linhas_origem % 200000 == 0:
                                    log(f"  ... {linhas_origem} linhas enviadas")
                    cur.execute("select count(*) from raw.status_conta")
                    linhas_destino = cur.fetchone()[0]
                    if linhas_origem != linhas_destino:
                        raise RuntimeError(
                            f"Conciliacao falhou: origem={linhas_origem} destino={linhas_destino}"
                        )
                    cur.execute(
                        "update raw.etl_carga set finalizado_em=%s, linhas_origem=%s,"
                        " linhas_destino=%s, status='SUCESSO', mensagem=%s"
                        " where batch_id=%s",
                        (
                            datetime.now(timezone.utc), linhas_origem, linhas_destino,
                            f"carga concluida, batch {batch_id}", batch_id,
                        ),
                    )
            log(f"Carga OK: {linhas_origem} linhas (batch {batch_id})")

            if do_backup and backup_file is not None:
                rotacionar_backups(backup_cfg, backup_file)

        except Exception as e:
            msg = str(e)
            log(f"ERRO na carga: {msg}")
            try:
                atualizar_erro(pg_conn, batch_id, msg)
            except Exception as e2:
                log(f"Falha ao registrar erro: {e2}")
            raise
    finally:
        try:
            my_cur.close()
            my_conn.close()
        except Exception:
            pass
        pg_conn.close()


def dry_run(cfg, limit=None):
    mysql_cfg = cfg["mysql"]
    batch_size = int(cfg.get("etl", {}).get("batch_size", 5000))
    query = build_query(mysql_cfg, limit)
    my_conn = mysql_connect(mysql_cfg)
    my_cur = None
    try:
        my_cur = my_conn.cursor()
        cols = get_source_columns(my_cur, mysql_cfg["database"])
        log(f"Dry-run: query = {query}")
        log(f"Dry-run: colunas = {len(cols)}")
        if limit:
            my_cur.execute(query)
            n = 0
            while True:
                rows = my_cur.fetchmany(batch_size)
                if not rows:
                    break
                n += len(rows)
            log(f"Dry-run: {n} linhas (limit {limit})")
        else:
            my_cur.execute(f"select count(*) from ({query}) t")
            n = my_cur.fetchone()[0]
            log(f"Dry-run: {n} linhas na origem")
    finally:
        try:
            if my_cur is not None:
                my_cur.close()
        except Exception:
            pass
        my_conn.close()


def main():
    parser = argparse.ArgumentParser(description="Carga espelho MySQL -> PostgreSQL (raw)")
    parser.add_argument("--limit", type=int, default=None, help="carrega apenas N linhas (teste)")
    parser.add_argument("--dry-run", action="store_true", help="apenas le o MySQL, sem gravar")
    parser.add_argument("--no-backup", action="store_true", help="nao gera/rotaciona backup")
    args = parser.parse_args()

    cfg = load_config()
    if args.dry_run:
        dry_run(cfg, args.limit)
        return
    executar_carga(cfg, limit=args.limit, do_backup=not args.no_backup)


if __name__ == "__main__":
    main()
