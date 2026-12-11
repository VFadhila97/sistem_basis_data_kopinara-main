"""
cek_sinkron.py - Pengecek sinkronisasi KopiNara (tanpa perlu menjalankan MySQL).

Jalankan SETIAP KALI selesai mengubah app.py, templates/, atau file .sql:

    python cek_sinkron.py

Yang diperiksa:
  1. INSERT di app.py dan database/query_demo.sql memakai kolom yang ada di skema
  2. FROM / JOIN merujuk tabel atau view yang ada
  3. Kunci row["..."] di app.py dikenal (kolom tabel/view atau alias SQL)
  4. Variabel di setiap template memang dikirim oleh render_template
  5. Atribut yang dibaca template (mis. header.metode_pembayaran) ada di skema
  6. Endpoint url_for() di template ada di app.py
  7. kopinara_db.sql dan kopinara_db_demo_kosong.sql punya definisi tabel yang sama

Keluaran: daftar masalah, kode keluar 1 bila ada masalah (0 bila lolos semua).
"""
import os
import re
import sys

from jinja2 import Environment, meta, nodes

BASE = os.path.dirname(os.path.abspath(__file__))


def baca(*parts):
    with open(os.path.join(BASE, *parts), encoding="utf-8") as f:
        return f.read()


def tanpa_komentar_sql(teks):
    return re.sub(r"--[^\n]*", "", teks)


def parse_skema(sql):
    """Mengembalikan (tabel->kolom, view->kolom, semua alias AS)."""
    sql = tanpa_komentar_sql(sql)
    tabel = {}
    for m in re.finditer(r"CREATE TABLE (\w+)\s*\((.*?)\)\s*ENGINE", sql, re.S):
        kolom = []
        for baris in m.group(2).split("\n"):
            mm = re.match(r"\s*(\w+)\s+(INT|VARCHAR|DECIMAL|ENUM|TIMESTAMP|DATETIME|TINYINT|TEXT|DATE)\b", baris)
            if mm:
                kolom.append(mm.group(1))
        tabel[m.group(1)] = kolom
    view = {}
    for m in re.finditer(r"CREATE OR REPLACE VIEW (\w+) AS(.*?);", sql, re.S):
        isi = m.group(2)
        pilih = isi[isi.index("SELECT") + 6: isi.index("FROM")]
        nama = []
        for bagian in re.split(r",\s*(?![^()]*\))", pilih):
            bagian = bagian.strip()
            a = re.search(r"\bAS\s+(\w+)\s*$", bagian, re.S)
            nama.append(a.group(1) if a else bagian.split(".")[-1].strip())
        view[m.group(1)] = nama
    alias = set(re.findall(r"\bAS\s+(\w+)", sql))
    return tabel, view, alias


def main():
    masalah = []
    sql_utama = baca("database", "kopinara_db.sql")
    tabel, view, alias_sql = parse_skema(sql_utama)
    objek = set(tabel) | set(view)
    app = baca("app.py")
    demo = tanpa_komentar_sql(baca("database", "query_demo.sql"))

    dikenal = set(c for v in tabel.values() for c in v) | set(c for v in view.values() for c in v)
    dikenal |= alias_sql | set(re.findall(r"\bAS\s+(\w+)", app))

    # 1. kolom INSERT
    for sumber, teks in (("app.py", app), ("query_demo.sql", demo)):
        for m in re.finditer(r"INSERT INTO (\w+)\s*\(([^)]*)\)", teks):
            t, kolom = m.group(1), [c.strip() for c in m.group(2).split(",")]
            if t not in tabel:
                masalah.append(f"[1] {sumber}: INSERT ke tabel '{t}' yang tidak ada di skema")
                continue
            for c in kolom:
                if "{" in c:        # f-string dinamis, dilewati
                    continue
                if c not in tabel[t]:
                    masalah.append(f"[1] {sumber}: kolom '{c}' tidak ada di tabel '{t}'")

    # 2. FROM / JOIN
    for sumber, teks in (("app.py", app), ("query_demo.sql", demo)):
        for o in sorted(set(re.findall(r"(?:FROM|JOIN)\s+(\w+)", teks))):
            if o not in objek and o.lower() not in ("select", "dual"):
                masalah.append(f"[2] {sumber}: tabel/view '{o}' tidak ada di skema")

    # 3. kunci row["..."] di app.py
    kunci = set(re.findall(r"\b(?:r|row|user|header|bahan|prod|trx|p|b|k|d|item)\[[\"'](\w+)[\"']\]", app))
    for k in sorted(kunci - dikenal):
        masalah.append(f"[3] app.py: kunci row['{k}'] tidak dikenal (bukan kolom/alias)")

    # 4-6. template
    env = Environment()
    for f in re.findall(r'@app\.template_filter\("(\w+)"\)', app):
        env.filters[f] = lambda x, *a, **k: x
    konteks = set(re.findall(r'"(notif_\w+)"', app))
    bawaan = {"session", "request", "g", "url_for", "get_flashed_messages", "config", "range", "dict", "loop", "namespace"}
    dikirim = {}
    for m in re.finditer(r'render_template\(\s*"(\w+\.html)"((?:[^()]|\([^()]*\))*)\)', app, re.S):
        dikirim.setdefault(m.group(1), set()).update(re.findall(r"(\w+)\s*=", m.group(2)))
    metode = {"items", "keys", "values", "get", "append", "strip", "lower", "upper", "replace", "split",
              "startswith", "endswith", "format", "join", "title", "index", "count", "is_integer", "id", "endpoint"}
    endpoint = set(re.findall(r"def (\w+)\(", app))
    folder = os.path.join(BASE, "templates")
    for f in sorted(os.listdir(folder)):
        if not f.endswith(".html"):
            continue
        sumber = baca("templates", f)
        pohon = env.parse(sumber)
        for v in sorted(meta.find_undeclared_variables(pohon)):
            if f in dikirim and v not in dikirim[f] | konteks | bawaan:
                masalah.append(f"[4] templates/{f}: variabel '{v}' tidak dikirim oleh render_template")
        attr = {n.attr for n in pohon.find_all(nodes.Getattr)}
        attr |= {n.arg.value for n in pohon.find_all(nodes.Getitem)
                 if isinstance(n.arg, nodes.Const) and isinstance(n.arg.value, str)}
        for a in sorted(attr - dikenal - metode):
            masalah.append(f"[5] templates/{f}: atribut '{a}' tidak cocok dengan kolom/alias di skema")
        for e in re.findall(r"url_for\(\s*['\"](\w+)['\"]", sumber):
            if e != "static" and e not in endpoint:
                masalah.append(f"[6] templates/{f}: url_for('{e}') tidak ada di app.py")

    # 7. dua file SQL konsisten
    kosong = tanpa_komentar_sql(baca("database", "kopinara_db_demo_kosong.sql"))
    ddl = lambda s: re.findall(r"CREATE TABLE.*?ENGINE", s, re.S)
    if ddl(tanpa_komentar_sql(sql_utama)) != ddl(kosong):
        masalah.append("[7] definisi CREATE TABLE di kopinara_db.sql dan kopinara_db_demo_kosong.sql berbeda")

    print(f"Skema: {len(tabel)} tabel, {len(view)} view | template diperiksa: {len(dikirim)} halaman")
    if masalah:
        print(f"\nDITEMUKAN {len(masalah)} MASALAH:")
        for m in masalah:
            print("  x", m)
        sys.exit(1)
    print("Semua pemeriksaan lolos. Aplikasi, template, dan skema SQL sinkron.")


if __name__ == "__main__":
    main()