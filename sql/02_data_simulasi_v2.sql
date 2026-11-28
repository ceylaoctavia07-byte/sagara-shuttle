-- =====================================================================
-- 02_data_simulasi_v2.sql : PEMBARUAN DATA SIMULASI (v1 -> v2)
-- Proyek   : reservasi-travel (Neon PostgreSQL, branch production, db neondb)
-- Penyusun : Anggota 4 (Agesti) - Data Simulasi dan Pengisian Database
-- Dasar    : Ketentuan Booking BK-01 s.d. BK-12 (Tabel 1.3), Tabel 1.5 dan 2.11
--            (kombinasi status), 01_schema_v2.sql milik Anggota 3
--
-- ISI SKRIP
--   1. Usia penumpang dan jumlah balita pada 13 reservasi lama
--   2. TRV-0004 diubah dari "dibatalkan pelanggan" menjadi HANGUS (BK-04)
--   3. Reservasi baru TRV-0014 (AKTIF, belum dibayar, batas bayar belum lewat)
--   4. Data pembayaran (15 baris: LUNAS, MENUNGGU, GAGAL, DIKEMBALIKAN)
--   5. Pemeriksaan kesesuaian data (C1 - C8)
--
-- PRASYARAT
--   - 01_schema_v2.sql SUDAH dijalankan (kolom usia_penumpang, jumlah_balita,
--     batas_bayar, alasan_batal ada; trigger dan fungsi hangus ada).
--   - Data simulasi lama (02_data_simulasi.sql: 2 armada, 8 pelanggan,
--     4 jadwal, 13 reservasi TRV-0001 s.d. TRV-0013) masih ada.
--   - Tabel pembayaran masih KOSONG.
--   Cek awal (jalankan SEBELUM skrip, satu per satu):
--     SELECT status, COUNT(*) FROM reservasi GROUP BY status;
--         harapan: AKTIF 10 dan DIBATALKAN 3
--     SELECT COUNT(*) FROM pembayaran;
--         harapan: 0
--   Jika hasilnya berbeda (misalnya reservasi AKTIF sudah berubah menjadi
--   DIBATALKAN karena fn_hanguskan_reservasi() pernah dijalankan), JANGAN
--   jalankan skrip ini dan kabari Anggota 3 dan Anggota 4.
--
-- SIFAT SKRIP
--   - Ini PEMBARUAN (UPDATE + INSERT), bukan reset. Tidak menghapus data.
--   - Aman dijalankan ulang: UPDATE bersifat menimpa dengan nilai yang sama,
--     INSERT memakai ON CONFLICT DO NOTHING (kode_booking / kode_pembayaran).
--   - Tidak memakai id manual. Relasi dicari lewat kode_booking, plat nomor,
--     jadwal, dan nomor telepon.
--
-- CARA MENJALANKAN DI NEON (SQL Editor)
--   a. Bagian 1 sampai 4: sorot semuanya (dari UPDATE pertama sampai INSERT
--      pembayaran) > Run Selected / Ctrl+Enter. Jalankan SEKALI.
--   b. Bagian 5: jalankan SATU query per kali (C1, C2, ... C8), screenshot tiap hasil.
--
-- PERINGATAN
--   - TRV-0014 dibuat dengan waktu_dibuat = jam database saat skrip dijalankan
--     dikurangi 10 menit, supaya batas bayarnya BELUM lewat. Sekitar 50 menit
--     kemudian batas itu lewat; jika aplikasi/fn_hanguskan_reservasi() dipanggil
--     sesudahnya, TRV-0014 menjadi HANGUS. Ambil screenshot C1 - C8 segera
--     setelah skrip dijalankan (hasil bagian 5 di bawah berlaku untuk saat itu).
--   - Jangan menjalankan 01_schema.sql (v1) lagi: file itu menghapus semua data.
--   - Seluruh data fiktif.
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. USIA PENUMPANG DAN JUMLAH BALITA (menggantikan nilai sementara 25)
--    * usia_penumpang 5 s.d. 120 (BK-07). Satu pelanggan = satu usia
--      (mis. Andi 34 pada TRV-0001 dan TRV-0007).
--    * jumlah_balita: balita dipangku, gratis, tidak memakai kursi (BK-08).
--      TRV-0012 memuat 3 balita untuk menunjukkan tidak ada batas maksimal.
-- ---------------------------------------------------------------------
UPDATE reservasi r
   SET usia_penumpang = v.usia,
       jumlah_balita  = v.balita
  FROM (VALUES
        ('TRV-0001', 34, 1),
        ('TRV-0002', 28, 0),
        ('TRV-0003', 45, 0),
        ('TRV-0004', 19, 0),
        ('TRV-0005', 52, 0),
        ('TRV-0006', 67, 0),
        ('TRV-0007', 34, 2),
        ('TRV-0008', 23, 0),
        ('TRV-0009', 17, 0),
        ('TRV-0010', 28, 0),
        ('TRV-0011', 45, 0),
        ('TRV-0012', 19, 3),
        ('TRV-0013', 67, 0)
       ) AS v(kode_booking, usia, balita)
 WHERE r.kode_booking = v.kode_booking;


