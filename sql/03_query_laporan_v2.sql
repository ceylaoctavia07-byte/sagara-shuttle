-- =====================================================================
-- 03_query_laporan_v2.sql : PEMBARUAN QUERY LAPORAN (v1 -> v2)
-- Proyek   : reservasi-travel (Neon PostgreSQL, branch production, db neondb)
-- Penyusun : Anggota 5 (Ceyla) - Query SQL, JOIN, dan Perhitungan Kursi
-- Dasar    : Ketentuan Booking BK-01 s.d. BK-12 (Tabel 1.3), skema
--            01_schema_v2.sql, dan data 02_data_simulasi_v2.sql
--
-- ISI SKRIP (semua hanya SELECT, tidak mengubah data)
--   Q1   JOIN jadwal + armada
--   Q2   Kapasitas, kursi terisi, sisa kursi per jadwal            (B04)
--   Q3   Reservasi AKTIF, dibatalkan HANGUS, dibatalkan PELANGGAN per jadwal
--   Q4   Nomor kursi terisi per jadwal
--   Q5   Nomor kursi kosong per jadwal
--   Q6   Detail reservasi (usia, balita, status, pembayaran)
--   Q7   Ringkasan per tanggal
--   Q8a  Cek reservasi, kontak benar    (U06)
--   Q8b  Cek reservasi, kontak salah    (U07)
--   Q9   Pendapatan simulasi dari pembayaran LUNAS
--   Q10  Pemeriksaan konsistensi (kolom status_cek harus OK semua)
--   Q11  [BARU] Reservasi belum bayar beserta sisa waktunya
--   Q12  [BARU] Reservasi hangus
--   Q13  [BARU] Ringkasan pembayaran per status
--   Q14  [BARU] Riwayat kursi 5 (tersedia lagi setelah hangus)
--   Q15  [BARU] Total penumpang (kursi AKTIF + balita)
--
-- ATURAN PERHITUNGAN
--   kursi_terisi = jumlah reservasi berstatus AKTIF pada jadwal tsb.
--   sisa_kursi   = kapasitas_kursi - kursi_terisi.
--   DIBATALKAN (HANGUS maupun PELANGGAN) TIDAK dihitung kursi terisi (BK-05).
--   Balita dipangku, tidak memakai kursi, TIDAK mengurangi sisa kursi (BK-08).
--   Pendapatan hanya dari pembayaran berstatus LUNAS (DIKEMBALIKAN, GAGAL,
--   dan MENUNGGU tidak dihitung).
--
-- PERINGATAN
--   * JANGAN menjalankan fn_hanguskan_reservasi() di data asli. Fungsi itu
--     menghanguskan TRV-0014 dan mengubah semua angka di bawah. Skrip ini
--     tidak memanggilnya.
--   * TRV-0014 AKTIF hanya sampai batas bayarnya lewat (sekitar 50 menit
--     setelah 02_data_simulasi_v2.sql dijalankan). Jika angka tidak cocok,
--     periksa dulu status TRV-0014.
--   * Q11 menampilkan sisa waktu dari jam database saat query dijalankan,
--     jadi nilainya berubah-ubah. Jika batas bayar sudah lewat, kolom
--     keterangan berisi LEWAT BATAS (belum dihanguskan).
--   * Di Neon SQL Editor jalankan SATU query per kali (sorot satu blok >
--     Ctrl+Enter), karena editor menampilkan hasil query terakhir.
--
-- HASIL YANG DIHARAPKAN (data v2, TRV-0014 masih AKTIF)
--   Jadwal               Kapasitas Terisi Sisa Aktif Hangus Pelanggan
--   20 Nov 06:00 Hiace      14        5     9     5     1       0
--   20 Nov 13:00 Elf        11        3     8     3     0       0
--   21 Nov 06:00 Hiace      14        3    11     3     0       1
--   21 Nov 13:00 Elf        11        0    11     0     0       1
-- =====================================================================


-- ---------------------------------------------------------------------
-- Q1. JOIN jadwal + armada (harapan: 4 baris)
-- ---------------------------------------------------------------------
SELECT j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat,
       j.lokasi_asal, j.lokasi_tujuan,
       a.nama_armada, a.plat_nomor, a.jenis_armada, a.kapasitas_kursi, j.tarif
  FROM jadwal j
  JOIN armada a ON a.id_armada = j.id_armada
 ORDER BY j.tanggal_berangkat, j.jam_berangkat;


