# HealthyIG: Automated iOS IPA Patching Guide (No Ghidra + Logout Fix)

This guide documents an automated alternative to manually patching the iOS `Instagram` binary in Ghidra, plus an optional rootless build mode that fixes the **iOS force-quit logout issue (#7)**.

> Tested end-to-end on a real iPhone with **Instagram `458.0.0`** sideloaded via **Sideloadly** on Windows (also compatible with **SideStore** and **AltStore**).

---

## Two Modes Available

| Mode | Command | Requirements | Fixes Force-Quit Logout (#7)? |
| :--- | :--- | :--- | :--- |
| **Quick Mode** (3 sec) | `python patch_ios_ipa.py -v Instagram.ipa` | Python 3.10+ (Windows, Linux, macOS, WSL) | No |
| **No-Logout Mode** (recommended) | `./build_ios_nologout.sh Instagram.ipa` | Linux or WSL2 (`git`, `curl`, `make`, `perl`, `python3`; **no `sudo` required**) | **Yes** (injects `HealthyIGSideloadFix.dylib`) |

---

## Why Use `patch_ios_ipa.py`?
- **No Linux VM or Ghidra required** in Quick Mode: parses ARM64 Mach-O headers directly and patches only read-only string sections (`__cstring`, `__const`, `__ustring`, `__rodata`), never touching ARM64 instructions or Objective-C selector tables.
- **Scans embedded Frameworks**: on newer Instagram builds (e.g., `458.0.0`), some endpoints live inside `Payload/Instagram.app/Frameworks/FBSharedFramework.framework/FBSharedFramework`. The script detects and patches both the main executable and embedded frameworks automatically.
- **Windows-safe repacking**: explicitly enforces Unix `0755` executable permissions inside the output `.ipa` archive so Windows NTFS never breaks the binary permissions.
- **Anti-logout runtime fix (`HealthyIGSideloadFix.dylib`)**: based on MIT-licensed `opa334/IGSideloadFix`, dynamically resolves the sideloaded `Keychain Access Group`, redirects unauthorized `App Group Containers` to `Documents/FakeGroupContainers`, and avoids expired TestFlight beta alerts — without version-fragile Swift hooks.

---

## 1. Quick Mode (Windows / Linux / macOS / WSL)

```bash
python patch_ios_ipa.py -v path/to/Instagram.ipa
```

Optional flags:
- `-o HealthyIG.ipa`: custom output file path
- `--preset ios-classic`: patch only the original 13 Ghidra endpoints
- `--keep-home`: keep the Home feed while blocking Explore and Reels
- `--block-stories`: also block the Stories tray (`feed/reels_tray/`)

---

## 2. No-Logout Mode (Linux / WSL2 — Fixes Issue #7)

```bash
chmod +x build_ios_nologout.sh
./build_ios_nologout.sh path/to/Instagram.ipa
```

On first run, the script downloads a rootless Theos toolchain and iOS SDK into `~/.healthyig-theos` (no `sudo` needed), compiles `HealthyIGSideloadFix.dylib` for ARM64, injects it via `LC_LOAD_DYLIB`, and outputs `HealthyIG-iOS-NoLogout.ipa`.

---

## 3. Install on iPhone

### Option A: Sideloadly (Windows / macOS — simplest setup)
1. Install **[Sideloadly](https://sideloadly.io/)** (on Windows, install the Apple **web versions** of iTunes and iCloud, not the Microsoft Store versions).
2. Connect your iPhone via USB, select `HealthyIG-iOS.ipa` (or `HealthyIG-iOS-NoLogout.ipa`), enter your full Apple ID email, and click **Start**.
3. On your iPhone:
   - Trust the developer profile in **Settings → General → VPN & Device Management**.
   - If prompted on first launch, enable **Developer Mode** in **Settings → Privacy & Security → Developer Mode** and reboot.

### Option B: SideStore
1. Transfer the generated `.ipa` to the **Files** app on your iPhone.
2. Connect to Wi-Fi + SideStore's local VPN, open **SideStore → My Apps → `+`**, and select the `.ipa`:
   - Quick Mode: choose **Remove Extensions**.
   - No-Logout Mode: choose **Keep App Extensions (Use Main Profile)**.

---

---

# HealthyIG: Guida Automatica Patch IPA iOS (Senza Ghidra + Fix Anti-Logout) [ITALIANO]

Questa guida descrive la procedura automatizzata per generare l'`.ipa` iOS di HealthyIG senza VM Linux né Ghidra, con la modalità opzionale che risolve anche il **bug del logout alla chiusura forzata dell'app su iOS (Issue #7)**.

> Testato su iPhone reale con **Instagram `458.0.0`** tramite **Sideloadly** su Windows (compatibile anche con **SideStore** e **AltStore**).

## 1. Modalità Rapida (Windows / Linux / macOS / WSL — 3 secondi)

```bash
python patch_ios_ipa.py -v percorso/Instagram.ipa
```

## 2. Modalità Anti-Logout (Linux / WSL2 — risolve Issue #7)

```bash
chmod +x build_ios_nologout.sh
./build_ios_nologout.sh percorso/Instagram.ipa
```

Alla prima esecuzione scarica in modo isolato Theos e l'SDK iOS in `~/.healthyig-theos` (senza `sudo`), compila `HealthyIGSideloadFix.dylib`, lo inietta nell'app e genera `HealthyIG-iOS-NoLogout.ipa` preservando il login anche dopo lo swipe-up dallo switcher iOS.

## 3. Installazione su iPhone
- **Con Sideloadly**: collega l'iPhone via USB, carica l'`.ipa`, inserisci l'email del tuo Apple ID e premi **Start**. Poi autorizza il profilo in *Impostazioni → Generali → VPN e gestione dispositivi* e attiva *Modalità sviluppo* in *Impostazioni → Privacy e sicurezza* se richiesto.
- **Con SideStore**: trasferisci l'`.ipa` nell'app File dell'iPhone, apri SideStore e installalo dal pulsante `+`.