-- ---------------------------------------------------------------------
-- 2. TRV-0004 : DIBATALKAN karena HANGUS (BK-04)
--    Pada data lama TRV-0004 dibatalkan pelanggan. Sekarang dijadikan contoh
--    hangus: alasan_batal HANGUS dan waktu_dibatalkan = batas_bayar.
--    Kursi 5 kemudian dipesan ulang oleh TRV-0005 (BK-05).
-- ---------------------------------------------------------------------
UPDATE reservasi
   SET alasan_batal     = 'HANGUS',
       waktu_dibatalkan = batas_bayar
 WHERE kode_booking = 'TRV-0004'
   AND status       = 'DIBATALKAN';


-- ---------------------------------------------------------------------
-- 3. RESERVASI BARU TRV-0014
--    AKTIF, belum dibayar, batas bayar belum lewat (dibuat 10 menit lalu).
--    Jadwal 21 Nov 2026 06:00 (Hiace), kursi 9, Rizky Maulana (usia 52).
--    batas_bayar diisi otomatis oleh trigger (waktu_dibuat + 1 jam).
-- ---------------------------------------------------------------------
INSERT INTO reservasi
    (kode_booking, id_jadwal, id_pelanggan, nomor_kursi, usia_penumpang,
     jumlah_balita, harga_tiket, status, waktu_dibuat)
SELECT 'TRV-0014', j.id_jadwal, p.id_pelanggan, 9, 52,
       0, j.tarif, 'AKTIF', now() - INTERVAL '10 minutes'
  FROM jadwal j
  JOIN armada    a ON a.id_armada = j.id_armada
  JOIN pelanggan p ON p.no_telepon = '081200000005'
 WHERE a.plat_nomor        = 'D 7001 SIM'
   AND j.tanggal_berangkat = DATE '2026-11-21'
   AND j.jam_berangkat     = TIME '06:00'
ON CONFLICT (kode_booking) DO NOTHING;


-- ---------------------------------------------------------------------
-- 4. DATA PEMBAYARAN (15 baris)
--    Sesuai Tabel 1.5 / 2.11:
--      LUNAS (10)        : 10 reservasi AKTIF yang dibayar sebelum batas_bayar
--                          (waktu_bayar = waktu_dibuat reservasi + 5 s.d. 50 menit)
--      MENUNGGU (1)      : TRV-0014, belum dibayar
--      GAGAL (2)         : PAY-0004 (TRV-0004, MENUNGGU -> GAGAL karena hangus)
--                          PAY-0009 (percobaan TRV-0009 gagal, lalu LUNAS pada PAY-0010)
--      DIKEMBALIKAN (2)  : TRV-0011 dan TRV-0013 (dibatalkan pelanggan, sudah LUNAS)
--    jumlah_bayar = harga_tiket (BK-09). Hanya satu LUNAS per reservasi.
--    Pembayaran LUNAS hanya untuk reservasi AKTIF dan sebelum batas_bayar
--    (trg_pembayaran_cek_batas), sehingga DIKEMBALIKAN dan GAGAL ditulis
--    langsung sebagai status akhirnya.
-- ---------------------------------------------------------------------
INSERT INTO pembayaran
    (kode_pembayaran, id_reservasi, metode_pembayaran, jumlah_bayar,
     status_pembayaran, waktu_dibuat, waktu_bayar)
