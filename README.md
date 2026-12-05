# Keuanganku

## 1. Masukkan template ke Google Sheets
1. Buka spreadsheet yang sudah Anda siapkan.
2. **File > Import > Upload** > pilih `Template_Keuanganku.xlsx`.
3. Pilih **Ganti spreadsheet** (ID dan link tetap sama). Isi lama akan hilang.
4. **File > Setelan**: zona waktu `(GMT+08:00) Makassar`.

Jangan mengubah nama sheet, urutan kolom, atau menyisipkan baris/kolom.

## 2. Buat akses untuk aplikasi (sekali saja)
Link dan ID saja belum cukup untuk menulis data; aplikasi butuh service account.
1. Buka https://console.cloud.google.com, buat project.
2. **APIs & Services > Library** > aktifkan **Google Sheets API**.
3. **IAM & Admin > Service Accounts** > buat akun > tab **Keys** > **Add key > JSON**.
4. Di spreadsheet klik **Bagikan**, masukkan `client_email` dari file JSON sebagai **Editor**.

## 3. Jalankan
**Streamlit Community Cloud:** upload `app.py`, `requirements.txt`, `.gitignore` ke GitHub,
buat app baru dengan file utama `app.py`, lalu tempel isi `secrets_template.toml`
(yang sudah diisi) ke **Settings > Secrets**.

**Lokal:**
```
pip install -r requirements.txt
mkdir .streamlit
copy secrets_template.toml .streamlit\secrets.toml     (Mac/Linux: cp secrets_template.toml .streamlit/secrets.toml)
streamlit run app.py
```

## Cara kerja
| Jenis | Yang diisi | Efek |
|---|---|---|
| Pemasukan | harga, sumber | saldo bertambah |
| Pengeluaran | harga, sumber, kategori | saldo berkurang |
| Cicilan | pilih plan | nominal & sumber otomatis, sisa utang dan "Ke-n" terisi |
| Rencana | pilih plan, harga | sumber bebas (default dari plan), sisa rencana berkurang |
| Transfer | harga, dari, ke | pindah saldo antar sumber |

Hanya status **Lunas** yang mengubah saldo. **Belum/Plan** masuk Saldo Proyeksi.

Utang Motor (Rp10.000.000) sudah terisi dari file Anda. Lengkapi tenor, sumber dana,
dan jatuh tempo pertama agar statusnya tidak lagi "Lengkapi data".

## Batas
1.000 transaksi, 20 sumber dana, 20 cicilan (tenor maksimal 60), 20 plan lainnya.
