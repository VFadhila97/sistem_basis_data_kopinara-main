# KopiNara POS – Sistem Point of Sale & Manajemen Inventaris Kafe

Proyek Ujian Akhir Semester (UAS) Mata Kuliah **Sistem Basis Data (SIF625202)** – Program Studi S1 Sistem Informasi, Universitas Lampung (Studi Kasus **SBD-05**).

## Fitur Utama & Arsitektur Basis Data
- **8 Tabel Relasional (3NF):** `pengguna`, `kategori`, `produk`, `bahan_baku`, `resep` (tabel asosiatif M:N), `transaksi`, `detail_transaksi`, dan `perubahan_stok` (audit log).
- **4 Database Views:** `v_laporan_penjualan`, `v_detail_penjualan` (5 tabel), `v_performa_produk` (4 tabel), dan `v_stok_bahan` (3 tabel).
- **3 Triggers:** Validasi exclusive FK pada `perubahan_stok`, pemotongan kuota & stok bahan baku otomatis via `resep` saat penjualan (`SIGNAL SQLSTATE '45000'` jika bahan kurang), serta pengembalian stok otomatis saat pembatalan.
- **Stored Procedure & Function:** `sp_rekap_omset_periode` dan `fn_porsi_tersedia`.
- **Keamanan & ACID:** Parameterized Query (`%s`), password hash `PBKDF2-SHA256`, serta `COMMIT`/`ROLLBACK` atomik pada transaksi kasir.

## Cara Menjalankan Proyek di Komputer Lokal

1. **Siapkan Database MySQL (Laragon / XAMPP):**
   - Jalankan layanan **MySQL** (port `3306`).
   - Buka **HeidiSQL** atau **phpMyAdmin**, lalu impor file `database/kopinara_db.sql`.
2. **Konfigurasi Environment (Opsional):**
   - Salin `.env.example` menjadi `.env` jika username/password MySQL berbeda dari default (`root` tanpa password).
3. **Instal Dependensi & Jalankan Aplikasi:**
   ```bash
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   python app.py
## Akun Uji (Login)
| Peran | Username | Password |
|---|---|---|
| Owner | `owner`, `owner2` | `owner123` |
| Kasir | `kasir1` … `kasir13` | `kasir123` |

Password tersimpan sebagai hash PBKDF2-SHA256 di tabel `pengguna`, bukan teks asli.

## Berkas Database (`database/`)
- `kopinara_db.sql` : skema lengkap + data contoh (20 transaksi). **Wajib diimpor pertama kali.**
- `kopinara_db_demo_kosong.sql` : skema yang sama tanpa transaksi (demo dari nol).
- `query_demo.sql` : kumpulan query untuk live demo (view, procedure, function, trigger, transaction, constraint).
- `migrasi_metode_pembayaran.sql` : hanya bila database lama belum punya kolom `transaksi.metode_pembayaran`.

## Menjaga Aplikasi dan Database Tetap Sinkron
Setiap kali mengubah `app.py`, `templates/`, atau file `.sql`, jalankan:
```bash
python cek_sinkron.py
```
Skrip ini memeriksa (tanpa MySQL) bahwa kolom di `INSERT`, tabel/view di `FROM`/`JOIN`, variabel template, dan endpoint
semuanya cocok dengan skema SQL. Jika ada masalah, skrip menampilkan daftarnya. **Ubah skema SQL lebih dulu bila fitur baru membutuhkan kolom baru.**

Metode pembayaran yang didukung: `Tunai`, `QRIS`, `Kartu Debit/Kredit`, `Transfer / E-Wallet`
(non-tunai langsung dicatat lunas: `uang_diterima` = `total_bayar`, `kembalian` = 0).