SELECT v.kode_pembayaran,
       r.id_reservasi,
       v.metode,
       r.harga_tiket,
       v.status,
       r.waktu_dibuat + make_interval(mins => v.menit_dibuat),
       CASE WHEN v.menit_bayar IS NULL THEN NULL
            ELSE r.waktu_dibuat + make_interval(mins => v.menit_bayar) END
  FROM (VALUES
        ('PAY-0001', 'TRV-0001', 'TRANSFER', 'LUNAS',        2, 15),
        ('PAY-0002', 'TRV-0002', 'QRIS',     'LUNAS',        1,  8),
        ('PAY-0003', 'TRV-0003', 'E_WALLET', 'LUNAS',        3, 20),
        ('PAY-0004', 'TRV-0004', 'TRANSFER', 'GAGAL',        2, NULL),
        ('PAY-0005', 'TRV-0005', 'QRIS',     'LUNAS',        2, 12),
        ('PAY-0006', 'TRV-0006', 'TUNAI',    'LUNAS',        4, 30),
        ('PAY-0007', 'TRV-0007', 'E_WALLET', 'LUNAS',        1,  5),
        ('PAY-0008', 'TRV-0008', 'TRANSFER', 'LUNAS',        2, 45),
        ('PAY-0009', 'TRV-0009', 'QRIS',     'GAGAL',        2, NULL),
        ('PAY-0010', 'TRV-0009', 'TRANSFER', 'LUNAS',       15, 25),
        ('PAY-0011', 'TRV-0010', 'E_WALLET', 'LUNAS',        2, 10),
        ('PAY-0012', 'TRV-0011', 'QRIS',     'DIKEMBALIKAN', 2, 18),
        ('PAY-0013', 'TRV-0012', 'TRANSFER', 'LUNAS',        3, 50),
        ('PAY-0014', 'TRV-0013', 'E_WALLET', 'DIKEMBALIKAN', 2,  9),
        ('PAY-0015', 'TRV-0014', 'QRIS',     'MENUNGGU',     2, NULL)
       ) AS v(kode_pembayaran, kode_booking, metode, status, menit_dibuat, menit_bayar)
  JOIN reservasi r ON r.kode_booking = v.kode_booking
ON CONFLICT (kode_pembayaran) DO NOTHING;


-- ---------------------------------------------------------------------
-- 5. PEMERIKSAAN KESESUAIAN DATA (jalankan SATU per satu, screenshot)
-- ---------------------------------------------------------------------

-- C1. Jumlah baris per tabel
-- Harapan: armada 2, pelanggan 8, jadwal 4, reservasi 14, pembayaran 15
SELECT 'armada' AS tabel, COUNT(*) AS jumlah_baris FROM armada
UNION ALL SELECT 'pelanggan',  COUNT(*) FROM pelanggan
UNION ALL SELECT 'jadwal',     COUNT(*) FROM jadwal
UNION ALL SELECT 'reservasi',  COUNT(*) FROM reservasi
UNION ALL SELECT 'pembayaran', COUNT(*) FROM pembayaran;

-- C2. Reservasi per status dan alasan batal
-- Harapan: AKTIF (kosong) 11 | DIBATALKAN HANGUS 1 | DIBATALKAN PELANGGAN 2
SELECT status,
       COALESCE(alasan_batal, '(kosong)') AS alasan_batal,
       COUNT(*)                           AS jumlah
  FROM reservasi
 GROUP BY status, alasan_batal
 ORDER BY status, alasan_batal;

-- C3. Pembayaran per status
-- Harapan: DIKEMBALIKAN 2 | GAGAL 2 | LUNAS 10 | MENUNGGU 1
SELECT status_pembayaran, COUNT(*) AS jumlah
  FROM pembayaran
 GROUP BY status_pembayaran
 ORDER BY status_pembayaran;

-- C4. Usia dan balita
-- Harapan: usia_terendah 17, usia_tertinggi 67, total_balita 6 (maksimal 3 per reservasi)
SELECT MIN(usia_penumpang) AS usia_terendah,
       MAX(usia_penumpang) AS usia_tertinggi,
       SUM(jumlah_balita)  AS total_balita,
       MAX(jumlah_balita)  AS balita_terbanyak
  FROM reservasi;

-- C5. Nomor kursi tidak melebihi kapasitas armada (Harapan: 0 baris)
SELECT r.kode_booking, r.nomor_kursi, a.kapasitas_kursi
  FROM reservasi r
  JOIN jadwal j ON j.id_jadwal = r.id_jadwal
  JOIN armada a ON a.id_armada = j.id_armada
 WHERE r.nomor_kursi > a.kapasitas_kursi;

