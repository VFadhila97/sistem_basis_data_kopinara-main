from contextlib import contextmanager
from datetime import datetime, date, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
import csv
import io
import json
import os
import random
import re

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    Response,
)
from werkzeug.security import check_password_hash

from db import (
    get_connection,
    get_cursor,
    query_all,
    query_one,
    execute_query,
    call_rekap_procedure,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-ganti-di-produksi")

# ============================================================================
# KONSTANTA BATAS INPUT (ANTI OVERFLOW / DATA MEMBLUDAK)
# ============================================================================
MAX_HARGA_PRODUK = Decimal("10000000")       # Maks Rp 10.000.000 per item menu
MIN_HARGA_PRODUK = Decimal("1000")           # Min Rp 1.000 per item menu
MAX_STOK_KUOTA_PRODUK = 2000                 # Maks 2.000 porsi kuota per menu
MAX_TAMBAH_KUOTA_SEKALI = 500                # Maks 500 porsi per sekali restock
MAX_STOK_GUDANG = Decimal("100000")          # Maks 100.000 satuan di gudang
MAX_MUTASI_SEKALI = Decimal("50000")         # Maks 50.000 satuan per sekali mutasi
MAX_UANG_DITERIMA = Decimal("100000000")     # Maks Rp 100.000.000 pembayaran tunai
MAX_QTY_PER_ITEM = 100                       # Maks 100 porsi per baris item keranjang
MAX_JENIS_ITEM_KERANJANG = 50                # Maks 50 jenis menu dalam 1 transaksi


# ============================================================================
# HELPER TRANSAKSI DATABASE (ACID)
# ============================================================================
@contextmanager
def transaction():
    """Satu unit kerja atomik: semua perintah di dalam blok `with` di-COMMIT
    bersama-sama, atau di-ROLLBACK seluruhnya bila ada exception."""
    conn = get_connection(autocommit=False)
    try:
        cur = get_cursor(conn)
        yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ============================================================================
# HELPER VALIDASI & SANITASI INPUT
# ============================================================================
def parse_int_strict(raw_val, field_label, min_val=None, max_val=None):
    """Memvalidasi input bilangan bulat secara ketat."""
    if raw_val is None:
        raise ValueError(f"Kolom '{field_label}' wajib diisi.")
    text = str(raw_val).strip()
    if not text:
        raise ValueError(f"Kolom '{field_label}' tidak boleh kosong.")
    if not re.fullmatch(r"-?\d+", text):
        raise ValueError(f"Input '{field_label}' harus berupa angka bulat yang valid (bukan huruf/simbol).")
    val = int(text)
    if min_val is not None and val < min_val:
        raise ValueError(f"Nilai '{field_label}' minimal adalah {min_val:,}.".replace(",", "."))
    if max_val is not None and val > max_val:
        raise ValueError(f"Nilai '{field_label}' maksimal adalah {max_val:,}.".replace(",", "."))
    return val


def parse_decimal_strict(raw_val, field_label, min_val=None, max_val=None, allow_decimal=True, decimals=2):
    """Memvalidasi input angka nominal/desimal secara ketat."""
    if raw_val is None:
        raise ValueError(f"Kolom '{field_label}' wajib diisi.")
    text = str(raw_val).strip().replace(",", ".")
    if not text:
        raise ValueError(f"Kolom '{field_label}' tidak boleh kosong.")
    pattern = rf"-?\d+(?:\.\d{{1,{decimals}}})?" if allow_decimal else r"-?\d+"
    if not re.fullmatch(pattern, text):
        aturan = f"angka desimal maksimal {decimals} digit di belakang koma" if allow_decimal else "angka bulat"
        raise ValueError(f"Input '{field_label}' tidak valid. Harus berupa {aturan} (tanpa huruf/simbol).")
    try:
        val = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"Format angka pada '{field_label}' tidak dapat diproses.")
    if not val.is_finite():
        raise ValueError(f"Nilai '{field_label}' tidak valid.")
    if min_val is not None and val < min_val:
        raise ValueError(f"Nilai '{field_label}' minimal adalah {min_val:,}.".replace(",", "."))
    if max_val is not None and val > max_val:
        raise ValueError(f"Nilai '{field_label}' maksimal adalah {max_val:,}.".replace(",", "."))
    return val


def parse_text_strict(raw_val, field_label, min_len=1, max_len=100, pattern=None, pattern_msg=None):
    """Memvalidasi panjang & format teks."""
    text = str(raw_val or "").strip()
    if len(text) < min_len:
        raise ValueError(f"Kolom '{field_label}' minimal {min_len} karakter.")
    if len(text) > max_len:
        raise ValueError(f"Kolom '{field_label}' maksimal {max_len} karakter.")
    if pattern and not re.fullmatch(pattern, text):
        raise ValueError(pattern_msg or f"Format '{field_label}' mengandung karakter yang tidak diizinkan.")
    return text


def format_db_error(err):
    """Mengubah pesan error MySQL menjadi peringatan ramah pengguna."""
    msg = getattr(err, "msg", None) or (err.args[1] if len(err.args) > 1 else str(err))
    msg = str(msg)
    lower = msg.lower()
    if "duplicate entry" in lower:
        return "Data sudah terdaftar di database (terdeteksi duplikasi data unik)."
    if "check constraint" in lower or "chk_" in lower:
        return "Nilai yang dimasukkan melanggar batas aturan validasi database."
    if "out of range" in lower:
        return "Angka terlalu besar melebihi kapasitas penyimpanan database."
    if "data too long" in lower:
        return "Teks terlalu panjang melebihi batas karakter kolom database."
    if "foreign key constraint fails" in lower:
        return "Data tidak dapat diubah/dihapus karena masih dipakai oleh data lain (relasi Foreign Key)."
    return msg


# ============================================================================
# TEMPLATE FILTER FORMAT RUPIAH & ANGKA BERSIH
# ============================================================================
@app.template_filter("rupiah")
def format_rupiah(value):
    if value is None:
        return "Rp 0"
    try:
        num = int(round(float(value)))
        return f"Rp {num:,}".replace(",", ".")
    except (ValueError, TypeError):
        return f"Rp {value}"


@app.template_filter("angka_stok")
def format_angka_stok(value):
    if value is None:
        return "0"
    try:
        f = float(value)
        if abs(f) < 0.01 or f.is_integer():
            return f"{int(round(f)):,}".replace(",", ".")
        return f"{f:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (ValueError, TypeError):
        return str(value)