-- ---------------------------------------------------------------------
-- Q2. KAPASITAS, KURSI TERISI, SISA KURSI PER JADWAL  (bukti B04)
--     Syarat status AKTIF di klausa ON agar jadwal tanpa reservasi AKTIF
--     tetap tampil (terisi 0).
--     Harapan terisi/sisa: 5/9, 3/8, 3/11, 0/11
-- ---------------------------------------------------------------------
SELECT j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat,
       a.nama_armada, a.kapasitas_kursi,
       COUNT(r.id_reservasi)                     AS kursi_terisi,
       a.kapasitas_kursi - COUNT(r.id_reservasi) AS sisa_kursi,
       ROUND(100.0 * COUNT(r.id_reservasi) / a.kapasitas_kursi, 1) AS persen_terisi,
       j.tarif
  FROM jadwal j
  JOIN armada a          ON a.id_armada = j.id_armada
  LEFT JOIN reservasi r  ON r.id_jadwal = j.id_jadwal AND r.status = 'AKTIF'
 GROUP BY j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat,
          a.nama_armada, a.kapasitas_kursi, j.tarif
 ORDER BY j.tanggal_berangkat, j.jam_berangkat;


-- ---------------------------------------------------------------------
-- Q3. Reservasi AKTIF dan DIBATALKAN (dipisah menurut alasan) per jadwal
--     Harapan (aktif / hangus / pelanggan / total dibatalkan):
--       20 Nov 06:00 -> 5 / 1 / 0 / 1     20 Nov 13:00 -> 3 / 0 / 0 / 0
--       21 Nov 06:00 -> 3 / 0 / 1 / 1     21 Nov 13:00 -> 0 / 0 / 1 / 1
--     Total keseluruhan: AKTIF 11, DIBATALKAN 3
-- ---------------------------------------------------------------------
SELECT j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat,
       a.nama_armada, a.kapasitas_kursi,
       COUNT(r.id_reservasi) FILTER (WHERE r.status = 'AKTIF')                              AS reservasi_aktif,
       COUNT(r.id_reservasi) FILTER (WHERE r.status = 'DIBATALKAN' AND r.alasan_batal = 'HANGUS')    AS batal_hangus,
       COUNT(r.id_reservasi) FILTER (WHERE r.status = 'DIBATALKAN' AND r.alasan_batal = 'PELANGGAN') AS batal_pelanggan,
       COUNT(r.id_reservasi) FILTER (WHERE r.status = 'DIBATALKAN')                         AS total_dibatalkan,
       a.kapasitas_kursi
         - COUNT(r.id_reservasi) FILTER (WHERE r.status = 'AKTIF')                          AS sisa_kursi
  FROM jadwal j
  JOIN armada a          ON a.id_armada = j.id_armada
  LEFT JOIN reservasi r  ON r.id_jadwal = j.id_jadwal
 GROUP BY j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat,
          a.nama_armada, a.kapasitas_kursi
 ORDER BY j.tanggal_berangkat, j.jam_berangkat;


-- ---------------------------------------------------------------------
-- Q4. Nomor kursi yang sudah terisi (AKTIF)
--     Harapan: 1,2,3,5,14 | 1,2,11 | 1,7,9 | -
-- ---------------------------------------------------------------------
SELECT j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, a.nama_armada,
       COALESCE(string_agg(r.nomor_kursi::text, ', ' ORDER BY r.nomor_kursi), '-') AS kursi_terisi
  FROM jadwal j
  JOIN armada a          ON a.id_armada = j.id_armada
  LEFT JOIN reservasi r  ON r.id_jadwal = j.id_jadwal AND r.status = 'AKTIF'
 GROUP BY j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, a.nama_armada
 ORDER BY j.tanggal_berangkat, j.jam_berangkat;


-- ---------------------------------------------------------------------
-- Q5. Nomor kursi yang MASIH KOSONG (harapan jumlah: 9, 8, 11, 11)
--     Kursi dari reservasi DIBATALKAN muncul lagi sebagai kosong.
-- ---------------------------------------------------------------------
SELECT j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, a.nama_armada,
       COUNT(*)                                          AS jumlah_kursi_kosong,
       string_agg(s.nomor::text, ', ' ORDER BY s.nomor)  AS kursi_kosong
  FROM jadwal j
  JOIN armada a ON a.id_armada = j.id_armada
 CROSS JOIN LATERAL generate_series(1, a.kapasitas_kursi) AS s(nomor)
 WHERE NOT EXISTS (
         SELECT 1 FROM reservasi r
          WHERE r.id_jadwal   = j.id_jadwal
            AND r.nomor_kursi = s.nomor
            AND r.status      = 'AKTIF')
 GROUP BY j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, a.nama_armada
 ORDER BY j.tanggal_berangkat, j.jam_berangkat;


