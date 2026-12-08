# Panduan Integrasi API Pengambilan Data Observasi CIS–SIMRS

## 1. Deskripsi

API CIS menyediakan data hasil pemantauan pasien yang diterima melalui integrasi HL7 Mindray eGateway.

Pengambilan data dilakukan berdasarkan nomor registrasi pasien (visit_number) di SIMRS.

Untuk tahap UAT, seluruh data yang disediakan merupakan data dummy.

## 2. Konfigurasi API

- Metode: GET
- Format respons: JSON
- Autentikasi: X-API-Key
- Prefix API: /api/v1
- Zona waktu rumah sakit: Asia/Jakarta (WIB)

Base URL dan API key UAT diberikan secara terpisah.

Header pada setiap request:

`X-API-Key: YOUR_UAT_API_KEY`

## 3. Pengambilan Data Terbaru

GET /api/v1/observations/{visit_number}/latest

Endpoint mengembalikan satu kelompok data observasi terbaru berdasarkan waktu observasi pasien.

## 4. Pengambilan Data Berdasarkan Rentang Tanggal

GET /api/v1/observations/{visit_number}?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD

| Parameter | Keterangan |
|---|---|
| visit_number | Nomor registrasi pasien |
| start_date | Tanggal awal |
| end_date | Tanggal akhir |
| limit | Jumlah maksimal data per halaman, default 100 |
| offset | Posisi awal pengambilan data, default 0 |

Tanggal awal dan akhir bersifat inklusif berdasarkan WIB.

Rentang tanggal maksimal adalah 31 hari, sedangkan jumlah data maksimal per halaman adalah 500 kelompok observasi.

## 5. Parameter Vital Sign

Data pengukuran tersedia dalam objek vital_signs.

| Nama field | Parameter | Satuan |
|---|---|---|
| heart_rate | Heart rate (HR) | bpm |
| systolic_bp | Tekanan darah sistolik noninvasif | mmHg |
| diastolic_bp | Tekanan darah diastolik noninvasif | mmHg |
| mean_arterial_pressure | MAP noninvasif | mmHg |
| spo2 | Saturasi oksigen | % |
| respiratory_rate | Respiratory rate (RR) | breaths/min |
| temperature | Suhu | °C |
| cvp | Central venous pressure | mmHg |

Nilai dikembalikan dalam bentuk angka atau null.

## 6. Contoh Data Dummy

| Parameter | Nilai |
|---|---:|
| HR | 80 |
| Sistolik | 120 |
| Diastolik | 78 |
| MAP | 92 |
| SpO2 | 98 |
| RR | 18 |
| Suhu | 36,8 |
| CVP | 8 |

Selain nilai pengukuran, respons API memuat waktu observasi, lokasi pasien, satuan dan metadata masing-masing parameter.

## 7. Status Data

Setiap parameter memiliki status pada objek measurements:

- available: Data tersedia dan memenuhi validasi.
- missing: Data tidak tersedia.
- invalid: Data tidak memenuhi validasi.
- ambiguous: Terdapat lebih dari satu kandidat pengukuran yang belum dapat dipilih secara aman.

Nilai null tidak boleh dikonversi menjadi angka nol.

## 8. Status Konfirmasi Pengukuran

Field result_status dan confirmed_by_user digunakan untuk membedakan pengukuran dari perangkat dengan pengukuran yang telah dikonfirmasi pengguna.

- R: Pengukuran valid, belum dikonfirmasi pengguna.
- F: Pengukuran valid, telah dikonfirmasi pengguna.

Pengukuran otomatis tidak boleh langsung dianggap sebagai data yang telah diverifikasi oleh tenaga kesehatan.

## 9. Waktu Pengukuran

Timestamp dikembalikan dalam format ISO 8601.

Field observed_at pada record menunjukkan waktu kelompok observasi, sedangkan measurements.{parameter}.observed_at menunjukkan waktu masing-masing pengukuran.

SIMRS disarankan menggunakan waktu masing-masing pengukuran saat mengisi form ICU.

## 10. Pagination

Respons riwayat observasi memuat objek pagination dan array records.

Jika has_more bernilai true dan next_offset tersedia, request berikutnya dapat menggunakan nilai next_offset tersebut.

Apabila tidak terdapat data pada rentang tanggal yang diminta, API mengembalikan HTTP 200 dengan records berupa array kosong.

## 11. HTTP Status Code

| Kode | Keterangan |
|---|---|
| 200 | Berhasil |
| 401 | API key tidak valid atau tidak tersedia |
| 404 | Registrasi atau data observasi terbaru tidak ditemukan |
| 422 | Parameter request tidak valid |
| 500 | Kesalahan internal |
| 503 | Layanan atau konfigurasi autentikasi belum tersedia |

## 12. Pengembangan Selanjutnya

Parameter ventilator, infusion pump, syringe pump, tekanan darah invasif, EtCO2, waveform dan alarm klinis akan dikembangkan setelah format data dari perangkat Mindray di rumah sakit diverifikasi.