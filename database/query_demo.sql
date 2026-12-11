-- ============================================================================
-- QUERY DEMO UNTUK LIVE DEMO DI HEIDISQL / PHPMYADMIN (jalankan satu per satu)
-- ============================================================================
USE kopinara_db;

-- 1. Struktur & relasi: tabel asosiatif resep (M:N)
SELECT p.nama_produk, b.nama_bahan, r.jumlah_pakai, b.satuan
FROM resep r JOIN produk p ON p.id = r.id_produk JOIN bahan_baku b ON b.id = r.id_bahan
WHERE p.id = 2;

-- 2. View gabungan >= 3 tabel
SELECT * FROM v_detail_penjualan LIMIT 10;      -- 5 tabel
SELECT * FROM v_performa_produk ORDER BY total_terjual DESC LIMIT 5;  -- 4 tabel
SELECT * FROM v_stok_bahan WHERE status_stok <> 'aman';               -- 3 tabel

-- 3. Stored Procedure & Function
CALL sp_rekap_omset_periode(DATE_SUB(CURDATE(), INTERVAL 6 DAY), CURDATE());
SELECT id, nama_produk, fn_porsi_tersedia(id) AS porsi_bisa_dibuat FROM produk;

-- 4. Agregasi GROUP BY + HAVING
SELECT nama_kategori, SUM(qty) AS total_qty, SUM(subtotal) AS pendapatan,
       MIN(harga_satuan) AS min_h, MAX(harga_satuan) AS max_h, AVG(harga_satuan) AS avg_h
FROM v_detail_penjualan WHERE status_pesanan <> 'Dibatalkan'
GROUP BY nama_kategori HAVING SUM(qty) >= 5 ORDER BY pendapatan DESC;

-- 4b. Agregasi per metode pembayaran (kolom transaksi.metode_pembayaran)
SELECT metode_pembayaran, COUNT(*) AS jumlah_trx, SUM(total_bayar) AS total
FROM transaksi WHERE status_pesanan <> 'Dibatalkan'
GROUP BY metode_pembayaran ORDER BY total DESC;

-- 5. TRIGGER penjualan: lihat stok SEBELUM, insert 1 detail, lihat SESUDAH
SELECT stok_kuota FROM produk WHERE id = 1;
SELECT nama_bahan, stok_gudang FROM bahan_baku WHERE id IN (1,3,4,9);
INSERT INTO transaksi (kode_trx, id_kasir, tipe_pesanan, metode_pembayaran, total_bayar, uang_diterima, kembalian)
VALUES ('TRX-DEMO-01', 2, 'Dine-In', 'QRIS', 40000, 40000, 0);
INSERT INTO detail_transaksi (id_transaksi, id_produk, qty, harga_satuan, subtotal)
VALUES (LAST_INSERT_ID(), 1, 2, 20000, 40000);
SELECT stok_kuota FROM produk WHERE id = 1;                              -- berkurang 2
SELECT nama_bahan, stok_gudang FROM bahan_baku WHERE id IN (1,3,4,9);    -- ikut berkurang sesuai resep
SELECT * FROM perubahan_stok ORDER BY id DESC LIMIT 6;                   -- audit log otomatis

-- 6. TRIGGER pembatalan: kuota & bahan kembali
UPDATE transaksi SET status_pesanan = 'Dibatalkan' WHERE kode_trx = 'TRX-DEMO-01';
SELECT stok_kuota FROM produk WHERE id = 1;
SELECT nama_bahan, stok_gudang FROM bahan_baku WHERE id IN (1,3,4,9);

-- 7. TRANSACTION: ROLLBACK membatalkan semua perubahan
START TRANSACTION;
UPDATE produk SET stok_kuota = 0 WHERE id = 1;
SELECT stok_kuota FROM produk WHERE id = 1;   -- 0 (belum permanen)
ROLLBACK;
SELECT stok_kuota FROM produk WHERE id = 1;   -- kembali

-- 8. TRANSACTION + trigger SIGNAL: bahan tidak cukup -> seluruh transaksi gagal
START TRANSACTION;
INSERT INTO transaksi (kode_trx, id_kasir, tipe_pesanan, metode_pembayaran, total_bayar, uang_diterima, kembalian)
VALUES ('TRX-DEMO-02', 2, 'Dine-In', 'Tunai', 2400000, 2400000, 0);
INSERT INTO detail_transaksi (id_transaksi, id_produk, qty, harga_satuan, subtotal)
VALUES (LAST_INSERT_ID(), 2, 100, 24000, 2400000);   -- 100 x 0.2 L oat milk > stok -> ERROR 1644
ROLLBACK;
SELECT COUNT(*) AS harus_nol FROM transaksi WHERE kode_trx = 'TRX-DEMO-02';

-- 9. Constraint (masing-masing HARUS ditolak)
INSERT INTO produk (id_kategori, nama_produk, harga, stok_kuota) VALUES (1, 'Pandan Oat Latte', 20000, 1);   -- UNIQUE
INSERT INTO produk (id_kategori, nama_produk, harga, stok_kuota) VALUES (1, 'Menu Murah', 500, 1);           -- CHECK harga
INSERT INTO produk (id_kategori, nama_produk, harga, stok_kuota) VALUES (99, 'Menu Hantu', 20000, 1);        -- FK
DELETE FROM kategori WHERE id = 1;                                                                           -- ON DELETE RESTRICT
INSERT INTO perubahan_stok (jenis_perubahan, jumlah, keterangan) VALUES ('masuk', 1, 'tanpa item');          -- trigger validasi