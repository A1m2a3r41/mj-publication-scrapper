"""Zip a folder (keeping the folder itself as the top entry). Retries files that are briefly locked, e.g. while
antivirus scans freshly built files.   python make_zip.py <folder> <zip>"""
import sys
import time
import zipfile
from pathlib import Path


def read(path: Path) -> bytes:
    for attempt in range(20):
        try:
            return path.read_bytes()
        except PermissionError:
            time.sleep(0.5 * (attempt + 1))
    return path.read_bytes()


def main() -> int:
    src, dst = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(p for p in src.rglob("*") if p.is_file()):
            z.writestr(zipfile.ZipInfo.from_file(f, f.relative_to(src.parent)), read(f), zipfile.ZIP_DEFLATED)
    tmp.replace(dst)
    print(f"{dst} ({dst.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
