#!/usr/bin/env bash
# Rootless Linux/WSL2 builder that compiles HealthyIGSideloadFix.dylib with
# Theos (no sudo required) and injects it into HealthyIG-iOS-NoLogout.ipa to
# fix the iOS force-quit logout issue (#7).

set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
THEOS_DIR="${HEALTHYIG_THEOS:-$HOME/.healthyig-theos}"

if [[ $# -lt 1 ]]; then
  printf 'Usage: %s <path/to/Instagram.ipa> [path/to/output.ipa]\n' "$0" >&2
  exit 1
fi

INPUT_IPA="$1"
OUTPUT_IPA="${2:-}"

if [[ ! -f "$INPUT_IPA" ]]; then
  printf 'error: source IPA not found: %s\n' "$INPUT_IPA" >&2
  exit 1
fi

theos_ready() {
  [[ -x "$THEOS_DIR/toolchain/linux/iphone/bin/clang" ]] &&
    compgen -G "$THEOS_DIR/sdks/iPhoneOS*.sdk" >/dev/null &&
    [[ -f "$THEOS_DIR/makefiles/common.mk" ]]
}

if ! theos_ready; then
  printf '[HealthyIG] Installing rootless Theos toolchain into %s (no sudo required)...\n' "$THEOS_DIR"
  if [[ ! -f "$THEOS_DIR/makefiles/common.mk" ]]; then
    rm -rf "$THEOS_DIR"
    git clone --recursive --depth 1 https://github.com/theos/theos.git "$THEOS_DIR"
  fi
  mkdir -p "$THEOS_DIR/toolchain"
  if [[ ! -x "$THEOS_DIR/toolchain/linux/iphone/bin/clang" ]]; then
    ARCH="$(uname -m)"
    curl --fail --location --retry 3 --show-error --silent \
      "https://github.com/L1ghtmann/llvm-project/releases/latest/download/iOSToolchain-${ARCH}.tar.xz" \
      | tar -xJ -C "$THEOS_DIR/toolchain/"
  fi
  if ! compgen -G "$THEOS_DIR/sdks/iPhoneOS*.sdk" >/dev/null; then
    THEOS="$THEOS_DIR" "$THEOS_DIR/bin/install-sdk" latest
  fi
fi

BUILD_TMP="$(mktemp -d)"
trap 'rm -rf "$BUILD_TMP"' EXIT
cp -r "$SCRIPT_DIR/ios_sideload_fix/"* "$BUILD_TMP/"

printf '[HealthyIG] Compiling HealthyIGSideloadFix.dylib (ARM64)...\n'
THEOS="$THEOS_DIR" make -C "$BUILD_TMP" clean all FINALPACKAGE=1

DYLIB_PATH="$BUILD_TMP/.theos/obj/HealthyIGSideloadFix.dylib"
CMD=(python3 "$SCRIPT_DIR/patch_ios_ipa.py" -v --sideload-fix "$DYLIB_PATH" "$INPUT_IPA")
if [[ -n "$OUTPUT_IPA" ]]; then
  CMD+=(-o "$OUTPUT_IPA")
fi

"${CMD[@]}"
