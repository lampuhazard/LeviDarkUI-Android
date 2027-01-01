<div align="center">

<img src="assets/icon.png" alt="LeviDarkUI" width="96" />

# LeviDarkUI

**Transforms the default Minecraft Bedrock interface into a dark theme!**

_LeviDarkUI_ adalah mod native Android untuk Minecraft Bedrock yang mengubah antarmuka terang bawaan menjadi tema gelap.

</div>

## Kompatibilitas

| Kebutuhan         | Dukungan                                                                                                                              |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| Platform          | Android ARM64 (`arm64-v8a`) saja, melalui LeviLauncher Android + Preloader                                                            |
| LeviLauncher      | Android **v1.5.19+** (disarankan v1.7.8+) agar resource pack bawaan mod dipasang otomatis; versi lama mengabaikan folder `resources/` |
| Target Minecraft  | `1.26.70*`, `1.26.71*` (tercatat di manifest; pack membutuhkan `min_engine_version` 1.26.70)                                          |
| Format distribusi | `.mcmod`                                                                                                                              |
| Build             | Android NDK r29 (teruji lokal/CI; NDK r28c dengan C++20 juga dapat dipakai), CMake ≥ 3.22, Ninja, C++20, STL `c++_shared`             |
| Dependensi build  | Diunduh otomatis lewat CMake FetchContent: header `preloader-android` commit `cc08b40a` dan `fmt` 11.2.0                              |

## Struktur Repositori

| Path                                  | Keterangan                                                                               |
| ------------------------------------- | ---------------------------------------------------------------------------------------- |
| `manifest.json`                       | Manifest mod `.mcmod` (`type: preload-native`, metadata, `entry`, `icon`, `overwrite_*`) |
| `lip.toml`                            | Metadata katalog LeviMC (format 4, `id`, `version`, `client`/`android-arm64`)            |
| `assets/icon.png`                     | Ikon mod 128×128 untuk arsip dan logo katalog                                            |
| `include/levidarkui/Mod.hpp`          | Deklarasi kelas `Mod` untuk lifecycle Preloader                                          |
| `src/Mod.cpp`                         | Implementasi native: log konteks dan lifecycle mod                                       |
| `CMakeLists.txt`                      | Konfigurasi build shared library `liblevidarkui.so`                                      |
| `cmake/android-arm64.toolchain.cmake` | Wrapper toolchain NDK untuk `arm64-v8a`                                                  |
| `scripts/package_mcmod.py`            | Packager `.mcmod` deterministik (termasuk `--resource-pack`) + verifikasi arsip          |
| `scripts/validate_mcmod.py`           | Validator offline arsip, manifest, pack bawaan, dan ELF AArch64                          |
| `scripts/validate_distribution.py`    | Validator konsistensi metadata, tag rilis, dan checksum artefak                          |
| `tests/test_package_mcmod.py`         | Unit test packaging dan validator                                                        |
| `tests/test_distribution_metadata.py` | Unit test metadata distribusi dan artefak rilis                                          |
| `tests/README.md`                     | Checklist validasi offline dan uji perangkat Android                                     |
| `release-notes/v0.1.0.md`             | Catatan rilis `v0.1.0` (validasi hello-world)                                            |
| `release-notes/v1.0.0.md`             | Catatan rilis `v1.0.0` (rilis publik pertama, pack Dark UI dibundel)                     |
| `LICENSE`                             | Lisensi GNU GPL v3.0 (`GPL-3.0-only`)                                                    |
| `resources/Dark-UI-1.0.0.mcpack`      | Resource pack Dark UI yang dibundel ke `.mcmod` (`resources/minecraft_resource_packs/`)  |
| `.github/workflows/android-mcmod.yml` | CI: validasi metadata, build NDK, test, package, validasi, dan rilis tag `v*`            |

## Distribusi, Rilis & Katalog

- **`manifest.json`** dibaca LeviLauncher/Preloader untuk memasang dan memuat mod
  (`mods/LeviDarkUI/`), termasuk `entry`, `icon`, dan `overwrite_*`.
- **`lip.toml`** adalah metadata katalog LeviMC. Katalog (`levimc.org/mods` dan
  halaman Resources LeviLauncher) membaca `lip.toml` pada tag versi, bukan
  `manifest.json`. Karena itu logo dipin ke tag (`v{{version}}`) dan aset
  menunjuk ke URL Release yang sesuai; entri katalog publik tidak mendeklarasikan
  dependensi.
- **`preserve = ["mods/LeviDarkUI/config/"]`** menjaga konfigurasi mod saat
  update maupun uninstall.
- **`overwrite_folders: ["resources/minecraft_resource_packs"]`** membuat impor
  ulang `.mcmod` memperbarui file pack bawaan; tanpa ini file pack lama
  dipertahankan.

## Instalasi

1. Pastikan LeviLauncher Android yang terpasang **v1.5.19 atau lebih baru**
   (disarankan v1.7.8+).
2. Unduh artefak `.mcmod` dari halaman Releases atau artifact CI.
3. Salin ke perangkat Android ARM64, lalu buka lewat **Open with → LeviLauncher**
   atau **Mods → Add mod**.
4. Pastikan mod aktif, lalu jalankan game. Tema diterapkan otomatis; pantau log
   dengan `adb logcat -s LeviDarkUI Preloader`.

Jika memakai LeviLauncher lebih lama dari v1.5.19, folder `resources/` diabaikan
dan UI tetap vanilla; impor `resources/Dark-UI-1.0.0.mcpack` langsung sebagai
resource pack sebagai gantinya.

## Pengembangan

Repositori ini berisi mod native C++20, skrip packaging, dan workflow rilis otomatis. Untuk membangun `.mcmod` secara lokal ke `dist/LeviDarkUI-1.0.0-arm64-v8a.mcmod`:

```bash
cmake -S . -B build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_TOOLCHAIN_FILE=cmake/android-arm64.toolchain.cmake
cmake --build build --verbose
python scripts/package_mcmod.py \
  --manifest manifest.json \
  --library build/liblevidarkui.so \
  --icon assets/icon.png \
  --resource-pack resources/Dark-UI-1.0.0.mcpack \
  --output dist/LeviDarkUI-1.0.0-arm64-v8a.mcmod
```

- [GitHub Actions](https://github.com/lampuhazard/LeviDarkUI-Android/actions)
- [Laporkan masalah](https://github.com/lampuhazard/LeviDarkUI-Android/issues)
- [Daftar rilis](https://github.com/lampuhazard/LeviDarkUI-Android/releases)
