# Validasi `.mcmod` — Checklist Uji

Dokumen ini mencakup validasi offline (bisa dijalankan di CI/lokal) dan uji
manual di perangkat Android ARM64. Format `.levipack` belum diuji pada tahap
ini.

## 1. Build & Validasi Offline

Prasyarat: Python 3.11+, CMake 3.22+, Ninja, dan Android NDK (diuji dengan r29).
Saat pertama kali configure, CMake mengunduh header `preloader-android`
(commit `cc08b40a31471d3e2dedb267f5f17b28da2b0604`) dan `fmt` 11.2.0.

```bash
# PowerShell: $env:ANDROID_NDK_HOME = "C:\path\to\ndk"
# Bash:       export ANDROID_NDK_HOME=/path/to/ndk
python scripts/validate_distribution.py
python -m unittest discover -s tests -v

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

python scripts/validate_mcmod.py dist/LeviDarkUI-1.0.0-arm64-v8a.mcmod

# Simulasi artefak rilis (di Linux/Git Bash/WSL):
(cd dist && sha256sum LeviDarkUI-1.0.0-arm64-v8a.mcmod > SHA256SUMS)
python scripts/validate_distribution.py --tag v1.0.0 --dist dist
```

Di Windows dengan NDK dari Android Studio, library berada di
`build/liblevidarkui.so` (Ninja) atau `build/<config>/liblevidarkui.so`
generator multi-config.

Configure juga menulis `build/compile_commands.json` yang dipakai
`.vscode/c_cpp_properties.json`. Jika IntelliSense menampilkan
`cannot open source file "concepts"` atau `#include errors detected` pada
`Mod.hpp`/`Mod.cpp`, pastikan configure sudah dijalankan (agar `build/_deps`
ada), lalu reload VS Code atau jalankan **C/C++: Reset IntelliSense Database**.

### Checklist offline

- [ ] `validate_distribution.py` PASS: `manifest.json` dan `lip.toml` sinkron
      (`1.0.0`), varian `client`/`android-arm64`, URL aset & logo sesuai pola,
      tanpa dependensi, `release-notes/v1.0.0.md` ada.
- [ ] Build selesai tanpa error dan warning compiler.
- [ ] `python -m unittest discover -s tests -v` lulus.
- [ ] `package_mcmod.py --resource-pack` menghasilkan `.mcmod`; jalankan dua kali
      ke path berbeda dan bandingkan hash SHA-256 → harus identik (deterministik).
- [ ] `unzip -l` menunjukkan `manifest.json` di root, `icon.png`, tepat satu
      `.so`, dan `resources/minecraft_resource_packs/Dark-UI-1.0.0/` berisi
      `manifest.json`, `ui/`, `textures/`, serta file pack lain; tidak ada folder
      pembungkus.
- [ ] `manifest.json` di arsip identik dengan `manifest.json` sumber dan
      `overwrite_folders` berisi `resources/minecraft_resource_packs`.
- [ ] `validate_mcmod.py` PASS: ZIP aman, nama folder valid, `type` benar,
      `entry` ada, ikon valid, `overwrite_files`/`overwrite_folders` resolve,
      pack bawaan valid (UUID `c273e4b7-3dd8-4926-9fc3-8ef42b4a193f`, version
      `[1,0,0]`, module `resources`), ELF AArch64 ET_DYN,
      `PLGetModRegistration` diekspor, alignment LOAD ≥ `0x4000`, tanpa text
      relocation.
- [ ] Artefak CI (`LeviDarkUI-mcmod`) berisi `.mcmod` + `SHA256SUMS`.
- [ ] `validate_distribution.py --tag v1.0.0 --dist dist` PASS: nama artefak,
      isi `SHA256SUMS`, dan catatan rilis sesuai tag.
- [ ] Saat tag `v1.0.0` dipush: draft release berisi `.mcmod` + `SHA256SUMS`,
      ukuran/digest aset terverifikasi, lalu release dipublikasikan sebagai
      latest dengan catatan dari `release-notes/v1.0.0.md` + checksum + tautan
      source.

## 2. Uji Impor di LeviLauncher Android

Prasyarat: perangkat Android ARM64, LeviLauncher Android **v1.5.19+** (disarankan
v1.7.8+) dengan Preloader, Bedrock `1.26.71.1` (atau `1.26.70.03`), `adb`.

- [ ] Salin `.mcmod` ke perangkat, buka lewat **Open with → LeviLauncher** atau
      **Mods → Add mod**.
- [ ] Tidak ada dialog error impor.
- [ ] Folder `mods/LeviDarkUI/` berisi `manifest.json`, `icon.png`,
      `liblevidarkui.so`, dan `resources/minecraft_resource_packs/Dark-UI-1.0.0/`
      (berisi `manifest.json`, `ui/`, `textures/`, `pack_icon.png`, dll).
