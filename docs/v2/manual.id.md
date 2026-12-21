# VAST Test Bench 2: Manual Penguji

Versi 2.1.18 ("Situs dan rencana"). Ditulis 2026-12-17, diperbarui 2026-12-21 untuk perubahan hingga 2.1.18.

Manual ini mengikuti aplikasi dari awal hingga akhir: membuka situs, menyiapkannya, membuat rencana uji, menjalankannya,
membaca hasil, dan menyerahkan laporan. Setiap langkah menjelaskan **apa fungsinya**, **apa yang Anda lakukan**, dan
**seperti apa hasil yang baik**.

Nama layar dan nama tombol ditulis **tebal**, persis seperti yang ditampilkan aplikasi berbahasa Indonesia. Pada
kemunculan pertama, label bahasa Inggrisnya diberikan dalam kurung, agar Anda tetap dapat mengikuti bila aplikasi
memakai bahasa Inggris. Rute setiap layar ditulis sebagai `code`, misalnya `#/site/plans`. Anda dapat mengetik rute
tersebut setelah alamat aplikasi untuk langsung membuka layarnya.

> **Istilah tetap dalam manual ini:** situs (site), rencana uji (test plan), sasaran (goal), mesin (machine, yaitu
> mesin klien), putaran (round), angka stabil (steady figure), sebaran (spread), pool alamat (address pool, VIP pool),
> area uji (test area), Mode lanjutan (Advanced mode), pemeriksaan lingkungan (environment check), penyetelan (tuning),
> pengaturan yang disarankan (suggested settings), laporan (report). Nama alat, protokol, dan opsi tidak diterjemahkan:
> elbencho, fio, vperfcheck, NFSv3, NFSv4, S3, nconnect, remoteports, spread_reads, spread_writes, VMS, VIP, CNode,
> DBox, QoS. Lihat [11. Glosarium](#11-glosarium).

## Daftar isi

0. [Tentang manual ini](#0-tentang-manual-ini)
1. [Sebelum memulai](#1-sebelum-memulai)
2. [Menjalankan aplikasi dan membuka situs](#2-menjalankan-aplikasi-dan-membuka-situs)
3. [Siapkan, langkah demi langkah](#3-siapkan-langkah-demi-langkah)
4. [Rencana uji](#4-rencana-uji)
5. [Menjalankan rencana](#5-menjalankan-rencana)
6. [Membaca hasil](#6-membaca-hasil)
7. [Laporan dan presentasi](#7-laporan-dan-presentasi)
8. [Membersihkan dan menyerahkan](#8-membersihkan-dan-menyerahkan)
9. [Metode: mengapa angkanya dapat dipercaya](#9-metode-mengapa-angkanya-dapat-dipercaya)
10. [Pemecahan masalah](#10-pemecahan-masalah)
11. [Glosarium](#11-glosarium)
12. [Lembar catatan](#12-lembar-catatan)
13. [Batasan yang diketahui pada 2.1.18](#13-known-limits-of-2118)

---

## 0. Tentang manual ini

**Untuk siapa.** Penguji yang menjalankan uji performa VAST pertamanya (POC) untuk pelanggan. Anda tidak perlu
menguasai elbencho atau fio. Anda cukup tahu cara masuk ke mesin Linux dengan SSH.

**Apa yang dilakukan aplikasi.** VAST Test Bench berjalan di laptop Anda. Aplikasi tersambung ke klaster VAST pelanggan
(VMS) dan ke mesin-mesin uji. Aplikasi menyiapkan area uji di klaster, menyiapkan mesin, menjalankan uji performa
standar, dan membuat laporan. Ujinya sama di setiap situs, sehingga hasilnya dapat dibandingkan dan diulang.

**Alurnya terdiri dari empat tahap:**

| Tahap | Apa yang terjadi | Layar |
|---|---|---|
| 1. Siapkan (Get ready) | Tersambung ke klaster, membuat area uji, menambahkan mesin, memeriksa jaringan dan mount | **Koneksi klaster** (Cluster connection), **Area uji** (Test area), **Mesin** (Machines), **Jaringan dan mount** (Network and mounts) |
| 2. Rencana | Membuat rencana uji dengan sasaran dari sizer pelanggan, lalu menerapkan pengaturan yang disarankan | **Rencana uji** (Test plans), **Pengaturan yang disarankan** (Suggested settings) |
| 3. Jalankan | Aplikasi memeriksa lingkungan, menjalankan vperfcheck bila Anda menginginkannya, lalu menjalankan sasaran | **Pemeriksaan lingkungan** (Environment check), **Pemeriksaan kesehatan VAST** (VAST health check), **Proses langsung** (Live run) |
| 4. Hasil | Membaca angka stabil, membuat laporan, mempresentasikannya, membersihkan | **Hasil** (Results), **Laporan** (Reports), **Bersihkan** (Clean up) |

**Apa yang berubah dari versi 1.x.**

- Versi 1 memakai tab (①, ②, Workbench). Versi 2 memakai **situs** dan **rencana uji**. Satu situs adalah satu klaster
  pelanggan. Satu situs berisi rencana uji. Satu rencana uji berisi sasaran.
- Aplikasi menyetel setiap sasaran secara otomatis dan melaporkan **angka stabil**, bukan satu putaran yang kebetulan
  bagus.
- Setiap saran disertai alasan (**Alasan**, Why) dan sumber (**Sumber**, Sources).
- Konsol dan pengaturan mentah masih tersedia. Aktifkan **Mode lanjutan** (Advanced mode) di bagian bawah menu samping.
- Layar versi 1 masih ada di `/classic`, lengkap dengan semua fiturnya. Gunakan hanya bila tidak ada rencana uji yang
  sedang berjalan.

**Apa yang berubah di 2.1.**

- **Mesin**, **Jaringan dan mount**, dan kartu pool alamat lebih mudah dipakai (lihat 3.2 sampai 3.4).
- **Pemeriksaan untuk situs ini** (Checks for this site) menjalankan pemeriksaan lingkungan dan pemeriksaan jalur
  jaringan tanpa rencana uji (lihat 3.4).
- Pemeriksaan menampilkan bilah kemajuan untuk setiap langkah dan setiap mesin.
- Layar rencana memiliki tombol **Jalankan rencana** (Run plan) di samping **Simpan** (Save), dengan satu baris yang
  menjelaskan mengapa rencana belum dapat dijalankan (lihat 4.2).
- Uji, pemeriksaan, dan konsol tetap berjalan saat Anda memuat ulang halaman atau membuka layar lain. Menu samping
  menampilkan apa yang sedang berjalan, dengan tautan untuk kembali ke sana (lihat 5.3).
- Perintah (elbencho, fio, vperfcheck, iperf3, mount) ditampilkan pada sebuah kartu, satu kelompok opsi per baris
  (lihat 5.3).
- **Log** (Logs) memiliki dua panel: daftar log di kiri, log yang Anda pilih di kanan (lihat 10).
- Sasaran fio menjalankan 3 putaran dan melaporkan angka stabil beserta sebarannya (lihat 5.4).
- Uji S3 memilih ukuran part unggahan yang diterima S3 sesuai ukuran objek uji (lihat 5.1).

---

## 1. Sebelum memulai

Sediakan waktu sekitar 1 hingga 2 jam untuk situs pertama. Siapkan hal-hal berikut:

| Yang Anda perlukan | Alasan | Cara mendapatkannya |
|---|---|---|
| VPN pelanggan, sudah tersambung | Aplikasi berkomunikasi dengan VMS dan mesin melalui VPN ini | Pelanggan |
| Alamat VMS (diawali `https://`) | Aplikasi masuk ke klaster | Pelanggan atau SE VAST |
| Token API VMS, atau nama pengguna dan kata sandi | Aplikasi membuat area uji | VMS → API tokens, atau admin klaster |
| Mesin klien: alamat, pengguna, kata sandi atau kunci | Aplikasi masuk dengan SSH untuk menjalankan uji | Pelanggan |
| `sudo` di setiap mesin | Diperlukan untuk mount dan pemasangan perangkat lunak | Pelanggan |
| Target dari sizer: GB/s dan IOPS | Setiap sasaran memerlukan target | Sizer VAST untuk proyek ini |
| Jumlah DBox dan CNode | Untuk ukuran dataset dan ekspektasi | Sizer, atau VMS |
| Python 3.10 atau lebih baru di laptop Anda | Aplikasi berjalan dengan Python | python.org |

**Perlu diketahui:**

- Gunakan mesin yang sama untuk setiap proses di satu situs. Hasil dari mesin yang berbeda tidak dapat dibandingkan.
- Lebih banyak mesin dapat memberikan beban lebih besar. Sebagai patokan, gunakan minimal satu mesin per CNode, atau
  pasang driver NFS VAST.
- Mesin uji sebaiknya tidak menjalankan apa pun selain uji selama pengujian berlangsung.

---

## 2. Menjalankan aplikasi dan membuka situs

### 2.1 Memulai dan menghentikan

| Sistem | Memulai | Menghentikan |
|---|---|---|
| Windows | Klik dua kali `run.bat` | Klik dua kali `stop.bat`, atau Ctrl+C di jendela run |
| macOS | Klik dua kali `run.command` | Klik dua kali `stop.command`, atau Ctrl+C |
| Linux | `./run.sh` | `./stop.sh`, atau Ctrl+C |

Start pertama memerlukan 1 hingga 2 menit karena aplikasi memasang apa yang dibutuhkannya. Start berikutnya hanya
beberapa detik.

Aplikasi terbuka di browser Anda di **http://127.0.0.1:8080**. Aplikasi hanya mendengarkan di laptop Anda. Tidak ada
orang lain yang dapat menjangkaunya.

Nomor versi ada di bagian atas menu kiri (misalnya **2.1.18**). Sebutkan nomor ini saat Anda melaporkan masalah.

### 2.2 Layar Semua situs (All sites) (`#/`)

**Apa fungsinya.** Menampilkan daftar situs Anda. Satu situs adalah satu klaster pelanggan. Semua hal tentang situs
disimpan dalam satu folder di laptop Anda: pengaturan, catatan area uji, mesin, rencana uji, hasil, laporan, dan log.

**Apa yang Anda lakukan.**

- Untuk memulai situs baru, klik **+ Situs baru** (+ New site).
- Untuk membuka situs yang dikirim rekan kerja, klik **Impor situs** (Import site) lalu pilih file `.zip`. Impor tidak
  pernah menimpa situs yang ada.
- Untuk membuka situs yang sudah Anda miliki, klik **Buka situs** (Go to site) pada kartunya.
- Baru dalam uji performa? Baca kotak **Baru dalam uji performa?** (New to performance testing?) di sebelah kanan.

### 2.3 Membuat situs (`#/new-site`)

1. **1 · Tentang situs** (1 · About the site): ketik **Nama situs** (Site name) (2 hingga 64 karakter: huruf, angka,
   spasi, titik, tanda hubung, atau garis bawah). Tambahkan **Deskripsi** (Description), misalnya nama pelanggan,
   lokasi, dan nama Anda.
2. **2 · Mulai dari** (2 · Start from): pilih salah satu.
   - **Penyiapan standar** (Standard setup): default yang aman. Gunakan ini bila Anda ragu.
   - **Templat** (Template): konfigurasi siap pakai dari folder templat.
   - **Salin situs lain** (Copy another site): memakai ulang klaster, mesin, dan pengaturan situs lain. Area uji dan
     hasilnya tidak disalin.
3. Klik **Buat situs dan siapkan** (Create site and get it ready).

**Seperti apa hasil yang baik.** Layar **Ikhtisar** (Overview) situs baru terbuka dan menampilkan **Siapkan: 0 dari 4
selesai** (Get ready: 0 of 4 done).

### 2.4 Mengekspor dan mengimpor situs

- **Ekspor** (Export): pada kartu situs, atau **Ikhtisar › Ekspor situs** (Overview › Export site). Pilih **Hanya
  pengaturan** (Settings only) atau **Semuanya, beserta hasil dan log** (Everything, with results and logs). Biarkan
  **Sertakan juga kata sandi dan kunci S3 yang tersimpan** (Also include saved passwords and S3 keys) mati, kecuali
  Anda mengirim file itu ke diri sendiri.
- **Impor** (Import): **Semua situs › Impor situs**. Jika namanya sudah dipakai, situs akan diganti namanya. Kata sandi
  tersimpan tidak diimpor kecuali ada di dalam `.zip`. Masukkan lagi kata sandi mesin di layar **Mesin**.

Ekspor situs beserta hasilnya sebelum Anda membersihkannya (lihat [bagian 8](#8-membersihkan-dan-menyerahkan)).

---

## 3. Siapkan, langkah demi langkah

Menu samping menampilkan empat langkah di bawah **Siapkan** (Get ready). Setiap layar diakhiri tombol **Berikutnya:**
(Next:) menuju langkah berikutnya. Layar **Ikhtisar** menampilkan berapa langkah yang sudah selesai dan menyarankan
langkah berikutnya.

### 3.1 Tersambung ke VMS (`#/site/cluster`)

**Apa fungsinya.** Menyimpan cara aplikasi masuk ke klaster, lalu mengujinya. Pengujian ini tidak mengubah apa pun di
klaster.

**Apa yang Anda lakukan.**

1. **Alamat manajemen** (Management address): alamat VMS, diawali `https://`.
2. **Masuk dengan** (Sign in with): **Token API** (API token) (disarankan), atau **Nama pengguna** (User name) dan
   **Kata sandi** (Password). Anda dapat mengetik `${env:VMS_API_TOKEN}` untuk membaca token dari variabel, sehingga
   token tidak tersimpan di file.
3. Buka **Lanjutan: path API, batas waktu, sertifikat** (Advanced: API path, timeout, certificate) hanya bila perlu:
   - **Path API** (API path): VMS 5.5 memakai `/api/v8`.
   - **Periksa sertifikat** (Check the certificate): matikan untuk sertifikat self-signed.
4. Klik **Uji koneksi** (Test connection), lalu **Simpan dan buka area uji** (Save and go to test area).

**Seperti apa hasil yang baik.** Status menunjukkan **Tersambung** (Connected), beserta nama klaster, versi perangkat
lunak, dan kondisinya.

**Jika gagal:**

| Pesan | Apa yang dilakukan |
|---|---|
| Token sudah kedaluwarsa atau salah | Minta token API baru kepada admin klaster |
| Tidak dapat tersambung | Periksa alamatnya dan pastikan VPN aktif |
| Kesalahan sertifikat | Matikan **Periksa sertifikat** |

### 3.2 Area uji: tenant, alamat, batas kapasitas dan kecepatan (`#/site/test-area`)

**Apa fungsinya.** Membuat ruang terpisah di klaster khusus untuk pengujian: tenant, login, pool alamat (VIP pool),
batas kapasitas, batas kecepatan, aturan akses, folder (view), dan bucket sendiri. Bagian lain klaster tidak disentuh.
Ada satu area uji per situs.

**Apa yang Anda lakukan.**

1. Klik **Periksa nama masih tersedia** (Check names are free). Jika sebuah nama sudah dipakai, ubah nama area uji,
   atau klik **Ubah nama** (Edit names).
2. Pilih alamat di **Pilih pool alamat (VIP pool)** (Choose the address pool (VIP pool)):
   - Ketik **Jaringan (tiga bagian pertama alamat)** (Network (first three parts of the address)), misalnya `192.0.2`.
   - Klik **Tampilkan peta alamat** (Show the address map). Alamat yang tersedia berwarna hijau.
   - Klik alamat pertama rentang, lalu alamat terakhir. **Alamat awal** (Start address) dan **Alamat akhir** (End
     address) terisi sendiri. Atau klik **Pilih blok yang tersedia** (Pick a free block) agar aplikasi yang memilih.
   - Klik **Pakai rentang ini** (Use this range) di bawah peta.

   Gunakan minimal 5 alamat. Patokan praktis: minimal satu alamat per mesin, ditambah satu.

   **Jaringan di luar rentang yang diizinkan.** Peta tetap terbuka, dan setiap alamat tampil sebagai **Tidak
   diizinkan** (Not allowed). Klik **Izinkan jaringan ini** (Allow this network) untuk menambahkan jaringan itu (.1
   sampai .254) ke **Pengaturan situs › Area uji › Rentang yang boleh dipakai pool** (Site settings › Test area ›
   Ranges the pool may use). Gunakan hanya jika alamat-alamat ini bebas dipakai untuk pengujian. Pengaturan lama
   disimpan sebagai cadangan.
3. Klik **Siapkan area uji** (Set up test area), lalu **Siapkan** (Set up). Aplikasi menjalankan setiap langkah
   secara berurutan. Jika sebuah nama sudah dipakai, langkah itu berhenti dan memberi tahu Anda.
4. Di bawah **Batas kapasitas dan kecepatan** (Space and speed limits), klik **Lepaskan untuk pengujian** (Lift for
   testing) di samping **Batas kecepatan** (Speed limits).

   Atau, sebelum **Siapkan area uji** (Set up test area), isi **Batas kecepatan baca** (Read speed limit) dan **Batas kecepatan tulis** (Write speed limit) dengan 0 di **Ubah nama** (Edit names). Dengan begitu tidak ada batas kecepatan yang dibuat, jadi tidak ada yang perlu dilepas atau dipasang kembali.

**Mengapa batas kecepatan harus dilepas.** Batas kecepatan QoS (Quality of Service, pembatasan kinerja) membatasi
setiap hasil. Kebijakan QoS juga dapat mengizinkan "burst" singkat di atas batas. Akibatnya, uji yang singkat mengukur
burst tersebut, bukan kecepatan yang stabil. Lepaskan batas untuk pengujian. Aplikasi menyimpan nilainya. Klik
**Kembalikan batas** (Put limits back) setelah Anda selesai.

**Seperti apa hasil yang baik.** **Semua N langkah penyiapan sudah selesai.** (All N setup steps are done.) Detailnya
menampilkan tenant, alamat, folder, ekspor NFS, contoh mount, alamat S3, dan bucket. **Batas kecepatan** menunjukkan
**Mati: tanpa batas kecepatan pada folder** (Off: no speed limit on the folder).

- **Tampilkan login** (Show logins) menampilkan kata sandi admin dan kunci S3 area uji. Jaga kerahasiaannya.
- **Contoh mount** (Mount examples) menampilkan perintah mount untuk setiap versi NFS yang aktif, lewat TCP dan lewat
  RDMA, masing-masing dengan **Salin** (Copy). Gunakan untuk me-mount satu mesin secara manual.
- **Login S3** (S3 sign-in) menampilkan alamat S3, bucket, dan access key. Secret key disembunyikan; **Tampilkan**
  (Show) menampilkannya selama 30 detik.
- **Ekspor catatan penyiapan** (Export setup record) menyimpan catatan tentang apa yang telah dibuat.
- Sasaran NFSv4 memerlukan NFS4 diaktifkan untuk folder: **Ubah nama › Protokol** (Edit names › Protocols) sebelum
  penyiapan.

### 3.3 Mesin (`#/site/machines`)

**Apa fungsinya.** Menyimpan daftar mesin uji. Aplikasi tersambung ke mesin-mesin itu dengan SSH, memeriksa perangkat
lunaknya, dan memasang yang kurang.

**Apa yang Anda lakukan.**

1. Klik **+ Tambah mesin** (+ Add machine). Masukkan nama, alamat, dan cara masuknya di jendela pop-up. Ulangi untuk
   setiap mesin. Setiap baris memiliki **Ubah** (Edit), **Sambungkan** (Connect) atau **Putuskan** (Disconnect), dan
   **Hapus** (Delete).
2. Klik **Sambungkan semua** (Connect all).
3. Lihat kartu **Paket yang tidak ada** (Missing packages). Kartu ini menampilkan **Belum diperiksa** (Not checked
   yet) sampai pemeriksaan dijalankan. Klik **Periksa semua** (Check all) untuk menyambungkan mesin yang belum
   tersambung dan memeriksa semua mesin sekaligus. Lalu klik **Pasang** (Install) untuk satu mesin, atau **Instal
   semua** (Install all): aplikasi mencantumkan apa yang dipasang di mesin mana dan bertanya dulu sebelum memasang.
   Setiap mesin menampilkan kemajuannya (menunggu, berjalan, selesai, atau gagal). Ini memasang elbencho, fio, iperf3,
   dan alat lainnya. Tidak ada yang dipasang tanpa permintaan Anda.
4. Kolom **Driver NFS VAST** (VAST NFS driver) menunjukkan apakah driver sudah terpasang. Driver baru hanya dimuat
   setelah mesin dinyalakan ulang. Lepas mount VAST sebelum Anda menghapus atau memasangnya ulang.
5. Klik **Buka konsol** (Open consoles) (Mode lanjutan) jika Anda ingin memantau mesin.

**Koordinator.** Mesin pertama dalam daftar adalah koordinator. Selama proses, koordinator mengirim perintah ke mesin
lain dan menjumlahkan hasilnya. Koordinator juga ikut membangkitkan beban.

**Satu mesin = satu host.** Jangan menambahkan mesin yang sama dua kali dengan dua nama. Dua entri untuk satu host
menggandakan beban pada satu mesin dan membuat hasilnya salah. Pemeriksaan lingkungan memberi peringatan tentang
duplikat.

**Seperti apa hasil yang baik.** **N mesin · semua siap** (N machines · all ready). Setiap mesin menampilkan ukurannya
(core, GB), kartu jaringannya, dan **siap** (ready).

Jika sebuah mesin tidak dapat tersambung, klik **Detail › Uji proses masuk langkah demi langkah** (Details › Test
sign-in step by step) untuk melihat penyebabnya.

### 3.4 Jaringan dan mount (`#/site/network`)

**Apa fungsinya.** Memeriksa jalur dari setiap mesin ke klaster. Lalu me-mount folder uji di setiap mesin. Layar ini
menampilkan pengaturan mount dan menyarankan pengaturan yang lebih baik.

**Apa yang Anda lakukan.**

1. Di bawah **Pemeriksaan untuk situs ini** (Checks for this site), klik **Jalankan semua pemeriksaan** (Run all
   checks). Tidak perlu rencana uji. Pemeriksaan hanya membaca; tidak ada yang diubah di mesin atau di klaster:
   - **Pemeriksaan lingkungan** (Environment check): kartu jaringan, MTU, perangkat lunak setiap mesin, dan apakah mesin
     dapat menjangkau pool alamat.
   - **Jalur jaringan** (Network path): paket terbesar yang sampai ke klaster (path MTU, dengan tracepath) dan
     kecepatan antar mesin (iperf3, masing-masing 5 detik).

   Bilah kemajuan menampilkan setiap langkah dan setiap mesin selama pemeriksaan berjalan. Sarannya disimpan untuk
   rencana baru.
2. Lihat **Pengaturan mount** (Mount settings) dan **Saran** (Suggestions). Klik **Pakai ini** (Use this) pada sebuah
   saran, lalu **Simpan pengaturan mount** (Save mount settings). Hanya protokol yang aktif untuk area uji yang
   ditampilkan.
3. Untuk setiap versi NFS, pilih **Transport**: **TCP**, atau **RDMA** dengan port-nya (default 20049). RDMA adalah
   transport, bukan protokol, dan memerlukan kartu RDMA serta driver NFS VAST; pemeriksaan menampilkan **RDMA siap**
   (RDMA ready) per mesin. Dapatkan hasil TCP terlebih dahulu, lalu bandingkan.
4. Klik **Mount** untuk NFSv3 (dan NFSv4 jika Anda mengujinya). Lalu klik **Periksa** (Check).

Pengaturan mount dalam bahasa sederhana:

| Pengaturan | Dalam bahasa sederhana | Awal yang baik |
|---|---|---|
| NFSv3 / NFSv4 | Dua versi protokol NFS. VAST melaporkan NFSv3 lebih cepat. | NFSv3, kecuali pelanggan memerlukan NFSv4 |
| S3 | Akses objek melalui HTTP. Tidak ada yang perlu di-mount. | |
| **Jalur per mesin (nconnect)** (Paths per machine (nconnect)) | Berapa banyak koneksi TCP yang dipakai satu mount. Satu koneksi membawa sekitar 2,5 GB/s, jadi kartu jaringan yang cepat memerlukan beberapa koneksi. | 8 per kartu 100 Gb. Klien Linux mengizinkan paling banyak 16; driver NFS VAST mengizinkan hingga 64. |
| Multipath (**remoteports**, **Pakai semua VIP** (Use all VIPs)) | Dengan driver NFS VAST, satu mount memakai setiap alamat dalam pool, sehingga setiap CNode ikut bekerja. Tanpa driver, satu mount hanya berkomunikasi dengan satu CNode. | Aktif, bila setiap mesin memiliki driver NFS VAST |
| Setiap port data (**localports**) | Dengan driver NFS VAST, mount mengirim koneksinya lewat setiap port data mesin yang didaftarkan. Tanpa itu, mesin hanya memakai satu port, sehingga mesin dengan dua port 200 Gb berhenti di kecepatan satu port (sekitar 22 GB/s). Port data tiap mesin ditemukan tepat sebelum mount (ip -br addr, ibdev2netdev, ip route get) dan ditampilkan di konsolnya; log run menampilkan perintah mount akhir tiap mesin; agar port tetap, pakai Jaringan dan mount › Port data: **Temukan port data** (Find data ports) mengisi kotak tiap mesin dan **Simpan port data** (Save data ports) menyimpannya (**Terapkan port lokal** (Apply local ports) melakukan keduanya dalam satu klik), dan nilai yang disimpan yang dipakai (kosongkan kotak lalu simpan untuk kembali menemukannya di setiap mount). Mesin juga memerlukan pengaturan ARP untuk beberapa port (TCP maupun RDMA): **Atur ARP** (Set ARP) di Port data menampilkan perintah sysctl yang persis dan menjalankannya setelah Anda mengonfirmasi, dan **Hapus ARP** (Remove ARP) mengembalikan nilai lama. Dengan TCP, mesin juga memerlukan routing berbasis sumber. Pada RDMA, yang dicantumkan adalah nama antarmuka tiap mesin (mis. ens3f0np0~ens3f1np1, kartu dengan port RDMA Up); nconnect minimal 16 per port. | Aktif, bila setiap mesin memiliki dua port data atau lebih dan driver NFS VAST |
| **spread_reads, spread_writes** | Memungkinkan baca dan tulis pada satu file memakai semua koneksi. Hanya untuk NFSv3. | Aktif untuk NFSv3 dengan driver |
| **Read-ahead (KB)** | Seberapa banyak mesin membaca lebih awal untuk file besar. Hanya baca ber-buffer yang memakainya. | 4096 atau lebih; aplikasi memakai 16384 |

**Seperti apa hasil yang baik.** **Ter-mount di N dari N** (Mounted on N of N). Pemeriksaan menampilkan jalur per mesin
dan **disebar ke setiap alamat uji** (spread over every test address). Klik **Selesai: buka rencana uji** (Done: go to
test plans).

---

## 4. Rencana uji

### 4.1 Apa itu rencana uji

**Rencana uji** (test plan) adalah sekumpulan sasaran yang penting bagi pelanggan. Rencana uji juga menentukan:

- **alat uji** (test tool): elbencho atau fio;
- **mesin** yang membangkitkan beban (mesin pertama yang dicentang adalah koordinator);
- **pemeriksaan** sebelum sasaran: pemeriksaan lingkungan, dan vperfcheck bila Anda menginginkannya.

**Sasaran** (goal) adalah satu hal yang diukur, dengan sebuah target. Sasaran memiliki empat bagian:

| Bagian | Contoh |
|---|---|
| Protokol | NFSv3, NFSv4, atau S3 |
| Apa yang diukur (area) | throughput baca, throughput tulis, IOPS baca, IOPS tulis |
| Target (minimal) | 20 GB/s |
| Menit | 12 |

Hanya satu rencana uji yang berjalan pada satu waktu.

### 4.2 Membuat rencana baru (`#/site/plans/new`)

1. Buka **Rencana uji** dan klik **Rencana baru** (New plan).
2. **1 · Mulai dari** (1 · Start from): pilih rencana siap pakai, atau **Rencana kosong** (Empty plan).

   | Rencana siap pakai | Sasaran |
   |---|---|
   | Throughput baseline | Throughput tulis dan baca NFSv3 |
   | Small random I/O (IOPS) | Tulis dan baca acak 4 KiB NFSv3 |
   | Full acceptance test | Throughput dan IOPS NFSv3, lalu throughput S3 |
   | NFSv3 against NFSv4 | Sasaran baca dan tulis yang sama pada kedua versi NFS |

3. **2 · Nama, alat, dan mesin** (2 · Name, tool and machines): ketik **Nama rencana** (Plan name), pilih **Alat uji**
   (Test tool), centang **Mesin**. Biarkan **Pemeriksaan lingkungan** tetap dicentang. Centang **Pemeriksaan kesehatan
   VAST (vperfcheck)** (VAST health check (vperfcheck)) untuk rencana pertama di sebuah situs.
4. **3 · Sasaran** (3 · Goals): masukkan target untuk setiap sasaran. Atur menitnya (lihat 4.4).
5. Klik **Buat rencana** (Create plan).

**Asal target.** Gunakan angka dari sizer pelanggan. Jika situs memiliki angka yang diharapkan (diatur di layar
**Laporan** di bawah **Angka yang diharapkan** (Expected figures)), target throughput diisi dari angka tersebut.
Rencana tanpa target ditolak dengan pesan yang jelas.

Anda juga dapat memulai dari **Templat rencana** (Plan templates) (`#/templates`) di menu samping Semua situs. Klik
**Pakai di situs ini** (Use in this site).

**Menjalankan rencana dari layar rencana.** Bilah di bagian bawah menampilkan **Perkiraan total waktu** (Estimated
total time), **Pengaturan yang disarankan** (Suggested settings), **Simpan** (Save), dan **Jalankan rencana** (Run plan).
**Jalankan rencana** menyimpan perubahan Anda terlebih dahulu, lalu memulai proses dan membuka proses langsung. Bila
rencana belum dapat dijalankan, tombolnya berwarna abu-abu dan satu baris di bawahnya menjelaskan alasannya, dengan
tautan bila membantu. Contohnya:

- **Centang minimal satu mesin di bawah Mesin.** (Tick at least one machine under Machines.)
- **Pemeriksaan lingkungan terakhir menemukan masalah.** (The last environment check found problems.) Perbaiki, atau
  centang **Pemeriksaan lingkungan** agar rencana memeriksa terlebih dahulu.
- Rencana lain atau sebuah pemeriksaan sedang berjalan di situs ini. Hanya satu uji yang berjalan pada satu waktu.

Selama rencana berjalan, tombol bertuliskan **Berjalan…** (Running…) dan membuka proses langsung.

### 4.3 elbencho atau fio

| | elbencho (disarankan) | fio |
|---|---|---|
| Cara berjalan | Semua mesin berjalan sebagai satu uji, dari koordinator | Setiap mesin menjalankan job fio yang tetap secara bersamaan; hasilnya dijumlahkan |
| Penyetelan | Menyetel dirinya sendiri putaran demi putaran: thread, kedalaman antrean, ukuran blok | Tanpa penyetelan: pengaturan tetap per sasaran |
| Angka stabil dan sebaran | Ya | Ya: 3 putaran berwaktu |
| NFSv3, NFSv4 | Ya | Ya |
| S3 | Ya | Tidak |
| Latensi | Ya: rata-rata dan p50 hingga p99.9 per putaran dan per sasaran (sejak 2.1.15) | Ya: rata-rata |
| Dalam laporan | Ya | Ya (angka dari proses berwaktu) |

Pilih elbencho kecuali pelanggan meminta fio. Sasaran S3 selalu memerlukan elbencho.

### 4.4 Waktu sasaran: berapa putaran yang didapat dari menitnya

Penyetel bekerja dalam **putaran** (round). Satu putaran menjalankan satu pengaturan selama **Durasi putaran (detik)**
(Round length (seconds)), default 60 dtk. Menit sebuah sasaran dibagi durasi putaran kurang lebih sama dengan jumlah
putaran yang didapatnya.

Sasaran throughput memerlukan sekitar 10 hingga 12 putaran: satu baseline, 1 hingga 3 langkah thread, 1 hingga 3
langkah kedalaman antrean, 3 ukuran blok, 1 putaran ber-buffer, dan minimal 2 putaran dengan pengaturan terbaik untuk
angka stabil.

Di tabel Putaran (Proses langsung, dan halaman hasil tiap sasaran), putaran baseline disorot dengan warna kuning
kecokelatan (amber). Tanda biru **spread_reads + spread_writes** menunjukkan putaran yang mount NFS-nya memakai opsi
itu, dan tanda **perbandingan** (comparison) menunjukkan putaran dari perbandingan dengan / tanpa spread_reads dan
spread_writes.

Sejak 2.1.17, penyetel memeriksa apakah putaran dengan pengaturan yang dipertahankan saling sesuai. Bila selisihnya
lebih dari 10 %, penyetel menjalankan hingga 2 putaran lagi dengan pengaturan yang sama. Dengan 4 putaran atau lebih,
putaran yang berjarak lebih dari 20 % dari nilai tengah putaran lainnya tidak dihitung dalam angka stabil dan ditandai
**pencilan** (outlier). Sasaran yang putarannya masih bervariasi lebih dari 10 % menampilkan **tercapai, tidak
konsisten** (met, not consistent). Setiap putaran juga menampilkan lalu lintas port data tiap mesin di bawah Dibatasi
oleh, diukur di mesin; port yang hampir tidak membawa lalu lintas ditampilkan merah dan disebut di log.

Sebelum baca yang menyusul tulis, run menunggu klaster tenang: minimal 30 dtk per TB yang ditulis (klaster memindahkan
tulisan baru ke flash di latar belakang), lalu sampai VMS menunjukkan klaster hampir menganggur, paling lama selama
**Waktu tunggu terlama agar klaster tenang sebelum baca** (Longest wait for the cluster to settle before reads) milik
rencana (default 600 dtk, di bawah **Pengaturan lain** (More settings)). Proses langsung menampilkan waktu tunggu itu
dan angka klaster saat ini. **File dalam dataset** (Files in the dataset) di kartu Pengaturan elbencho mengatur berapa
banyak file yang dipakai dataset Otomatis (0 = otomatis).

**Waktu minimum yang disarankan per sasaran:**

| Sasaran | Menit |
|---|---|
| Throughput (baca atau tulis) | 12 |
| IOPS (baca atau tulis) | 8 |

Rencana siap pakai dimulai dengan 8 hingga 10 menit. Naikkan sasaran throughput menjadi 12 untuk hasil yang akan Anda
laporkan. Pertahankan durasi putaran 60 dtk atau lebih.

#### Pengaturan elbencho: Otomatis atau Manual

Kartu **Pengaturan elbencho** ada di bawah **Target**. **Otomatis** (bawaan) membiarkan aplikasi memilih thread,
kedalaman antrean, dan ukuran blok untuk tiap target lalu menyetelnya; kolomnya abu-abu dan menampilkan pilihan run
terakhir. **Manual** menjalankan setiap target dengan nilai Anda apa adanya, tanpa penyetelan: **--iodepth**,
**--size** (GiB per file), **-b** (ukuran blok), **--threads** (per mesin: 256 di 2 mesin = 512 thread),
**--direct**, **--rand**, jumlah dan nama file (file1, file2 …), dan **--blockvarpct** (100 = data acak baru di setiap
blok, agar kompresi dan deduplikasi tidak memperkecil tulisan). Kartu menampilkan total data (100 file × 40 GiB =
3,91 TiB), memeriksanya terhadap batas kapasitas, dan menampilkan perintah tulis dan baca akhir.

Dalam mode Otomatis pun, setiap tulis memakai `--blockvarpct 100`, dan log run menampilkan perintah mount tiap mesin (dengan `localports=` bila aktif).

**Bandingkan dengan dan tanpa spread_reads dan spread_writes** (NFSv3, perlu driver VAST NFS): setelah target NFSv3,
aplikasi me-mount ulang dengan pengaturan sebaliknya dan menjalankan pengaturan terbaik tiap target 3 kali lagi. Hasil
target menampilkan kedua angka berdampingan. Pengaturan yang lebih cepat (rata-rata minimal 3 %) disimpan di rencana
dan dipakai mulai run berikutnya; Anda juga bisa mengaturnya sendiri di kartu yang sama.

### 4.5 Pengaturan yang disarankan (`#/site/plan/<id>/suggest`)

**Apa fungsinya.** Mengubah praktik terbaik pengujian VAST menjadi saran untuk rencana ini. Layar ini memakai temuan
pemeriksaan lingkungan terakhir: jumlah core, memori, kartu jaringan, dan driver NFS pada mesin.

**Apa yang Anda lakukan.**

1. Pada rencana, klik **Sarankan pengaturan** (Suggest settings). Jika muncul **Belum ada pemeriksaan lingkungan** (No
   environment check yet), klik **Jalankan pemeriksaan lingkungan** terlebih dahulu. Lalu klik **Cari lagi** (Find
   again).
2. Baca setiap saran:
   - **Alasan** (Why): alasannya dalam satu atau dua kalimat.
   - **Sekarang** (Now) dan **Disarankan** (Suggested): nilai saat ini dan nilai yang disarankan.
   - **Sumber** (Sources): halaman VAST atau dokumen alat yang menjadi rujukannya.
   - **belum diverifikasi** (unverified): kami belum dapat memastikannya dari sumber primer. Gunakan penilaian Anda.
3. Klik **Terapkan** (Apply) pada satu saran, atau **Terapkan semua perubahan (N)** (Apply all changes (N)).
   Perubahan disimpan di rencana.
4. Jika aplikasi menampilkan **Beberapa target melebihi kemampuan penyiapan ini** (Some targets are above what this
   setup can reach), baca batasnya. Lalu:
   - klik **Pakai sasaran yang realistis** (Use realistic goals) untuk menurunkan target ke angka yang dapat dicapai
     penyiapan ini; atau
   - tambahkan mesin untuk menunjukkan kemampuan klaster.

**Seperti apa hasil yang baik.** Yang tersisa hanya item **ok** dan **info**, atau Anda tahu mengapa sebuah item
**ubah** (change) tidak berlaku.

Alasan dan sumbernya dijelaskan di [docs/v2/vast-testing-best-practices.md](vast-testing-best-practices.md).

---

## 5. Menjalankan rencana

Buka rencana dan klik **Jalankan rencana** (Run plan). Anda juga dapat menjalankan satu sasaran saja: **Jalankan satu
sasaran saja** (Run one goal only). Aplikasi bertanya terlebih dahulu. Data uji ditulis ke klaster dan dihapus
setelahnya. Mesin dikembalikan seperti semula.

### 5.1 Pemeriksaan lingkungan (`#/site/preflight`)

**Apa fungsinya.** Ini adalah langkah pertama setiap rencana. Pemeriksaan ini melihat mesin, jaringan, mount,
kapasitas, dan klaster, agar angkanya adil dan proses dapat diulang. Hanya membaca. Tidak ada yang diubah.

**Hasilnya memiliki tiga tingkat:**

| Tingkat | Arti | Apa yang Anda lakukan |
|---|---|---|
| **Lolos** (Passed) | Semua baik | Tidak ada |
| **Perlu dilihat** (Worth a look) | Rencana dapat berjalan, tetapi hasilnya mungkin lebih rendah dari seharusnya | Baca; perbaiki jika bisa |
| **Menghambat** (Blocking) | Rencana tidak akan dimulai | Perbaiki, lalu klik **Periksa lagi** (Check again) |

**Penghambat yang umum dan cara memperbaikinya:**

| Penghambat | Perbaikan |
|---|---|
| Sebuah mesin tidak tersambung | **Mesin › Sambungkan semua** |
| Sebuah alat tidak ada (elbencho, fio) | **Mesin › Paket yang tidak ada › Pasang semua yang tidak ada** |
| Titik mount sedang dipakai atau tidak kosong | **Jaringan dan mount › Lepas mount** (Unmount), atau pilih titik mount lain di **Pengaturan lain** (More settings) pada rencana |
| nconnect di atas 16 tanpa driver NFS VAST | Turunkan **Jalur per mesin (nconnect)** menjadi 16, atau pasang driver |
| Dua mesin adalah host yang sama | Hapus duplikatnya di **Mesin** |
| Area uji tidak ada di klaster (kesalahan "View 404") | Siapkan lagi area uji di **Area uji** |
| Batas kecepatan (QoS) pada folder | **Area uji › Batas kecepatan › Lepaskan untuk pengujian** |

Pemeriksaan ini juga menampilkan:

- **Pengaturan mount untuk mesin-mesin ini** (Mount settings for these machines): klik **Pakai ini di rencana** (Use
  these in the plan) untuk menyimpannya.
- **Sasaran dibandingkan kemampuan perangkat keras** (Goals against what the hardware allows): angka realistis untuk
  setiap sasaran dan apa yang membatasinya. Klik **Pakai sasaran yang realistis** untuk menurunkan target.
- **Apa yang akan dilakukan uji** (What the test will do) dan **Setelah rencana** (After the plan): apa yang ditulis
  dan apa yang dikembalikan.
- **Ukuran part unggahan S3** (S3 upload part size) (rencana S3): ukuran objek uji dan ukuran part yang dipakai saat
  menulis S3. S3 mengizinkan paling banyak 10.000 part per objek, jadi objek besar memerlukan part yang besar; aplikasi
  memilih ukurannya untuk Anda.

Anda juga dapat menjalankan pemeriksaan lingkungan tanpa rencana: **Jaringan dan mount › Pemeriksaan untuk situs ini**.

### 5.2 vperfcheck: pemeriksaan kesehatan VAST (`#/site/vperfcheck`)

**Apa fungsinya.** vperfcheck adalah alat uji milik VAST. Alat ini menjalankan profil standar (throughput file besar,
I/O acak kecil, latensi) dari koordinator terhadap semua mesin. Hasilnya menunjukkan kemampuan klaster dari
mesin-mesin ini. Dengan begitu, angka elbencho atau fio yang rendah dapat dibedakan dari masalah klaster.

**Kapan menjalankannya.** Sekali per situs, sebelum rencana pertama, dan lagi setelah Anda menambah mesin. Centang
**Pemeriksaan kesehatan VAST (vperfcheck)** di rencana, atau buka layarnya dari **Rencana uji › Pemeriksaan kesehatan
VAST**.

**Apa yang Anda lakukan.**

1. Buka dulu konsol mesin-mesin. vperfcheck berjalan melalui konsol tersebut.
2. Di bawah **Siapkan vperfcheck** (Set up vperfcheck), klik **Pasang atau perbarui** (Install or update).
3. **Koordinator dapat masuk ke mesin lain** (The coordinator can sign in to the others): klik **Siapkan**, lalu
   **Uji** (Test). Ini membuat kepercayaan SSH dari koordinator ke mesin lain dengan kuncinya sendiri. Tidak ada hal
   lain yang diubah.
4. Klik **Pemeriksaan awal** (Pre-check). Langkah ini memberi tahu apa yang masih diperlukan.
5. **Dataset**: gunakan **Siapkan otomatis** (Prepare automatically) di awal, dan setelah menambah mesin.
6. Klik **Jalankan vperfcheck** (Run vperfcheck). Konsol koordinator menampilkan setiap langkah.
7. **Paket hasil untuk dukungan VAST** (Results package for VAST support) mengunduh `.tar.gz` bila tim dukungan VAST
   memintanya.

Langkah penyiapan, **Pemeriksaan awal**, dan prosesnya tetap berjalan di aplikasi meskipun Anda memuat ulang halaman
atau membuka layar lain. Kembali ke layar ini untuk melihat setiap langkah sejauh ini.

### 5.3 Proses langsung (`#/site/run`)

**Apa fungsinya.** Menampilkan proses saat sedang berlangsung. Anda dapat menutup halaman, memuat ulang, atau membuka
layar lain; proses tetap berjalan. Saat Anda kembali, proses langsung menampilkan semuanya sejauh ini: grafik, sasaran
dan putaran, waktu, serta log. Menu samping menampilkan apa yang sedang berjalan di setiap layar, dengan tautan untuk
kembali ke sana. Konsol juga tetap terbuka, dan tersambung lagi dengan isi yang ditampilkan sebelumnya.

**Yang Anda lihat:**

- **Kemajuan** (Progress): daftar langkah. Pemeriksaan dulu, lalu setiap sasaran.
- **Sekarang** (Now): sasaran yang sedang berjalan.
- **Putaran terakhir** (Last round): angka putaran terakhir, dan seberapa jauh dari sasaran (**N% dari sasaran**, N %
  of the goal).
- **Stabil sejauh ini** (Steady so far): nilai tengah putaran dengan pengaturan terbaik. Sampai ada dua putaran dengan
  pengaturan yang sama, yang ditampilkan adalah putaran terbaik sejauh ini.
- **Mesin saat ini** (Machines now): apa yang dikirim mesin dan apa yang dilihat klaster.
- **Kecepatan dari waktu ke waktu** (Speed over time): grafik mesin dan klaster, dengan tanda untuk setiap putaran.
- **Putaran** (Rounds): tabel dengan satu baris per putaran: protokol, area, thread, kedalaman antrean, ukuran blok,
  hasil, latensi rata-rata, p99, dan **vs sasaran** (vs goal). Di bawah **Dibatasi oleh** (Limited by), lalu lintas
  port data tiap mesin pada putaran itu (merah: port yang hampir tidak membawa lalu lintas). Tanda: **baseline**
  (pengukuran pertama sasaran, disorot kuning kecokelatan), **spread_reads + spread_writes** (mount NFS memakai opsi
  itu), **perbandingan** (comparison; satu putaran dari perbandingan dengan / tanpa spread_reads dan spread_writes),
  dan **pencilan** (outlier; tidak dihitung dalam angka stabil). Keterangan tanda ada di bawah tabel.
- **Mengapa penyetel melakukan hal itu** (Why the tuner did what it did): satu baris per langkah, beserta alasannya.
- **Perintah** (Commands): setiap perintah (elbencho, fio, vperfcheck, iperf3, mount) ada di sebuah kartu, satu
  kelompok opsi per baris, dengan pengaturan utama dalam bahasa sederhana (misalnya "16 thread per mesin").
  **Tampilkan dalam satu baris** (Show as one line) menampilkannya seperti diketik; **Salin perintah** (Copy the
  command) selalu menyalin perintah satu baris. **Tampilkan semua dalam satu baris** (Show all as one line) dan
  **Tampilkan semua per baris** (Show all as multiline) mengubah semua kartu sekaligus; pilihannya disimpan.
- **Log lengkap** (Full log): setiap baris run beserta waktunya. **Salin** (Copy) menyalin seluruh log ke clipboard;
  **Ekspor ke .txt** (Export to .txt) menyimpannya sebagai `vast-test-bench-log-<site>-<plan>-<run id>.txt`.

**Waktu tunggu sebelum baca.** Sebelum baca yang menyusul tulis, run menunggu klaster tenang (lihat 4.4). **Waktu**
(Time) menampilkan **menunggu klaster tenang sebelum baca** (waiting for the cluster to settle before reads), beserta
angka klaster saat ini dari VMS. Log mencatat berapa lama run menunggu dan apa yang dilihatnya.

**Baris Alasan.** Penyetel mengubah satu pengaturan pada satu waktu dan hanya mempertahankannya jika membantu. Setiap
baris menjelaskan apa yang dicoba dan apa hasilnya:

| Yang dicoba | Dalam bahasa sederhana |
|---|---|
| Thread | Lebih banyak pekerja paralel di setiap mesin. Konkurensi yang rendah adalah penyebab paling umum hasil yang buruk. |
| Kedalaman antrean | Lebih banyak permintaan yang berjalan bersamaan per pekerja. |
| Ukuran blok | Ukuran setiap baca atau tulis: blok besar untuk throughput, 4 KiB untuk IOPS. Ukuran besar dicoba lebih dulu. |
| Putaran ber-buffer | Satu putaran baca tanpa direct I/O, agar read-ahead mesin dapat membantu (hanya throughput baca). |

**Aturan 3 %.** Sebuah perubahan hanya dipertahankan jika minimal 3 % lebih baik daripada yang terbaik sejauh ini.
Kenaikan yang lebih kecil tidak sebanding dengan beban tambahannya. Contoh (dalam bahasa Inggris; aplikasi menampilkan baris ini dalam bahasa
Anda):

```
threads 32 → 64: 31.2 GB/s, +8.1 % - kept (at least 3 % better)
queue depth 4 → 8: 31.9 GB/s, 2.2 % better but under the 3 % bar - dropped
```

Artinya: menaikkan thread dari 32 ke 64 memberi +8,1 % sehingga dipertahankan; menaikkan kedalaman antrean dari 4 ke 8
hanya memberi +2,2 % sehingga dibuang.

Saat waktu sasaran hampir habis, penyetel mengulangi pengaturan terbaik. Putaran-putaran itulah yang membentuk angka
stabil.

**Tombol selama proses:**

| Tombol | Fungsinya |
|---|---|
| **Lewati ke sasaran berikutnya** (Skip to next goal) | Mengakhiri sasaran saat ini setelah putaran ini dan lanjut |
| **Lewati ke protokol berikutnya** (Skip to next protocol) | Mengakhiri sasaran protokol ini setelah putaran ini |
| **Hentikan dan kembalikan mesin** (Stop and put machines back) | Mengakhiri putaran yang sedang berjalan. Lalu data uji dihapus, read-ahead dipulihkan, dan mount uji dilepas. Sasaran yang belum selesai ditandai dilewati. |

**Usulan mount ulang.** Jika sebuah sasaran di bawah targetnya dan belum ada yang penuh (CPU mesin, jaringan, QoS,
klaster), penyetel dapat menawarkan untuk me-mount NFS lagi dengan lebih banyak koneksi. Klik **Setujui dan mount
ulang** (Approve and remount), atau **Lewati** (Skip). Jika Anda tidak melakukan apa pun, usulan itu dilewati setelah
waktu yang ditampilkan.

**Seperti apa hasil yang baik.** Setiap sasaran berakhir **tercapai** (met) atau **tidak tercapai** (missed), dengan
angka stabil dari 2 putaran atau lebih.

### 5.4 Proses fio

Sasaran fio menjalankan 3 putaran berwaktu dengan pengaturan tetap, di setiap mesin secara bersamaan. Setiap putaran
dijumlahkan dari semua mesin. Angka sasaran adalah nilai tengah dari 3 putaran, beserta sebarannya. Tidak ada
penyetelan dan tidak ada baris Alasan. Buka **Pantau mesin** (Watch a machine) untuk melihat fio bekerja.

fio memakai mount situs (dari **Jaringan dan mount**). Mount folder uji di sana sebelum Anda menjalankan rencana fio.

---

## 6. Membaca hasil

Buka **Hasil** (Results) (`#/site/results`) di menu samping. Setiap sasaran menampilkan angka stabil yang masuk ke
laporan. Throughput dijumlahkan dari semua mesin. Satuannya desimal: 1 GB/s = 1000 MB/s.

### 6.1 Angka stabil dan putaran terbaik

| Angka | Apa itu | Dipakai untuk |
|---|---|---|
| **Hasil stabil** (Steady result) (angka stabil) | Nilai tengah (median) putaran yang memakai pengaturan terbaik | Laporan dan pelanggan |
| **Putaran tunggal terbaik** (Best single round) | Satu putaran tertinggi | Informasi saja |

Satu putaran yang kebetulan bagus bukan angka yang adil. Angka stabil adalah angka yang adil.

**Usahakan 3 putaran dengan pengaturan terbaik.** Jika muncul **Hanya satu putaran yang memakai pengaturan terbaik**
(Only one round used the best settings), angkanya adalah putaran tunggal terbaik, bukan angka stabil. Beri sasaran
lebih banyak menit lalu jalankan lagi.

### 6.2 Sebaran: apakah angkanya dapat diulang?

**Sebaran antarputaran** (Rounds varied by) (sebaran) = (tertinggi − terendah) ÷ tertinggi, untuk putaran dengan
pengaturan terbaik.

| Sebaran | Arti | Apa yang Anda lakukan |
|---|---|---|
| 5 % atau kurang | Dapat diulang | Laporkan |
| 5 % hingga 10 % | Cukup stabil | Jalankan sasaran lagi untuk memastikan sebelum melaporkannya |
| Lebih dari 10 % | Besar | Mungkin ada pihak lain yang memakai klaster atau jaringan. Cari tahu, lalu jalankan sasaran lagi. |
| "–" atau "0.0 %" dengan satu putaran | Tidak diukur | Satu putaran tidak memiliki sebaran. Beri sasaran lebih banyak menit. |

Sejak 2.1.17, penyetel memeriksanya sendiri: putaran yang bervariasi lebih dari 10 % mendapat hingga 2 putaran lagi,
putaran yang berjarak lebih dari 20 % dari yang lain tidak dihitung dan ditandai **pencilan** (outlier), dan sasaran
yang putarannya masih bervariasi lebih dari 10 % menampilkan **tercapai, tidak konsisten** (met, not consistent),
bukan **tercapai** (met).

### 6.3 Tercapai atau tidak, dan "Dibatasi oleh"

Sasaran **tercapai** (met) bila angka stabil mencapai target. Jika tidak, sasaran **tidak tercapai** (missed) (**di
bawah sasaran**, below goal).

Layar **Hasil sasaran** (Goal result) (`#/site/goal/...`) menjelaskan **Apa yang menahannya** (What held it back):

| Dibatasi oleh (Limited by) | Dalam bahasa sederhana | Langkah berikutnya |
|---|---|---|
| Jaringan klien (Client network) | Kartu jaringan mesin sudah penuh | Tambahkan mesin, atau gunakan kartu yang lebih cepat |
| Port data sebuah mesin (diukur) (A machine's data port (measured)) | Satu port data sebuah mesin berjalan pada kecepatan penuhnya, diukur di mesin. "… hampir tidak membawa lalu lintas" (… carried almost nothing) berarti mesin hanya memakai satu port. | Aktifkan localports, tekan **Terapkan port lokal** (Apply local ports) dan **Atur ARP di semua** (Set ARP on all) di Jaringan dan mount › Port data, lalu jalankan lagi |
| CPU klien (Client CPU) | CPU mesin habis sebelum klaster sibuk | Tambahkan mesin; coba RDMA |
| Batas QoS (QoS limit) | Batas kecepatan pada folder membatasi hasil | Lepaskan batas kecepatan di **Area uji**. Label ini hanya muncul bila hasilnya dekat dengan batas. |
| Kemungkinan klaster (perkiraan) (Probably the cluster (an estimate)) | Hasilnya kurang lebih sama dengan angka klaster yang diharapkan dari pengaturan Laporan performa (Performance report). Angka ini tidak diukur di klaster. | Periksa angka yang diharapkan dengan sizer VAST; lihat beban CNode di VMS |
| Belum ada yang penuh (Nothing full yet) | Tidak ada yang penuh: CPU mesin, jaringan, QoS, dan klaster | Lebih banyak thread atau mesin mungkin memberi angka lebih tinggi; terima usulan mount ulang |

### 6.4 Mengulang sasaran dan membandingkan

- Di layar **Hasil sasaran**, klik **Jalankan sasaran ini lagi** (Run this goal again). Hanya sasaran itu yang
  dijalankan, dengan pengaturan rencana.
- Di **Hasil**, **Bandingkan proses** (Compare runs) menampilkan proses-proses sebuah sasaran secara berdampingan.
  Angkanya seharusnya konsisten dari proses ke proses. **Tampilkan semua target** (Show all goals) (pilihan pertama)
  menampilkan setiap sasaran dalam satu tampilan: satu kelompok per sasaran, satu batang per proses, masing-masing
  dengan garis sasaran putus-putusnya sendiri. Sasaran throughput memakai satu skala bersama; sasaran IOPS memiliki
  panelnya sendiri.
- **Untuk mengulanginya persis** (To repeat this exactly) menampilkan alat, pengaturan terbaik yang ditemukan, dan
  **Perintah** (Command) lengkapnya. Klik **Salin perintah** (Copy command) untuk menjalankan uji yang sama secara
  manual.

Catatan: "Jalankan sasaran ini lagi" menyetel ulang dari awal. Hasilnya bisa memilih pengaturan terbaik yang
lain. Bandingkan angka stabilnya, bukan pengaturannya.

### 6.5 Latensi

Sejak 2.1.15, setiap baca dan tulis elbencho berjalan dengan `--lat --latpercent --latpercent9s 1`. Setiap putaran
menyimpan latensi rata-ratanya dan persentilnya (p1, p50, p75, p99, p99.9). Latensi sebuah sasaran adalah nilai tengah
putaran dengan pengaturan terbaik, yaitu putaran yang sama dengan angka stabilnya. Proses langsung menampilkan
rata-rata dan p99 per sasaran dan per putaran; halaman hasil sasaran menampilkan rata-rata, p50, p99, p99.9, dan yang
tertinggi. p99 berarti 99 dari 100 baca atau tulis selesai setidaknya secepat ini. Sasaran fio melaporkan latensi
rata-rata. elbencho versi lama tanpa `--latpercent9s` berjalan tanpa angka latensi, dan log run memberitahukannya.

Kartu **Log lengkap** (Full log) di Proses langsung memiliki **Salin** (Copy) dan **Ekspor ke .txt** (Export to .txt)
untuk seluruh log beserta waktunya.

### 6.6 Mengunduh angka

**Unduh sebagai CSV** (Download as CSV) dan **Unduh sebagai JSON** (Download as JSON) menyimpan angka sasaran yang
sedang Anda lihat.

---

## 7. Laporan dan presentasi

Buka **Laporan** (Reports) (`#/site/report`).

1. **1 · Isi laporan** (1 · What goes in): centang proses rencana. Proses terbaru setiap rencana sudah dicentang.
   Centang **Tambahkan juga setiap putaran penyetelan dari proses ini** (Also add every tuning round of these runs)
   hanya untuk lampiran teknis.
2. **2 · Format dan label** (2 · Format and labels): pilih **PowerPoint, untuk rapat** (PowerPoint, for a meeting),
   **Word, sebagai catatan tertulis** (Word, for a written record), atau keduanya. Isi **Penulis** (Author) dan **Label
   diagram jaringan** (Network diagram labels). Isi **Angka yang diharapkan** (Expected figures) untuk halaman
   "Perkiraan vs aktual" (Estimated vs actual).
3. **3 · Kerangka** (3 · Outline): periksa halaman-halamannya. Klik **Buat laporan** (Make report).

**Templat.** Laporan Word memakai templat situs jika sudah diunggah (**Pengaturan situs** (Site settings) › Running
and reports). Klik **Unduh templat awal** (Download a starter template) untuk membuat templat Anda sendiri.

**Presentasi di layar.** Klik **Presentasikan di layar** (Present on screen) untuk membuka **Tampilan presenter**
(Presenter view) (`#/site/present`): satu sasaran per halaman, dengan target, angka stabil, dan sebaran.

**Apa yang diserahkan ke pelanggan.**

- Angka stabil setiap sasaran, tercapai atau tidak, sebarannya, dan penyiapan uji.
- Bukan kata sandi, kunci, atau log.
- Halaman laporan menampilkan angka stabil setiap sasaran: untuk elbencho, nilai tengah putaran pada pengaturan yang
  dipertahankan; untuk fio, angka dari proses berwaktu. Putaran dengan pengaturan terbaik tidak pernah menjadi angka utama.

---

## 8. Membersihkan dan menyerahkan

Lakukan langkah-langkah ini sesuai urutan.

1. **Pastikan tidak ada rencana yang berjalan.** **Rencana uji** menampilkan **Sedang berjalan** (Running now) jika ada.
2. **Kembalikan mesin.** Jika **Ikhtisar** menampilkan **Uji terakhir meninggalkan perubahan di mesin** (The last test
   left changes on the machines), klik **Kembalikan mesin** (Put machines back). Ini menghentikan layanan uji yang
   tersisa, menghapus data uji, mengembalikan read-ahead, dan melepas mount uji. Hasil tetap disimpan.
3. **Lepas mount.** **Jaringan dan mount › Lepas semua mount** (Unmount all).
4. **Ekspor situs beserta hasilnya.** **Ikhtisar › Ekspor situs › Semuanya, beserta hasil dan log**. Lakukan ini
   sebelum Anda menghapus rencana apa pun: menghapus rencana juga menghapus hasilnya.
5. **Hapus area uji.** **Bersihkan** (Clean up) (`#/site/cleanup`):
   - Ketik nama situs dan nama area uji.
   - Klik **Lihat di klaster** (Look on the cluster). Melihat tidak mengubah apa pun.
   - Baca **Apa yang akan dihapus** (What will be removed). Item dihapus dari atas ke bawah, dengan urutan terbalik dari
     saat dibuat. Hanya item yang dibuat aplikasi ini yang tercantum.
   - Klik **Hapus dari klaster sekarang?** (Remove from the cluster now?) lalu konfirmasi. Item klaster tidak dapat
     dikembalikan.
6. **Tempat sampah.** Situs pindah ke **Tempat sampah** (Recycle bin) (`#/recycle`) beserta hasil dan laporannya.
   Nantinya, **Pindahkan ke Tempat Sampah** (Move to Trash) mengirim folder situs ke tempat sampah laptop. **Periksa
   sisa di klaster** (Check cluster for leftovers) mencari apa pun yang tertinggal dari pembersihan sebelumnya.

Setiap pembersihan dan penghapusan dicatat di **Log penghapusan** (Delete log) pada layar Tempat sampah.

---

## 9. Metode: mengapa angkanya dapat dipercaya

Aplikasi mengikuti panduan benchmark VAST. Delapan aturan berikut menjadi dasar setiap angka stabil.

| # | Aturan | Alasan |
|---|---|---|
| 1 | **Pemanasan terlebih dahulu.** Satu putaran baseline dijalankan sebelum penyetelan, dan fio melewati 10 dtk pertamanya. | Awal sebuah uji lebih lambat dan tidak mewakili |
| 2 | **Putaran minimal 60 dtk.** | Putaran yang lebih singkat hanya mengukur fase awal dan burst QoS |
| 3 | **Dataset yang cukup besar.** Sekitar 4 TB per DBox, dan lebih dari 2 × total memori mesin. | Pembacaan harus berasal dari drive, bukan dari SCM atau memori mesin |
| 4 | **Direct I/O.** Setiap putaran kecuali satu putaran baca ber-buffer. | Angkanya mencerminkan penyimpanan, bukan memori mesin |
| 5 | **QoS dimatikan.** Lepaskan batas kecepatan untuk pengujian. | Batas atau burst mengubah angkanya |
| 6 | **Mesin yang sama untuk setiap proses.** | Hasil dari mesin yang berbeda tidak dapat dibandingkan |
| 7 | **Ulangi dan ambil nilai tengahnya.** Angka stabil adalah median putaran dengan pengaturan terbaik, disertai sebarannya. | Satu putaran yang kebetulan bagus bukan angka yang adil |
| 8 | **Periksa jaringan terlebih dahulu.** Pemeriksaan lingkungan dan vperfcheck dijalankan sebelum sasaran. | Penyimpanan tidak dapat lebih cepat daripada jaringannya |

Penyetel menentukan ukuran dataset baca sekitar 4 TB per DBox, dan minimal dua kali memori mesin. Bila penulisannya
terlalu lama, ia menulis lebih sedikit dan menyebutkannya di log proses. Untuk uji penerimaan formal, periksa ukuran
dataset di sana.

Daftar lengkap aturan beserta sumbernya ada di
[docs/v2/vast-testing-best-practices.md](vast-testing-best-practices.md).

---

## 10. Pemecahan masalah

| Gejala | Kemungkinan penyebab | Perbaikan |
|---|---|---|
| Aplikasi tidak terbuka | Python tidak ada atau terlalu lama | Pasang Python 3.10 atau lebih baru lalu mulai lagi |
| **Uji koneksi** gagal | VPN mati, alamat salah, token kedaluwarsa | Sambungkan VPN; periksa alamat di browser; dapatkan token baru |
| "View: GET /views/10/ failed (404)" | Area uji tidak ada di klaster, misalnya setelah klaster di-reset | Siapkan lagi area uji di **Area uji** |
| Langkah penyiapan berhenti: nama sudah dipakai | Nama itu sudah pernah dipakai | **Periksa nama masih tersedia**, lalu ubah nama area uji |
| Pemeriksaan lingkungan menyatakan dua mesin duplikat | Satu host ditambahkan dua kali dengan dua nama | Hapus salah satunya di **Mesin** |
| Rencana ditolak: tidak ada target | Sasaran tidak memiliki target dan situs tidak memiliki angka yang diharapkan | Masukkan target untuk setiap sasaran |
| Sebuah mesin tidak dapat tersambung | Alamat, port, pengguna, atau kata sandi salah | **Mesin › Detail › Uji proses masuk langkah demi langkah** |
| Mount gagal: "incorrect mount option" | Driver NFS VAST belum dimuat, atau nconnect di atas 16 tanpa driver | Pasang driver dan nyalakan ulang mesin, atau turunkan nconnect menjadi 16 |
| "Stale file handle" | Folder dihapus atau dibuat ulang di klaster saat sedang di-mount | **Jaringan dan mount › Lepas semua mount**, lalu **Mount** lagi |
| Hasil rendah dengan sebaran di atas 10 % | Ada lalu lintas lain di klaster atau jaringan | Periksa lalu lintas lain di klaster pada grafik langsung; jalankan sasaran lagi saat sepi |
| Hasil rendah, Dibatasi oleh: Jaringan klien | Mesin terlalu sedikit atau kartu lambat | Tambahkan mesin |
| Hasil rendah, Dibatasi oleh: Belum ada yang penuh | Koneksi atau thread terlalu sedikit | Terapkan pengaturan yang disarankan; terima usulan mount ulang; beri sasaran lebih banyak menit |
| "Hanya satu putaran yang memakai pengaturan terbaik" | Waktu sasaran terlalu singkat | Beri sasaran lebih banyak menit (12 untuk throughput) |
| Uji baru tidak dapat dimulai: ada perubahan tersisa di mesin | Aplikasi berhenti di tengah uji | **Ikhtisar › Kembalikan mesin** |
| Sasaran S3 berakhir "tidak diukur": "multi-part upload would exceed 10,000 parts" | Versi 2.1.3 atau lebih lama memakai ukuran blok yang terlalu kecil untuk objek S3 besar | Gunakan 2.1.4 atau lebih baru; aplikasi memilih ukuran part sendiri. Pada preset **Elbencho S3 Write**, gunakan ukuran blok minimal ukuran objek ÷ 10.000 |
| **Jalankan rencana** berwarna abu-abu | Rencana belum dapat dijalankan | Baca baris di bawah tombol; baris itu menjelaskan alasannya dan memberi tautan ke perbaikannya |

**Log.** **Log** (`#/site/logs`) mencantumkan semua yang dilakukan aplikasi di situs ini. Pilih log di kiri untuk
membaca perintah dan output-nya di kanan. Log yang gagal diberi tanda dan terbuka di bagian kesalahan. Gunakan **Cari di
log ini** (Find in this log), **Lipat baris panjang** (Wrap long lines), **Salin** (Copy), dan **Unduh** (Download).
Tombol panah atas dan bawah berpindah di dalam daftar.

**Setiap perintah di mesin** (bagian bawah Log) mencantumkan setiap perintah yang dijalankan aplikasi atau seseorang di mesin: putaran uji, mount, deteksi port, layanan elbencho, pemeriksaan, tombol, dan baris yang diketik di konsol. Setiap baris menunjukkan waktu, mesin, siapa atau apa yang memulainya (dengan protokol, target, dan putaran), kode keluar, lama waktu, dan keluarannya bila dibuka. Saring per mesin, cari, atau centang **Hanya yang gagal**. Baris yang diketik di prompt kata sandi dicatat tanpa teksnya. Kartu perintah punya **Tampilkan semua dalam satu baris** dan **Tampilkan semua per baris**; pilihannya disimpan.

---

## 11. Glosarium

| Istilah | Arti |
|---|---|
| **Situs** (Site) | Satu klaster pelanggan, beserta pengaturan, area uji, mesin, rencana uji, dan hasilnya. Satu folder di laptop Anda. |
| **Rencana uji** (Test plan) | Sekumpulan sasaran, beserta alat uji, mesin, dan pemeriksaan sebelum sasaran. |
| **Sasaran** (Goal) | Satu hal yang diukur: protokol, area (baca atau tulis, throughput atau IOPS), target, dan menit. |
| **Mesin** (Machine) | Klien uji: mesin Linux yang membangkitkan beban terhadap klaster. |
| **Koordinator** (Coordinator) | Mesin pertama dalam sebuah rencana. Mesin ini mengirim perintah ke mesin lain dan menjumlahkan hasilnya. |
| **Putaran** (Round) | Satu kali alat uji dijalankan dengan satu set pengaturan, selama durasi putaran (default 60 dtk). |
| **Angka stabil** (Steady figure) | Nilai tengah (median) putaran yang memakai pengaturan terbaik. Inilah angka yang dilaporkan. |
| **Sebaran** (Spread) | Seberapa besar variasi putaran-putaran tersebut: (tertinggi − terendah) ÷ tertinggi. 5 % atau kurang berarti dapat diulang. |
| **Pool alamat** (Address pool) | VIP milik area uji (VIP pool). Mesin menjangkau klaster melalui alamat-alamat ini. |
| **Area uji** (Test area) | Tenant, login, pool alamat, folder (view), dan bucket yang dibuat aplikasi untuk pengujian. |
| **Penyetelan** (Tuning) | Cara aplikasi mencoba thread, kedalaman antrean, dan ukuran blok putaran demi putaran untuk mencapai sasaran. |
| **Pengaturan yang disarankan** (Suggested settings) | Saran untuk sebuah rencana, berdasarkan praktik terbaik VAST dan pemeriksaan lingkungan, masing-masing dengan alasan dan sumber. |
| **Pemeriksaan lingkungan** (Environment check) | Langkah pertama setiap rencana: memeriksa mesin, jaringan, mount, kapasitas, dan klaster tanpa mengubah apa pun. |
| **Laporan** (Report) | Dokumen PowerPoint atau Word berisi hasil untuk pelanggan. |
| **VMS** | VAST Management Service: alamat manajemen dan API klaster. |
| **VIP** | Alamat IP virtual klaster. Setiap VIP dilayani oleh sebuah CNode. |
| **CNode** | Node komputasi klaster. CNode melayani protokol (NFS, S3). |
| **DBox** | Enclosure penyimpanan yang berisi drive. |
| **SCM** | Storage-class memory: buffer tulis cepat di dalam DBox. |
| **QoS** | Batas kecepatan pada folder (Max, Burst, dan Credit). Lepaskan untuk pengujian. |
| **nconnect** | Berapa banyak koneksi TCP yang dipakai satu mount NFS. Ditampilkan sebagai **Jalur per mesin** (Paths per machine) atau **Koneksi per mount** (Connections per mount). |
| **remoteports** | Opsi driver NFS VAST: satu mount memakai setiap VIP dalam pool (multipath). |
| **spread_reads, spread_writes** | Opsi driver NFS VAST untuk NFSv3: baca dan tulis pada satu file memakai semua koneksi. |
| **Read-ahead** | Seberapa banyak mesin membaca lebih awal untuk file besar. Hanya baca ber-buffer yang memakainya. |
| **Direct I/O** | Baca dan tulis yang melewati cache memori mesin, sehingga angkanya mencerminkan penyimpanan. |
| **Kedalaman antrean** (Queue depth) | Berapa banyak permintaan yang dijaga tetap berjalan bersamaan oleh satu pekerja. |
| **Thread** (Threads) | Berapa banyak pekerja paralel yang berjalan di setiap mesin. |
| **Ukuran blok** (Block size) | Ukuran setiap baca atau tulis: 1 MiB atau lebih untuk throughput, 4 KiB untuk IOPS. |
| **Throughput** | Data per detik (GB/s), dengan blok besar. |
| **IOPS** | Jumlah baca atau tulis per detik, dengan blok kecil. |
| **elbencho** | Alat uji yang dipakai penyetel. Menjalankan semua mesin sebagai satu uji dan juga menguji S3. |
| **fio** | Alat uji Linux yang dikenal luas. Di aplikasi ini, fio menjalankan satu job tetap per sasaran. |
| **vperfcheck** | Pemeriksaan kesehatan VAST: profil standar yang dijalankan dengan elbencho. |
| **Mode lanjutan** (Advanced mode) | Menampilkan konsol, perintah, dan pengaturan mentah. Sakelarnya ada di bagian bawah menu samping. |

---

## 12. Lembar catatan

Isi satu lembar per situs dan rencana. Simpan bersama laporan.

| Item | Nilai |
|---|---|
| Nama situs | |
| Pelanggan dan lokasi | |
| Penguji dan tanggal | |
| Alamat VMS dan versi perangkat lunak | |
| CNode / DBox | |
| Nama area uji dan pool alamat | |
| Mesin (jumlah, core, memori, kartu jaringan) | |
| Driver NFS VAST di setiap mesin (ya atau tidak) | |
| Opsi mount (nconnect, remoteports, spread, read-ahead) | |
| QoS dilepas (ya atau tidak) | |
| Nama rencana uji dan alat | |
| vperfcheck dijalankan (ya atau tidak, angka) | |

| Sasaran | Target | Angka stabil | Sebaran | Putaran dengan pengaturan terbaik | Tercapai atau tidak | Dibatasi oleh | Catatan |
|---|---|---|---|---|---|---|---|
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |
| | | | | | | | |

---

<a id="13-known-limits-of-2118"></a>
## 13. Batasan yang diketahui pada 2.1.18

Batasan berikut masih terbuka. Masing-masing dicatat di Notion proyek. Lihat CHANGELOG untuk perbaikan di versi
berikutnya.

- **Hanya satu rencana uji berjalan dalam satu waktu.** Layar klasik juga menolak memulai uji selama rencana berjalan.
- **iperf3 hanya mengukur kecepatan antar mesin.** Pemeriksaan jalur jaringan menjalankan iperf3 (4 aliran, 5 detik)
  antar mesin. Pemeriksaan ini belum mengukur jaringan data dari setiap mesin ke alamat CNode.
- **Beberapa pesan tetap berbahasa Inggris.** Sejak 2.1.18, log run, baris **Alasan** (Why), dan detail pemeriksaan
  yang umum ditampilkan dalam bahasa Anda. Perintah serta nama mesin, port, dan file tetap apa adanya, dan pesan
  aplikasi yang lebih jarang (sebagian alasan saran dan detail pemeriksaan) masih berbahasa Inggris. Terjemahan masih
  perlu ditinjau penutur asli.
- **Pembersihan situs berhenti jika Anda memuat ulang halamannya.** Penghapusan area uji dari klaster hanya berjalan
  selama halaman **Bersihkan** (Clean up) terbuka. Uji, pemeriksaan, dan vperfcheck tetap berjalan.
- **Deck menampilkan gambar layar**, bukan tangkapan layar.
