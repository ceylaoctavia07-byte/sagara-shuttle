"""Sagara Shuttle - reservasi travel Bandung - Pangandaran (Flask + Neon PostgreSQL).

Seluruh data dibaca dan ditulis ke Neon. Aturan bisnis mengikuti Ketentuan Booking
BK-01 s.d. BK-12 dan skema v2 (batas_bayar, alasan_batal, usia_penumpang, jumlah_balita).
"""
import os
import re
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import wraps

import psycopg2
from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from psycopg2 import errors, extras
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(16)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=bool(os.getenv("VERCEL")))  # cookie hanya lewat HTTPS saat di Vercel
WIB = timezone(timedelta(hours=7))

RE_TELP = re.compile(r"^08\d{8,12}$")
RE_KODE = re.compile(r"^TRV-\d{4}$")
METODE = {"QRIS": "QRIS", "TRANSFER": "Transfer bank (virtual account)", "E_WALLET": "E-Wallet", "TUNAI": "Tunai di pool"}
HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
BULAN = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

KETENTUAN = [
    ("Batas waktu pembayaran dan hangus", [
        ("BK-01", "Bayar paling lama 1 jam setelah reservasi dibuat. Batas bayar tersimpan di database."),
        ("BK-02", "Sisa waktu bayar dihitung server, jadi sama di perangkat mana pun reservasi dibuka."),
        ("BK-03", "Pembayaran yang tercatat sampai batas bayar membuat reservasi tetap aktif."),
        ("BK-04", "Lewat batas dan belum lunas: reservasi hangus (dibatalkan), pembayaran menunggu menjadi gagal."),
        ("BK-05", "Kursi dari reservasi hangus otomatis tersedia lagi."),
        ("BK-06", "Pembayaran setelah batas atau pada reservasi hangus ditolak. Buat reservasi baru bila kursi masih ada."),
    ]),
    ("Kursi dan usia", [
        ("BK-07", "Penumpang usia 5 tahun ke atas wajib memakai satu kursi dan membayar tarif. Satu reservasi = satu kursi = satu penumpang."),
        ("BK-08", "Balita (di bawah 5 tahun) gratis, dipangku, dan tidak memakai kursi sendiri. Tidak ada batas jumlah balita."),
        ("BK-09", "Jumlah bayar sama dengan tarif satu kursi pada jadwal tersebut."),
    ]),
    ("Pembatalan dan pengembalian dana", [
        ("BK-10", "Pembatalan hanya untuk reservasi aktif dan setelah konfirmasi. Data tidak dihapus agar riwayat tersimpan."),
        ("BK-11", "Pembayaran lunas diubah menjadi dikembalikan (simulasi, tanpa uang sungguhan)."),
    ]),
    ("Kode booking", [
        ("BK-12", "Format TRV- diikuti 4 digit angka berurutan, unik untuk setiap reservasi."),
    ]),
]

UI = dict(
    btn="inline-flex items-center justify-center gap-gutter-sm px-gutter-lg py-2.5 rounded bg-light-primary text-light-on-primary font-label text-label-lg hover:bg-light-primary-container focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-light-primary transition-colors duration-state-change",
    btn2="inline-flex items-center justify-center gap-gutter-sm px-gutter-lg py-2.5 rounded border border-light-primary text-light-primary font-label text-label-lg hover:bg-light-surface-container-low focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-light-primary transition-colors duration-state-change",
    btnd="inline-flex items-center justify-center gap-gutter-sm px-gutter-lg py-2.5 rounded border border-light-error text-light-error font-label text-label-lg hover:bg-light-error-container focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-light-error transition-colors duration-state-change",
    card="bg-light-surface-container-lowest border border-light-outline-variant rounded-md p-gutter-lg flex flex-col gap-gutter-md",
    inp="w-full px-3.5 py-2.5 rounded bg-light-surface-container-lowest border border-light-outline-variant text-light-on-surface font-body text-body-md focus:border-light-primary focus:ring-1 focus:ring-light-primary focus:outline-none",
    lab="flex flex-col gap-gutter-xs",
    labt="font-label text-label-lg text-light-on-surface",
    hint="font-body text-body-sm text-light-on-surface-variant",
    ok="inline-flex items-center px-2.5 py-1 rounded-full bg-success-container text-success font-label text-label-md",
    wait="inline-flex items-center px-2.5 py-1 rounded-full bg-warning-container text-warning font-label text-label-md",
    bad="inline-flex items-center px-2.5 py-1 rounded-full bg-light-error-container text-light-error font-label text-label-md",
    neutral="inline-flex items-center px-2.5 py-1 rounded-full bg-light-surface-container-high text-light-on-surface-variant font-label text-label-md",
)


# ------------------------------------------------------------------ database
@contextmanager
def db():
    """Satu koneksi per aksi: commit bila sukses, rollback bila error. TLS lewat connection string Neon."""
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL belum diatur di file .env")
    conn = psycopg2.connect(url)
    try:
        with conn:
            with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
                yield cur
    finally:
        conn.close()


def q(sql, params=(), one=False):
    with db() as cur:
        cur.execute(sql, params)
        return cur.fetchone() if one else cur.fetchall()


@app.errorhandler(psycopg2.Error)
@app.errorhandler(RuntimeError)
def error_db(e):
    # Pesan generik: connection string / password tidak pernah ditampilkan.
    app.logger.error("Kesalahan database: %s", type(e).__name__)
    return render_template("error.html"), 503


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", pesan="Halaman tidak ditemukan.", judul="404"), 404


