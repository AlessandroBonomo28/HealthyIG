# HealthyIG: Automated iOS IPA Patching Guide (No Ghidra / Cross-Platform)

This guide documents an automated alternative to manually patching the iOS `Instagram` binary in Ghidra. It works natively on **Windows, Linux, macOS, and WSL** using Python 3.10+ with **zero external dependencies**.

> Tested on **Instagram `458.0.0`** (iOS) sideloaded via **Sideloadly** on Windows (also compatible with **SideStore** and **AltStore**).

---

## Why Use `patch_ios_ipa.py`?
- **No Linux VM or Ghidra required**: parses ARM64 Mach-O headers directly and patches only read-only string sections (`__cstring`, `__const`, `__ustring`, `__rodata`), never touching ARM64 instructions or Objective-C selector tables.
- **Scans embedded Frameworks**: on newer Instagram builds (e.g., `458.0.0`), some endpoints live inside `Payload/Instagram.app/Frameworks/FBSharedFramework.framework/FBSharedFramework`. The script detects and patches both the main executable and embedded frameworks automatically.
- **Windows-safe repacking**: explicitly enforces Unix `0755` executable permissions inside the output `.ipa` archive so Windows NTFS never breaks the binary permissions.
- **Safety checks**: verifies `LC_ENCRYPTION_INFO_64` (`cryptid == 0`) to reject encrypted IPAs, strips `/Extensions` and `/PlugIns` for free Apple ID sideloading, and runs a full ZIP CRC check on the output.

---

## 1. Requirements
- **Python 3.10+** (`python --version`)
- A decrypted Instagram `.ipa` (e.g., from `decrypt.day` or another trusted decrypted IPA source)
- A sideloading tool: **[Sideloadly](https://sideloadly.io/)** (Windows/macOS, no local VPN needed), **[SideStore](https://sidestore.io/)**, or **[AltStore](https://altstore.io/)**

---

## 2. Build Your Patched `.ipa`

```bash
python patch_ios_ipa.py -v path/to/Instagram.ipa
```

This creates `HealthyIG-iOS.ipa` in the same folder in a few seconds.

### Optional flags
- `-o HealthyIG.ipa`: custom output file path
- `--preset ios-classic`: patch only the original 13 Ghidra endpoints
- `--keep-home`: keep the Home feed while blocking Explore and Reels
- `--block-stories`: also block the Stories tray (`feed/reels_tray/`)

---

## 3. Install on iPhone

### Option A: Sideloadly (Windows / macOS — simplest setup)
1. Install Sideloadly (on Windows, install the Apple **web versions** of iTunes and iCloud, not the Microsoft Store versions).
2. Connect your iPhone via USB, select `HealthyIG-iOS.ipa`, enter your full Apple ID email, and click **Start**.
3. On your iPhone:
   - Trust the developer profile in **Settings → General → VPN & Device Management**.
   - If prompted on first launch, enable **Developer Mode** in **Settings → Privacy & Security → Developer Mode** and reboot.

### Option B: SideStore
1. Transfer `HealthyIG-iOS.ipa` to the **Files** app on your iPhone.
2. Connect to Wi-Fi + SideStore's local VPN, open **SideStore → My Apps → `+`**, and select `HealthyIG-iOS.ipa` (choose **Remove Extensions** if prompted).

---

---

# HealthyIG: Guida Automatica Patch IPA iOS (Senza Ghidra) [ITALIANO]

Questa guida descrive la procedura automatizzata per generare l'`.ipa` iOS di HealthyIG direttamente su **Windows, Linux, macOS o WSL** tramite Python 3.10+, senza dover usare una VM Linux né Ghidra.

> Testato su **Instagram `458.0.0`** (iOS) installato tramite **Sideloadly** su Windows (compatibile anche con **SideStore** e **AltStore**).

## 1. Requisiti
- **Python 3.10+**
- Un file `Instagram.ipa` **decrittato** (es. da `decrypt.day`)
- **[Sideloadly](https://sideloadly.io/)**, **[SideStore](https://sidestore.io/)** o **[AltStore](https://altstore.io/)**

## 2. Generazione dell'IPA

```bash
python patch_ios_ipa.py -v percorso/Instagram.ipa
```

Lo script verifica che l'IPA sia decrittata (`cryptid == 0`), neutralizza gli endpoint di Home, Esplora e Reels sia nel binario principale `Instagram` sia nei framework interni (es. `FBSharedFramework`), rimuove `Extensions/PlugIns` e salva `HealthyIG-iOS.ipa` preservando i permessi Unix `0755` anche su Windows.

## 3. Installazione su iPhone
- **Con Sideloadly**: collega l'iPhone via USB, carica `HealthyIG-iOS.ipa`, inserisci l'email del tuo Apple ID e premi **Start**. Poi sull'iPhone autorizza il profilo in *Impostazioni → Generali → VPN e gestione dispositivi* e attiva *Modalità sviluppo* in *Impostazioni → Privacy e sicurezza* se richiesto.
- **Con SideStore**: trasferisci `HealthyIG-iOS.ipa` nell'app File dell'iPhone, apri SideStore e installalo dal pulsante `+`.