- [ ] Mod tampil di daftar Mods dengan nama `LeviDarkUI`, author
      `lampuhazard`, versi `1.0.0`, ikon dan deskripsi benar.
- [ ] `mods/mods_config.json` memuat entri `LeviDarkUI` dengan
      `"enabled": true`.
- [ ] Uji negatif ditolak dengan pesan jelas:
  - ZIP rusak / bukan ZIP
  - tanpa `manifest.json` di root
  - `type` bukan `preload-native`
  - `name` berisi `/` atau karakter tidak valid
  - `entry` tidak ada di arsip atau bukan `.so`
- [ ] Uji impor ulang (ubah `version` manifest sementara, mis. `1.0.1`):
      dialog overwrite muncul; `manifest.json`, `liblevidarkui.so`, dan file
      di `overwrite_files`/`overwrite_folders` terganti; `data/`/`config/` yang
      sudah ada tetap.
- [ ] Hapus mod dari launcher: folder `mods/LeviDarkUI/` hilang.

## 3. Uji Runtime (`adb logcat`)

```bash
adb logcat -c
# jalankan game lewat LeviLauncher, lalu:
adb logcat -s LeviDarkUI Preloader
```

- [ ] Saat launch, Preloader memuat mod; log tag `LeviDarkUI` menampilkan
      `load: LeviDarkUI native mod`.
- [ ] Log `context:` menampilkan `id`, `name`, `author`, `version`, `entry`,
      `modRoot`, `dataDir`, `configDir`, `resourceDir` yang masuk akal.
- [ ] Log `enable:` muncul dan menyebut pack dipasang LeviLauncher.
- [ ] Tidak ada crash, `UnsatisfiedLinkError`, atau error `dlopen`.
- [ ] Matikan mod di launcher lalu launch ulang: mod tidak dimuat (tidak ada
      log `load`).
- [ ] Aktifkan kembali, launch, lalu keluar game: log `disable` diikuti
      `unload` (urutan terbalik).

## 4. Uji Bootstrap Pack (LeviLauncher v1.5.19+)

- [ ] Log/launch trace LeviLauncher menampilkan
      `Prepared 1 bundled native-mod pack(s)` / `Bundled native-mod packs
      synchronized`.
- [ ] Di game data instance (internal dan/atau eksternal sesuai profil) ada
      `resource_packs/levilauncher_rp_c273e4b7_3dd8_4926_9fc3_8ef42b4a193f/`
      berisi `manifest.json`, `ui/`, dan `textures/`.
- [ ] `minecraftpe/global_resource_packs.json` memuat objek dengan
      `pack_id` `c273e4b7-3dd8-4926-9fc3-8ef42b4a193f` dan version `[1,0,0]`.
- [ ] `minecraftpe/levilauncher_bundled_mod_packs.json` mencatat `mod_id`
      `LeviDarkUI` dan pack di atas.
- [ ] Saat game dibuka, tampilan UI berubah menjadi tema gelap Dark UI tanpa
      langkah aktivasi manual.
- [ ] Nonaktifkan mod di launcher lalu launch ulang: pack di
      `resource_packs/levilauncher_rp_*` dan entrinya di
      `global_resource_packs.json` hilang; UI kembali vanilla.
- [ ] Hapus mod lalu launch ulang: tidak ada pack/state tersisa.
- [ ] Dengan Version Isolation aktif, instance lain tidak mendapat pack atau
      perubahan UI; dengan isolasi nonaktif, perilaku mengikuti game data
      bersama yang dikelola launcher (catat hasilnya).
- [ ] Jika launcher lebih lama dari v1.5.19: tema tidak berubah dan folder
      `resources/` diabaikan (gunakan impor `.mcpack` biasa).

## 5. Matriks Perangkat

| Kasus | Isolasi off | Isolasi on |
| --- | --- | --- |
| Impor `.mcmod` | [ ] | [ ] |
| Load + enable + log | [ ] | [ ] |
| Pack terpasang & tema tampil | [ ] | [ ] |
| Disable lalu launch ulang (cleanup) | [ ] | [ ] |
| Uninstall → tidak ada residue | [ ] | [ ] |
| Instance lain tidak terpengaruh | [ ] | [ ] |

Versi Bedrock yang diuji: `1.26.71.1` (wajib), `1.26.70.03` (bila tersedia).

## 6. Batasan Tahap Ini

- Pemasangan pack sepenuhnya bergantung pada LeviLauncher Android v1.5.19+;
  Preloader sendiri tidak menyediakan API resource pack dan mod native tidak
  menyalin file game.
- `lip.toml` sudah disiapkan, tetapi belum ada rilis publik sehingga repo belum
  terdaftar di katalog LeviMC (`content/mods/repos.txt`).
- `.levipack` belum dibuat/diuji.
- Hook UI internal tidak dikerjakan selama pack bawaan bekerja.
