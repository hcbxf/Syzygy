#!/usr/bin/env python3
"""Host verification tests for Syzygy M6.19-OPEN (SOBS v1.0)."""
import gzip
import pathlib
import re
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB_GZ_H = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else (ROOT / "build/u-boot-src/board/zte/zx279132_g7615/g7615_web_gz.h")
UIMG = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else (ROOT / "out/m619-universal-open-lan113-uimg.bin")
SIM_C = pathlib.Path(sys.argv[3]) if len(sys.argv) > 3 else (ROOT / "tests/test_m618_cfg_pool.c")
G7615A_UIMG = pathlib.Path(sys.argv[4]) if len(sys.argv) > 4 else (ROOT / "out/g7615a-universal-open-lan113-uimg.bin")


def test_gzip_web():
    txt = WEB_GZ_H.read_text(encoding="utf-8")
    gz_len = int(re.search(r"SYZYGY_WEB_GZ_LEN\s+(\d+)U", txt).group(1))
    hex_bytes = [int(x, 16) for x in re.findall(r"0x([0-9a-fA-F]{2})", txt)]
    assert len(hex_bytes) == gz_len, f"gz_len mismatch: {len(hex_bytes)} != {gz_len}"
    raw = gzip.decompress(bytes(hex_bytes))
    raw_len = len(raw)
    html = raw.decode("utf-8")
    assert "Syzygy Open Boot" in html
    assert "UBOOT-UIMAGE" in html
    assert "设备型号 / 硬件 VID" in html
    assert "d.vid" in html
    assert "G7615A" not in html, "generic M6.19 web UI must stay board-agnostic"
    assert "clear-fail" not in html
    assert "ptPre('zwrt-full')" in html
    assert "ptPre('openwrt-single-ubi')" in html
    web_src = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert "M6.17" not in web_src, "generic M6.19 web/index.html must not be replaced by old G7615A M6.17 UI"
    print(f"[PASS] Host Test 1: g7615_web_gz.h valid gzip ({gz_len} B -> {raw_len} B UTF-8 HTML)")


def test_uimage_7point(path, expect_name, markers=(), forbidden=(), expect_ip=(192, 168, 113, 1)):
    data = path.read_bytes()
    assert len(data) == 262144
    magic, hcrc, ts, dsize, load, ep, dcrc, os_t, arch, itype, comp = struct.unpack(">IIIIIIIBBBB", data[:32])
    name = data[32:64].split(b"\x00", 1)[0].decode("ascii")
    assert magic == 0x27051956, f"bad magic 0x{magic:x}"
    assert arch == 22, f"bad arch {arch}"
    assert itype in (1, 2, 5), f"bad type {itype}"
    assert comp == 0
    assert dsize > 0 and 64 + dsize <= 262144
    hdr = bytearray(data[:64])
    hdr[4:8] = b"\x00\x00\x00\x00"
    assert (zlib.crc32(hdr) & 0xFFFFFFFF) == hcrc, "header CRC32 mismatch"
    assert (zlib.crc32(data[64 : 64 + dsize]) & 0xFFFFFFFF) == dcrc, "data CRC32 mismatch"
    assert name == expect_name, f"unexpected name {name} (want {expect_name})"
    payload = data[64 : 64 + dsize]
    rec_matches = [m.start() for m in re.finditer(b"G7615IP\x00.{4}\x00\x00\x00\x00", payload, re.S)]
    assert len(rec_matches) == 1, f"expected 1 G7615IP record, found {len(rec_matches)}"
    off = 64 + rec_matches[0]
    ip = list(data[off + 8 : off + 12])
    assert ip == list(expect_ip), f"unexpected default IP {ip} (want {list(expect_ip)})"
    for marker in markers:
        assert marker in payload, f"{path.name}: missing expected marker {marker!r}"
    for marker in forbidden:
        assert marker not in payload, f"{path.name}: unexpected cross-board marker {marker!r}"
    print(f"[PASS] Host Test 2: {expect_name} uImage 7-point CRC32 + unique G7615IP (dsize={dsize} B, headroom={262144 - 64 - dsize} B)")


def test_dynamic_fence_math():
    fmin = 0x00D00000
    bbt = 0x00100000
    cap = 0x1FF00000
    for mib, want in [(128, 0x07F00000), (256, 0x0FF00000), (512, 0x1FF00000)]:
        dyn = (mib << 20) - bbt
        got = min(dyn, cap) if (mib << 20) > fmin + bbt else fmin
        assert got == want, f"size={mib} MiB -> 0x{got:x} != 0x{want:x}"
    print("[PASS] Host Test 3: Dynamic FENCE_MAX math verified (128M->0x07f00000, 256M->0x0ff00000, 512M->0x1ff00000)")