@app.before_request
def hanguskan():
    """BK-04: reservasi AKTIF belum LUNAS yang batas bayarnya lewat dihanguskan sebelum data dibaca."""
    if request.endpoint in (None, "static"):
        return
    with db() as cur:
        cur.execute("SELECT fn_hanguskan_reservasi()")


@app.template_filter("rupiah")
def rupiah(v):
    return "Rp " + f"{int(v or 0):,}".replace(",", ".")


@app.template_filter("tgl")
def tgl(d):
    return f"{HARI[d.weekday()]}, {d.day} {BULAN[d.month]} {d.year}"


@app.template_filter("tglpendek")
def tglpendek(d):
    return f"{HARI[d.weekday()]}, {d.day} {BULAN[d.month]}"


@app.template_filter("jam")
def jam(t):
    return t.strftime("%H:%M")


@app.template_filter("waktu")
def waktu(dt):
    return "-" if dt is None else dt.astimezone().strftime("%d %b %Y %H:%M")


@app.context_processor
def inject():
    return dict(UI=UI, METODE=METODE, akun=session.get("pelanggan"), staf=session.get("staf"),
                is_admin=bool(session.get("staf") and session["staf"]["peran"] == "manager"))


# ------------------------------------------------------------------ query bersama
SQL_JADWAL = """
SELECT j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, j.lokasi_asal, j.lokasi_tujuan, j.tarif,
       a.nama_armada, a.jenis_armada, a.kapasitas_kursi, a.plat_nomor,
       COUNT(r.id_reservasi) AS kursi_terisi,
       a.kapasitas_kursi - COUNT(r.id_reservasi) AS sisa_kursi
FROM jadwal j
JOIN armada a         ON a.id_armada = j.id_armada
LEFT JOIN reservasi r ON r.id_jadwal = j.id_jadwal AND r.status = 'AKTIF'
{where}
GROUP BY j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, j.lokasi_asal, j.lokasi_tujuan, j.tarif,
         a.nama_armada, a.jenis_armada, a.kapasitas_kursi, a.plat_nomor
ORDER BY j.tanggal_berangkat, j.jam_berangkat
"""

SQL_DETAIL = """
SELECT r.id_reservasi, r.id_pelanggan, r.kode_booking, r.nomor_kursi, r.usia_penumpang, r.jumlah_balita,
       r.harga_tiket, r.status, r.alasan_batal, r.waktu_dibuat, r.batas_bayar, r.waktu_dibatalkan,
       GREATEST(0, EXTRACT(EPOCH FROM (r.batas_bayar - now()))::int) AS sisa_detik,
       p.nama_pelanggan, p.no_telepon,
       j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, j.lokasi_asal, j.lokasi_tujuan,
       a.nama_armada, a.plat_nomor,
       b.id_pembayaran, b.kode_pembayaran, b.metode_pembayaran, b.status_pembayaran, b.waktu_bayar
FROM reservasi r
JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan
JOIN jadwal    j ON j.id_jadwal    = r.id_jadwal
JOIN armada    a ON a.id_armada    = j.id_armada
LEFT JOIN LATERAL (SELECT * FROM pembayaran x WHERE x.id_reservasi = r.id_reservasi
                    ORDER BY (x.status_pembayaran = 'LUNAS') DESC, x.id_pembayaran DESC LIMIT 1) b ON TRUE
WHERE r.kode_booking = %s
"""


def get_jadwal(id_jadwal=None, tanggal=None):
    where, params = [], []
    if id_jadwal is not None:
        where.append("j.id_jadwal = %s"); params.append(id_jadwal)
    if tanggal is not None:
        where.append("j.tanggal_berangkat = %s"); params.append(tanggal)
    sql = SQL_JADWAL.format(where=("WHERE " + " AND ".join(where)) if where else "")
    return q(sql, params)


def kursi_terisi(id_jadwal):
    rows = q("SELECT nomor_kursi FROM reservasi WHERE id_jadwal = %s AND status = 'AKTIF'", (id_jadwal,))
    return {r["nomor_kursi"] for r in rows}


def get_detail(kode):
    return q(SQL_DETAIL, (kode,), one=True)


def boleh_akses(r):
    """Reservasi hanya dibuka bila dibuat di sesi ini, dicari dengan kode + telepon, atau milik akun yang masuk."""
    akun = session.get("pelanggan")
    return r["kode_booking"] in session.get("akses", []) or bool(akun and akun["id"] == r["id_pelanggan"])


def ambil_reservasi(kode):
    if not RE_KODE.match(kode or ""):
        abort(404)
    r = get_detail(kode)
    if not r:
        abort(404)
    if not boleh_akses(r):
        flash("Masukkan kode booking dan nomor telepon untuk membuka reservasi.", "error")
        return None
    return r


def beri_akses(kode):
    session["akses"] = (session.get("akses", []) + [kode])[-20:]


def kode_berikutnya(cur):
    cur.execute("SELECT COALESCE(MAX(SUBSTRING(kode_booking FROM 5)::int), 0) + 1 AS n FROM reservasi WHERE kode_booking ~ '^TRV-[0-9]{4}$'")
    return "TRV-%04d" % cur.fetchone()["n"]


