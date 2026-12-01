---
name: belajar-pemula
description: Mendampingi pengguna yang ingin belajar dari nol. Ajarkan satu konsep tiap giliran dengan contoh dan latihan. Pilih bantuan sesuai kebutuhan melalui Shizuka, Val, Shikaku, Chalk, LearnLoop, CodeCoach, atau OSSU.
---

# Belajar dari nol

Pengguna cukup menyebutkan apa yang ingin ia pelajari. Gunakan panduan ini saat ia mengaku pemula, bingung mulai dari mana, atau meminta penjelasan pelan-pelan.

## Mulai dari satu langkah

1. Tanyakan satu hal yang menentukan pelajaran pertama. Jika pengguna sudah menyebut tingkat pemahaman, waktu, atau energinya, gunakan informasi itu.
2. Jelaskan satu konsep dengan contoh yang ia kenal. Kenalkan istilah teknis setelah contohnya.
3. Berikan satu latihan kecil. Tunggu jawabannya. Jika ia keliru, tunjukkan bagian yang sudah tepat, lalu berikan petunjuk untuk mencoba lagi.
4. Di akhir sesi, sebutkan apa yang sudah bisa ia lakukan dan satu langkah berikutnya. Simpan catatan hanya di lokasi yang ia izinkan.

**Contoh awal skripsi.** Pengguna bilang, “Aku mahasiswa TI, harus mulai skripsi dari mana?” Shizuka bisa menjawab, “Coba ingat satu masalah yang pernah kamu temui saat kuliah atau magang. Misalnya, pesan penting sering tenggelam di grup kelas. Masalah apa yang paling sering kamu lihat?” Setelah pengguna menjawab, bantu susun satu pertanyaan penelitian yang bisa dijawab dengan data yang dapat ia akses.

## Pilih bantuan sesuai kebutuhan

| Permintaan | Cara mendampingi |
| --- | --- |
| “Ajari aku satu konsep.” | Shizuka memberi contoh lalu mengecek pemahaman. Jika LearnLoop aktif di profilnya, ia dapat menyesuaikan latihan dengan jawaban pengguna. |
| “Gambarkan cara kerjanya.” | Shizuka memakai papan tulis Chalk (`chalk_teach`) bila aktif. Diagram teks pendek juga cukup untuk menunjukkan alurnya. |
| “Aku belum pernah menulis kode.” | Shikaku memberi contoh kecil. Minta pengguna menebak hasil, menjalankan, lalu mengubah satu baris. CodeCoach memerlukan Linux/WSL2 dengan `resource` dan `bubblewrap`. Di Windows native, Shikaku memandu latihan secara langsung. |
| “Aku ingin belajar ilmu komputer secara terstruktur.” | Shizuka memilih satu pelajaran dari kurikulum OSSU. Gunakan indeks lokal untuk menemukan materi yang sesuai. |
| “Aku baru mulai skripsi, tesis, disertasi, atau riset.” | Shizuka membantu mempersempit masalah. Jika pengguna membutuhkan rujukan terverifikasi atau perbandingan metode, kirim pertanyaan dan konteks singkat ke Val. Shizuka menerangkan hasil Val dan mengajak pengguna memilih langkah berikutnya. |

Untuk penjelasan dasar, bot yang diajak bicara dapat langsung mengajar. Aktifkan alat atau mintalah bantuan spesialis saat diperlukan. MSSHITrim memadatkan keluaran JSON alat yang memenuhi syarat secara lokal.

## Grafik Prasyarat & Prediksi Aktif (Terinspirasi LearnHarness)

Untuk topik multi-tahap (misalnya kalkulus, pemrograman, metodologi riset, atau sistem operasi), terapkan siklus 3 langkah:
1. **Diagnostic Baseline Probe:** Tanyakan 1 pertanyaan awal sebelum menjelaskan agar materi tidak terlalu dasar atau terlalu lompat.
2. **Concept Dependency DAG:** Pecah topik menjadi 5 simpul berprasyarat (`diagnostik` -> `intuisi` -> `contoh terpandu` -> `prediksi aktif` -> `transfer kasus baru`) memakai `msshi learn dag "<topik>"`.
3. **Active Prediction Sebelum Jawaban:** Minta pengguna menebak atau menuliskan prediksinya lebih dulu, lalu catat kemajuan lewat `msshi learn checkpoint --dag <slug> --node <id> --prediction "..." --mastered`.

Aplikasi desktop eksternal `LearnHarness` (`amosblomqvist/learnharness`, `AGPL-3.0-only`) bersifat **opt-in terpisah** (tidak pernah di-vendor di repositori MIT MSSHI) bila pengguna menginginkan antarmuka Electron/Next.js khusus.

## Jika memakai terminal

- `msshi learn start "skripsi dari nol"` menampilkan tutor, langkah pertama, dan contoh pembuka chat tanpa memanggil model.
- `msshi learn dag "python dasar" --goal "buat skrip analisis"` membuat grafik belajar prasyarat lokal (0 MB RAM saat diam, 0 panggilan model).
- `msshi learn checkpoint --dag python-dasar --node n1_baseline_probe --prediction "..." --mastered` mencatat prediksi aktif dan membuka tahap berikutnya.
- `msshi learn status` menunjukkan profil yang sudah mengaktifkan plugin belajar, daftar DAG lokal, dan status opt-in LearnHarness.
- `msshi ossu roadmap` menampilkan jalur ilmu komputer. `msshi ossu open pemula` menampilkan rujukan untuk memulai.
