"""Draws the app icon (the same 'MJ' tile as mj_ui/app.py) into app.ico at several sizes."""
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter


def tile(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    s = size / 64
    p.setBrush(QColor("#2563EB"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(2 * s, 2 * s, 60 * s, 60 * s), 14 * s, 14 * s)
    p.setPen(QColor("#FFFFFF"))
    f = QFont("Segoe UI")
    f.setPixelSize(max(int(29 * s), 6))
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "MJ")
    p.end()
    return img


def write_ico(path: Path, sizes=(16, 24, 32, 48, 64, 128, 256)) -> None:
    """ICO with PNG-compressed entries (supported since Windows Vista)."""
    import struct
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    pngs = []
    for n in sizes:
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        tile(n).save(buf, "PNG")
        pngs.append(bytes(ba))
    out = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    for n, data in zip(sizes, pngs):
        out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    path.write_bytes(out + b"".join(pngs))


if __name__ == "__main__":
    app = QGuiApplication(sys.argv[:1])
    target = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("app.ico"))
    write_ico(target)
    print(f"wrote {target}")
