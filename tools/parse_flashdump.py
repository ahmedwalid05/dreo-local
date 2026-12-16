#!/usr/bin/env python3
"""Reconstruct the 128 KB flash tail (0x1E0000..0x200000) from ESPHome
`flashdump` logs (DUMPBEGIN..DUMPEND) and extract license.json offline."""
import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LINE_RE = re.compile(r"D:([0-9A-Fa-f]{6}):([0-9A-Fa-f]{64})")
END_RE = re.compile(r"DUMPEND lines=(\d+)")


def main():
    ap = argparse.ArgumentParser(description="Reconstruct 128 KB tail binary from flashdump ESPHome logs")
    ap.add_argument("log_file", help="Captured `esphome logs` text containing DUMPBEGIN..DUMPEND")
    ap.add_argument("--bin-out", required=True, help="Output 128 KB tail binary path")
    ap.add_argument("--license-out", help="Optional: also run extract_license.py and write license.json")
    args = ap.parse_args()

    text = open(args.log_file, "r", errors="replace").read()
    buf = bytearray(b"\xff" * 0x20000)
    seen = set()
    for m in LINE_RE.finditer(text):
        off = int(m.group(1), 16)
        chunk = bytes.fromhex(m.group(2))
        if 0 <= off <= 0x20000 - 32:
            buf[off:off + 32] = chunk
            seen.add(off)

    end_m = END_RE.search(text)
    expected = int(end_m.group(1)) if end_m else None
    print(f"Captured {len(seen)} non-blank 32-byte lines (expected={expected})")
    if expected is not None and len(seen) != expected:
        print("WARNING: line count mismatch — some log lines may have dropped; re-run Flash Dump Tail.",
              file=sys.stderr)

    out_dir = os.path.dirname(os.path.abspath(args.bin_out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(args.bin_out, "wb") as f:
        f.write(buf)
    print(f"Wrote 128 KB tail -> {args.bin_out}")

    if args.license_out:
        extractor = os.path.join(HERE, "extract_license.py")
        rc = subprocess.call([sys.executable, extractor, args.bin_out, "--out", args.license_out])
        sys.exit(rc)


if __name__ == "__main__":
    main()
