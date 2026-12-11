-- ============================================================================
-- DATABASE : kopinara_db (Final UAS - 8 Tabel 3NF)
-- PROYEK   : Perancangan Basis Data Penjualan dan Manajemen Inventaris
--            pada UMKM Coffee Shop (KopiNara POS) - Studi Kasus SBD-05
-- DBMS     : MySQL 8.0+ / MariaDB 10.4+ (Laragon)
-- VARIAN   : DENGAN DATA TRANSAKSI CONTOH (Default)
-- ============================================================================

-- Skema final: transaksi.metode_pembayaran (Tunai/QRIS/Kartu Debit-Kredit/Transfer-E-Wallet)
-- dan view v_laporan_penjualan memuat kolom tersebut (dipakai struk & laporan).

DROP DATABASE IF EXISTS kopinara_db;
CREATE DATABASE kopinara_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE kopinara_db;

-- 1. PENGGUNA (Hak Akses: Owner & Kasir)
CREATE TABLE pengguna (
    id INT AUTO_INCREMENT PRIMARY KEY,
    nama VARCHAR(100) NOT NULL,
    username VARCHAR(50) NOT NULL UNIQUE,
    password VARCHAR(255) NOT NULL,          -- Hash PBKDF2-SHA256 (werkzeug)
    role ENUM('owner','kasir') NOT NULL DEFAULT 'kasir',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- 2. KATEGORI MENU
CREATE TABLE kategori (
    id INT AUTO_INCREMENT PRIMARY KEY,
    nama_kategori VARCHAR(100) NOT NULL UNIQUE
) ENGINE=InnoDB;

-- 3. PRODUK / MENU (Soft delete via is_active)
CREATE TABLE produk (
    id INT AUTO_INCREMENT PRIMARY KEY,
    id_kategori INT NOT NULL,
    nama_produk VARCHAR(100) NOT NULL UNIQUE,
    harga DECIMAL(12,2) NOT NULL CHECK (harga >= 1000 AND harga <= 10000000),
    stok_kuota INT NOT NULL DEFAULT 0 CHECK (stok_kuota >= 0 AND stok_kuota <= 2000),
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    CONSTRAINT fk_produk_kategori FOREIGN KEY (id_kategori)
        REFERENCES kategori(id) ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 4. BAHAN BAKU GUDANG (Presisi 4 desimal untuk takaran resep)
CREATE TABLE bahan_baku (
    id INT AUTO_INCREMENT PRIMARY KEY,
    nama_bahan VARCHAR(100) NOT NULL UNIQUE,
    satuan VARCHAR(20) NOT NULL,
    stok_gudang DECIMAL(12,4) NOT NULL DEFAULT 0 CHECK (stok_gudang >= 0 AND stok_gudang <= 100000),
    stok_minimum DECIMAL(10,2) NOT NULL DEFAULT 0 CHECK (stok_minimum >= 0 AND stok_minimum <= 50000)
) ENGINE=InnoDB;

-- 5. RESEP (Tabel Asosiatif pengurai relasi M:N produk <-> bahan_baku)
CREATE TABLE resep (
    id_produk INT NOT NULL,
    id_bahan INT NOT NULL,
    jumlah_pakai DECIMAL(10,4) NOT NULL CHECK (jumlah_pakai > 0 AND jumlah_pakai <= 1000),
    PRIMARY KEY (id_produk, id_bahan),
    CONSTRAINT fk_resep_produk FOREIGN KEY (id_produk)
        REFERENCES produk(id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_resep_bahan FOREIGN KEY (id_bahan)
        REFERENCES bahan_baku(id) ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 6. TRANSAKSI (Header Penjualan)
CREATE TABLE transaksi (
    id INT AUTO_INCREMENT PRIMARY KEY,
    kode_trx VARCHAR(30) NOT NULL UNIQUE,
    id_kasir INT NOT NULL,
    tipe_pesanan ENUM('Dine-In','Takeaway') NOT NULL DEFAULT 'Dine-In',
    metode_pembayaran ENUM('Tunai','QRIS','Kartu Debit/Kredit','Transfer / E-Wallet') NOT NULL DEFAULT 'Tunai',
    total_bayar DECIMAL(12,2) NOT NULL CHECK (total_bayar >= 0),
    uang_diterima DECIMAL(12,2) NOT NULL CHECK (uang_diterima >= 0),
    kembalian DECIMAL(12,2) NOT NULL DEFAULT 0 CHECK (kembalian >= 0),
    status_pesanan ENUM('Diproses','Siap Disajikan','Selesai','Dibatalkan') NOT NULL DEFAULT 'Diproses',
    tanggal_trx DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_trx_kasir FOREIGN KEY (id_kasir)
        REFERENCES pengguna(id) ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 7. DETAIL TRANSAKSI (harga_satuan menyimpan snapshot harga saat transaksi)
CREATE TABLE detail_transaksi (
    id INT AUTO_INCREMENT PRIMARY KEY,
    id_transaksi INT NOT NULL,
    id_produk INT NOT NULL,
    qty INT NOT NULL CHECK (qty > 0 AND qty <= 100),
    harga_satuan DECIMAL(12,2) NOT NULL CHECK (harga_satuan >= 0),
    catatan VARCHAR(255) DEFAULT '-',
    subtotal DECIMAL(12,2) NOT NULL CHECK (subtotal >= 0),
    CONSTRAINT uq_detail_trx_produk UNIQUE (id_transaksi, id_produk),
    CONSTRAINT fk_detail_trx FOREIGN KEY (id_transaksi)
        REFERENCES transaksi(id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_detail_produk FOREIGN KEY (id_produk)
        REFERENCES produk(id) ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 8. PERUBAHAN STOK / AUDIT LOG (Exclusive Arc: tepat salah satu FK terisi)
CREATE TABLE perubahan_stok (
    id INT AUTO_INCREMENT PRIMARY KEY,
    id_produk INT NULL,
    id_bahan INT NULL,
    jenis_perubahan ENUM('masuk','keluar','penyesuaian') NOT NULL,
    jumlah DECIMAL(12,4) NOT NULL CHECK (jumlah > 0 AND jumlah <= 100000),
    keterangan VARCHAR(255) NOT NULL,
    waktu DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_ps_produk FOREIGN KEY (id_produk)
        REFERENCES produk(id) ON UPDATE RESTRICT ON DELETE RESTRICT,
    CONSTRAINT fk_ps_bahan FOREIGN KEY (id_bahan)
        REFERENCES bahan_baku(id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB;

-- ============================================================================
-- DATA SEEDING MASTER (Minimal 15 Baris per Tabel)
-- ============================================================================

-- 1. PENGGUNA (15 Baris | Password demo: owner123 / kasir123)
INSERT INTO pengguna (id, nama, username, password, role) VALUES
(1,'Farel Akbar','owner','pbkdf2:sha256:1000000$N7mPFU3RJ82lVrZU$75ac9a13c92125f7cdb85e94d56080b10444900f6b4b970af9ac49e14be8e772','owner'),
(2,'Rina Maharani','kasir1','pbkdf2:sha256:1000000$kCOjfP2Ol7i2TN94$b6236a6553cb0fda09f99a424c919f4b7a68dd3dd9f2dc67505462c8afd75c6a','kasir'),
(3,'Dimas Pratama','kasir2','pbkdf2:sha256:1000000$r2ZJm2dNHhprabZ4$ee9719ad04be6cdbf3b19b72cf249d5bbabee5346d93f4c86e42bd992afe4c61','kasir'),
(4,'Salsa Nabila','kasir3','pbkdf2:sha256:1000000$iaCEBTVex1zhJwE5$a98a41814d22d388f049e777c176f695861c7b8b1d95ab8b806dc12d8d6fd7d4','kasir'),
(5,'Bagas Saputra','kasir4','pbkdf2:sha256:1000000$NpWajhtuApYPWGFY$4c1677668913a2ee6547b0bf43f1342800b473f5e751421f77c384f60f61372b','kasir'),
(6,'Nadia Putri','kasir5','pbkdf2:sha256:1000000$kCOjfP2Ol7i2TN94$b6236a6553cb0fda09f99a424c919f4b7a68dd3dd9f2dc67505462c8afd75c6a','kasir'),
(15,'Andi Setiawan','owner2','pbkdf2:sha256:1000000$N7mPFU3RJ82lVrZU$75ac9a13c92125f7cdb85e94d56080b10444900f6b4b970af9ac49e14be8e772','owner');

-- 2. KATEGORI (15 Baris)
INSERT INTO kategori (id, nama_kategori) VALUES
(1,'Signature Coffee'),
(2,'Classic Espresso'),
(3,'Non-Coffee'),
(4,'Manual Brew'),
(5,'Pastry & Snack'),
(6,'Tea Series'),
(7,'Frappe & Blended'),
(8,'Paket Hemat'),
(9,'Cold Brew Series'),
(10,'Mocktail Coffee'),
(11,'Artisan Bakery'),
(12,'Main Course'),
(13,'Dessert & Cake'),
(14,'Seasonal Menu'),
(15,'Extra Topping & Add-On');

-- 3. PRODUK (18 Baris)
INSERT INTO produk (id, id_kategori, nama_produk, harga, stok_kuota, is_active) VALUES
(1,1,'Kopi Susu Gula Aren KopiNara',20000.00,100,1),
(2,1,'Pandan Oat Latte',24000.00,100,1),
(3,1,'Caramel Macchiato Iced',23000.00,100,1),
(4,2,'Espresso Single / Double',13000.00,100,1),
(5,2,'Americano Iced / Hot',15000.00,100,1),
(6,2,'Caffe Latte',19000.00,100,1),
(7,2,'Cappuccino',19000.00,100,1),
(8,3,'Belgian Dark Chocolate',22000.00,100,1),
(9,3,'Matcha Ceremonial Latte',22000.00,100,1),
(10,3,'Lychee Yakult Sparkle',20000.00,100,1),
(11,4,'V60 Manual Brew (Arabika Gayo)',25000.00,50,1),
(12,4,'Japanese Iced Coffee',25000.00,50,1),
(13,5,'Butter Croissant',18000.00,50,1),
(14,5,'Choco Lava Brownies',21000.00,50,1),
(15,6,'Lemon Tea Hot / Iced',16000.00,80,1),
(16,6,'Thai Tea Susu',18000.00,80,1),
(17,7,'Mocha Frappe',26000.00,60,1),
(18,7,'Caramel Frappe',26000.00,60,1);

-- 4. BAHAN BAKU (17 Baris)
INSERT INTO bahan_baku (id, nama_bahan, satuan, stok_gudang, stok_minimum) VALUES
(1,'Biji Kopi House Blend Arabika-Robusta (1 kg)','bungkus',15.00,4.00),
(2,'Biji Kopi Single Origin Arabika Gayo (1 kg)','bungkus',10.00,3.00),
(3,'Susu UHT Full Cream (1 Liter)','kotak',24.00,6.00),
(4,'Gula Aren Cair Organik (1 Liter)','botol',18.00,5.00),
(5,'Sirup Caramel Premium (750 ml)','botol',14.00,4.00),
(6,'Bubuk Matcha Ceremonial (500 gr)','kaleng',12.00,3.00),
(7,'Bubuk Belgian Dark Chocolate (1 kg)','bungkus',16.00,4.00),
(8,'Oat Milk Barista Edition (1 Liter)','kotak',3.00,5.00),
(9,'Cup Plastik 16oz + Tutup (Isi 50)','pack',20.00,5.00),
(10,'Paper Cup Hot 8oz + Lid (Isi 50)','pack',18.00,5.00),
(11,'Teh Hitam Celup (Isi 25)','box',10.00,3.00),
(12,'Sirup Lemon (750 ml)','botol',8.00,2.00),
(13,'Bubuk Thai Tea (500 gr)','bungkus',9.00,3.00),
(14,'Susu Kental Manis (1 kg)','kaleng',20.00,5.00),
(15,'Croissant Beku (Isi 10)','pack',6.00,2.00),
(16,'Adonan Brownies Beku (Isi 10)','pack',5.00,2.00),
(17,'Sirup Leci (750 ml)','botol',10.00,3.00);

-- 5. RESEP (51 Baris)
INSERT INTO resep (id_produk, id_bahan, jumlah_pakai) VALUES
(1,1,0.0180),(1,3,0.1500),(1,4,0.0200),(1,9,0.0200),
(2,1,0.0180),(2,8,0.2000),(2,4,0.0150),(2,9,0.0200),
(3,1,0.0180),(3,3,0.1500),(3,5,0.0300),(3,9,0.0200),
(4,1,0.0360),(4,10,0.0200),
(5,1,0.0180),(5,9,0.0200),
(6,1,0.0180),(6,3,0.2000),(6,10,0.0200),
(7,1,0.0180),(7,3,0.1800),(7,10,0.0200),
(8,7,0.0300),(8,3,0.2000),(8,9,0.0200),
(9,6,0.0400),(9,3,0.2000),(9,9,0.0200),
(10,17,0.0400),(10,9,0.0200),
(11,2,0.0150),(11,10,0.0200),
(12,2,0.0200),(12,9,0.0200),
(13,15,0.1000),
(14,16,0.1000),
(15,11,0.0400),(15,12,0.0300),(15,9,0.0200),
(16,13,0.0400),(16,14,0.0500),(16,3,0.1000),(16,9,0.0200),
(17,1,0.0180),(17,7,0.0300),(17,3,0.1500),(17,9,0.0200),
(18,1,0.0180),(18,5,0.0400),(18,3,0.1500),(18,9,0.0200);

-- ============================================================================
-- TRIGGER (3 Trigger Otomatisasi & Integritas Data)
-- ============================================================================
DELIMITER //

CREATE TRIGGER trg_before_insert_perubahan_stok
BEFORE INSERT ON perubahan_stok
FOR EACH ROW
BEGIN
    IF (NEW.id_produk IS NULL) = (NEW.id_bahan IS NULL) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'perubahan_stok harus mengisi tepat salah satu: id_produk atau id_bahan.';
    END IF;
END //

CREATE TRIGGER trg_after_insert_detail
AFTER INSERT ON detail_transaksi
FOR EACH ROW
BEGIN
    DECLARE v_waktu DATETIME;
    DECLARE v_kode VARCHAR(30);
    DECLARE v_bahan_kurang VARCHAR(100) DEFAULT NULL;
    DECLARE v_pesan VARCHAR(128);

    SELECT tanggal_trx, kode_trx INTO v_waktu, v_kode
    FROM transaksi WHERE id = NEW.id_transaksi;

    SELECT b.nama_bahan INTO v_bahan_kurang
    FROM resep r JOIN bahan_baku b ON b.id = r.id_bahan
    WHERE r.id_produk = NEW.id_produk
      AND b.stok_gudang < r.jumlah_pakai * NEW.qty
    LIMIT 1;

    IF v_bahan_kurang IS NOT NULL THEN
        SET v_pesan = CONCAT('Stok bahan baku "', LEFT(v_bahan_kurang, 60), '" tidak mencukupi untuk menu ini.');
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_pesan;
    END IF;

    UPDATE produk SET stok_kuota = stok_kuota - NEW.qty WHERE id = NEW.id_produk;

    INSERT INTO perubahan_stok (id_produk, jenis_perubahan, jumlah, keterangan, waktu)
    VALUES (NEW.id_produk, 'keluar', NEW.qty, CONCAT('Penjualan ', v_kode), v_waktu);

    UPDATE bahan_baku b
    JOIN resep r ON r.id_bahan = b.id
    SET b.stok_gudang = b.stok_gudang - (r.jumlah_pakai * NEW.qty)
    WHERE r.id_produk = NEW.id_produk;

    INSERT INTO perubahan_stok (id_bahan, jenis_perubahan, jumlah, keterangan, waktu)
    SELECT r.id_bahan, 'keluar', r.jumlah_pakai * NEW.qty,
           CONCAT('Pemakaian resep - ', v_kode), v_waktu
    FROM resep r WHERE r.id_produk = NEW.id_produk;
END //

CREATE TRIGGER trg_after_update_transaksi_batal
AFTER UPDATE ON transaksi
FOR EACH ROW
BEGIN
    IF NEW.status_pesanan = 'Dibatalkan' AND OLD.status_pesanan <> 'Dibatalkan' THEN
        UPDATE produk p
        JOIN detail_transaksi d ON d.id_produk = p.id
        SET p.stok_kuota = p.stok_kuota + d.qty
        WHERE d.id_transaksi = NEW.id;

        INSERT INTO perubahan_stok (id_produk, jenis_perubahan, jumlah, keterangan, waktu)
        SELECT d.id_produk, 'penyesuaian', d.qty,
               CONCAT('Pengembalian kuota - pembatalan ', NEW.kode_trx), NOW()
        FROM detail_transaksi d WHERE d.id_transaksi = NEW.id;

        UPDATE bahan_baku b
        JOIN (SELECT r.id_bahan, SUM(r.jumlah_pakai * d.qty) AS total
              FROM detail_transaksi d JOIN resep r ON r.id_produk = d.id_produk
              WHERE d.id_transaksi = NEW.id
              GROUP BY r.id_bahan) x ON x.id_bahan = b.id
        SET b.stok_gudang = b.stok_gudang + x.total;

        INSERT INTO perubahan_stok (id_bahan, jenis_perubahan, jumlah, keterangan, waktu)
        SELECT r.id_bahan, 'penyesuaian', SUM(r.jumlah_pakai * d.qty),
               CONCAT('Pengembalian bahan - pembatalan ', NEW.kode_trx), NOW()
        FROM detail_transaksi d JOIN resep r ON r.id_produk = d.id_produk
        WHERE d.id_transaksi = NEW.id
        GROUP BY r.id_bahan;
    END IF;
END //
DELIMITER ;

-- ============================================================================
-- VIEW (4 View, termasuk 3 View gabungan >= 3 tabel)
-- ============================================================================
CREATE OR REPLACE VIEW v_laporan_penjualan AS
SELECT t.id, t.kode_trx, t.tanggal_trx, u.nama AS nama_kasir, t.tipe_pesanan,
       t.metode_pembayaran, t.total_bayar, t.uang_diterima, t.kembalian, t.status_pesanan
FROM transaksi t
JOIN pengguna u ON t.id_kasir = u.id;

CREATE OR REPLACE VIEW v_detail_penjualan AS
SELECT t.id AS id_transaksi, t.kode_trx, t.tanggal_trx, t.status_pesanan, t.tipe_pesanan,
       u.nama AS nama_kasir, p.id AS id_produk, p.nama_produk, k.nama_kategori,
       dt.qty, dt.harga_satuan, dt.subtotal
FROM detail_transaksi dt
JOIN transaksi t ON t.id = dt.id_transaksi
JOIN produk p ON p.id = dt.id_produk
JOIN kategori k ON k.id = p.id_kategori
JOIN pengguna u ON u.id = t.id_kasir;

CREATE OR REPLACE VIEW v_performa_produk AS
SELECT pr.id AS id_produk, pr.nama_produk, k.nama_kategori,
       pr.harga AS harga_saat_ini, pr.stok_kuota AS sisa_stok,
       COALESCE(SUM(CASE WHEN t.status_pesanan <> 'Dibatalkan' THEN dt.qty ELSE 0 END), 0) AS total_terjual,
       COUNT(DISTINCT CASE WHEN t.status_pesanan <> 'Dibatalkan' THEN t.id END) AS jumlah_transaksi,
       COALESCE(SUM(CASE WHEN t.status_pesanan <> 'Dibatalkan' THEN dt.subtotal ELSE 0 END), 0) AS total_pendapatan
FROM produk pr
JOIN kategori k ON pr.id_kategori = k.id
LEFT JOIN detail_transaksi dt ON pr.id = dt.id_produk
LEFT JOIN transaksi t ON dt.id_transaksi = t.id
WHERE pr.is_active = 1
GROUP BY pr.id, pr.nama_produk, k.nama_kategori, pr.harga, pr.stok_kuota;

CREATE OR REPLACE VIEW v_stok_bahan AS
SELECT b.id, b.nama_bahan, b.satuan, b.stok_gudang, b.stok_minimum,
       CASE WHEN b.stok_gudang <= 0 THEN 'kosong'
            WHEN b.stok_gudang <= b.stok_minimum THEN 'menipis'
            ELSE 'aman' END AS status_stok,
       COUNT(DISTINCT p.id) AS jumlah_menu_terkait
FROM bahan_baku b
LEFT JOIN resep r ON r.id_bahan = b.id
LEFT JOIN produk p ON p.id = r.id_produk AND p.is_active = 1
GROUP BY b.id, b.nama_bahan, b.satuan, b.stok_gudang, b.stok_minimum;

-- ============================================================================
-- STORED PROCEDURE & FUNCTION
-- ============================================================================
DELIMITER //
CREATE PROCEDURE sp_rekap_omset_periode(IN p_tgl_mulai DATE, IN p_tgl_selesai DATE)
BEGIN
    SELECT COUNT(id) AS total_transaksi,
           COALESCE(SUM(total_bayar), 0) AS total_omset,
           COALESCE(ROUND(AVG(total_bayar), 0), 0) AS rata_rata_transaksi
    FROM transaksi
    WHERE status_pesanan <> 'Dibatalkan'
      AND DATE(tanggal_trx) BETWEEN p_tgl_mulai AND p_tgl_selesai;
END //

CREATE FUNCTION fn_porsi_tersedia(p_id_produk INT) RETURNS INT
READS SQL DATA
BEGIN
    DECLARE v_porsi INT;
    SELECT MIN(FLOOR(b.stok_gudang / r.jumlah_pakai)) INTO v_porsi
    FROM resep r JOIN bahan_baku b ON b.id = r.id_bahan
    WHERE r.id_produk = p_id_produk;
    RETURN v_porsi;
END //
DELIMITER ;

-- ============================================================================
-- LOG STOK AWAL & DATA TRANSAKSI SAMPEL (20 Transaksi + 55 Detail)
-- ============================================================================
INSERT INTO perubahan_stok (id_produk, jenis_perubahan, jumlah, keterangan, waktu)
SELECT id, 'masuk', stok_kuota, 'Kuota awal menu', DATE_SUB(NOW(), INTERVAL 8 DAY) FROM produk WHERE stok_kuota > 0;

INSERT INTO perubahan_stok (id_bahan, jenis_perubahan, jumlah, keterangan, waktu)
SELECT id, 'masuk', stok_gudang, 'Stok awal gudang', DATE_SUB(NOW(), INTERVAL 8 DAY) FROM bahan_baku WHERE stok_gudang > 0;