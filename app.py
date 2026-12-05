"""KEUANGANKU — antarmuka Streamlit untuk spreadsheet Template_Keuanganku.

Semua perhitungan dilakukan oleh rumus di Google Sheets. Aplikasi hanya
menulis ke kolom input (kuning) dan membaca hasilnya.
"""
import hmac
import re
import time
from datetime import date, datetime, timedelta, timezone

import gspread
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Keuanganku", page_icon="💰", layout="wide")

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
         "Agustus", "September", "Oktober", "November", "Desember"]
STATUS = ["Lunas", "Belum", "Plan"]
KELUAR = ["Pengeluaran", "Cicilan", "Rencana"]
EPOCH = date(1899, 12, 30)

# nama tab -> (baris terakhir, kolom). Kolom input selalu di depan.
TABS = {
    "cf": ("Cash Flow", 1004, ["no", "tgl", "jenis", "kategori", "plan", "item", "harga", "sumber", "ke",
                               "status", "jumlah", "sumber_pakai", "cicilan_ke", "cek", "kat_pakai"]),
    "saldo": ("Saldo", 24, ["sumber", "awal", "masuk", "keluar", "cicilan", "tf_masuk", "tf_keluar", "saldo",
                            "akan_masuk", "akan_keluar", "proyeksi", "porsi", "kondisi"]),
    "pc": ("Plan Cicilan", 24, ["nama", "total", "tenor", "nominal_ops", "sumber", "jt1", "sebelum", "nominal",
                                "dibayar", "sisa", "kali", "sisa_tenor", "progres", "jt_next", "status"]),
    "pl": ("Plan Lainnya", 24, ["nama", "jenis", "total", "sumber", "target", "sebelum", "dibayar", "sisa",
                                "progres", "sisa_hari", "per_bulan", "status"]),
}


# ───────────────────────── util ─────────────────────────
def today() -> date:
    return datetime.now(timezone(timedelta(hours=8))).date()  # WITA


def rp(x) -> str:
    x = num(x)
    return ("-" if x < 0 else "") + "Rp" + f"{abs(x):,.0f}".replace(",", ".")


def num(x) -> float:
    return float(x) if isinstance(x, (int, float)) and not pd.isna(x) else 0.0


def to_date(x):
    return EPOCH + timedelta(days=int(x)) if isinstance(x, (int, float)) and not pd.isna(x) and x > 0 else None


def serial(d: date) -> int:
    return (d - EPOCH).days


def col_letter(n: int) -> str:
    return chr(64 + n)  # cukup untuk A..O


def pad(row, n):
    return (list(row) + [""] * n)[:n]


def flash(msg):
    st.session_state["flash"] = msg
    st.cache_data.clear()
    st.rerun()


# ───────────────────────── login ─────────────────────────
def check_secrets():
    try:
        keys = set(st.secrets.keys())
    except Exception:
        keys = set()
    missing = [k for k in ("login", "sheets", "gcp_service_account") if k not in keys]
    if missing:
        st.error(f"Secrets belum lengkap. Bagian yang belum ada: {', '.join(missing)}. Lihat secrets_template.toml.")
        st.stop()
    if not st.secrets["login"].get("email") or not st.secrets["login"].get("password"):
        st.error("Isi email dan password di bagian [login] pada secrets.")
        st.stop()