-- ---------------------------------------------------------------------
-- Q6. Detail reservasi (harapan: 14 baris; 11 AKTIF, 3 DIBATALKAN)
-- ---------------------------------------------------------------------
SELECT r.kode_booking, p.nama_pelanggan, p.no_telepon,
       j.tanggal_berangkat, j.jam_berangkat, a.nama_armada,
       r.nomor_kursi, r.usia_penumpang AS usia, r.jumlah_balita AS balita,
       r.harga_tiket, r.status, COALESCE(r.alasan_batal, '-') AS alasan_batal,
       COALESCE(string_agg(b.status_pembayaran, ', ' ORDER BY b.id_pembayaran), '-') AS pembayaran
  FROM reservasi r
  JOIN pelanggan p       ON p.id_pelanggan = r.id_pelanggan
  JOIN jadwal    j       ON j.id_jadwal    = r.id_jadwal
  JOIN armada    a       ON a.id_armada    = j.id_armada
  LEFT JOIN pembayaran b ON b.id_reservasi = r.id_reservasi
 GROUP BY r.kode_booking, p.nama_pelanggan, p.no_telepon,
          j.tanggal_berangkat, j.jam_berangkat, a.nama_armada,
          r.nomor_kursi, r.usia_penumpang, r.jumlah_balita,
          r.harga_tiket, r.status, r.alasan_batal
 ORDER BY r.kode_booking;


-- ---------------------------------------------------------------------
-- Q7. Ringkasan per tanggal keberangkatan
--     Harapan: 20 Nov -> kapasitas 25, terisi 8, sisa 17
--              21 Nov -> kapasitas 25, terisi 3, sisa 22
-- ---------------------------------------------------------------------
WITH per_jadwal AS (
    SELECT j.id_jadwal, j.tanggal_berangkat, a.kapasitas_kursi,
           COUNT(r.id_reservasi) AS kursi_terisi
      FROM jadwal j
      JOIN armada a         ON a.id_armada = j.id_armada
      LEFT JOIN reservasi r ON r.id_jadwal = j.id_jadwal AND r.status = 'AKTIF'
     GROUP BY j.id_jadwal, j.tanggal_berangkat, a.kapasitas_kursi
)
SELECT tanggal_berangkat,
       COUNT(*)                            AS jumlah_jadwal,
       SUM(kapasitas_kursi)                AS total_kapasitas,
       SUM(kursi_terisi)                   AS total_kursi_terisi,
       SUM(kapasitas_kursi - kursi_terisi) AS total_sisa_kursi
  FROM per_jadwal
 GROUP BY tanggal_berangkat
 ORDER BY tanggal_berangkat;


-- ---------------------------------------------------------------------
-- Q8a. U06: kode booking + telepon BENAR -> harapan 1 baris
-- ---------------------------------------------------------------------
SELECT r.kode_booking, p.nama_pelanggan, p.no_telepon,
       j.tanggal_berangkat, j.jam_berangkat, j.lokasi_asal, j.lokasi_tujuan,
       a.nama_armada, r.nomor_kursi, r.usia_penumpang, r.jumlah_balita,
       r.harga_tiket, r.status, r.batas_bayar
  FROM reservasi r
  JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan
  JOIN jadwal    j ON j.id_jadwal    = r.id_jadwal
  JOIN armada    a ON a.id_armada    = j.id_armada
 WHERE r.kode_booking = 'TRV-0001'
   AND p.no_telepon   = '081200000001';

-- Q8b. U07: kode benar, telepon SALAH -> harapan 0 baris
SELECT r.kode_booking, p.nama_pelanggan, p.no_telepon,
       j.tanggal_berangkat, j.jam_berangkat,
       a.nama_armada, r.nomor_kursi, r.status
  FROM reservasi r
  JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan
  JOIN jadwal    j ON j.id_jadwal    = r.id_jadwal
  JOIN armada    a ON a.id_armada    = j.id_armada
 WHERE r.kode_booking = 'TRV-0001'
   AND p.no_telepon   = '089999999999';


