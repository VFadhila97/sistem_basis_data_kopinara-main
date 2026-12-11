-- ============================================================================
-- MIGRASI (opsional): tambah kolom metode_pembayaran pada database yang SUDAH diimpor
-- Pakai ini bila tidak ingin mengimpor ulang kopinara_db.sql (data lama tetap aman).
-- Baris lama otomatis bernilai 'Tunai'. Jalankan SEKALI di database kopinara_db.
-- Jika muncul "Duplicate column name", berarti kolom sudah ada: tidak perlu dijalankan.
-- ============================================================================
USE kopinara_db;

ALTER TABLE transaksi
  ADD COLUMN metode_pembayaran
      ENUM('Tunai','QRIS','Kartu Debit/Kredit','Transfer / E-Wallet')
      NOT NULL DEFAULT 'Tunai' AFTER tipe_pesanan;

CREATE OR REPLACE VIEW v_laporan_penjualan AS
SELECT t.id, t.kode_trx, t.tanggal_trx, u.nama AS nama_kasir, t.tipe_pesanan,
       t.metode_pembayaran, t.total_bayar, t.uang_diterima, t.kembalian, t.status_pesanan
FROM transaksi t
JOIN pengguna u ON t.id_kasir = u.id;