-- 04_tambahan_akun.sql : TAMBAHAN OPSIONAL untuk fitur Masuk dan Daftar pelanggan.
-- Menambah satu kolom pada tabel pelanggan. Aman dijalankan berulang, tidak menghapus data.
-- Koordinasikan dengan perancang database (Anggota 2 dan 3): ini mengubah skema v2.
-- Jalankan di Neon SQL Editor SEBELUM memakai halaman /masuk dan /daftar.
ALTER TABLE pelanggan ADD COLUMN IF NOT EXISTS password_hash TEXT;
COMMENT ON COLUMN pelanggan.password_hash IS 'Hash kata sandi akun pelanggan (opsional); NULL bila hanya memesan tanpa akun';
SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'pelanggan' ORDER BY ordinal_position;