def login():
    if st.session_state.get("auth"):
        return
    _, mid, _ = st.columns([1, 1.3, 1])
    with mid:
        st.title("💰 Keuanganku")
        with st.form("login"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            ok = st.form_submit_button("Masuk", type="primary")
        if ok:
            cfg = st.secrets["login"]
            email_ok = hmac.compare_digest(email.strip().lower().encode(), str(cfg["email"]).strip().lower().encode())
            pass_ok = hmac.compare_digest(password.encode(), str(cfg["password"]).encode())
            if email_ok and pass_ok:
                st.session_state["auth"] = True
                st.rerun()
            time.sleep(2)  # perlambat tebak-tebakan password
            st.error("Email atau password salah.")
    st.stop()


# ───────────────────────── Google Sheets ─────────────────────────
@st.cache_resource(show_spinner=False)
def book():
    sid = str(st.secrets["sheets"]["spreadsheet_id"]).strip()
    found = re.search(r"/d/([\w-]+)", sid)  # boleh tempel link penuh
    client = gspread.service_account_from_dict(dict(st.secrets["gcp_service_account"]))
    return client.open_by_key(found.group(1) if found else sid)


@st.cache_data(ttl=60, show_spinner="Memuat data…")
def fetch():
    ranges = [f"'{name}'!A5:{col_letter(len(cols))}{last}" for name, last, cols in TABS.values()]
    ranges += ["'Pengaturan'!A5:A30", "'Pengaturan'!K5"]
    res = book().values_batch_get(ranges, params={"valueRenderOption": "UNFORMATTED_VALUE"})
    return [v.get("values", []) for v in res["valueRanges"]]


def load():
    raw = fetch()
    data = {}
    for (key, (_, _, cols)), values in zip(TABS.items(), raw):
        rows = []
        for i, v in enumerate(values):
            v = pad(v, len(cols))
            rows.append({**dict(zip(cols, v)), "row": 5 + i, "raw": v})
        df = pd.DataFrame(rows, columns=cols + ["row", "raw"], dtype=object)
        keys = ["tgl", "jenis", "item", "harga", "status"] if key == "cf" else [cols[0]]
        data[key] = df[(df[keys] != "").any(axis=1)].reset_index(drop=True)
    data["kategori"] = [str(r[0]) for r in raw[4] if r and r[0] != ""] or ["Lainnya"]
    data["batas"] = num(raw[5][0][0]) if raw[5] and raw[5][0] else 0.3
    return data


def next_row(tab: str, width: int) -> int:
    name, last, _ = TABS[tab]
    values = book().worksheet(name).get(f"A5:{col_letter(width)}{last}", value_render_option="UNFORMATTED_VALUE")
    # kolom A di Cash Flow berisi rumus nomor, jadi abaikan
    start = 1 if tab == "cf" else 0
    used = [any(c != "" for c in pad(r, width)[start:]) for r in values]
    used += [False] * (last - 4 - len(used))
    after_last = max((i + 1 for i, u in enumerate(used) if u), default=0)
    if after_last < len(used):
        return 5 + after_last
    if False in used:
        return 5 + used.index(False)
    raise ValueError(f"Sheet {name} sudah penuh.")


def save(tab: str, values: list, row: int | None = None, expect: list | None = None):
    """Tulis kolom input. Cash Flow mulai kolom B, tab lain mulai kolom A.

    expect = isi baris saat ditampilkan; kalau sudah berubah, batal menimpa.
    values=None berarti kosongkan baris.
    """
    name = TABS[tab][0]
    first = 2 if tab == "cf" else 1
    width = 9 if tab == "cf" else {"saldo": 2, "pc": 7, "pl": 6}[tab]
    last_col = first + width - 1
    if row is None:
        row = next_row(tab, last_col)
    ws = book().worksheet(name)
    rng = f"{col_letter(first)}{row}:{col_letter(last_col)}{row}"
    if expect is not None:
        now = ws.get(rng, value_render_option="UNFORMATTED_VALUE")
        if pad(now[0] if now else [], width) != pad(expect[first - 1:last_col], width):
            st.cache_data.clear()
            raise ValueError("Data di spreadsheet sudah berubah. Klik Muat ulang lalu coba lagi.")
    if values is None:
        ws.batch_clear([rng])
    else:
        # RAW: teks tidak pernah dieksekusi sebagai rumus
        ws.update(range_name=rng, values=[values], value_input_option="RAW")


def attempt(action, success: str):
    try:
        action()
    except ValueError as e:
        st.error(str(e))
    except Exception as e:
        st.error(f"Gagal menyimpan ke Google Sheets: {e}")
    else:
        flash(success)


def bill(plan) -> float:
    """Nominal cicilan berikutnya (angsuran terakhir = sisa)."""
    return min(num(plan["nominal"]), num(plan["sisa"]))


def tx(tgl, jenis, kategori="", plan="", item="", harga="", sumber="", ke="", status="Lunas"):
    return [serial(tgl), jenis, kategori, plan, item.strip(), harga, sumber, ke, status]


def ready_plans(pc):
    return pc[(pc["status"] != "Lengkapi data") & (pc["sisa"].map(num) > 0)]


def pay_installment(plan, tgl, status, item=""):
    harga = bill(plan) if status == "Lunas" else ""  # Lunas: nominal dikunci sebagai riwayat
    save("cf", tx(tgl, "Cicilan", plan=plan["nama"], item=item, harga=harga, status=status))


def valid_tx(cf):
    df = cf[cf["cek"] == "OK"].copy()
    df["tanggal"] = df["tgl"].map(to_date)
    df["jumlah"] = df["jumlah"].map(num)
    return df[df["tanggal"].notna()]


def in_month(df, y, m):
    return df[df["tanggal"].map(lambda d: d.year == y and d.month == m).astype(bool)]


def pick_period(key):
    t = today()
    a, b = st.columns(2)
    m = a.selectbox("Bulan", BULAN, index=t.month - 1, key=f"{key}_m")
    y = b.number_input("Tahun", 2000, 2100, t.year, key=f"{key}_y")
    return int(y), BULAN.index(m) + 1


def money_table(df, money=(), dates=(), pct=()):
    df = df.copy()
    for c in money:
        df[c] = df[c].map(lambda v: "" if v == "" else rp(v))
    for c in dates:
        df[c] = df[c].map(lambda v: to_date(v).strftime("%d/%m/%Y") if to_date(v) else "")
    for c in pct:
        df[c] = df[c].map(lambda v: "" if v == "" else f"{num(v):.0%}")
    st.dataframe(df.astype(str), hide_index=True)


# ───────────────────────── halaman ─────────────────────────
def page_dashboard(d):
    st.header("📊 Dashboard")
    y, m = pick_period("dash")
    month = in_month(valid_tx(d["cf"]), y, m)
    paid = month[month["status"] == "Lunas"]
    masuk = paid.loc[paid["jenis"] == "Pemasukan", "jumlah"].sum()
    keluar = paid.loc[paid["jenis"].isin(KELUAR), "jumlah"].sum()
    saldo, pc = d["saldo"], d["pc"]
    cicilan_bulanan = sum(num(p["nominal"]) for _, p in pc.iterrows() if num(p["sisa"]) > 0)

    c = st.columns(4)
    c[0].metric("Total saldo saat ini", rp(saldo["saldo"].map(num).sum()))
    c[1].metric("Pemasukan bulan ini", rp(masuk))
    c[2].metric("Keluar bulan ini", rp(keluar))
    c[3].metric("Selisih", rp(masuk - keluar))
    all_tx = valid_tx(d["cf"])
    pending = all_tx[(all_tx["status"] != "Lunas") & all_tx["jenis"].isin(KELUAR)]["jumlah"].sum()
    c = st.columns(4)
    c[0].metric("Sisa utang cicilan", rp(pc["sisa"].map(num).sum()))
    c[1].metric("Cicilan per bulan", rp(cicilan_bulanan))
    c[2].metric("Belum dibayar / plan", rp(pending))
    c[3].metric("Saldo proyeksi", rp(saldo["proyeksi"].map(num).sum()))

    st.subheader("Peringatan")
    notes = []
    if masuk and keluar > masuk:
        notes.append(f"Pengeluaran melebihi pemasukan sebesar {rp(keluar - masuk)}.")
    if masuk and cicilan_bulanan / masuk > d["batas"]:
        notes.append(f"Cicilan {cicilan_bulanan / masuk:.0%} dari pemasukan, di atas batas {d['batas']:.0%}.")
    for _, p in pc[pc["status"].isin(["TERLAMBAT", "SEGERA", "Lengkapi data"])].iterrows():
        due = to_date(p["jt_next"])
        notes.append(f"{p['nama']}: {p['status']}" + (f" (jatuh tempo {due:%d/%m/%Y}, {rp(bill(p))})" if due else ""))
    for _, s in saldo[saldo["kondisi"] != "AMAN"].iterrows():
        notes.append(f"{s['sumber']}: {s['kondisi']} (saldo {rp(s['saldo'])}, proyeksi {rp(s['proyeksi'])}).")
    bad = d["cf"][d["cf"]["cek"] != "OK"]
    if len(bad):
        notes.append(f"{len(bad)} transaksi belum valid dan tidak dihitung. Cek halaman Riwayat.")
    for n in notes:
        st.warning(n)
    if not notes:
        st.success("Tidak ada peringatan.")

    left, right = st.columns(2)
    with left:
        st.subheader("Saldo per sumber dana")
        money_table(saldo[["sumber", "saldo", "proyeksi", "kondisi"]], money=["saldo", "proyeksi"])
    with right:
        st.subheader("Pengeluaran per kategori")
        cat = paid[paid["jenis"].isin(KELUAR)].groupby("kat_pakai")["jumlah"].sum()
        if len(cat):
            st.bar_chart(cat.rename("Jumlah"), horizontal=True)
        else:
            st.info("Belum ada pengeluaran di bulan ini.")


def page_add(d):
    st.header("➕ Tambah Transaksi")
    sources = d["saldo"]["sumber"].tolist()
    if not sources:
        st.info("Tambahkan sumber dana dulu di halaman Saldo.")
        return
    jenis = st.radio("Jenis", ["Pengeluaran", "Pemasukan", "Cicilan", "Rencana", "Transfer"], horizontal=True)

    plan = None
    if jenis == "Cicilan":
        plans = ready_plans(d["pc"])
        if plans.empty:
            st.info("Belum ada cicilan aktif yang datanya lengkap. Atur di halaman Cicilan.")
            return
        plan = plans[plans["nama"] == st.selectbox("Nama cicilan", plans["nama"])].iloc[0]
        c = st.columns(3)
        c[0].metric("Bayar ke-", f"{int(num(plan['kali'])) + 1} dari {int(num(plan['tenor']))}")
        c[1].metric("Nominal (otomatis)", rp(bill(plan)))
        c[2].metric("Sumber dana (tetap)", str(plan["sumber"]))
    elif jenis == "Rencana":
        plans = d["pl"][d["pl"]["sisa"].map(num) > 0]
        if plans.empty:
            st.info("Belum ada rencana aktif. Tambahkan di halaman Plan Lainnya.")
            return
        plan = plans[plans["nama"] == st.selectbox("Nama rencana", plans["nama"])].iloc[0]
        st.caption(f"Sisa yang harus dibayar: {rp(plan['sisa'])}")

    with st.form(f"add_{jenis}", clear_on_submit=True):
        tgl = st.date_input("Tanggal", today(), format="DD/MM/YYYY")
        kategori = harga = sumber = ke = ""
        if jenis in ("Pengeluaran", "Pemasukan"):
            kategori = st.selectbox("Kategori", d["kategori"], index=None)
        if jenis != "Cicilan":
            harga = st.number_input("Harga / jumlah (Rp)", min_value=0, step=1000, value=None)
            default = 0
            if jenis == "Rencana" and plan["sumber"] in sources:
                default = sources.index(plan["sumber"])
            sumber = st.selectbox("Dari sumber dana" if jenis == "Transfer" else "Sumber dana", sources, index=default)
        if jenis == "Transfer":
            ke = st.selectbox("Ke rekening", sources, index=min(1, len(sources) - 1))
        item = st.text_input("Nama item / keterangan")
        status = st.selectbox("Status", STATUS)
        ok = st.form_submit_button("Simpan", type="primary")
    if not ok:
        return
    if jenis == "Cicilan":
        attempt(lambda: pay_installment(plan, tgl, status, item), "Pembayaran cicilan tersimpan.")
    elif not harga:
        st.error("Harga harus lebih dari 0.")
    elif jenis == "Transfer" and sumber == ke:
        st.error("Sumber dan tujuan transfer tidak boleh sama.")
    else:
        row = tx(tgl, jenis, kategori or "", plan["nama"] if jenis == "Rencana" else "", item, harga, sumber, ke, status)
        attempt(lambda: save("cf", row), "Transaksi tersimpan.")


def page_history(d):
    st.header("🧾 Riwayat Transaksi")
    cf = d["cf"]
    if cf.empty:
        st.info("Belum ada transaksi.")
        return
    c = st.columns(4)
    jenis = c[0].multiselect("Jenis", ["Pemasukan", "Pengeluaran", "Cicilan", "Rencana", "Transfer"])
    status = c[1].multiselect("Status", STATUS)
    src = c[2].multiselect("Sumber dana", d["saldo"]["sumber"].tolist())
    q = c[3].text_input("Cari nama item / plan")
    view = cf
    if jenis:
        view = view[view["jenis"].isin(jenis)]
    if status:
        view = view[view["status"].isin(status)]
    if src:
        view = view[view["sumber_pakai"].isin(src)]
    if q:
        text = view["item"].astype(str) + " " + view["plan"].astype(str)
        view = view[text.str.contains(q, case=False, regex=False).astype(bool)]
    view = view.sort_values("tgl", key=lambda s: s.map(num), ascending=False, kind="stable")
    cols = ["row", "tgl", "jenis", "kat_pakai", "plan", "item", "jumlah", "sumber_pakai", "ke", "status", "cicilan_ke", "cek"]
    out = view[cols].rename(columns={"row": "baris", "kat_pakai": "kategori", "sumber_pakai": "sumber"})
    money_table(out, money=["jumlah"], dates=["tgl"])
    csv = out.assign(tgl=out["tgl"].map(to_date)).to_csv(index=False).encode("utf-8-sig")
    st.download_button("⬇️ Unduh CSV", csv, "transaksi.csv", "text/csv")
    if view.empty:
        return

    st.subheader("Ubah / hapus")
    labels = {r["row"]: f"Baris {r['row']} · {to_date(r['tgl']) or '?'} · {r['jenis']} · {r['plan'] or r['item']} · {rp(r['jumlah'])} · {r['status']}"
              for _, r in view.iterrows()}
    picked = st.selectbox("Pilih transaksi", list(labels), format_func=labels.get)
    r = cf[cf["row"] == picked].iloc[0]
    sources = d["saldo"]["sumber"].tolist()
    with st.form(f"edit_{picked}"):
        tgl = st.date_input("Tanggal", to_date(r["tgl"]) or today(), format="DD/MM/YYYY")
        item = st.text_input("Nama item / keterangan", str(r["item"]))
        harga = st.number_input("Jumlah (Rp)", min_value=0.0, value=num(r["jumlah"]) or num(r["harga"]), step=1000.0)
        sumber, ke, kategori = r["sumber"], r["ke"], r["kategori"]
        if r["jenis"] != "Cicilan":
            sumber = st.selectbox("Sumber dana", sources, index=sources.index(r["sumber_pakai"]) if r["sumber_pakai"] in sources else 0)
        if r["jenis"] == "Transfer":
            ke = st.selectbox("Ke rekening", sources, index=sources.index(r["ke"]) if r["ke"] in sources else 0)
        if r["jenis"] in ("Pemasukan", "Pengeluaran"):
            cats = d["kategori"]
            kategori = st.selectbox("Kategori", cats, index=cats.index(r["kategori"]) if r["kategori"] in cats else None) or ""
        status = st.selectbox("Status", STATUS, index=STATUS.index(r["status"]) if r["status"] in STATUS else 0)
        ok = st.form_submit_button("Simpan perubahan", type="primary")
    if ok:
        if harga <= 0:
            st.error("Jumlah harus lebih dari 0.")
        elif r["jenis"] == "Transfer" and sumber == ke:
            st.error("Sumber dan tujuan transfer tidak boleh sama.")
        else:
            amount = "" if r["jenis"] == "Cicilan" and status != "Lunas" else harga
            new = [serial(tgl), r["jenis"], kategori, r["plan"], item.strip(), amount, sumber, ke, status]
            attempt(lambda: save("cf", new, picked, r["raw"]), "Transaksi diperbarui.")
    sure = st.checkbox("Saya yakin ingin menghapus transaksi ini", key=f"sure_{picked}")
    if st.button("🗑️ Hapus", disabled=not sure):
        attempt(lambda: save("cf", None, picked, r["raw"]), "Transaksi dihapus.")


def plan_names(d):
    return {str(n).strip().lower() for n in [*d["pc"]["nama"], *d["pl"]["nama"]]}


def page_installments(d):
    st.header("💳 Plan Cicilan")
    pc, sources = d["pc"], d["saldo"]["sumber"].tolist()
    for _, p in ready_plans(pc).iterrows():
        with st.container(border=True):
            due = to_date(p["jt_next"])
            st.markdown(f"**{p['nama']}** · {p['status']} · sumber: {p['sumber']}")
            st.progress(min(1.0, max(0.0, num(p["progres"]))),
                        text=f"{int(num(p['kali']))}/{int(num(p['tenor']))} kali · terbayar {rp(p['dibayar'])} · sisa {rp(p['sisa'])}")
            with st.popover(f"Bayar ke-{int(num(p['kali'])) + 1} ({rp(bill(p))})"):
                if due:
                    st.caption(f"Jatuh tempo: {due:%d/%m/%Y}")
                tgl = st.date_input("Tanggal bayar", today(), format="DD/MM/YYYY", key=f"d_{p['row']}")
                if st.button("Konfirmasi bayar", type="primary", key=f"b_{p['row']}"):
                    attempt(lambda p=p, t=tgl: pay_installment(p, t, "Lunas"), f"Cicilan {p['nama']} dibayar.")

    if not pc.empty:
        st.subheader("Semua cicilan")
        money_table(pc[["nama", "total", "tenor", "nominal", "sumber", "dibayar", "sisa", "progres", "jt_next", "status"]],
                    money=["total", "nominal", "dibayar", "sisa"], dates=["jt_next"], pct=["progres"])
        names = pc["nama"].tolist()
        sel = st.selectbox("Riwayat pembayaran", names)
        hist = d["cf"][(d["cf"]["jenis"] == "Cicilan") & (d["cf"]["plan"] == sel)]
        if hist.empty:
            st.caption("Belum ada pembayaran tercatat di Cash Flow.")
        else:
            money_table(hist[["cicilan_ke", "tgl", "jumlah", "sumber_pakai", "status", "cek"]], money=["jumlah"], dates=["tgl"])

    st.subheader("Tambah / ubah cicilan")
    choice = st.selectbox("Pilih", ["➕ Cicilan baru", *pc["nama"]])
    old = None if choice == "➕ Cicilan baru" else pc[pc["nama"] == choice].iloc[0]
    g = (lambda k: "") if old is None else (lambda k: old[k])
    if old is not None:
        st.caption("Mengubah sumber dana juga memindahkan riwayat pembayaran cicilan ini ke sumber baru.")
    with st.form(f"pc_{choice}"):
        nama = st.text_input("Nama cicilan (mis. Utang Motor)", str(g("nama")), disabled=old is not None)
        total = st.number_input("Jumlah total (Rp)", min_value=0.0, value=num(g("total")), step=100000.0)
        tenor = st.number_input("Tenor (bulan)", 1, 60, int(num(g("tenor"))) or 12)
        nominal = st.number_input("Cicilan per bulan (0 = total ÷ tenor)", min_value=0.0, value=num(g("nominal_ops")), step=10000.0)
        sumber = st.selectbox("Sumber dana (tetap)", sources, index=sources.index(g("sumber")) if g("sumber") in sources else None)
        jt = st.date_input("Jatuh tempo pertama", to_date(g("jt1")) or today(), format="DD/MM/YYYY")
        before = st.number_input("Sudah dibayar sebelum memakai aplikasi (kali)", 0, 60, int(num(g("sebelum"))))
        ok = st.form_submit_button("Simpan", type="primary")
    if ok:
        nama = nama.strip()
        if not nama or total <= 0 or not sumber:
            st.error("Nama, jumlah total, dan sumber dana wajib diisi.")
        elif old is None and nama.lower() in plan_names(d):
            st.error("Nama plan sudah dipakai.")
        elif before > tenor:
            st.error("Jumlah yang sudah dibayar tidak boleh melebihi tenor.")
        else:
            row = [nama, total, tenor, nominal or "", sumber, serial(jt), before]
            if old is None:
                attempt(lambda: save("pc", row), "Cicilan ditambahkan.")
            else:
                attempt(lambda: save("pc", row, old["row"], old["raw"]), "Cicilan diperbarui.")


def page_plans(d):
    st.header("🎯 Plan Lainnya (bukan cicilan)")
    pl, sources = d["pl"], d["saldo"]["sumber"].tolist()
    if not pl.empty:
        money_table(pl[["nama", "jenis", "total", "sumber", "target", "dibayar", "sisa", "progres", "per_bulan", "status"]],
                    money=["total", "dibayar", "sisa", "per_bulan"], dates=["target"], pct=["progres"])
        st.caption("Pembayaran dicatat lewat Tambah Transaksi → Rencana.")
    choice = st.selectbox("Tambah / ubah", ["➕ Rencana baru", *pl["nama"]])
    old = None if choice == "➕ Rencana baru" else pl[pl["nama"] == choice].iloc[0]
    g = (lambda k: "") if old is None else (lambda k: old[k])
    types = ["Sekali Bayar", "Bertahap"]
    with st.form(f"pl_{choice}"):
        nama = st.text_input("Nama rencana", str(g("nama")), disabled=old is not None)
        jenis = st.selectbox("Jenis pembayaran", types, index=types.index(g("jenis")) if g("jenis") in types else 0)
        total = st.number_input("Jumlah total (Rp)", min_value=0.0, value=num(g("total")), step=100000.0)
        sumber = st.selectbox("Sumber dana utama", sources, index=sources.index(g("sumber")) if g("sumber") in sources else None)
        target = st.date_input("Target tanggal", to_date(g("target")) or today() + timedelta(days=90), format="DD/MM/YYYY")
        before = st.number_input("Sudah dibayar sebelumnya (Rp)", min_value=0.0, value=num(g("sebelum")), step=10000.0)
        ok = st.form_submit_button("Simpan", type="primary")
    if ok:
        nama = nama.strip()
        if not nama or total <= 0:
            st.error("Nama dan jumlah total wajib diisi.")
        elif old is None and nama.lower() in plan_names(d):
            st.error("Nama plan sudah dipakai.")
        else:
            row = [nama, jenis, total, sumber or "", serial(target), before]
            if old is None:
                attempt(lambda: save("pl", row), "Rencana ditambahkan.")
            else:
                attempt(lambda: save("pl", row, old["row"], old["raw"]), "Rencana diperbarui.")


def page_balance(d):
    st.header("🏦 Saldo & Sumber Dana")
    s = d["saldo"]
    if not s.empty:
        money_table(s[["sumber", "awal", "masuk", "keluar", "cicilan", "tf_masuk", "tf_keluar", "saldo", "proyeksi", "kondisi"]],
                    money=["awal", "masuk", "keluar", "cicilan", "tf_masuk", "tf_keluar", "saldo", "proyeksi"])
    choice = st.selectbox("Tambah sumber / ubah saldo awal", [*s["sumber"], "➕ Sumber baru"])
    old = None if choice == "➕ Sumber baru" else s[s["sumber"] == choice].iloc[0]
    with st.form(f"s_{choice}"):
        nama = st.text_input("Nama sumber dana", "" if old is None else str(old["sumber"]), disabled=old is not None)
        awal = st.number_input("Saldo awal (Rp)", value=0.0 if old is None else num(old["awal"]), step=10000.0)
        ok = st.form_submit_button("Simpan", type="primary")
    if ok:
        nama = nama.strip()
        if not nama:
            st.error("Nama sumber dana wajib diisi.")
        elif old is None and nama.lower() in {str(x).lower() for x in s["sumber"]}:
            st.error("Sumber dana sudah ada.")
        elif old is None:
            attempt(lambda: save("saldo", [nama, awal]), "Sumber dana ditambahkan.")
        else:
            attempt(lambda: save("saldo", [nama, awal], old["row"], old["raw"]), "Saldo awal diperbarui.")


def page_report(d):
    st.header("📅 Rekap")
    y = int(st.number_input("Tahun", 2000, 2100, today().year))
    df = valid_tx(d["cf"])
    df = df[(df["status"] == "Lunas") & df["tanggal"].map(lambda t: t.year == y).astype(bool)].copy()
    if df.empty:
        st.info("Belum ada transaksi lunas pada tahun ini.")
        return
    df["bulan"] = df["tanggal"].map(lambda t: t.month)
    t = (df.pivot_table(index="bulan", columns="jenis", values="jumlah", aggfunc="sum")
         .reindex(index=range(1, 13), columns=["Pemasukan", *KELUAR]).fillna(0).astype(float))
    t["Total Keluar"] = t[KELUAR].sum(axis=1)
    t["Selisih"] = t["Pemasukan"] - t["Total Keluar"]
    chart = t[["Pemasukan", "Total Keluar"]].copy()
    chart.index = [f"{i:02d} {BULAN[i - 1][:3]}" for i in chart.index]
    st.bar_chart(chart, stack=False)
    t.index = pd.Index(BULAN, name="Bulan")
    t.loc["TOTAL"] = t.sum()
    money_table(t.reset_index(), money=list(t.columns))
    st.download_button("⬇️ Unduh rekap bulanan", t.to_csv().encode("utf-8-sig"), f"rekap_{y}.csv", "text/csv")

    st.subheader("Pengeluaran per kategori")
    out = df[df["jenis"].isin(KELUAR)]
    if not out.empty:
        cat = out.pivot_table(index="kat_pakai", columns="bulan", values="jumlah", aggfunc="sum").fillna(0)
        cat.columns = [BULAN[i - 1][:3] for i in cat.columns]
        cat["Total"] = cat.sum(axis=1)
        cat = cat.sort_values("Total", ascending=False).rename_axis("Kategori")
        money_table(cat.reset_index(), money=list(cat.columns))


PAGES = {
    "📊 Dashboard": page_dashboard,
    "➕ Tambah Transaksi": page_add,
    "🧾 Riwayat": page_history,
    "💳 Cicilan": page_installments,
    "🎯 Plan Lainnya": page_plans,
    "🏦 Saldo": page_balance,
    "📅 Rekap": page_report,
}


def main():
    check_secrets()
    login()
    with st.sidebar:
        st.title("💰 Keuanganku")
        page = st.radio("Menu", list(PAGES), label_visibility="collapsed")
        if st.button("🔄 Muat ulang data"):
            st.cache_data.clear()
            st.rerun()
        if st.button("Keluar"):
            st.session_state.clear()
            st.rerun()
    if msg := st.session_state.pop("flash", None):
        st.success(msg)
    try:
        data = load()
    except Exception as e:
        st.error(f"Tidak bisa membaca spreadsheet: {type(e).__name__}: {e}")
        st.markdown(
            "Periksa:\n"
            "1. `spreadsheet_id` di secrets benar.\n"
            "2. Spreadsheet sudah dibagikan ke `client_email` service account sebagai **Editor**.\n"
            "3. File sudah berformat **Google Sheets** (bukan .xlsx) dan nama sheet tidak diubah.\n"
            "4. Google Sheets API sudah diaktifkan.")
        st.stop()
    PAGES[page](data)


main()