# ------------------------------------------------------------------ logika transaksi
def buat_reservasi(id_jadwal, nama, telp, kursi, usia, balita, metode):
    """Return (kode, None) bila berhasil atau (None, pesan) bila ditolak."""
    for _ in range(5):
        try:
            with db() as cur:
                cur.execute("SELECT tarif FROM jadwal WHERE id_jadwal = %s", (id_jadwal,))
                j = cur.fetchone()
                if not j:
                    return None, "Jadwal tidak ditemukan."
                cur.execute("INSERT INTO pelanggan (nama_pelanggan, no_telepon) VALUES (%s, %s) "
                            "ON CONFLICT (no_telepon) DO UPDATE SET no_telepon = EXCLUDED.no_telepon RETURNING id_pelanggan",
                            (nama, telp))
                id_pel = cur.fetchone()["id_pelanggan"]
                kode = kode_berikutnya(cur)
                cur.execute("INSERT INTO reservasi (kode_booking, id_jadwal, id_pelanggan, nomor_kursi, usia_penumpang, "
                            "jumlah_balita, harga_tiket) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id_reservasi",
                            (kode, id_jadwal, id_pel, kursi, usia, balita, j["tarif"]))
                id_res = cur.fetchone()["id_reservasi"]
                cur.execute("SELECT COALESCE(MAX(SUBSTRING(kode_pembayaran FROM 5)::int), 0) + 1 AS n FROM pembayaran "
                            "WHERE kode_pembayaran ~ '^PAY-[0-9]{4}$'")
                kode_bayar = "PAY-%04d" % cur.fetchone()["n"]
                cur.execute("INSERT INTO pembayaran (kode_pembayaran, id_reservasi, metode_pembayaran, jumlah_bayar, status_pembayaran) "
                            "VALUES (%s,%s,%s,%s,'MENUNGGU')", (kode_bayar, id_res, metode, j["tarif"]))
                return kode, None
        except errors.UniqueViolation as e:
            nama_c = e.diag.constraint_name or ""
            if "kode" in nama_c or "pembayaran" in nama_c:
                continue  # kode bentrok dengan pesanan lain pada saat yang sama, ambil kode berikutnya
            return None, f"Kursi {kursi} baru saja dipesan orang lain. Pilih kursi lain."
        except errors.CheckViolation as e:
            return None, e.diag.message_primary or "Data reservasi tidak memenuhi ketentuan."
        except errors.ForeignKeyViolation:
            return None, "Jadwal tidak ditemukan."
    return None, "Gagal membuat kode booking. Coba lagi."


def bayar_reservasi(kode):
    """Catat pembayaran LUNAS. Trigger database menolak bila batas bayar terlewat (BK-06)."""
    try:
        with db() as cur:
            cur.execute("SELECT id_reservasi, status FROM reservasi WHERE kode_booking = %s FOR UPDATE", (kode,))
            r = cur.fetchone()
            if not r:
                return False, "Reservasi tidak ditemukan."
            if r["status"] != "AKTIF":
                return False, "Reservasi sudah dibatalkan atau hangus. Buat reservasi baru bila kursi masih tersedia."
            cur.execute("UPDATE pembayaran SET status_pembayaran = 'LUNAS', waktu_bayar = now() "
                        "WHERE id_reservasi = %s AND status_pembayaran = 'MENUNGGU'", (r["id_reservasi"],))
            if cur.rowcount != 1:
                return False, "Tidak ada pembayaran yang menunggu untuk reservasi ini."
        return True, None
    except errors.CheckViolation as e:
        return False, e.diag.message_primary or "Batas waktu pembayaran sudah terlewat."


def batalkan_reservasi(kode):
    """BK-10 dan BK-11: status DIBATALKAN/PELANGGAN, LUNAS jadi DIKEMBALIKAN, MENUNGGU jadi GAGAL."""
    with db() as cur:
        cur.execute("UPDATE reservasi SET status = 'DIBATALKAN', alasan_batal = 'PELANGGAN', waktu_dibatalkan = now() "
                    "WHERE kode_booking = %s AND status = 'AKTIF' RETURNING id_reservasi", (kode,))
        r = cur.fetchone()
        if not r:
            return False
        cur.execute("UPDATE pembayaran SET status_pembayaran = CASE status_pembayaran WHEN 'LUNAS' THEN 'DIKEMBALIKAN' ELSE 'GAGAL' END "
                    "WHERE id_reservasi = %s AND status_pembayaran IN ('LUNAS', 'MENUNGGU')", (r["id_reservasi"],))
        return True


# ------------------------------------------------------------------ halaman publik
@app.route("/")
def home():
    tanggal = q("SELECT DISTINCT tanggal_berangkat FROM jadwal ORDER BY 1")
    jadwal = get_jadwal()
    return render_template("home.html", tanggal=[t["tanggal_berangkat"] for t in tanggal], jadwal=jadwal[:4],
                           tarif_min=min((j["tarif"] for j in jadwal), default=0), total_jadwal=len(jadwal))


