#!/usr/bin/env bash
# Syzygy Open Boot Standard (SOBS v1.0) — One-Command Reproducible Build
#
# Produces BOTH official deliverables for BOTH board profiles directly from
# open-source code:
#   G7615 V1:
#     1) out/m619-universal-open-lan113-uimg-<STAMP>.bin  (256 KiB Web UI online-upgrade uImage)
#     2) out/g7615-install-uboot-<STAMP>                  (static ARM64 root-shell one-command installer)
#   G7615A (VID=139, 74HC595 LEDs):
#     3) out/g7615a-universal-open-lan113-uimg-<STAMP>.bin
#     4) out/g7615a-install-uboot-<STAMP>
#
# Environment overrides:
#   UBOOT_SRC=/path/to/u-boot-v2025.01   Reuse an existing clean U-Boot v2025.01 checkout (offline mode)
#   UBOOT_REPO=https://...               Custom upstream U-Boot git mirror
#   JOBS=4                               Parallel make jobs (default: min(nproc, 4))
#   STAMP=YYYYMMDD                       Release date stamp (default: system date +%Y%m%d)
#   SKIP_TESTS=1                         Skip host unit tests & zero-wear simulator
#   USE_CCACHE=1                         Compile through ccache (CCACHE_DIR defaults to ~/.cache/ccache)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STAMP="${STAMP:-$(date +%Y%m%d)}"
NCPU="$(nproc 2>/dev/null || echo 4)"
JOBS="${JOBS:-$(( NCPU < 4 ? NCPU : 4 ))}"
CROSS_COMPILE="${CROSS_COMPILE:-aarch64-linux-gnu-}"
UBOOT_TAG="v2025.01"
UBOOT_REPO="${UBOOT_REPO:-https://source.denx.de/u-boot/u-boot.git}"
WORK_SRC="${ROOT}/build/u-boot-src"
WORK_BLD="${ROOT}/build/u-boot-out"
WORK_BLD_A="${ROOT}/build/u-boot-out-g7615a"
OUT="${ROOT}/out"

for tool in "${CROSS_COMPILE}gcc" mkimage dtc bison flex python3 patch; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "FATAL: missing required build tool: $tool" >&2
    exit 1
  }
done

MAKE_FLAGS=(-C "$WORK_SRC" CROSS_COMPILE="$CROSS_COMPILE")
if [ "${USE_CCACHE:-0}" -eq 1 ]; then
  command -v ccache >/dev/null 2>&1 || {
    echo "FATAL: USE_CCACHE=1 requires ccache" >&2
    exit 1
  }
  export CCACHE_DIR="${CCACHE_DIR:-${HOME}/.cache/ccache}"
  export CCACHE_MAXSIZE="${CCACHE_MAXSIZE:-500M}"
  export CCACHE_COMPILERCHECK="${CCACHE_COMPILERCHECK:-content}"
  mkdir -p "$CCACHE_DIR"
  MAKE_FLAGS+=("CC=ccache ${CROSS_COMPILE}gcc")
  echo "=== ccache enabled: CCACHE_DIR=${CCACHE_DIR}, max=${CCACHE_MAXSIZE} ==="
fi

mkdir -p "${ROOT}/build" "$OUT"

echo "=== [1/7] Preparing clean mainline U-Boot ${UBOOT_TAG} source tree ==="
if [ -n "${UBOOT_SRC:-}" ]; then
  echo "Using UBOOT_SRC=${UBOOT_SRC} -> syncing clean working copy into ${WORK_SRC}"
  rm -rf "$WORK_SRC"
  if [ -d "${UBOOT_SRC}/.git" ]; then
    git clone --no-hardlinks --branch "$UBOOT_TAG" --single-branch "$UBOOT_SRC" "$WORK_SRC" 2>/dev/null \
      || git clone --no-hardlinks "$UBOOT_SRC" "$WORK_SRC"
    git -C "$WORK_SRC" checkout -f "$UBOOT_TAG" 2>/dev/null || git -C "$WORK_SRC" checkout -f HEAD
    git -C "$WORK_SRC" clean -fdx
  else
    cp -a "$UBOOT_SRC" "$WORK_SRC"
  fi
elif [ ! -d "${WORK_SRC}/.git" ]; then
  echo "Cloning upstream U-Boot ${UBOOT_TAG} from ${UBOOT_REPO}..."
  git clone --depth 1 --branch "$UBOOT_TAG" "$UBOOT_REPO" "$WORK_SRC"
else
  echo "Resetting cached ${WORK_SRC} to clean ${UBOOT_TAG}..."
  git -C "$WORK_SRC" reset --hard HEAD
  git -C "$WORK_SRC" clean -fdx
fi

echo "=== [2/7] Applying upstream hook patch & Syzygy board overlay ==="
patch -d "$WORK_SRC" -p1 < "${ROOT}/uboot-overlay/patches/0001-zte-zx279132-kconfig-makefile.patch"
cp -a "${ROOT}/uboot-overlay/arch/." "${WORK_SRC}/arch/"
cp -a "${ROOT}/uboot-overlay/board/." "${WORK_SRC}/board/"
cp -a "${ROOT}/uboot-overlay/configs/." "${WORK_SRC}/configs/"
cp -a "${ROOT}/uboot-overlay/drivers/." "${WORK_SRC}/drivers/"
cp -a "${ROOT}/uboot-overlay/include/." "${WORK_SRC}/include/"

