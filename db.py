import os
import mysql.connector


def _load_local_env():
    """Membaca file .env secara opsional jika tersedia di folder proyek."""
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip())


_load_local_env()


def get_connection(autocommit=True):
    """Membuka koneksi ke database MySQL KopiNara POS."""
    return mysql.connector.connect(
        host=os.environ.get("DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ.get("DB_USER", "root"),
        password=os.environ.get("DB_PASSWORD", ""),
        database=os.environ.get("DB_NAME", "kopinara_db"),
        charset="utf8mb4",
        autocommit=autocommit,
    )


def get_cursor(conn):
    """Mengembalikan cursor bertipe dictionary agar hasil kueri mudah dibaca."""
    return conn.cursor(dictionary=True)


def query_all(sql, params=None):
    """Menjalankan kueri SELECT (Prepared Statement) dan mengembalikan seluruh baris."""
    conn = get_connection(autocommit=True)
    try:
        cur = get_cursor(conn)
        cur.execute(sql, params or ())
        rows = cur.fetchall()
        cur.close()
        return rows
    finally:
        conn.close()


def query_one(sql, params=None):
    """Menjalankan kueri SELECT (Prepared Statement) dan mengembalikan 1 baris."""
    conn = get_connection(autocommit=True)
    try:
        cur = get_cursor(conn)
        cur.execute(sql, params or ())
        row = cur.fetchone()
        cur.close()
        return row
    finally:
        conn.close()


def execute_query(sql, params=None):
    """Menjalankan kueri INSERT/UPDATE/DELETE tunggal dengan Prepared Statement."""
    conn = get_connection(autocommit=False)
    try:
        cur = get_cursor(conn)
        cur.execute(sql, params or ())
        last_id = cur.lastrowid
        conn.commit()
        cur.close()
        return last_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def call_rekap_procedure(tgl_mulai, tgl_selesai):
    """Memanggil Stored Procedure sp_rekap_omset_periode secara aman."""
    conn = get_connection(autocommit=True)
    try:
        cur = get_cursor(conn)
        cur.callproc("sp_rekap_omset_periode", (tgl_mulai, tgl_selesai))
        result = {"total_transaksi": 0, "total_omset": 0, "rata_rata_transaksi": 0}
        for res in cur.stored_results():
            row = res.fetchone()
            if row:
                result = row
                break
        cur.close()
        return result
    finally:
        conn.close()