def test_74hc595_state_machine():
    with tempfile.TemporaryDirectory() as td:
        src = pathlib.Path(td) / "led_test.c"
        exe = pathlib.Path(td) / "led_test"
        src.write_text(
            "#include <assert.h>\n"
            "#include <stdio.h>\n"
            "#include \"g7615_led.h\"\n"
            "int main(void) {\n"
            "  unsigned short s = 0x7fff;\n"
            "  const unsigned short wps = 1u << 3, lan1 = 1u << 10;\n"
            "  assert(!(s & wps) == 0 && !(s & lan1) == 0);\n"
            "  s = g7615_led_74hc595_apply(s, wps, true);\n"
            "  assert(s == 0x7ff7);\n"
            "  s = g7615_led_74hc595_apply(s, lan1, true);\n"
            "  assert(s == 0x7bf7);\n"
            "  s = g7615_led_74hc595_apply(s, wps, false);\n"
            "  assert(s == 0x7bff);\n"
            "  s = g7615_led_74hc595_apply(s, lan1, false);\n"
            "  assert(s == 0x7fff);\n"
            "  s = g7615_led_74hc595_apply(0x7fff, 1u << 15, false);\n"
            "  assert(s == 0x7fff);\n"
            "  s = g7615_led_74hc595_apply(0x0000, 1u << 15, true);\n"
            "  assert(s == 0x0000);\n"
            "  puts(\"ok\");\n"
            "  return 0;\n"
            "}\n",
            encoding="utf-8",
        )
        subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-I",
                        str(ROOT / "uboot-overlay/include"), str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    print("[PASS] Host Test 4: G7615A 74HC595 active-low state transitions & 15-bit mask verified")


def test_g7615a_source_support():
    cfg = (ROOT / "uboot-overlay/board/zte/zx279132_g7615/syzygy_board_config.h").read_text(encoding="utf-8")
    assert 'SYZYGY_BOARD_MODEL' in cfg and '"ZTE G7615A (ZX279132)"' in cfg
    assert 'SYZYGY_BOARD_VID' in cfg and '139U' in cfg
    assert 'SYZYGY_LED_74HC595' in cfg and '0x7fffU' in cfg

    defcfg = (ROOT / "uboot-overlay/configs/zte_g7615a_defconfig").read_text(encoding="utf-8")
    assert 'CONFIG_TARGET_ZTE_G7615A=y' in defcfg
    assert 'CONFIG_DEFAULT_DEVICE_TREE="zx279132-g7615a"' in defcfg
    assert 'CONFIG_SYS_PROMPT="G7615A-Boot> "' in defcfg

    g7615a_hdr = (ROOT / "uboot-overlay/include/configs/zte_g7615a.h").read_text(encoding="utf-8")
    assert 'ipaddr=192.168.1.1' in g7615a_hdr and 'serverip=192.168.1.108' in g7615a_hdr
    g7615_v1_hdr = (ROOT / "uboot-overlay/include/configs/zte_g7615_v1.h").read_text(encoding="utf-8")
    assert 'ipaddr=192.168.113.1' in g7615_v1_hdr and 'serverip=192.168.113.108' in g7615_v1_hdr
    assert 'SYZYGY_DEFAULT_RECOVERY_IP_STR' in cfg and '"192.168.1.1"' in cfg
    assert '"192.168.113.1"' in cfg

    dts = (ROOT / "uboot-overlay/arch/arm/dts/zx279132-g7615a.dts").read_text(encoding="utf-8")
    assert 'model = "ZTE G7615A (ZX279132)";' in dts
    assert '"zte,g7615a-m6"' in dts

    kconfig = (ROOT / "uboot-overlay/board/zte/zx279132_g7615/Kconfig").read_text(encoding="utf-8")
    assert 'TARGET_ZTE_G7615A' in kconfig and 'default "zte_g7615a"' in kconfig
    makefile = (ROOT / "uboot-overlay/board/zte/zx279132_g7615/Makefile").read_text(encoding="utf-8")
    assert 'g7615_led.o' in makefile
    patch = (ROOT / "uboot-overlay/patches/0001-zte-zx279132-kconfig-makefile.patch").read_text(encoding="utf-8")
    assert 'config TARGET_ZTE_G7615A' in patch
    assert 'dtb-$(CONFIG_TARGET_ZTE_G7615A) += zx279132-g7615a.dtb' in patch

    ll = (ROOT / "uboot-overlay/board/zte/zx279132_g7615/lowlevel_init.S").read_text(encoding="utf-8")
    assert '#ifndef CONFIG_TARGET_ZTE_G7615A' in ll
    assert 'NEVER direct-drive GPIO 38' in ll

    board = (ROOT / "uboot-overlay/board/zte/zx279132_g7615/g7615.c").read_text(encoding="utf-8")
    assert 'G7615A Keys (act-low):' in board and 'G7615A 74HC595 LEDs:' in board
    assert 'disabled on G7615A (74HC595 auto-driven)' in board
    led = (ROOT / "uboot-overlay/board/zte/zx279132_g7615/g7615_led.c").read_text(encoding="utf-8")
    assert 'SYZYGY_LED_WPS_74HC595_BIT' in led and 'SYZYGY_LED_LAN1_74HC595_BIT' in led
    assert 'led_74hc595_set_mask' in led

    httpd = (ROOT / "uboot-overlay/board/zte/zx279132_g7615/g7615_httpd.c").read_text(encoding="utf-8")
    assert 'SYZYGY_DEFAULT_RECOVERY_IP_STR' in httpd
    for fname in ("g7615a-mtd1-uboot.bin", "g7615a-mtd3-paramtag.bin", "g7615a-wlan-cu-ct.bin",
                  "g7615a-factory-13m.bin", "g7615a-m6-slot-768k.bin", "g7615a-part.bin", "g7615a-raw.bin"):
        assert fname in httpd, f"missing G7615A dump filename {fname}"
    assert 'Rebooting G7615A...' in httpd
    assert 'g7615_led_wps_is_on()' in httpd

    build = (ROOT / "scripts/build.sh").read_text(encoding="utf-8")
    assert 'zte_g7615a_defconfig' in build
    assert 'g7615a-universal-open-lan113-uimg' in build
    assert 'g7615a-install-uboot' in build
    assert 'BOARD_NAME="G7615A" BOARD_74HC595=1' in build
    assert 'BOARD_DEFAULT_IP=192.168.1.1' in build
    bin_build = (ROOT / "installer/build-installer.sh").read_text(encoding="utf-8")
    assert 'SYZYGY_BOARD_NAME' in bin_build and 'SYZYGY_BOARD_74HC595' in bin_build
    assert 'BOARD_DEFAULT_IP' in bin_build and 'SYZYGY_DEFAULT_RECOVERY_IP_STR' in bin_build
    inst = (ROOT / "installer/g7615-install-uboot.c").read_text(encoding="utf-8")
    assert 'SYZYGY_BOARD_NAME' in inst and 'SYZYGY_BOARD_74HC595' in inst
    assert 'SYZYGY_DEFAULT_RECOVERY_IP_STR' in inst
    print("[PASS] Host Test 5: G7615A board profile, DTS, Kconfig, LED wiring, build pipeline & strings verified")