-- ---------------------------------------------------------------------
-- Q9. Pendapatan simulasi dari pembayaran LUNAS per jadwal
--     (DIKEMBALIKAN, GAGAL, MENUNGGU tidak dihitung)
--     Harapan: 750000, 405000, 300000, 0 -> total 1455000
--     Jumlah pembayaran LUNAS: 5, 3, 2, 0
-- ---------------------------------------------------------------------
SELECT j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, a.nama_armada,
       COUNT(b.id_pembayaran)           AS pembayaran_lunas,
       COALESCE(SUM(b.jumlah_bayar), 0) AS pendapatan_simulasi
  FROM jadwal j
  JOIN armada a          ON a.id_armada = j.id_armada
  LEFT JOIN reservasi r  ON r.id_jadwal = j.id_jadwal
  LEFT JOIN pembayaran b ON b.id_reservasi = r.id_reservasi
                        AND b.status_pembayaran = 'LUNAS'
 GROUP BY j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, a.nama_armada
 ORDER BY j.tanggal_berangkat, j.jam_berangkat;


-- ---------------------------------------------------------------------
-- Q10. Pemeriksaan konsistensi (kolom status_cek harus OK semua)
-- ---------------------------------------------------------------------
SELECT pemeriksaan, hasil, harapan,
       CASE WHEN hasil = harapan THEN 'OK' ELSE 'PERIKSA' END AS status_cek
  FROM (
    SELECT 'Total reservasi AKTIF' AS pemeriksaan,
           (SELECT COUNT(*) FROM reservasi WHERE status = 'AKTIF')::int AS hasil,
           11 AS harapan
    UNION ALL
    SELECT 'Total reservasi DIBATALKAN',
           (SELECT COUNT(*) FROM reservasi WHERE status = 'DIBATALKAN')::int,
           3
    UNION ALL
    SELECT 'Jadwal dengan sisa kursi negatif',
           (SELECT COUNT(*) FROM jadwal j
              JOIN armada a ON a.id_armada = j.id_armada
             WHERE a.kapasitas_kursi < (SELECT COUNT(*) FROM reservasi r
                                         WHERE r.id_jadwal = j.id_jadwal
                                           AND r.status = 'AKTIF'))::int,
           0
    UNION ALL
    SELECT 'Jadwal tanpa reservasi AKTIF',
           (SELECT COUNT(*) FROM jadwal j
             WHERE NOT EXISTS (SELECT 1 FROM reservasi r
                                WHERE r.id_jadwal = j.id_jadwal
                                  AND r.status = 'AKTIF'))::int,
           1
    UNION ALL
    SELECT 'Reservasi AKTIF belum LUNAS (hanya TRV-0014)',
           (SELECT COUNT(*) FROM reservasi r
             WHERE r.status = 'AKTIF'
               AND NOT EXISTS (SELECT 1 FROM pembayaran p
                                WHERE p.id_reservasi = r.id_reservasi
                                  AND p.status_pembayaran = 'LUNAS'))::int,
           1
    UNION ALL
    SELECT 'Total pendapatan simulasi (LUNAS)',
           (SELECT COALESCE(SUM(jumlah_bayar), 0) FROM pembayaran
             WHERE status_pembayaran = 'LUNAS')::int,
           1455000
  ) t;


-- =====================================================================
-- QUERY BARU UNTUK DATA V2
-- =====================================================================

-- ---------------------------------------------------------------------
-- Q11. Reservasi AKTIF yang belum LUNAS beserta sisa waktu bayarnya (BK-02)
--      Sisa waktu dihitung server dari batas_bayar - now(), sama di perangkat
--      mana pun. Harapan: 1 baris (TRV-0014). Nilai sisa_waktu berubah
--      setiap query dijalankan; jika sudah lewat, keterangan = LEWAT BATAS.
-- ---------------------------------------------------------------------
SELECT r.kode_booking, p.nama_pelanggan, j.tanggal_berangkat, j.jam_berangkat,
       r.nomor_kursi, r.batas_bayar,
       r.batas_bayar - now()                                    AS sisa_waktu,
       ROUND(EXTRACT(EPOCH FROM (r.batas_bayar - now())) / 60)  AS sisa_menit,
       CASE WHEN r.batas_bayar > now() THEN 'MASIH ADA WAKTU'
            ELSE 'LEWAT BATAS (belum dihanguskan)' END          AS keterangan
  FROM reservasi r
  JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan
  JOIN jadwal    j ON j.id_jadwal    = r.id_jadwal
 WHERE r.status = 'AKTIF'
   AND NOT EXISTS (SELECT 1 FROM pembayaran b
                    WHERE b.id_reservasi = r.id_reservasi
                      AND b.status_pembayaran = 'LUNAS')
 ORDER BY r.batas_bayar;