-- C6. Tidak ada kursi AKTIF ganda pada jadwal yang sama (Harapan: 0 baris)
SELECT id_jadwal, nomor_kursi, COUNT(*) AS jumlah_aktif
  FROM reservasi
 WHERE status = 'AKTIF'
 GROUP BY id_jadwal, nomor_kursi
HAVING COUNT(*) > 1;

-- C7. Konsistensi reservasi dan pembayaran (Harapan: seluruh baris status_cek = OK)
SELECT 'Reservasi AKTIF tanpa pembayaran LUNAS (hanya TRV-0014)' AS pemeriksaan,
       (SELECT COUNT(*) FROM reservasi r
         WHERE r.status = 'AKTIF'
           AND NOT EXISTS (SELECT 1 FROM pembayaran p
                            WHERE p.id_reservasi = r.id_reservasi
                              AND p.status_pembayaran = 'LUNAS'))::int AS hasil,
       1 AS harapan,
       CASE WHEN (SELECT COUNT(*) FROM reservasi r
                   WHERE r.status = 'AKTIF'
                     AND NOT EXISTS (SELECT 1 FROM pembayaran p
                                      WHERE p.id_reservasi = r.id_reservasi
                                        AND p.status_pembayaran = 'LUNAS')) = 1
            THEN 'OK' ELSE 'PERIKSA' END AS status_cek
UNION ALL
SELECT 'Pembayaran LUNAS pada reservasi yang bukan AKTIF',
       (SELECT COUNT(*) FROM pembayaran p
          JOIN reservasi r ON r.id_reservasi = p.id_reservasi
         WHERE p.status_pembayaran = 'LUNAS' AND r.status <> 'AKTIF')::int,
       0,
       CASE WHEN (SELECT COUNT(*) FROM pembayaran p
                    JOIN reservasi r ON r.id_reservasi = p.id_reservasi
                   WHERE p.status_pembayaran = 'LUNAS' AND r.status <> 'AKTIF') = 0
            THEN 'OK' ELSE 'PERIKSA' END
UNION ALL
SELECT 'Pembayaran LUNAS melewati batas_bayar',
       (SELECT COUNT(*) FROM pembayaran p
          JOIN reservasi r ON r.id_reservasi = p.id_reservasi
         WHERE p.status_pembayaran = 'LUNAS' AND p.waktu_bayar > r.batas_bayar)::int,
       0,
       CASE WHEN (SELECT COUNT(*) FROM pembayaran p
                    JOIN reservasi r ON r.id_reservasi = p.id_reservasi
                   WHERE p.status_pembayaran = 'LUNAS' AND p.waktu_bayar > r.batas_bayar) = 0
            THEN 'OK' ELSE 'PERIKSA' END
UNION ALL
SELECT 'jumlah_bayar tidak sama dengan harga_tiket',
       (SELECT COUNT(*) FROM pembayaran p
          JOIN reservasi r ON r.id_reservasi = p.id_reservasi
         WHERE p.jumlah_bayar <> r.harga_tiket)::int,
       0,
       CASE WHEN (SELECT COUNT(*) FROM pembayaran p
                    JOIN reservasi r ON r.id_reservasi = p.id_reservasi
                   WHERE p.jumlah_bayar <> r.harga_tiket) = 0
            THEN 'OK' ELSE 'PERIKSA' END;

-- C8. Data reservasi yang tersimpan (14 baris, untuk screenshot)
SELECT r.kode_booking, p.nama_pelanggan, j.tanggal_berangkat, j.jam_berangkat,
       r.nomor_kursi, r.usia_penumpang AS usia, r.jumlah_balita AS balita,
       r.status, COALESCE(r.alasan_batal, '-') AS alasan_batal,
       COALESCE(string_agg(b.status_pembayaran, ', ' ORDER BY b.id_pembayaran), '-') AS pembayaran
  FROM reservasi r
  JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan
  JOIN jadwal    j ON j.id_jadwal    = r.id_jadwal
  LEFT JOIN pembayaran b ON b.id_reservasi = r.id_reservasi
 GROUP BY r.kode_booking, p.nama_pelanggan, j.tanggal_berangkat, j.jam_berangkat,
          r.nomor_kursi, r.usia_penumpang, r.jumlah_balita, r.status, r.alasan_batal
 ORDER BY r.kode_booking;
