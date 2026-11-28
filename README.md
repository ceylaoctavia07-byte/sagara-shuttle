# Sagara Shuttle: Reservasi Travel Bandung - Pangandaran

Aplikasi web Flask yang membaca dan menulis ke **Neon PostgreSQL**. Tampilan memakai desain Stitch
(Tailwind CSS lewat CDN, jadi butuh internet saat membuka halaman). Semua data adalah simulasi (fiktif).

## Yang dibutuhkan
- Python 3.11 atau lebih baru dan VS Code
- Database Neon yang sudah menjalankan `01_schema_v2.sql` (dari tim) lalu `sql/02_data_simulasi_v2.sql`

## Langkah menjalankan di VS Code (Windows)
1. Ekstrak zip, lalu **File > Open Folder** dan pilih folder `sagara-shuttle` (yang langsung berisi `app.py`).
2. Buka terminal VS Code (**Terminal > New Terminal**) lalu jalankan satu per satu:
   ```
   py -m venv .venv
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .venv\Scripts\activate
   pip install -r requirements.txt
   copy .env.example .env
   ```
3. Di VS Code tekan **Ctrl + Shift + P**, pilih **Python: Select Interpreter**, lalu pilih yang berlabel `.venv`.
4. Buka `.env`, isi:
   - `DATABASE_URL` dengan connection string dari Neon (**Connect**, branch production, database neondb), tanpa spasi dan tanpa tanda kutip.
   - `SECRET_KEY` dengan teks acak, serta `ADMIN_USER` dan `ADMIN_PASSWORD` untuk halaman admin.
5. (Opsional, untuk Masuk dan Daftar pelanggan) jalankan `sql/04_tambahan_akun.sql` di Neon SQL Editor. Berkas ini menambah kolom `password_hash` pada tabel `pelanggan`; koordinasikan dengan perancang database.
6. Jalankan `python app.py`, **biarkan terminal terbuka**, lalu buka http://127.0.0.1:5000

## Halaman
| Alamat | Fungsi |
|---|---|
| `/` | Beranda, pencarian tanggal, keberangkatan terdekat |
| `/jadwal` | Pilih tanggal, jadwal, dan kursi pada denah (sisa kursi dari data) |
| `/pesan/<jadwal>/<kursi>` | Data penumpang (usia, balita) dan metode bayar |
| `/bayar/<kode>` | Hitung mundur batas bayar (dihitung server) dan tombol bayar simulasi |
| `/berhasil/<kode>` | E-tiket setelah lunas |
| `/cek` | Cari dengan kode booking + nomor telepon |
| `/reservasi/<kode>` | Detail dan pembatalan |
| `/dibatalkan/<kode>` | Status batal atau hangus |
| `/ketentuan` | Ketentuan booking BK-01 sampai BK-12 |
| `/masuk`, `/daftar` | Akun pelanggan (opsional, perlu langkah 5) |
| `/admin` | Dashboard, kelola reservasi, jadwal dan armada (perlu `ADMIN_USER` dan `ADMIN_PASSWORD`) |

## Aturan bisnis yang dijalankan
- BK-01/02: batas bayar 1 jam diisi trigger database; sisa waktu dihitung server.
- BK-04/05: setiap permintaan memanggil `fn_hanguskan_reservasi()`; reservasi belum lunas yang lewat batas menjadi HANGUS dan kursinya tersedia lagi.
- BK-06: pembayaran setelah batas ditolak oleh trigger `trg_pembayaran_cek_batas`.
- BK-07/08: usia minimal 5 tahun; balita dicatat di `jumlah_balita` dan tidak memakai kursi.
- BK-10/11: pembatalan pelanggan mengubah LUNAS menjadi DIKEMBALIKAN dan MENUNGGU menjadi GAGAL.
- BK-12: kode booking `TRV-` + 4 digit berurutan.
- Kursi ganda ditolak oleh partial unique index, kapasitas oleh trigger.

## Catatan penting
- **Aplikasi mengubah data saat dibuka**: karena `fn_hanguskan_reservasi()` dipanggil di setiap permintaan, reservasi TRV-0014 pada data simulasi akan menjadi HANGUS setelah batas bayarnya lewat. Angka pada laporan berubah (AKTIF 11 menjadi 10). Ambil screenshot Neon sebelum menjalankan aplikasi, atau biarkan kelompok memutuskan.
- Jadwal lama tidak disembunyikan walaupun tanggalnya sudah lewat, agar data simulasi tetap tampil.
- File `.env` berisi password database: jangan dikumpulkan, di-commit, atau dikirim ke grup.