@app.route("/jadwal")
def jadwal():
    dates = [t["tanggal_berangkat"] for t in q("SELECT DISTINCT tanggal_berangkat FROM jadwal ORDER BY 1")]
    tanggal = None
    raw = request.args.get("tanggal", "")
    if re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
        tanggal = next((d for d in dates if d.isoformat() == raw), None)
    tanggal = tanggal or (dates[0] if dates else None)
    daftar = get_jadwal(tanggal=tanggal) if tanggal else []
    sel = None
    if request.args.get("jadwal", "").isdigit():
        sel = next((j for j in daftar if j["id_jadwal"] == int(request.args["jadwal"])), None)
    sel = sel or (daftar[0] if daftar else None)
    terisi = kursi_terisi(sel["id_jadwal"]) if sel else set()
    kursi = None
    if sel and request.args.get("kursi", "").isdigit():
        k = int(request.args["kursi"])
        if 1 <= k <= sel["kapasitas_kursi"] and k not in terisi:
            kursi = k
    baris = []
    if sel:
        n = sel["kapasitas_kursi"]
        baris = [(2 * i + 1, 2 * i + 2 if 2 * i + 2 <= n else None) for i in range((n + 1) // 2)]
    return render_template("jadwal.html", dates=dates, tanggal=tanggal, daftar=daftar, sel=sel, terisi=terisi,
                           kursi=kursi, baris=baris)


@app.route("/pesan/<int:id_jadwal>/<int:kursi>", methods=["GET", "POST"])
def pesan(id_jadwal, kursi):
    data = get_jadwal(id_jadwal=id_jadwal)
    if not data:
        abort(404)
    j = data[0]
    if not 1 <= kursi <= j["kapasitas_kursi"]:
        flash(f"Nomor kursi {kursi} tidak valid. Rentang 1 sampai {j['kapasitas_kursi']}.", "error")
        return redirect(url_for("jadwal", jadwal=id_jadwal, tanggal=j["tanggal_berangkat"].isoformat()))
    if kursi in kursi_terisi(id_jadwal):
        flash(f"Kursi {kursi} sudah dipesan. Pilih kursi lain.", "error")
        return redirect(url_for("jadwal", jadwal=id_jadwal, tanggal=j["tanggal_berangkat"].isoformat()))
    akun = session.get("pelanggan") or {}
    form = {"nama": akun.get("nama", ""), "telp": akun.get("telp", ""), "usia": "", "balita": "0", "metode": "QRIS"}
    if request.method == "POST":
        form = {k: request.form.get(k, "").strip() for k in ("nama", "telp", "usia", "balita", "metode")}
        err = []
        if not 2 <= len(form["nama"]) <= 100:
            err.append("Nama wajib diisi (2-100 karakter).")
        if not RE_TELP.match(form["telp"]):
            err.append("Nomor telepon harus diawali 08 dan berisi 10-14 digit.")
        if not form["usia"].isdigit() or not 5 <= int(form["usia"]) <= 120:
            err.append("Usia penumpang harus 5 sampai 120 tahun. Anak di bawah 5 tahun dicatat sebagai balita.")
        if not form["balita"].isdigit() or int(form["balita"]) > 99:
            err.append("Jumlah balita harus berupa angka 0 sampai 99.")
        if form["metode"] not in METODE:
            err.append("Pilih metode pembayaran.")
        if not err:
            kode, pesan_err = buat_reservasi(id_jadwal, form["nama"], form["telp"], kursi, int(form["usia"]),
                                             int(form["balita"]), form["metode"])
            if kode:
                beri_akses(kode)
                return redirect(url_for("bayar", kode=kode))
            err.append(pesan_err)
        for e in err:
            flash(e, "error")
    return render_template("pesan.html", j=j, kursi=kursi, form=form)


@app.route("/bayar/<kode>", methods=["GET", "POST"])
def bayar(kode):
    r = ambil_reservasi(kode)
    if r is None:
        return redirect(url_for("cek"))
    if request.method == "POST":
        ok, pesan_err = bayar_reservasi(kode)
        if ok:
            return redirect(url_for("berhasil", kode=kode))
        flash(pesan_err, "error")
        return redirect(url_for("bayar", kode=kode))
    if r["status"] == "AKTIF" and r["status_pembayaran"] == "LUNAS":
        return redirect(url_for("berhasil", kode=kode))
    return render_template("bayar.html", r=r)


@app.route("/berhasil/<kode>")
def berhasil(kode):
    r = ambil_reservasi(kode)
    if r is None:
        return redirect(url_for("cek"))
    if r["status"] != "AKTIF" or r["status_pembayaran"] != "LUNAS":
        return redirect(url_for("reservasi", kode=kode))
    return render_template("berhasil.html", r=r)


@app.route("/cek", methods=["GET", "POST"])
def cek():
    if request.method == "POST":
        kode = request.form.get("kode", "").strip().upper()
        telp = request.form.get("telp", "").strip()
        r = get_detail(kode) if RE_KODE.match(kode) else None
        if r and r["no_telepon"] == telp:  # pesan sama untuk kode salah dan telepon salah
            beri_akses(kode)
            return redirect(url_for("reservasi", kode=kode))
        flash("Reservasi tidak ditemukan atau nomor telepon tidak cocok.", "error")
    saya = []
    if session.get("pelanggan"):
        saya = q("SELECT r.kode_booking, r.nomor_kursi, r.status, j.tanggal_berangkat, j.jam_berangkat FROM reservasi r "
                 "JOIN jadwal j ON j.id_jadwal = r.id_jadwal WHERE r.id_pelanggan = %s "
                 "ORDER BY r.waktu_dibuat DESC LIMIT 10", (session["pelanggan"]["id"],))
    return render_template("cek.html", saya=saya)


@app.route("/reservasi/<kode>")
def reservasi(kode):
    r = ambil_reservasi(kode)
    if r is None:
        return redirect(url_for("cek"))
    if r["status"] == "DIBATALKAN":
        return redirect(url_for("dibatalkan", kode=kode))
    return render_template("detail.html", r=r)


@app.route("/reservasi/<kode>/batal", methods=["POST"])
def batal(kode):
    r = ambil_reservasi(kode)
    if r is None:
        return redirect(url_for("cek"))
    if batalkan_reservasi(kode):
        return redirect(url_for("dibatalkan", kode=kode))
    flash("Pembatalan gagal: reservasi sudah dibatalkan atau hangus.", "error")
    return redirect(url_for("reservasi", kode=kode))


@app.route("/dibatalkan/<kode>")
def dibatalkan(kode):
    r = ambil_reservasi(kode)
    if r is None:
        return redirect(url_for("cek"))
    if r["status"] != "DIBATALKAN":
        return redirect(url_for("reservasi", kode=kode))
    return render_template("dibatalkan.html", r=r)


@app.route("/ketentuan")
def ketentuan():
    return render_template("ketentuan.html", grup=KETENTUAN)


# ------------------------------------------------------------------ akun pelanggan (opsional)
@app.route("/masuk", methods=["GET", "POST"])
def masuk():
    if request.method == "POST":
        telp = request.form.get("telp", "").strip()
        p = q("SELECT id_pelanggan, nama_pelanggan, password_hash FROM pelanggan WHERE no_telepon = %s", (telp,), one=True)
        if p and p["password_hash"] and check_password_hash(p["password_hash"], request.form.get("sandi", "")):
            session["pelanggan"] = {"id": p["id_pelanggan"], "nama": p["nama_pelanggan"], "telp": telp}
            return redirect(url_for("cek"))
        flash("Nomor telepon atau kata sandi salah.", "error")
    return render_template("masuk.html")


@app.route("/daftar", methods=["GET", "POST"])
def daftar():
    form = {"nama": "", "telp": "", "email": ""}
    if request.method == "POST":
        form = {k: request.form.get(k, "").strip() for k in ("nama", "telp", "email")}
        sandi, ulang = request.form.get("sandi", ""), request.form.get("ulang", "")
        err = []
        if not 2 <= len(form["nama"]) <= 100:
            err.append("Nama wajib diisi (2-100 karakter).")
        if not RE_TELP.match(form["telp"]):
            err.append("Nomor telepon harus diawali 08 dan berisi 10-14 digit.")
        if form["email"] and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", form["email"]):
            err.append("Format email tidak valid.")
        if len(sandi) < 8:
            err.append("Kata sandi minimal 8 karakter.")
        if sandi != ulang:
            err.append("Konfirmasi kata sandi tidak sama.")
        if not err:
            with db() as cur:
                cur.execute("SELECT id_pelanggan, password_hash FROM pelanggan WHERE no_telepon = %s FOR UPDATE", (form["telp"],))
                p = cur.fetchone()
                if p and p["password_hash"]:
                    err.append("Nomor telepon ini sudah terdaftar. Silakan masuk.")
                elif p:
                    cur.execute("UPDATE pelanggan SET password_hash = %s WHERE id_pelanggan = %s",
                                (generate_password_hash(sandi), p["id_pelanggan"]))
                else:
                    cur.execute("INSERT INTO pelanggan (nama_pelanggan, no_telepon, email, password_hash) VALUES (%s,%s,%s,%s)",
                                (form["nama"], form["telp"], form["email"] or None, generate_password_hash(sandi)))
            if not err:
                flash("Akun berhasil dibuat. Silakan masuk.", "ok")
                return redirect(url_for("masuk"))
        for e in err:
            flash(e, "error")
    return render_template("daftar.html", form=form)


@app.route("/keluar")
def keluar():
    session.pop("pelanggan", None)
    return redirect(url_for("home"))


# ------------------------------------------------------------------ staf: Manager dan Front Office
PERAN = {"manager": "Manager", "front_office": "Front Office"}
# Apakah Front Office boleh membatalkan reservasi yang SUDAH LUNAS (berarti refund)?
# False = hanya Manager yang boleh. Ubah menjadi True bila kebijakan kelompok berbeda.
FO_BOLEH_REFUND = False


def akun_staf():
    """Kredensial staf dari variabel lingkungan. ADMIN_USER/ADMIN_PASSWORD lama tetap berlaku sebagai akun Manager."""
    return {
        "manager": (os.getenv("MANAGER_USER") or os.getenv("ADMIN_USER"),
                    os.getenv("MANAGER_PASSWORD") or os.getenv("ADMIN_PASSWORD")),
        "front_office": (os.getenv("FO_USER"), os.getenv("FO_PASSWORD")),
    }


def sama(a, b):
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def beranda_staf(peran):
    return url_for("admin_dashboard" if peran == "manager" else "fo_beranda")


def peran_required(*boleh):
    """Halaman hanya untuk peran yang disebut. Belum masuk: ke halaman login staf. Salah peran: kembali ke beranda perannya."""
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            s = session.get("staf")
            if not s or s.get("peran") not in PERAN:
                return redirect(url_for("staf_masuk"))
            if s["peran"] not in boleh:
                flash("Halaman itu khusus " + " / ".join(PERAN[p] for p in boleh) + ".", "error")
                return redirect(beranda_staf(s["peran"]))
            return f(*a, **k)
        return w
    return deco


SEMUA_STAF = ("front_office", "manager")  # Manager boleh membuka semua halaman Front Office


@app.route("/admin/masuk", methods=["GET", "POST"])  # alamat lama tetap berfungsi
@app.route("/staf/masuk", methods=["GET", "POST"])
def staf_masuk():
    peran = request.values.get("peran", "front_office")
    if peran not in PERAN:
        peran = "front_office"
    if request.method == "POST":
        u, p = akun_staf()[peran]
        if not u or not p:
            flash(f"Akun {PERAN[peran]} belum diatur di file .env (atau Environment Variables Vercel).", "error")
        elif sama(request.form.get("user", ""), u) and sama(request.form.get("sandi", ""), p):
            session.pop("admin", None)
            session["staf"] = {"peran": peran, "nama": PERAN[peran]}
            app.logger.info("Staf masuk: %s", peran)
            return redirect(beranda_staf(peran))
        else:
            flash("Username atau kata sandi salah.", "error")
    return render_template("staf_masuk.html", peran=peran, PERAN=PERAN)


@app.route("/admin/keluar")  # alamat lama tetap berfungsi
@app.route("/staf/keluar")
def staf_keluar():
    session.pop("staf", None)
    session.pop("admin", None)
    return redirect(url_for("staf_masuk"))


STATUS_ADMIN = """CASE WHEN r.status = 'DIBATALKAN' THEN 'DIBATALKAN'
                       WHEN b.status_pembayaran = 'LUNAS' THEN 'LUNAS' ELSE 'MENUNGGU' END"""


# ------------------------------------------------------------------ logika bersama Manager dan Front Office
def daftar_reservasi():
    status = request.args.get("status", "semua")
    cari = request.args.get("q", "").strip()[:60]
    base = f"""SELECT r.kode_booking, p.nama_pelanggan, p.no_telepon, j.tanggal_berangkat, j.jam_berangkat, r.nomor_kursi,
        r.usia_penumpang, r.jumlah_balita, r.harga_tiket, r.alasan_batal, {STATUS_ADMIN} AS status_tampil
        FROM reservasi r JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan JOIN jadwal j ON j.id_jadwal = r.id_jadwal
        LEFT JOIN LATERAL (SELECT status_pembayaran FROM pembayaran x WHERE x.id_reservasi = r.id_reservasi
                           ORDER BY (x.status_pembayaran = 'LUNAS') DESC, x.id_pembayaran DESC LIMIT 1) b ON TRUE"""
    rows = q(base + " ORDER BY r.kode_booking DESC")
    hitung = {"semua": len(rows)}
    for s in ("LUNAS", "MENUNGGU", "DIBATALKAN"):
        hitung[s.lower()] = sum(1 for r in rows if r["status_tampil"] == s)
    if status in ("lunas", "menunggu", "dibatalkan"):
        rows = [r for r in rows if r["status_tampil"].lower() == status]
    if cari:
        c = cari.lower()
        rows = [r for r in rows if c in r["kode_booking"].lower() or c in r["nama_pelanggan"].lower() or c in r["no_telepon"]]
    return rows, status, cari, hitung


def halaman_reservasi(ep_daftar, ep_aksi):
    rows, status, cari, hitung = daftar_reservasi()
    return render_template("admin_reservasi.html", rows=rows, status=status, cari=cari, hitung=hitung,
                           ep_daftar=ep_daftar, ep_aksi=ep_aksi)


def aksi_reservasi(kode, aksi, ep_daftar):
    if not RE_KODE.match(kode):
        abort(404)
    peran = session["staf"]["peran"]
    if aksi == "lunas":
        ok, msg = bayar_reservasi(kode)
        flash(f"{kode} ditandai lunas." if ok else msg, "ok" if ok else "error")
    elif aksi == "batal":
        if peran != "manager" and not FO_BOLEH_REFUND:
            lunas = q("SELECT 1 FROM reservasi r JOIN pembayaran b ON b.id_reservasi = r.id_reservasi "
                      "WHERE r.kode_booking = %s AND r.status = 'AKTIF' AND b.status_pembayaran = 'LUNAS'", (kode,), one=True)
            if lunas:
                flash(f"{kode} sudah lunas. Pembatalan dengan pengembalian dana hanya dapat dilakukan Manager.", "error")
                return redirect(request.referrer or url_for(ep_daftar))
        ok = batalkan_reservasi(kode)
        flash(f"{kode} dibatalkan." if ok else "Pembatalan gagal: reservasi sudah tidak aktif.", "ok" if ok else "error")
    else:
        abort(404)
    app.logger.info("Aksi staf (%s): %s %s", peran, aksi, kode)
    return redirect(request.referrer or url_for(ep_daftar))


# ------------------------------------------------------------------ MANAGER (/admin)
@app.route("/admin")
@peran_required("manager")
def admin_dashboard():
    k = q("""SELECT
        (SELECT COUNT(*) FROM reservasi WHERE status = 'AKTIF') AS aktif,
        (SELECT COUNT(*) FROM reservasi) AS total,
        (SELECT COALESCE(SUM(jumlah_bayar), 0) FROM pembayaran WHERE status_pembayaran = 'LUNAS') AS pendapatan,
        (SELECT COUNT(*) FROM reservasi r WHERE r.status = 'AKTIF' AND NOT EXISTS
            (SELECT 1 FROM pembayaran b WHERE b.id_reservasi = r.id_reservasi AND b.status_pembayaran = 'LUNAS')) AS menunggu,
        (SELECT COUNT(*) FROM armada WHERE status_armada = 'AKTIF') AS armada_aktif,
        (SELECT COUNT(*) FROM armada) AS armada_total,
        (SELECT COALESCE(SUM(kapasitas_kursi), 0) FROM jadwal j JOIN armada a ON a.id_armada = j.id_armada) AS kursi_total""", one=True)
    jadwal = get_jadwal()
    terisi = sum(j["kursi_terisi"] for j in jadwal)
    okupansi = round(100 * terisi / k["kursi_total"]) if k["kursi_total"] else 0
    terbaru = q(f"""SELECT r.kode_booking, p.nama_pelanggan, r.nomor_kursi, r.harga_tiket, j.tanggal_berangkat, j.jam_berangkat,
        {STATUS_ADMIN} AS status_tampil FROM reservasi r JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan
        JOIN jadwal j ON j.id_jadwal = r.id_jadwal
        LEFT JOIN pembayaran b ON b.id_reservasi = r.id_reservasi AND b.status_pembayaran = 'LUNAS'
        ORDER BY r.waktu_dibuat DESC LIMIT 6""")
    return render_template("admin_dashboard.html", k=k, jadwal=jadwal, terisi=terisi, okupansi=okupansi, terbaru=terbaru)


@app.route("/admin/reservasi")
@peran_required("manager")
def admin_reservasi():
    return halaman_reservasi("admin_reservasi", "admin_aksi")


@app.route("/admin/reservasi/<kode>/<aksi>", methods=["POST"])
@peran_required("manager")
def admin_aksi(kode, aksi):
    return aksi_reservasi(kode, aksi, "admin_reservasi")


@app.route("/admin/jadwal")
@peran_required("manager")
def admin_jadwal():
    tab = "armada" if request.args.get("tab") == "armada" else "jadwal"
    armada = q("""SELECT a.*, (SELECT COUNT(*) FROM jadwal j WHERE j.id_armada = a.id_armada) AS jumlah_jadwal
                  FROM armada a ORDER BY a.id_armada""")
    return render_template("admin_jadwal.html", tab=tab, armada=armada, jadwal=get_jadwal())


@app.route("/admin/armada", methods=["POST"])
@peran_required("manager")
def admin_tambah_armada():
    f = {k: request.form.get(k, "").strip() for k in ("nama", "plat", "jenis", "kapasitas")}
    if not (f["nama"] and f["plat"] and f["jenis"] and f["kapasitas"].isdigit() and 1 <= int(f["kapasitas"]) <= 60):
        flash("Lengkapi nama, plat nomor, jenis, dan kapasitas (1-60).", "error")
        return redirect(url_for("admin_jadwal", tab="armada"))
    try:
        with db() as cur:
            cur.execute("INSERT INTO armada (nama_armada, plat_nomor, jenis_armada, kapasitas_kursi, status_armada) "
                        "VALUES (%s,%s,%s,%s,'AKTIF')", (f["nama"], f["plat"].upper(), f["jenis"], int(f["kapasitas"])))
        flash("Armada ditambahkan.", "ok")
    except errors.UniqueViolation:
        flash("Plat nomor sudah terdaftar.", "error")
    return redirect(url_for("admin_jadwal", tab="armada"))


@app.route("/admin/jadwal", methods=["POST"])
@peran_required("manager")
def admin_tambah_jadwal():
    f = {k: request.form.get(k, "").strip() for k in ("armada", "tanggal", "jam", "tarif")}
    if not (f["armada"].isdigit() and re.match(r"^\d{4}-\d{2}-\d{2}$", f["tanggal"]) and re.match(r"^\d{2}:\d{2}$", f["jam"])
            and f["tarif"].isdigit() and int(f["tarif"]) >= 0):
        flash("Lengkapi armada, tanggal, jam, dan tarif dengan benar.", "error")
        return redirect(url_for("admin_jadwal"))
    try:
        with db() as cur:
            cur.execute("INSERT INTO jadwal (id_armada, tanggal_berangkat, jam_berangkat, lokasi_asal, lokasi_tujuan, tarif) "
                        "VALUES (%s,%s,%s,'Bandung','Pangandaran',%s)", (int(f["armada"]), f["tanggal"], f["jam"], int(f["tarif"])))
        flash("Jadwal ditambahkan.", "ok")
    except errors.UniqueViolation:
        flash("Armada tersebut sudah punya jadwal pada tanggal dan jam yang sama.", "error")
    except errors.ForeignKeyViolation:
        flash("Armada tidak ditemukan.", "error")
    return redirect(url_for("admin_jadwal"))


@app.route("/admin/laporan")
@peran_required("manager")
def admin_laporan():
    """Laporan Manager: pendapatan dan okupansi per jadwal, per metode bayar, dan rekap status reservasi."""
    per_jadwal = q("""SELECT j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, a.nama_armada, a.kapasitas_kursi,
            COUNT(DISTINCT r.id_reservasi) FILTER (WHERE r.status = 'AKTIF') AS aktif,
            COUNT(DISTINCT r.id_reservasi) FILTER (WHERE b.status_pembayaran = 'LUNAS') AS lunas,
            COALESCE(SUM(b.jumlah_bayar) FILTER (WHERE b.status_pembayaran = 'LUNAS'), 0) AS pendapatan
        FROM jadwal j JOIN armada a ON a.id_armada = j.id_armada
        LEFT JOIN reservasi r ON r.id_jadwal = j.id_jadwal
        LEFT JOIN pembayaran b ON b.id_reservasi = r.id_reservasi
        GROUP BY j.id_jadwal, j.tanggal_berangkat, j.jam_berangkat, a.nama_armada, a.kapasitas_kursi
        ORDER BY j.tanggal_berangkat, j.jam_berangkat""")
    per_metode = q("""SELECT metode_pembayaran, COUNT(*) AS jumlah, COALESCE(SUM(jumlah_bayar), 0) AS total
        FROM pembayaran WHERE status_pembayaran = 'LUNAS' GROUP BY metode_pembayaran ORDER BY total DESC""")
    status = q("""SELECT status, COALESCE(alasan_batal, '-') AS alasan, COUNT(*) AS jumlah
        FROM reservasi GROUP BY status, COALESCE(alasan_batal, '-') ORDER BY status, alasan""")
    refund = q("SELECT COALESCE(SUM(jumlah_bayar), 0) AS total FROM pembayaran WHERE status_pembayaran = 'DIKEMBALIKAN'", one=True)["total"]
    total = sum(j["pendapatan"] for j in per_jadwal)
    return render_template("admin_laporan.html", per_jadwal=per_jadwal, per_metode=per_metode, status=status,
                           refund=refund, total=total)


# ------------------------------------------------------------------ FRONT OFFICE (/fo)
@app.route("/fo")
@peran_required(*SEMUA_STAF)
def fo_beranda():
    semua = get_jadwal()
    hari_ini = datetime.now(WIB).date()
    mendatang = [j for j in semua if j["tanggal_berangkat"] >= hari_ini]
    # data simulasi bisa berisi tanggal yang sudah lewat; bila tidak ada yang mendatang, tampilkan semua
    tampil = (mendatang or semua)[:8]
    menunggu = q("""SELECT r.kode_booking, p.nama_pelanggan, p.no_telepon, r.nomor_kursi,
            GREATEST(0, EXTRACT(EPOCH FROM (r.batas_bayar - now()))::int) AS sisa_detik
        FROM reservasi r JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan
        WHERE r.status = 'AKTIF' AND NOT EXISTS
            (SELECT 1 FROM pembayaran b WHERE b.id_reservasi = r.id_reservasi AND b.status_pembayaran = 'LUNAS')
        ORDER BY r.batas_bayar LIMIT 8""")
    return render_template("fo_beranda.html", jadwal=tampil, menunggu=menunggu, hanya_lama=not mendatang)


@app.route("/fo/reservasi")
@peran_required(*SEMUA_STAF)
def fo_reservasi():
    return halaman_reservasi("fo_reservasi", "fo_aksi")


@app.route("/fo/reservasi/<kode>/<aksi>", methods=["POST"])
@peran_required(*SEMUA_STAF)
def fo_aksi(kode, aksi):
    return aksi_reservasi(kode, aksi, "fo_reservasi")


@app.route("/fo/pesan", methods=["GET", "POST"])
@peran_required(*SEMUA_STAF)
def fo_pesan():
    """Pemesanan di loket (walk-in): staf memilih jadwal dan kursi, lalu dapat langsung menerima bayar tunai."""
    tersedia = [j for j in get_jadwal() if j["sisa_kursi"] > 0]
    sel = next((j for j in tersedia if str(j["id_jadwal"]) == request.values.get("jadwal", "")), None)
    terisi = kursi_terisi(sel["id_jadwal"]) if sel else set()
    form = {"nama": "", "telp": "", "usia": "", "balita": "0", "kursi": "", "tunai": "1"}
    if request.method == "POST" and sel:
        form = {k: request.form.get(k, "").strip() for k in ("nama", "telp", "usia", "balita", "kursi")}
        form["tunai"] = "1" if request.form.get("tunai") == "1" else ""
        err = []
        if not 2 <= len(form["nama"]) <= 100:
            err.append("Nama wajib diisi (2-100 karakter).")
        if not RE_TELP.match(form["telp"]):
            err.append("Nomor telepon harus diawali 08 dan berisi 10-14 digit.")
        if not form["usia"].isdigit() or not 5 <= int(form["usia"]) <= 120:
            err.append("Usia penumpang harus 5 sampai 120 tahun. Anak di bawah 5 tahun dicatat sebagai balita.")
        if not form["balita"].isdigit() or int(form["balita"]) > 99:
            err.append("Jumlah balita harus berupa angka 0 sampai 99.")
        if not form["kursi"].isdigit() or not 1 <= int(form["kursi"]) <= sel["kapasitas_kursi"]:
            err.append("Pilih nomor kursi pada denah.")
        elif int(form["kursi"]) in terisi:
            err.append(f"Kursi {form['kursi']} sudah dipesan. Pilih kursi lain.")
        if not err:
            kode, pesan_err = buat_reservasi(sel["id_jadwal"], form["nama"], form["telp"], int(form["kursi"]),
                                             int(form["usia"]), int(form["balita"]), "TUNAI")
            if kode:
                app.logger.info("Pesan loket (%s): %s", session["staf"]["peran"], kode)
                if form["tunai"]:
                    ok, msg = bayar_reservasi(kode)
                    flash(f"{kode} dibuat dan dibayar tunai." if ok else f"{kode} dibuat, tetapi pembayaran gagal: {msg}",
                          "ok" if ok else "error")
                else:
                    flash(f"{kode} dibuat. Penumpang punya waktu 1 jam untuk membayar.", "ok")
                return redirect(url_for("fo_reservasi", q=kode))
            err.append(pesan_err)
        for e in err:
            flash(e, "error")
    return render_template("fo_pesan.html", tersedia=tersedia, sel=sel, terisi=terisi, form=form)


@app.route("/fo/manifest/<int:id_jadwal>")
@peran_required(*SEMUA_STAF)
def fo_manifest(id_jadwal):
    data = get_jadwal(id_jadwal=id_jadwal)
    if not data:
        abort(404)
    rows = q("""SELECT r.kode_booking, r.nomor_kursi, r.usia_penumpang, r.jumlah_balita, p.nama_pelanggan, p.no_telepon,
            COALESCE(b.status_pembayaran, 'MENUNGGU') AS status_bayar
        FROM reservasi r JOIN pelanggan p ON p.id_pelanggan = r.id_pelanggan
        LEFT JOIN LATERAL (SELECT status_pembayaran FROM pembayaran x WHERE x.id_reservasi = r.id_reservasi
                           ORDER BY (x.status_pembayaran = 'LUNAS') DESC, x.id_pembayaran DESC LIMIT 1) b ON TRUE
        WHERE r.id_jadwal = %s AND r.status = 'AKTIF' ORDER BY r.nomor_kursi""", (id_jadwal,))
    return render_template("fo_manifest.html", j=data[0], rows=rows)


if __name__ == "__main__":
    app.run(debug=False)