def test_installer_board_labels():
    with tempfile.TemporaryDirectory() as td:
        tdir = pathlib.Path(td)
        (tdir / "m612_embedded.h").write_text(
            "#ifndef __M612_EMBEDDED_H__\n"
            "#define __M612_EMBEDDED_H__\n"
            "#include <stddef.h>\n"
            "#include <stdint.h>\n"
            "static const size_t g_m612_uimg_len = 262144U;\n"
            "static const uint8_t g_m612_uimg[262144] = {0};\n"
            "#endif\n",
            encoding="utf-8",
        )
        for name, hc595, default_ip in (("G7615 V1", 0, "192.168.113.1"), ("G7615A", 1, "192.168.1.1")):
            exe = tdir / f"installer-{hc595}"
            subprocess.run(
                [
                    "gcc", "-Os", "-Wall", "-Wextra", "-Werror",
                    f'-DSYZYGY_BOARD_NAME="{name}"',
                    f"-DSYZYGY_BOARD_74HC595={hc595}",
                    "-I", str(tdir),
                    str(ROOT / "installer/g7615-install-uboot.c"),
                    "-o", str(exe),
                ],
                check=True,
            )
            res = subprocess.run([str(exe), "--help"], capture_output=True, text=True)
            out = res.stdout + res.stderr
            assert f"{name} One-Command Dual-Slot Undying U-Boot Installer" in out, out
            assert f"--ip      {default_ip}" in out, out
    print("[PASS] Host Test 6: G7615 V1 & G7615A installer variants compile and report board identity")


def test_cfg_pool_simulator():
    with tempfile.TemporaryDirectory() as td:
        exe = pathlib.Path(td) / "test_cfg_pool"
        subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", str(SIM_C), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    test_gzip_web()
    test_uimage_7point(
        UIMG, "G7615-M6.19-OPEN",
        (b"G7615 V1", b"SOBS-1.0", b"M6.19-OPEN"),
        (b"G7615A", b"74HC595", b"g7615a-"),
    )
    test_dynamic_fence_math()
    test_74hc595_state_machine()
    test_g7615a_source_support()
    test_installer_board_labels()
    test_uimage_7point(
        G7615A_UIMG, "G7615A-M6.19-OPEN",
        (
            b"G7615A (ZX279132, VID=139) M6.19-OPEN",
            b"G7615A 74HC595 LEDs:",
            b"G7615A-Boot> ",
            b"ZTE G7615A (ZX279132)",
            b"disabled on G7615A (74HC595 auto-driven)",
            b"g7615a-mtd1-uboot.bin",
            b"SOBS-1.0",
        ),
        (b"G7615 V1", b"VID=141", b"G7615-V1-M6"),
        expect_ip=(192, 168, 1, 1),
    )
    test_cfg_pool_simulator()
    print("=== ALL M6.19 HOST UNIT TESTS PASSED ===")