echo "=== [3/7] Generating deterministic gzip -9 Web Recovery UI header ==="
WEB_GZ_H="${WORK_SRC}/board/zte/zx279132_g7615/g7615_web_gz.h"
python3 "${ROOT}/scripts/gen_web_gz.py" "${ROOT}/web/index.html" "$WEB_GZ_H"

echo "=== [4/7] Building mainline U-Boot 2025.01 (G7615 V1, M6.19-OPEN, -j${JOBS}) ==="
rm -rf "$WORK_BLD"
mkdir -p "$WORK_BLD"
make "${MAKE_FLAGS[@]}" O="$WORK_BLD" zte_g7615_v1_defconfig
make "${MAKE_FLAGS[@]}" O="$WORK_BLD" -j"$JOBS" u-boot.bin

cp "${WORK_BLD}/u-boot.bin" "${OUT}/m619-raw.bin"
mkimage -A arm64 -O u-boot -T standalone -C none -a 0x81000000 -e 0x81000000 \
  -n 'G7615-M6.19-OPEN' -d "${OUT}/m619-raw.bin" "${OUT}/m619-unpadded.uimg"

SZ="$(stat -c %s "${OUT}/m619-unpadded.uimg")"
FREE="$((262144 - SZ))"
echo "=== M6.19-OPEN SIZE: ${SZ} B / 262144 B (HEADROOM: ${FREE} B) ==="
if [ "$SZ" -gt 262144 ]; then
  echo "FATAL: uImage exceeds 256 KiB slot limit (${SZ} > 262144)!" >&2
  exit 1
fi

UIMG_DATED="${OUT}/m619-universal-open-lan113-uimg-${STAMP}.bin"
UIMG_LATEST="${OUT}/m619-universal-open-lan113-uimg.bin"
dd if=/dev/zero bs=262144 count=1 2>/dev/null | tr '\000' '\377' > "$UIMG_LATEST"
dd if="${OUT}/m619-unpadded.uimg" of="$UIMG_LATEST" conv=notrunc 2>/dev/null
cp "$UIMG_LATEST" "$UIMG_DATED"

echo "=== [5/7] Building mainline U-Boot 2025.01 (G7615A, M6.19-OPEN, -j${JOBS}) ==="
rm -rf "$WORK_BLD_A"
mkdir -p "$WORK_BLD_A"
make "${MAKE_FLAGS[@]}" O="$WORK_BLD_A" zte_g7615a_defconfig
make "${MAKE_FLAGS[@]}" O="$WORK_BLD_A" -j"$JOBS" u-boot.bin

cp "${WORK_BLD_A}/u-boot.bin" "${OUT}/g7615a-raw.bin"
mkimage -A arm64 -O u-boot -T standalone -C none -a 0x81000000 -e 0x81000000 \
  -n 'G7615A-M6.19-OPEN' -d "${OUT}/g7615a-raw.bin" "${OUT}/g7615a-unpadded.uimg"

A_SZ="$(stat -c %s "${OUT}/g7615a-unpadded.uimg")"
A_FREE="$((262144 - A_SZ))"
echo "=== G7615A M6.19-OPEN SIZE: ${A_SZ} B / 262144 B (HEADROOM: ${A_FREE} B) ==="
if [ "$A_SZ" -gt 262144 ]; then
  echo "FATAL: G7615A uImage exceeds 256 KiB slot limit (${A_SZ} > 262144)!" >&2
  exit 1
fi

A_UIMG_DATED="${OUT}/g7615a-universal-open-lan113-uimg-${STAMP}.bin"
A_UIMG_LATEST="${OUT}/g7615a-universal-open-lan113-uimg.bin"
dd if=/dev/zero bs=262144 count=1 2>/dev/null | tr '\000' '\377' > "$A_UIMG_LATEST"
dd if="${OUT}/g7615a-unpadded.uimg" of="$A_UIMG_LATEST" conv=notrunc 2>/dev/null
cp "$A_UIMG_LATEST" "$A_UIMG_DATED"

echo "=== [6/7] Building static ARM64 one-command root-shell installers ==="
INST_DATED="${OUT}/g7615-install-uboot-${STAMP}"
INST_LATEST="${OUT}/g7615-install-uboot"
CROSS_COMPILE="$CROSS_COMPILE" "${ROOT}/installer/build-installer.sh" "$UIMG_LATEST" "$INST_LATEST"
cp "$INST_LATEST" "$INST_DATED"

A_INST_DATED="${OUT}/g7615a-install-uboot-${STAMP}"
A_INST_LATEST="${OUT}/g7615a-install-uboot"
CROSS_COMPILE="$CROSS_COMPILE" BOARD_NAME="G7615A" BOARD_74HC595=1 BOARD_DEFAULT_IP=192.168.1.1 \
  "${ROOT}/installer/build-installer.sh" "$A_UIMG_LATEST" "$A_INST_LATEST"
cp "$A_INST_LATEST" "$A_INST_DATED"

if [ "${SKIP_TESTS:-0}" -ne 1 ]; then
  echo "=== [7/7] Running host verification & zero-wear cfg pool simulator ==="
  python3 "${ROOT}/tests/test_m619_host.py" "$WEB_GZ_H" "$UIMG_LATEST" "${ROOT}/tests/test_m618_cfg_pool.c" "$A_UIMG_LATEST"
fi

(
  cd "$OUT"
  sha256sum \
    "$(basename "$UIMG_DATED")" \
    "$(basename "$INST_DATED")" \
    "$(basename "$A_UIMG_DATED")" \
    "$(basename "$A_INST_DATED")" \
    > SHA256SUMS
)
echo "=== BUILD COMPLETE: ${OUT} ==="
cat "${OUT}/SHA256SUMS"