# ============================================================================
# CONTEXT PROCESSOR: NOTIFIKASI GUDANG REAL-TIME UNTUK OWNER
# ============================================================================
@app.context_processor
def inject_owner_notifications():
    if session.get("role") != "owner":
        return {
            "notif_stok_kosong": [],
            "notif_stok_menipis": [],
            "notif_total_gudang": 0,
        }
    try:
        stok_kosong = query_all(
            "SELECT id, nama_bahan, satuan, stok_gudang, stok_minimum FROM v_stok_bahan WHERE stok_gudang < 0.01 ORDER BY nama_bahan ASC"
        )
        stok_menipis = query_all(
            "SELECT id, nama_bahan, satuan, stok_gudang, stok_minimum FROM v_stok_bahan WHERE stok_gudang >= 0.01 AND stok_gudang <= stok_minimum ORDER BY stok_gudang ASC, nama_bahan ASC"
        )
        return {
            "notif_stok_kosong": stok_kosong,
            "notif_stok_menipis": stok_menipis,
            "notif_total_gudang": len(stok_kosong) + len(stok_menipis),
        }
    except Exception:
        return {
            "notif_stok_kosong": [],
            "notif_stok_menipis": [],
            "notif_total_gudang": 0,
        }


# ============================================================================
# DECORATOR HAK AKSES (PEMISAHAN TEGAS KASIR VS OWNER)
# ============================================================================
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Silakan login terlebih dahulu untuk mengakses sistem.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated


def kasir_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Silakan login terlebih dahulu.", "warning")
            return redirect(url_for("login"))
        if session.get("role") != "kasir":
            flash("Halaman ini khusus untuk operasional Kasir.", "info")
            return redirect(url_for("laporan"))
        return f(*args, **kwargs)

    return decorated


def owner_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            flash("Silakan login terlebih dahulu.", "warning")
            return redirect(url_for("login"))
        if session.get("role") != "owner":
            flash("Akses ditolak! Halaman ini khusus untuk Owner.", "danger")
            return redirect(url_for("pos"))
        return f(*args, **kwargs)

    return decorated