-- ---------------------------------------------------------------------
-- Q12. Reservasi hangus (BK-04)
--      Harapan: 1 baris (TRV-0004, kursi 5, alasan HANGUS, pembayaran GAGAL,
--      waktu_dibatalkan = batas_bayar; kursi kini dipegang TRV-0005)
-- ---------------------------------------------------------------------
SELECT r.kode_booking, p.nama_pelanggan, j.tanggal_berangkat, j.jam_berangkat,
       r.nomor_kursi, r.batas_bayar, r.waktu_dibatalkan, r.alasan_batal,
       COALESCE(string_agg(b.status_pembayaran, ', ' ORDER BY b.id_pembayaran), '-') AS pembayaran,
       (SELECT r2.kode_booking FROM reservasi r2
         WHERE r2.id_jadwal = r.id_jadwal AND r2.nomor_kursi = r.nomor_kursi
           AND r2.status = 'AKTIF')                              AS kursi_dipegang_sekarang
  FROM reservasi r
  JOIN pelanggan p       ON p.id_pelanggan = r.id_pelanggan
  JOIN jadwal    j       ON j.id_jadwal    = r.id_jadwal
  LEFT JOIN pembayaran b ON b.id_reservasi = r.id_reservasi
 WHERE r.status = 'DIBATALKAN' AND r.alasan_batal = 'HANGUS'
 GROUP BY r.id_reservasi, r.kode_booking, p.nama_pelanggan, j.tanggal_berangkat,
          j.jam_berangkat, r.nomor_kursi, r.batas_bayar, r.waktu_dibatalkan,
          r.alasan_batal, r.id_jadwal
 ORDER BY r.kode_booking;


-- ---------------------------------------------------------------------
-- Q13. Ringkasan pembayaran per status
--      Harapan (jumlah / total):
--        DIKEMBALIKAN 2 / 285000 | GAGAL 2 / 285000
--        LUNAS 10 / 1455000      | MENUNGGU 1 / 150000
-- ---------------------------------------------------------------------
SELECT status_pembayaran,
       COUNT(*)          AS jumlah,
       SUM(jumlah_bayar) AS total_jumlah_bayar
  FROM pembayaran
 GROUP BY status_pembayaran
 ORDER BY status_pembayaran;


-- ---------------------------------------------------------------------
-- Q14. Riwayat kursi 5 pada jadwal 20 Nov 2026 06:00 (BK-05)
--      Kursi 5 dihanguskan (TRV-0004) lalu dipesan ulang (TRV-0005).
--      Harapan: 2 baris. Hanya SATU yang berstatus AKTIF.
-- ---------------------------------------------------------------------
SELECT r.kode_booking, p.nama_pelanggan, r.nomor_kursi, r.status,
       COALESCE(r.alasan_batal, '-') AS alasan_batal, r.waktu_dibuat
  FROM reservasi r
  JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan
  JOIN jadwal    j ON j.id_jadwal    = r.id_jadwal
  JOIN armada    a ON a.id_armada    = j.id_armada
 WHERE a.plat_nomor        = 'D 7001 SIM'
   AND j.tanggal_berangkat = DATE '2026-11-20'
   AND j.jam_berangkat     = TIME '06:00'
   AND r.nomor_kursi       = 5
 ORDER BY r.waktu_dibuat;


-- ---------------------------------------------------------------------
-- Q15. Total penumpang per jadwal = kursi AKTIF + balita (BK-08)
--      Balita tidak mengurangi sisa kursi.
--      Harapan (kursi / balita / total): 5/1/6, 3/2/5, 3/3/6, 0/0/0
--      Total keseluruhan: 11 kursi + 6 balita = 17 penumpang
-- ---------------------------------------------------------------------
SELECT j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, a.nama_armada,
       COUNT(r.id_reservasi)                       AS penumpang_berkursi,
       COALESCE(SUM(r.jumlah_balita), 0)           AS balita,
       COUNT(r.id_reservasi) + COALESCE(SUM(r.jumlah_balita), 0) AS total_penumpang,
       a.kapasitas_kursi - COUNT(r.id_reservasi)   AS sisa_kursi
  FROM jadwal j
  JOIN armada a          ON a.id_armada = j.id_armada
  LEFT JOIN reservasi r  ON r.id_jadwal = j.id_jadwal AND r.status = 'AKTIF'
 GROUP BY j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat,
          a.nama_armada, a.kapasitas_kursi
 ORDER BY j.tanggal_berangkat, j.jam_berangkat;
