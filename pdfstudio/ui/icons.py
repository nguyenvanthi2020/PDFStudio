"""Nạp icon SVG thành QIcon (nhiều kích thước, sắc nét trên màn hình HiDPI)."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..icons_svg import APP_ICON, APP_ICON_SMALL, INK, svg

_SIZES = (16, 20, 24, 32, 48, 64)


def _ink_color() -> str:
    """Nét icon sáng lên khi Windows dùng giao diện tối."""
    app = QGuiApplication.instance()
    if app is not None:
        bg = app.palette().color(QPalette.Window)
        if bg.lightness() < 110:
            return "#e2e8f0"
    return INK


def _render(data: str, size: int) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(data.encode("utf-8")))
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    renderer.render(p, QRectF(0, 0, size, size))
    p.end()
    return pm


@lru_cache(maxsize=None)
def icon(name: str) -> QIcon:
    data = svg(name, _ink_color())
    ic = QIcon()
    for s in _SIZES:
        ic.addPixmap(_render(data, s))   # Qt tự sinh trạng thái mờ (disabled)
    return ic


@lru_cache(maxsize=1)
def app_icon() -> QIcon:
    ic = QIcon()
    for s in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        ic.addPixmap(_render(APP_ICON_SMALL if s <= 32 else APP_ICON, s))
    return ic