# ============================================================================
# RUTE AUTENTIKASI (LOGIN / LOGOUT)
# ============================================================================
@app.route("/")
def index():
    if "user_id" in session:
        if session.get("role") == "owner":
            return redirect(url_for("laporan"))
        return redirect(url_for("pos"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        if not username or not password:
            flash("Username dan password wajib diisi.", "warning")
            return render_template("login.html")

        if len(username) > 50 or len(password) > 100:
            flash("Panjang username atau password melebihi batas maksimal.", "danger")
            return render_template("login.html")

        try:
            user = query_one(
                "SELECT id, nama, username, password, role FROM pengguna WHERE username = %s",
                (username,),
            )
            if user and check_password_hash(user["password"], password):
                session["user_id"] = user["id"]
                session["nama"] = user["nama"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                flash(f"Selamat datang, {user['nama']}!", "success")
                if user["role"] == "owner":
                    return redirect(url_for("laporan"))
                return redirect(url_for("pos"))
            else:
                flash("Username atau password tidak sesuai.", "danger")
        except Exception as e:
            flash(
                f"Gagal terhubung ke database MySQL. Pastikan MySQL aktif & kopinara_db sudah diimpor. Detail: {e}",
                "danger",
            )

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Anda telah keluar dari sesi KopiNara POS.", "info")
    return redirect(url_for("login"))


# ============================================================================
# RUTE KHUSUS KASIR: POINT OF SALE (POS) DENGAN ACID TRANSACTION
# ============================================================================
@app.route("/pos", methods=["GET"])
@kasir_required
def pos():
    kategori_list = query_all("SELECT id, nama_kategori FROM kategori ORDER BY id ASC")
    produk_list = query_all(
        """
        SELECT p.id, p.id_kategori, k.nama_kategori, p.nama_produk, p.harga, p.stok_kuota
        FROM produk p
        JOIN kategori k ON p.id_kategori = k.id
        WHERE p.is_active = 1
        ORDER BY p.id_kategori ASC, p.nama_produk ASC
        """
    )

    return render_template(
        "pos.html",
        kategori_list=kategori_list,
        produk_list=produk_list,
    )


@app.route("/pos/checkout", methods=["POST"])
@kasir_required
def pos_checkout():
    cart_raw = request.form.get("cart_json", "[]")
    tipe_pesanan = request.form.get("tipe_pesanan", "Dine-In").strip()
    metode_pembayaran = request.form.get("metode_pembayaran", "Tunai").strip()
    uang_diterima_raw = request.form.get("uang_diterima", "").strip()

    if tipe_pesanan not in ("Dine-In", "Takeaway"):
        flash("Tipe pesanan tidak valid.", "danger")
        return redirect(url_for("pos"))

    valid_methods = ("Tunai", "QRIS", "Kartu Debit/Kredit", "Transfer / E-Wallet")
    if metode_pembayaran not in valid_methods:
        flash("Metode pembayaran tidak valid.", "danger")
        return redirect(url_for("pos"))

    try:
        cart_items = json.loads(cart_raw)
        if not isinstance(cart_items, list):
            raise ValueError("Format keranjang tidak valid.")
    except Exception:
        flash("Data keranjang tidak valid.", "danger")
        return redirect(url_for("pos"))

    if not cart_items:
        flash("Keranjang belanja masih kosong! Pilih minimal 1 menu.", "warning")
        return redirect(url_for("pos"))

    if len(cart_items) > MAX_JENIS_ITEM_KERANJANG:
        flash(f"Maksimal {MAX_JENIS_ITEM_KERANJANG} jenis menu dalam satu transaksi.", "warning")
        return redirect(url_for("pos"))

    uang_diterima = Decimal("0")
    if metode_pembayaran == "Tunai":
        try:
            uang_diterima = parse_decimal_strict(
                uang_diterima_raw,
                "Uang Tunai Diterima",
                min_val=Decimal("0"),
                max_val=MAX_UANG_DITERIMA,
                allow_decimal=False,
            )
        except ValueError as e:
            flash(str(e), "danger")
            return redirect(url_for("pos"))

    conn = get_connection(autocommit=False)
    try:
        cur = get_cursor(conn)
        total_bayar = Decimal("0")
        validated_items = []
        seen_products = set()

        for item in cart_items:
            if not isinstance(item, dict):
                raise ValueError("Struktur item keranjang tidak valid.")
            prod_id = parse_int_strict(item.get("id"), "ID Produk", min_val=1)
            qty = parse_int_strict(item.get("qty"), "Jumlah Pesanan (Qty)", min_val=1, max_val=MAX_QTY_PER_ITEM)

            if prod_id in seen_products:
                raise ValueError("Terdapat duplikasi item produk dalam keranjang.")
            seen_products.add(prod_id)

            catatan_raw = str(item.get("catatan", "-")).strip() or "-"
            if len(catatan_raw) > 100:
                raise ValueError("Catatan per item maksimal 100 karakter.")

            cur.execute(
                "SELECT id, nama_produk, harga, stok_kuota, is_active FROM produk WHERE id = %s FOR UPDATE",
                (prod_id,),
            )
            prod = cur.fetchone()
            if not prod or prod["is_active"] != 1:
                raise ValueError("Salah satu produk sudah tidak tersedia.")
            if prod["stok_kuota"] < qty:
                raise ValueError(
                    f"Stok kuota '{prod['nama_produk']}' tidak mencukupi (tersisa {prod['stok_kuota']} porsi)."
                )

            harga_satuan = Decimal(str(prod["harga"]))
            subtotal = harga_satuan * qty
            total_bayar += subtotal
            validated_items.append(
                {
                    "id_produk": prod_id,
                    "qty": qty,
                    "harga_satuan": harga_satuan,
                    "catatan": catatan_raw,
                    "subtotal": subtotal,
                }
            )

        if metode_pembayaran == "Tunai":
            if uang_diterima < total_bayar:
                raise ValueError(
                    f"Uang tunai diterima (Rp {int(uang_diterima):,}) kurang dari total bayar (Rp {int(total_bayar):,}).".replace(",", ".")
                )
            kembalian = uang_diterima - total_bayar
        else:
            uang_diterima = total_bayar
            kembalian = Decimal("0")

        kode_trx = f"TRX-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{random.randint(10, 99)}"

        cur.execute(
            """
            INSERT INTO transaksi
            (kode_trx, id_kasir, tipe_pesanan, metode_pembayaran, total_bayar, uang_diterima, kembalian, status_pesanan, tanggal_trx)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'Diproses', NOW())
            """,
            (kode_trx, session["user_id"], tipe_pesanan, metode_pembayaran, total_bayar, uang_diterima, kembalian),
        )
        trx_id = cur.lastrowid

        for v in validated_items:
            cur.execute(
                """
                INSERT INTO detail_transaksi (id_transaksi, id_produk, qty, harga_satuan, catatan, subtotal)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (trx_id, v["id_produk"], v["qty"], v["harga_satuan"], v["catatan"], v["subtotal"]),
            )

        conn.commit()
        cur.close()
        if metode_pembayaran == "Tunai":
            flash(f"Transaksi {kode_trx} (Tunai) berhasil! Kembalian: Rp {int(kembalian):,}".replace(",", "."), "success")
        else:
            flash(f"Transaksi {kode_trx} via {metode_pembayaran} berhasil dicatat lunas!", "success")
        return redirect(url_for("struk", trx_id=trx_id))

    except Exception as e:
        conn.rollback()
        flash(f"Transaksi dibatalkan (Rollback): {format_db_error(e)}", "danger")
        return redirect(url_for("pos"))
    finally:
        conn.close()


# ============================================================================
# RUTE CETAK STRUK PEMBAYARAN (KASIR & OWNER)
# ============================================================================
@app.route("/struk/<int:trx_id>")
@login_required
def struk(trx_id):
    header = query_one("SELECT * FROM v_laporan_penjualan WHERE id = %s", (trx_id,))
    if not header:
        flash("Data struk transaksi tidak ditemukan.", "danger")
        return redirect(url_for("index"))

    items = query_all(
        """
        SELECT dt.qty, dt.harga_satuan, dt.catatan, dt.subtotal, p.nama_produk
        FROM detail_transaksi dt
        JOIN produk p ON dt.id_produk = p.id
        WHERE dt.id_transaksi = %s
        ORDER BY dt.id ASC
        """,
        (trx_id,),
    )
    back_url = url_for("laporan") if session.get("role") == "owner" else url_for("pos")
    back_label = "Kembali ke Dashboard" if session.get("role") == "owner" else "Kembali ke Kasir POS"
    return render_template("struk.html", header=header, items=items, back_url=back_url, back_label=back_label)


# ============================================================================
# RUTE KHUSUS KASIR: ANTREAN PESANAN
# ============================================================================
@app.route("/antrean")
@kasir_required
def antrean():
    orders = query_all(
        """
        SELECT * FROM v_laporan_penjualan
        ORDER BY
            FIELD(status_pesanan, 'Diproses', 'Siap Disajikan', 'Selesai', 'Dibatalkan'),
            tanggal_trx DESC
        LIMIT 30
        """
    )

    order_details = {}
    for o in orders:
        order_details[o["id"]] = query_all(
            """
            SELECT dt.qty, dt.catatan, p.nama_produk
            FROM detail_transaksi dt
            JOIN produk p ON dt.id_produk = p.id
            WHERE dt.id_transaksi = %s
            """,
            (o["id"],),
        )

    return render_template("antrean.html", orders=orders, order_details=order_details)


@app.route("/antrean/update/<int:trx_id>", methods=["POST"])
@kasir_required
def update_status_antrean(trx_id):
    status_baru = request.form.get("status_pesanan", "").strip()
    valid_statuses = {"Diproses", "Siap Disajikan", "Selesai", "Dibatalkan"}
    if status_baru not in valid_statuses:
        flash("Status pesanan tidak valid.", "danger")
        return redirect(url_for("antrean"))

    conn = get_connection(autocommit=False)
    try:
        cur = get_cursor(conn)
        cur.execute("SELECT id, kode_trx, status_pesanan FROM transaksi WHERE id = %s FOR UPDATE", (trx_id,))
        trx = cur.fetchone()
        if not trx:
            raise ValueError("Transaksi tidak ditemukan.")

        status_lama = trx["status_pesanan"]
        if status_lama == "Dibatalkan":
            raise ValueError("Transaksi yang sudah dibatalkan tidak dapat diubah kembali.")
        if status_lama == "Selesai" and status_baru == "Dibatalkan":
            raise ValueError("Transaksi yang sudah 'Selesai' tidak dapat dibatalkan karena bahan baku telah digunakan.")

        cur.execute("UPDATE transaksi SET status_pesanan = %s WHERE id = %s", (status_baru, trx_id))

        conn.commit()
        cur.close()
        flash(f"Status pesanan {trx['kode_trx']} diperbarui menjadi '{status_baru}'.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Gagal memperbarui status: {format_db_error(e)}", "danger")
    finally:
        conn.close()

    return redirect(url_for("antrean"))


# ============================================================================
# RUTE KHUSUS OWNER: DASHBOARD PEMILIK USAHA & LAPORAN PENJUALAN
# ============================================================================
def parse_date_safe(raw_date, fallback_str):
    try:
        datetime.strptime(raw_date, "%Y-%m-%d")
        return raw_date
    except (ValueError, TypeError):
        return fallback_str


def like_escape(text):
    """Escape karakter wildcard LIKE agar input pengguna dibaca literal."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@app.route("/laporan")
@owner_required
def laporan():
    today_dt = date.today()
    today_str = today_dt.strftime("%Y-%m-%d")
    seven_days_ago_str = (today_dt - timedelta(days=6)).strftime("%Y-%m-%d")

    tgl_mulai = parse_date_safe(request.args.get("tgl_mulai", today_str), today_str)
    tgl_selesai = parse_date_safe(request.args.get("tgl_selesai", today_str), today_str)

    if tgl_mulai > tgl_selesai:
        flash("Tanggal mulai tidak boleh melebihi tanggal selesai. Filter disesuaikan otomatis.", "warning")
        tgl_mulai, tgl_selesai = tgl_selesai, tgl_mulai

    q = request.args.get("q", "").strip()[:50]
    f_status = request.args.get("status", "").strip()
    f_tipe = request.args.get("tipe", "").strip()
    if f_status not in ("Diproses", "Siap Disajikan", "Selesai", "Dibatalkan"):
        f_status = ""
    if f_tipe not in ("Dine-In", "Takeaway"):
        f_tipe = ""

    where = ["DATE(tanggal_trx) BETWEEN %s AND %s"]
    params = [tgl_mulai, tgl_selesai]
    if q:
        where.append("(kode_trx LIKE %s OR nama_kasir LIKE %s)")
        params += [f"%{like_escape(q)}%", f"%{like_escape(q)}%"]
    if f_status:
        where.append("status_pesanan = %s")
        params.append(f_status)
    if f_tipe:
        where.append("tipe_pesanan = %s")
        params.append(f_tipe)

    rekap = call_rekap_procedure(tgl_mulai, tgl_selesai)
    daftar_transaksi = query_all(
        "SELECT * FROM v_laporan_penjualan WHERE " + " AND ".join(where) + " ORDER BY tanggal_trx DESC",
        tuple(params),
    )

    end_dt = datetime.strptime(tgl_selesai, "%Y-%m-%d").date()
    start_dt = datetime.strptime(tgl_mulai, "%Y-%m-%d").date()
    chart_start_dt = end_dt - timedelta(days=6) if (end_dt - start_dt).days < 6 else start_dt

    rows_harian = query_all(
        """
        SELECT DATE(tanggal_trx) AS tgl, COALESCE(SUM(total_bayar), 0) AS omset
        FROM transaksi
        WHERE status_pesanan <> 'Dibatalkan'
          AND DATE(tanggal_trx) BETWEEN %s AND %s
        GROUP BY DATE(tanggal_trx)
        ORDER BY tgl ASC
        """,
        (chart_start_dt.strftime("%Y-%m-%d"), end_dt.strftime("%Y-%m-%d")),
    )
    omset_map = {str(r["tgl"]): float(r["omset"]) for r in rows_harian}
    chart_labels, chart_values = [], []
    cur_d = chart_start_dt
    while cur_d <= end_dt:
        chart_labels.append(cur_d.strftime("%d %b"))
        chart_values.append(omset_map.get(cur_d.strftime("%Y-%m-%d"), 0))
        cur_d += timedelta(days=1)

    rows_tipe = query_all(
        """
        SELECT tipe_pesanan, COUNT(*) AS jml
        FROM transaksi
        WHERE status_pesanan <> 'Dibatalkan' AND DATE(tanggal_trx) BETWEEN %s AND %s
        GROUP BY tipe_pesanan
        """,
        (tgl_mulai, tgl_selesai),
    )
    tipe_map = {r["tipe_pesanan"]: int(r["jml"]) for r in rows_tipe}
    dine_in_count = tipe_map.get("Dine-In", 0)
    takeaway_count = tipe_map.get("Takeaway", 0)

    min_qty = request.args.get("min_qty", default=1, type=int)
    min_qty = max(1, min(min_qty or 1, 100000))
    rekap_kategori = query_all(
        """
        SELECT nama_kategori,
               COUNT(DISTINCT id_transaksi)   AS jumlah_transaksi,
               SUM(qty)                       AS total_qty,
               SUM(subtotal)                  AS total_pendapatan,
               MIN(harga_satuan)              AS harga_termurah,
               MAX(harga_satuan)              AS harga_termahal,
               ROUND(AVG(harga_satuan), 0)    AS harga_rata_rata
        FROM v_detail_penjualan
        WHERE status_pesanan <> 'Dibatalkan'
          AND DATE(tanggal_trx) BETWEEN %s AND %s
        GROUP BY nama_kategori
        HAVING SUM(qty) >= %s
        ORDER BY total_pendapatan DESC
        """,
        (tgl_mulai, tgl_selesai, min_qty),
    )

    menu_terlaris = query_all(
        "SELECT nama_produk, nama_kategori, total_terjual, total_pendapatan FROM v_performa_produk "
        "WHERE total_terjual > 0 ORDER BY total_terjual DESC, total_pendapatan DESC LIMIT 5"
    )

    return render_template(
        "laporan.html",
        today_str=today_str,
        seven_days_ago_str=seven_days_ago_str,
        tgl_mulai=tgl_mulai,
        tgl_selesai=tgl_selesai,
        rekap=rekap,
        daftar_transaksi=daftar_transaksi,
        chart_labels=chart_labels,
        chart_values=chart_values,
        dine_in_count=dine_in_count,
        takeaway_count=takeaway_count,
        q=q,
        f_status=f_status,
        f_tipe=f_tipe,
        min_qty=min_qty,
        rekap_kategori=rekap_kategori,
        menu_terlaris=menu_terlaris,
    )


@app.route("/laporan/void/<int:trx_id>", methods=["POST"])
@owner_required
def owner_void_transaksi(trx_id):
    """Owner membatalkan (void) transaksi berjalan yang salah input & mengembalikan stok."""
    tgl_mulai = request.form.get("tgl_mulai", date.today().strftime("%Y-%m-%d"))
    tgl_selesai = request.form.get("tgl_selesai", date.today().strftime("%Y-%m-%d"))

    conn = get_connection(autocommit=False)
    try:
        cur = get_cursor(conn)
        cur.execute("SELECT id, kode_trx, status_pesanan FROM transaksi WHERE id = %s FOR UPDATE", (trx_id,))
        trx = cur.fetchone()
        if not trx:
            raise ValueError("Transaksi tidak ditemukan.")
        if trx["status_pesanan"] == "Dibatalkan":
            raise ValueError("Transaksi ini sudah berstatus Dibatalkan.")
        if trx["status_pesanan"] == "Selesai":
            raise ValueError("Transaksi berstatus 'Selesai' tidak dapat di-void karena pesanan telah disajikan.")

        cur.execute("UPDATE transaksi SET status_pesanan = 'Dibatalkan' WHERE id = %s", (trx_id,))

        conn.commit()
        cur.close()
        flash(f"Transaksi {trx['kode_trx']} berhasil dibatalkan (Void); kuota menu & stok bahan baku dikembalikan oleh trigger.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Gagal membatalkan transaksi: {format_db_error(e)}", "danger")
    finally:
        conn.close()

    return redirect(url_for("laporan", tgl_mulai=tgl_mulai, tgl_selesai=tgl_selesai))


@app.route("/laporan/export")
@owner_required
def export_laporan_csv():
    today_str = date.today().strftime("%Y-%m-%d")
    tgl_mulai = parse_date_safe(request.args.get("tgl_mulai", today_str), today_str)
    tgl_selesai = parse_date_safe(request.args.get("tgl_selesai", today_str), today_str)

    rows = query_all(
        """
        SELECT kode_trx, tanggal_trx, nama_kasir, tipe_pesanan,
               total_bayar, uang_diterima, kembalian, status_pesanan
        FROM v_laporan_penjualan
        WHERE DATE(tanggal_trx) BETWEEN %s AND %s
        ORDER BY tanggal_trx DESC
        """,
        (tgl_mulai, tgl_selesai),
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Kode Transaksi",
            "Tanggal",
            "Kasir",
            "Tipe Pesanan",
            "Total Bayar",
            "Uang Diterima",
            "Kembalian",
            "Status",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r["kode_trx"],
                r["tanggal_trx"],
                r["nama_kasir"],
                r["tipe_pesanan"],
                r["total_bayar"],
                r["uang_diterima"],
                r["kembalian"],
                r["status_pesanan"],
            ]
        )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=Laporan_KopiNara_{tgl_mulai}_sd_{tgl_selesai}.csv"
        },
    )


# ============================================================================
# RUTE KHUSUS OWNER: MASTER MENU PRODUK & KATEGORI (CRUD RELASIONAL)
# ============================================================================
def catat_log_stok(cur, jenis_item, id_item, jenis, jumlah, keterangan):
    """Menulis audit log perubahan_stok. jenis_item: 'produk' atau 'bahan'."""
    kolom = "id_produk" if jenis_item == "produk" else "id_bahan"
    cur.execute(
        f"INSERT INTO perubahan_stok ({kolom}, jenis_perubahan, jumlah, keterangan, waktu) "
        "VALUES (%s, %s, %s, %s, NOW())",
        (id_item, jenis, jumlah, keterangan),
    )


@app.route("/menu", methods=["GET", "POST"])
@owner_required
def kelola_menu():
    if request.method == "POST":
        action = request.form.get("action", "").strip()
        try:
            if action == "tambah":
                nama_produk = parse_text_strict(request.form.get("nama_produk"), "Nama Menu", min_len=2, max_len=100)
                id_kategori = parse_int_strict(request.form.get("id_kategori"), "Kategori", min_val=1)
                harga = parse_decimal_strict(
                    request.form.get("harga"),
                    "Harga Jual",
                    min_val=MIN_HARGA_PRODUK,
                    max_val=MAX_HARGA_PRODUK,
                    allow_decimal=False,
                )
                stok_kuota = parse_int_strict(
                    request.form.get("stok_kuota"),
                    "Kuota Porsi Harian",
                    min_val=0,
                    max_val=MAX_STOK_KUOTA_PRODUK,
                )

                with transaction() as cur:
                    cur.execute(
                        "INSERT INTO produk (id_kategori, nama_produk, harga, stok_kuota, is_active) VALUES (%s, %s, %s, %s, 1)",
                        (id_kategori, nama_produk, harga, stok_kuota),
                    )
                    if stok_kuota > 0:
                        catat_log_stok(cur, "produk", cur.lastrowid, "masuk", stok_kuota, "Stok awal menu baru")
                flash(f"Menu '{nama_produk}' berhasil ditambahkan. Atur resepnya di halaman Resep.", "success")

            elif action == "update_harga":
                prod_id = parse_int_strict(request.form.get("id_produk"), "ID Produk", min_val=1)
                harga_baru = parse_decimal_strict(
                    request.form.get("harga_baru"),
                    "Harga Jual Baru",
                    min_val=MIN_HARGA_PRODUK,
                    max_val=MAX_HARGA_PRODUK,
                    allow_decimal=False,
                )
                prod = query_one("SELECT nama_produk FROM produk WHERE id = %s", (prod_id,))
                if not prod:
                    raise ValueError("Produk tidak ditemukan.")
                execute_query("UPDATE produk SET harga = %s WHERE id = %s", (harga_baru, prod_id))
                flash(f"Harga '{prod['nama_produk']}' diperbarui menjadi Rp {int(harga_baru):,}.".replace(",", "."), "success")

            elif action == "restock":
                prod_id = parse_int_strict(request.form.get("id_produk"), "ID Produk", min_val=1)
                tambah_kuota = parse_int_strict(
                    request.form.get("tambah_kuota"),
                    "Jumlah Tambah Kuota",
                    min_val=1,
                    max_val=MAX_TAMBAH_KUOTA_SEKALI,
                )
                with transaction() as cur:
                    cur.execute("SELECT nama_produk, stok_kuota FROM produk WHERE id = %s FOR UPDATE", (prod_id,))
                    prod = cur.fetchone()
                    if not prod:
                        raise ValueError("Produk tidak ditemukan.")
                    stok_sekarang = int(prod["stok_kuota"])
                    if stok_sekarang + tambah_kuota > MAX_STOK_KUOTA_PRODUK:
                        sisa = max(0, MAX_STOK_KUOTA_PRODUK - stok_sekarang)
                        raise ValueError(
                            f"Penambahan ditolak! Total kuota '{prod['nama_produk']}' tidak boleh melebihi {MAX_STOK_KUOTA_PRODUK:,} porsi (stok saat ini: {stok_sekarang:,}, sisa kapasitas: {sisa:,}).".replace(",", ".")
                        )
                    cur.execute("UPDATE produk SET stok_kuota = stok_kuota + %s WHERE id = %s", (tambah_kuota, prod_id))
                    catat_log_stok(cur, "produk", prod_id, "masuk", tambah_kuota, "Penambahan kuota porsi harian oleh Owner")
                flash(f"Kuota '{prod['nama_produk']}' berhasil ditambah +{tambah_kuota} porsi (Total: {stok_sekarang + tambah_kuota}).", "success")

            elif action == "toggle_active":
                prod_id = parse_int_strict(request.form.get("id_produk"), "ID Produk", min_val=1)
                status_baru = parse_int_strict(request.form.get("is_active"), "Status Aktif", min_val=0, max_val=1)
                execute_query("UPDATE produk SET is_active = %s WHERE id = %s", (status_baru, prod_id))
                flash(f"Status menu berhasil {'diaktifkan kembali' if status_baru == 1 else 'dinonaktifkan'}.", "info")

            elif action == "hapus_produk":
                prod_id = parse_int_strict(request.form.get("id_produk"), "ID Produk", min_val=1)
                with transaction() as cur:
                    cur.execute("SELECT nama_produk FROM produk WHERE id = %s FOR UPDATE", (prod_id,))
                    prod = cur.fetchone()
                    if not prod:
                        raise ValueError("Produk tidak ditemukan.")
                    cur.execute("SELECT COUNT(*) AS n FROM detail_transaksi WHERE id_produk = %s", (prod_id,))
                    if int(cur.fetchone()["n"]) > 0:
                        raise ValueError(f"Menu '{prod['nama_produk']}' sudah pernah terjual dan tidak boleh dihapus. Gunakan Nonaktifkan.")
                    cur.execute("DELETE FROM perubahan_stok WHERE id_produk = %s", (prod_id,))
                    cur.execute("DELETE FROM produk WHERE id = %s", (prod_id,))
                flash(f"Menu '{prod['nama_produk']}' dihapus permanen.", "success")

            elif action == "kategori_tambah":
                nama = parse_text_strict(request.form.get("nama_kategori"), "Nama Kategori", min_len=2, max_len=100)
                execute_query("INSERT INTO kategori (nama_kategori) VALUES (%s)", (nama,))
                flash(f"Kategori '{nama}' ditambahkan.", "success")

            elif action == "kategori_ubah":
                id_kat = parse_int_strict(request.form.get("id_kategori"), "ID Kategori", min_val=1)
                nama = parse_text_strict(request.form.get("nama_kategori"), "Nama Kategori", min_len=2, max_len=100)
                execute_query("UPDATE kategori SET nama_kategori = %s WHERE id = %s", (nama, id_kat))
                flash("Nama kategori diperbarui.", "success")

            elif action == "kategori_hapus":
                id_kat = parse_int_strict(request.form.get("id_kategori"), "ID Kategori", min_val=1)
                execute_query("DELETE FROM kategori WHERE id = %s", (id_kat,))
                flash("Kategori dihapus.", "success")

            else:
                flash("Aksi tidak dikenali.", "warning")

        except Exception as e:
            flash(f"Input ditolak: {format_db_error(e)}", "danger")

        return redirect(url_for("kelola_menu"))

    q = request.args.get("q", "").strip()[:60]
    f_kat = request.args.get("kategori", default=0, type=int) or 0
    f_status = request.args.get("status", "").strip()

    where, params = ["1=1"], []
    if q:
        where.append("p.nama_produk LIKE %s")
        params.append(f"%{like_escape(q)}%")
    if f_kat > 0:
        where.append("p.id_kategori = %s")
        params.append(f_kat)
    if f_status == "aktif":
        where.append("p.is_active = 1")
    elif f_status == "nonaktif":
        where.append("p.is_active = 0")

    kategori_list = query_all(
        """
        SELECT k.id, k.nama_kategori, COUNT(p.id) AS jumlah_menu
        FROM kategori k LEFT JOIN produk p ON p.id_kategori = k.id
        GROUP BY k.id, k.nama_kategori ORDER BY k.id ASC
        """
    )
    produk_list = query_all(
        "SELECT p.id, p.nama_produk, p.harga, p.stok_kuota, p.is_active, k.nama_kategori, "
        "       fn_porsi_tersedia(p.id) AS porsi_bahan "
        "FROM produk p JOIN kategori k ON p.id_kategori = k.id "
        "WHERE " + " AND ".join(where) + " ORDER BY p.is_active DESC, k.id ASC, p.nama_produk ASC",
        tuple(params),
    )
    return render_template(
        "menu.html",
        kategori_list=kategori_list,
        produk_list=produk_list,
        q=q,
        f_kat=f_kat,
        f_status=f_status,
        max_stok_kuota=MAX_STOK_KUOTA_PRODUK,
        max_tambah_kuota=MAX_TAMBAH_KUOTA_SEKALI,
        max_harga=int(MAX_HARGA_PRODUK),
    )


# ============================================================================
# RUTE KHUSUS OWNER: RESEP (TABEL ASOSIATIF M:N PRODUK <-> BAHAN BAKU)
# ============================================================================
@app.route("/resep", methods=["GET", "POST"])
@owner_required
def kelola_resep():
    if request.method == "POST":
        action = request.form.get("action", "").strip()
        id_produk = None
        try:
            id_produk = parse_int_strict(request.form.get("id_produk"), "Menu", min_val=1)
            if action == "simpan":
                id_bahan = parse_int_strict(request.form.get("id_bahan"), "Bahan Baku", min_val=1)
                jumlah = parse_decimal_strict(
                    request.form.get("jumlah_pakai"),
                    "Jumlah Pakai per Porsi",
                    min_val=Decimal("0.0001"),
                    max_val=Decimal("1000"),
                    allow_decimal=True,
                    decimals=4,
                )
                execute_query(
                    "INSERT INTO resep (id_produk, id_bahan, jumlah_pakai) VALUES (%s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE jumlah_pakai = VALUES(jumlah_pakai)",
                    (id_produk, id_bahan, jumlah),
                )
                flash("Resep disimpan.", "success")
            elif action == "hapus":
                id_bahan = parse_int_strict(request.form.get("id_bahan"), "Bahan Baku", min_val=1)
                execute_query("DELETE FROM resep WHERE id_produk = %s AND id_bahan = %s", (id_produk, id_bahan))
                flash("Bahan dihapus dari resep.", "info")
            else:
                flash("Aksi tidak dikenali.", "warning")
        except Exception as e:
            flash(f"Input ditolak: {format_db_error(e)}", "danger")
        return redirect(url_for("kelola_resep", id_produk=id_produk or ""))

    daftar_menu = query_all(
        """
        SELECT p.id, p.nama_produk, k.nama_kategori, COUNT(r.id_bahan) AS jumlah_bahan,
               fn_porsi_tersedia(p.id) AS porsi_bahan
        FROM produk p
        JOIN kategori k ON k.id = p.id_kategori
        LEFT JOIN resep r ON r.id_produk = p.id
        GROUP BY p.id, p.nama_produk, k.nama_kategori
        ORDER BY p.nama_produk ASC
        """
    )
    pilih_id = request.args.get("id_produk", type=int)
    menu_dipilih, resep_list = None, []
    if pilih_id:
        menu_dipilih = query_one("SELECT id, nama_produk FROM produk WHERE id = %s", (pilih_id,))
        if menu_dipilih:
            resep_list = query_all(
                """
                SELECT r.id_bahan, b.nama_bahan, b.satuan, r.jumlah_pakai, b.stok_gudang
                FROM resep r JOIN bahan_baku b ON b.id = r.id_bahan
                WHERE r.id_produk = %s ORDER BY b.nama_bahan
                """,
                (pilih_id,),
            )
    bahan_list = query_all("SELECT id, nama_bahan, satuan FROM bahan_baku ORDER BY nama_bahan ASC")
    return render_template(
        "resep.html",
        daftar_menu=daftar_menu,
        menu_dipilih=menu_dipilih,
        resep_list=resep_list,
        bahan_list=bahan_list,
    )


# ============================================================================
# RUTE KHUSUS OWNER: INVENTARIS BAHAN BAKU GUDANG & RIWAYAT MUTASI STOK
# ============================================================================
def mutasi_bahan(cur, id_bahan, jenis, jumlah, keterangan):
    """Mutasi manual stok bahan: baca (dikunci) -> validasi -> UPDATE -> log."""
    cur.execute("SELECT nama_bahan, satuan, stok_gudang FROM bahan_baku WHERE id = %s FOR UPDATE", (id_bahan,))
    bahan = cur.fetchone()
    if not bahan:
        raise ValueError("Bahan baku tidak ditemukan.")
    stok_lama = Decimal(str(bahan["stok_gudang"]))
    if jenis == "keluar":
        if stok_lama < jumlah:
            raise ValueError(f"Stok gudang '{bahan['nama_bahan']}' tidak mencukupi (tersisa {stok_lama:.2f} {bahan['satuan']}).")
        sisa_baru = stok_lama - jumlah
        # Nol-kan sisa debu desimal < 0.01 agar status langsung terbaca 'kosong'
        if sisa_baru < Decimal("0.01"):
            sisa_baru = Decimal("0")
        cur.execute("UPDATE bahan_baku SET stok_gudang = %s WHERE id = %s", (sisa_baru, id_bahan))
    else:
        if stok_lama + jumlah > MAX_STOK_GUDANG:
            sisa = max(Decimal("0"), MAX_STOK_GUDANG - stok_lama)
            raise ValueError(
                f"Stok masuk ditolak! Melebihi kapasitas gudang {MAX_STOK_GUDANG:,} {bahan['satuan']} (sisa kapasitas: {sisa:,.2f}).".replace(",", ".")
            )
        cur.execute("UPDATE bahan_baku SET stok_gudang = stok_gudang + %s WHERE id = %s", (jumlah, id_bahan))
    catat_log_stok(cur, "bahan", id_bahan, jenis, jumlah, keterangan)
    return bahan


@app.route("/inventaris", methods=["GET", "POST"])
@owner_required
def inventaris():
    if request.method == "POST":
        action = request.form.get("action", "").strip()
        try:
            if action in ("mutasi", "quick_mutasi"):
                id_bahan = parse_int_strict(request.form.get("id_bahan"), "Bahan Baku", min_val=1)
                jenis = request.form.get("jenis_perubahan", "").strip()
                if jenis not in ("masuk", "keluar"):
                    raise ValueError("Jenis mutasi harus berupa 'masuk' atau 'keluar'.")
                jumlah = parse_decimal_strict(
                    request.form.get("jumlah"),
                    "Jumlah Mutasi",
                    min_val=Decimal("0.01"),
                    max_val=MAX_MUTASI_SEKALI,
                    allow_decimal=True,
                )
                if action == "mutasi":
                    ket = parse_text_strict(request.form.get("keterangan"), "Keterangan Mutasi", min_len=3, max_len=200)
                else:
                    ket = "Penambahan cepat stok gudang oleh Owner" if jenis == "masuk" else "Pengurangan cepat stok gudang oleh Owner"
                with transaction() as cur:
                    bahan = mutasi_bahan(cur, id_bahan, jenis, jumlah, ket)
                flash(f"Mutasi stok '{bahan['nama_bahan']}' ({jenis}) sebesar {jumlah} {bahan['satuan']} berhasil dicatat.", "success")

            elif action == "tambah_bahan":
                nama_bahan = parse_text_strict(request.form.get("nama_bahan"), "Nama Bahan Baku", min_len=2, max_len=100)
                satuan = parse_text_strict(
                    request.form.get("satuan"),
                    "Satuan",
                    min_len=1,
                    max_len=20,
                    pattern=r"[A-Za-z0-9/\s-]+",
                    pattern_msg="Satuan hanya boleh berisi huruf atau angka (contoh: gram, ml, pcs).",
                )
                stok_gudang = parse_decimal_strict(
                    request.form.get("stok_gudang"),
                    "Stok Awal",
                    min_val=Decimal("0"),
                    max_val=MAX_STOK_GUDANG,
                    allow_decimal=True,
                )
                stok_minimum = parse_decimal_strict(
                    request.form.get("stok_minimum"),
                    "Batas Minimum Alert",
                    min_val=Decimal("0"),
                    max_val=MAX_MUTASI_SEKALI,
                    allow_decimal=True,
                )
                with transaction() as cur:
                    cur.execute(
                        "INSERT INTO bahan_baku (nama_bahan, satuan, stok_gudang, stok_minimum) VALUES (%s, %s, %s, %s)",
                        (nama_bahan, satuan, stok_gudang, stok_minimum),
                    )
                    if stok_gudang > 0:
                        catat_log_stok(cur, "bahan", cur.lastrowid, "masuk", stok_gudang, "Stok awal bahan baku baru")
                flash(f"Bahan baku '{nama_bahan}' berhasil ditambahkan.", "success")

            elif action == "ubah_bahan":
                id_bahan = parse_int_strict(request.form.get("id_bahan"), "Bahan Baku", min_val=1)
                nama_bahan = parse_text_strict(request.form.get("nama_bahan"), "Nama Bahan Baku", min_len=2, max_len=100)
                satuan = parse_text_strict(
                    request.form.get("satuan"),
                    "Satuan",
                    min_len=1,
                    max_len=20,
                    pattern=r"[A-Za-z0-9/\s-]+",
                    pattern_msg="Satuan hanya boleh berisi huruf atau angka.",
                )
                stok_minimum = parse_decimal_strict(
                    request.form.get("stok_minimum"),
                    "Batas Minimum Alert",
                    min_val=Decimal("0"),
                    max_val=MAX_MUTASI_SEKALI,
                    allow_decimal=True,
                )
                execute_query(
                    "UPDATE bahan_baku SET nama_bahan = %s, satuan = %s, stok_minimum = %s WHERE id = %s",
                    (nama_bahan, satuan, stok_minimum, id_bahan),
                )
                flash("Data bahan baku diperbarui.", "success")

            elif action == "hapus_bahan":
                id_bahan = parse_int_strict(request.form.get("id_bahan"), "Bahan Baku", min_val=1)
                with transaction() as cur:
                    cur.execute("SELECT nama_bahan FROM bahan_baku WHERE id = %s FOR UPDATE", (id_bahan,))
                    bahan = cur.fetchone()
                    if not bahan:
                        raise ValueError("Bahan baku tidak ditemukan.")
                    cur.execute("SELECT COUNT(*) AS n FROM resep WHERE id_bahan = %s", (id_bahan,))
                    if int(cur.fetchone()["n"]) > 0:
                        raise ValueError(f"'{bahan['nama_bahan']}' masih dipakai pada resep menu. Hapus dari resep terlebih dahulu.")
                    cur.execute("SELECT COUNT(*) AS n FROM perubahan_stok WHERE id_bahan = %s AND jenis_perubahan <> 'masuk'", (id_bahan,))
                    if int(cur.fetchone()["n"]) > 0:
                        raise ValueError(f"'{bahan['nama_bahan']}' sudah punya riwayat pemakaian dan tidak boleh dihapus.")
                    cur.execute("DELETE FROM perubahan_stok WHERE id_bahan = %s", (id_bahan,))
                    cur.execute("DELETE FROM bahan_baku WHERE id = %s", (id_bahan,))
                flash(f"Bahan baku '{bahan['nama_bahan']}' dihapus.", "success")

            else:
                flash("Aksi tidak dikenali.", "warning")

        except Exception as e:
            flash(f"Input ditolak: {format_db_error(e)}", "danger")

        return redirect(url_for("inventaris"))

    pilih_bahan_id = request.args.get("pilih_bahan", type=int)
    q = request.args.get("q", "").strip()[:60]
    f_stok = request.args.get("stok", "").strip()
    where, params = ["1=1"], []
    if q:
        where.append("nama_bahan LIKE %s")
        params.append(f"%{like_escape(q)}%")

    if f_stok == "kosong":
        where.append("stok_gudang < 0.01")
    elif f_stok == "menipis":
        where.append("stok_gudang >= 0.01 AND stok_gudang <= stok_minimum")
    elif f_stok == "aman":
        where.append("stok_gudang > stok_minimum")
    else:
        f_stok = ""

    bahan_list = query_all(
        "SELECT * FROM v_stok_bahan WHERE "
        + " AND ".join(where)
        + " ORDER BY CASE WHEN stok_gudang < 0.01 THEN 1 WHEN stok_gudang <= stok_minimum THEN 2 ELSE 3 END, nama_bahan ASC",
        tuple(params),
    )
    ringkasan_stok = query_one(
        """
        SELECT
            COALESCE(SUM(CASE WHEN stok_gudang > stok_minimum THEN 1 ELSE 0 END), 0) AS aman,
            COALESCE(SUM(CASE WHEN stok_gudang >= 0.01 AND stok_gudang <= stok_minimum THEN 1 ELSE 0 END), 0) AS menipis,
            COALESCE(SUM(CASE WHEN stok_gudang < 0.01 THEN 1 ELSE 0 END), 0) AS kosong
        FROM bahan_baku
        """
    )
    semua_bahan = query_all("SELECT id, nama_bahan, satuan, stok_gudang FROM bahan_baku ORDER BY nama_bahan ASC")
    log_stok = query_all(
        """
        SELECT ps.*,
               CASE WHEN ps.id_produk IS NOT NULL THEN 'produk' ELSE 'bahan_baku' END AS jenis_item,
               COALESCE(p.nama_produk, b.nama_bahan) AS nama_item
        FROM perubahan_stok ps
        LEFT JOIN produk p ON p.id = ps.id_produk
        LEFT JOIN bahan_baku b ON b.id = ps.id_bahan
        ORDER BY ps.waktu DESC, ps.id DESC
        LIMIT 30
        """
    )
    return render_template(
        "inventaris.html",
        bahan_list=bahan_list,
        ringkasan_stok=ringkasan_stok,
        semua_bahan=semua_bahan,
        log_stok=log_stok,
        pilih_bahan_id=pilih_bahan_id,
        q=q,
        f_stok=f_stok,
        max_stok_gudang=int(MAX_STOK_GUDANG),
        max_mutasi_sekali=int(MAX_MUTASI_SEKALI),
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=os.environ.get("FLASK_DEBUG", "0") == "1")