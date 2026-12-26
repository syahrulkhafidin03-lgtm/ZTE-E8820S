# ZTE E8820S — ImmortalWrt Custom Firmware (BREED)

Custom firmware **ImmortalWrt** untuk router **ZTE E8820S** dengan layout partisi **BREED HC5962**, target `ramips/mt7621`. Repo ini merupakan fork dan modifikasi dari [srt19/ZTE-E8820S](https://github.com/srt19/ZTE-E8820S), dengan build utama melalui GitHub Actions.

## Fitur utama

- **Multi-WAN MWAN3** — load balancing HTTPS (TCP/QUIC port 443) dan sticky session untuk UDP gaming dari banyak sumber WAN sekaligus.
- **SmartDNS dual-engine** — port `6053` untuk DoH/DoT dan port `6054` (grup `gaming`, Anycast Jakarta IX) untuk domain game.
- **Performa** — TCP BBR + `fq_codel`, IRQBalance aktif otomatis, Native Fullcone NAT, ZRAM 96 MB, dan rule firewall DSCP `EF` untuk UDP gaming.
- **WiFi anti-disconnect** — setting khusus MT7603E (2.4 GHz) dan MT7612E (5 GHz), lihat tabel di bawah.
- **Traffic Monitor v2** — monitoring trafik, latency, dan status Multi-WAN dari LuCI.
- **Auto maintenance** — pembersihan RAM/cache/log (`/usr/bin/freeram.sh`) setiap pukul 03:00, plus NTP server Indonesia.
- **Package dari backup internal router** — python3 (untuk aplikasi/bot lokal), ModemManager, nodogsplash, tc-full, curl, jq, e2fsprogs/fdisk, iptables-mod-nat-extra, dan cloudflared sudah termasuk di build.
- **Overlay aplikasi lokal (`files/`)** — script dan konfigurasi dari backup internal router ikut ditanam ke firmware: bot Telegram (`telebot`), voucher hotspot (`VOUCHER` + nodogsplash), `botcuan`, bot OpenAI, watchdog WiFi/tunnel, crontab, dan Traffic Monitor versi router. Token, file `.env` asli, dan database aplikasi **tidak** ikut (diganti template kosong) — isi lagi dari backup setelah flash.

## ⚠️ Topologi port (penting, beda dari router biasa!)

Firmware ini memakai peta port yang tidak biasa:

| Port fisik | Fungsi di firmware ini |
|---|---|
| **WAN** (biru) | Masuk ke `br-lan` — ini port **LAN** kamu (`192.168.11.1`) |
| **LAN1–LAN4** | Jadi **WAN1–WAN4** (DHCP, Multi-WAN) |
| USB modem / 3G/4G/5G | Jadi WAN tambahan (`wanusb`, `wwan`, `wwan2`) |

Jadi kabel internet dari modem/ONT colok ke **LAN1–LAN4**, sedangkan untuk mengakses LuCI hubungkan PC ke **port WAN fisik** atau lewat WiFi.

## Default akses

| | Nilai |
|---|---|
| LuCI / SSH | `http://192.168.11.1` |
| User | `root` |
| Password | `indonesiaraya` |
| WiFi 2.4 GHz | SSID `ImmortalWrt` · channel 6 · password `internet` |
| WiFi 5 GHz | SSID `ImmortalWrt-5GHZ` · channel 36 (VHT80) · password `internetcepat` |

> ⚠️ Password di atas bersifat default dan tercantum di repo ini. **Segera ganti password root dan password WiFi** setelah login pertama (LuCI → System → Administration, dan Wireless).

## Download firmware

Ambil file dari halaman [**Releases**](https://github.com/syahrulkhafidin03-lgtm/ZTE-E8820S/releases):

- `*-squashfs-factory.bin` — untuk flash pertama kali via BREED.
- `*-squashfs-sysupgrade.bin` — untuk upgrade dari LuCI.
- Abaikan `*-initramfs-kernel.bin` untuk pemakaian normal — file itu hanya untuk boot dari RAM (pengujian), bukan untuk flash permanen.

## Instalasi pertama via BREED

Firmware ini wajib memakai [BREED](https://breed.hackpascal.net/) untuk boot. Kalau perangkat kamu masih memakai **U-Boot** mod, pakai build resmi [ImmortalWrt](https://firmware-selector.immortalwrt.org/) sebagai gantinya.

1. Matikan router, lalu nyalakan sambil menekan dan menahan tombol reset ±5 detik sampai masuk BREED web recovery.
2. Hubungkan PC ke router lalu buka `http://192.168.11.1`.
3. Pilih firmware `immortalwrt-*-ramips-mt7621-zte_e8820s-squashfs-factory.bin` dengan layout **HC5962**.

![Installation](image/BREED.webp)

> ⚠️ Flash hanya untuk **ZTE E8820S** dengan layout **HC5962**. Salah perangkat/layout bisa membuat router brick. Backup konfigurasi penting sebelum flashing, dan jangan matikan daya selama proses berlangsung.

## Upgrade via LuCI

Upgrade hanya bisa dilakukan dari firmware yang sudah memakai patch sysupgrade ZTE E8820S (yaitu release dari repo ini). Dari firmware resmi tanpa patch tersebut, gunakan cara flash BREED di atas.

1. Buka LuCI di `http://192.168.11.1`, masuk dengan `root` / `indonesiaraya`.
2. Ke menu **System → Backup / Flash Firmware → Flash new firmware image**.
3. Upload file `immortalwrt-*-ramips-mt7621-zte_e8820s-squashfs-sysupgrade.bin`, lanjutkan, dan tunggu router restart.

## Build firmware

### Cara utama: GitHub Actions (disarankan)

1. Buka tab **Actions** pada repo ini, pilih workflow **Build ImmortalWrt Firmware**, lalu **Run workflow**.
2. Isi inputnya (biarkan default bila tidak perlu mengubah):

   | Input | Default | Keterangan |
   |---|---|---|
   | `repo_branch` | `v25.12.2` | Versi/tag rilis ImmortalWrt yang di-build |
   | `target_arch` | `ramips/mt7621` | Target architecture |
   | `config_link` | `auto` | URL `config.buildinfo`; `auto` = ambil otomatis dari server resmi |
   | `toolchain_link` | `auto` | URL toolchain pre-compiled; `auto` = deteksi otomatis |
   | `llvm_link` | `auto` | URL LLVM BPF; `auto` = deteksi otomatis |
   | `is_latest` | `true` | Jadikan rilis sebagai Latest di GitHub |
   | `is_prerelease` | `false` | Jadikan rilis sebagai Pre-release |

3. Workflow akan meng-clone source ImmortalWrt, mengunduh toolchain + LLVM BPF resmi, menerapkan `patch/` dan semua kustomisasi yang tertanam di `build.yml` (topologi Multi-WAN, SmartDNS, Traffic Monitor, dsb.), meng-compile, lalu menerbitkan hasilnya ke halaman **Releases**.

### Build manual

Cara ini hanya menerapkan file di folder `patch/` — kustomisasi lengkap seperti topologi Multi-WAN, SmartDNS, dan Traffic Monitor **hanya ada di workflow GitHub Actions** di atas.

1. Install build dependencies mengikuti [Build System Setup](https://openwrt.org/docs/guide-developer/toolchain/install-buildsystem), lalu update feeds mengikuti [OpenWrt Build System Usage](https://openwrt.org/docs/guide-developer/toolchain/use-buildsystem) sampai langkah 5.
2. Clone source ImmortalWrt di sebelah folder repo ini, misalnya menjadi folder `immortalwrt/`, lalu dari folder repo ini terapkan patch:

   ```bash
   # DTS File
   cp patch/mt7621_zte_e8820s.dts immortalwrt/target/linux/ramips/dts

   # LED & dukungan sysupgrade: tambahkan isi kedua file ini sebagai
   # pattern "zte,e8820s" pada case yang sesuai di masing-masing file
   # target (nomor baris bisa berbeda antar versi — selalu cek dulu isinya)
   cat patch/leds.txt
   cat patch/upgrade.txt

   # Definisi device: HANYA bila "Device/zte_e8820s" belum ada di
   # target/linux/ramips/image/mt7621.mk — bila sudah ada, hapus/ganti
   # definisi lama dulu agar tidak dobel
   cat patch/zte.txt >> immortalwrt/target/linux/ramips/image/mt7621.mk

   # Default setting WiFi (ubah dulu wlan_name & wlan_password di dalam
   # file tersebut — default isinya SSID "OpenWrt" / password "12345678")
   cp patch/99-default-settings immortalwrt/package/base-files/files/etc/uci-defaults
   ```

3. Download `config.buildinfo` dari server ImmortalWrt dan simpan sebagai `.config`, lalu pilih Target Profile **ZTE E8820S** di menuconfig:

   ```bash
   cd immortalwrt
   wget -O .config https://downloads.immortalwrt.org/releases/25.12.2/targets/ramips/mt7621/config.buildinfo
   make menuconfig
   ```

4. Build firmware:

   ```bash
   make defconfig download clean world
   ```

## Struktur repo

```
.github/workflows/build.yml   Workflow build ImmortalWrt via GitHub Actions (+ kustomisasi firmware)
patch/
  mt7621_zte_e8820s.dts       Device Tree ZTE E8820S (partisi BREED)
  zte.txt                     Definisi Device/zte_e8820s untuk mt7621.mk
  leds.txt                    Definisi LED untuk board.d/01_leds
  upgrade.txt                 Pattern sysupgrade untuk platform.sh
  99-default-settings         Default WiFi untuk build manual
image/BREED.webp              Contoh layar BREED saat instalasi
```

## Kredit & based on

- Fork dan modifikasi dari [srt19/ZTE-E8820S](https://github.com/srt19/ZTE-E8820S)
- File patch sebagai rujukan: [TwoOnefour/E8820S-OpenWrt](https://github.com/TwoOnefour/E8820S-OpenWrt)
- Basis source: [OpenWrt](https://github.com/openwrt/openwrt) dan [ImmortalWrt](https://github.com/immortalwrt/immortalwrt)
