"""Lớp nội dung PDF (Optional Content Groups – OCG): liệt kê, hiện/ẩn.

Bản đồ xuất từ ArcGIS, MapInfo, QGIS, AutoCAD… thường có nhiều lớp (ranh giới, nhãn, lưới,
hiện trạng rừng…). Danh sách lấy theo cấu hình hiển thị của chính file (thứ tự, nhóm lồng
nhau, nhóm chọn một), giống bảng Layers của các phần mềm đọc PDF khác.
"""

from __future__ import annotations

from dataclasses import dataclass

ON, TOGGLE, OFF = 0, 1, 2      # mã thao tác của Document.set_layer_ui_config


@dataclass
class Layer:
    number: int          # số thứ tự trong cấu hình hiển thị (dùng để bật/tắt)
    text: str
    depth: int           # mức lồng nhau (0 = gốc)
    kind: str            # "checkbox" | "radiobox" | "label" (nhãn nhóm, không bật/tắt được)
    on: bool
    locked: bool

    @property
    def toggleable(self) -> bool:
        return self.kind != "label" and not self.locked


def list_layers(doc) -> list[Layer]:
    if doc is None:
        return []
    try:
        configs = doc.layer_ui_configs() or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for i, c in enumerate(configs):
        out.append(Layer(number=int(c.get("number", i)), text=str(c.get("text", "") or "(không tên)"),
                         depth=int(c.get("depth", 0) or 0), kind=str(c.get("type", "checkbox")),
                         on=bool(c.get("on", True)), locked=bool(c.get("locked", False))))
    return out


def has_layers(doc) -> bool:
    try:
        return bool(doc is not None and doc.get_ocgs())
    except Exception:  # noqa: BLE001
        return False


def set_visible(doc, number: int, on: bool) -> None:
    doc.set_layer_ui_config(number, ON if on else OFF)


def states(doc) -> list[tuple[int, bool]]:
    """Trạng thái hiện/ẩn hiện tại – gửi sang tiến trình vẽ để hai bên vẽ giống nhau."""
    return [(lay.number, lay.on) for lay in list_layers(doc) if lay.kind != "label"]


def tree_parents(layers: list[Layer]) -> list[int | None]:
    """Chỉ số phần tử cha của từng lớp theo `depth` (None = gốc)."""
    parents: list[int | None] = []
    stack: list[tuple[int, int]] = []          # (depth, index)
    for i, lay in enumerate(layers):
        while stack and stack[-1][0] >= lay.depth:
            stack.pop()
        parents.append(stack[-1][1] if stack else None)
        stack.append((lay.depth, i))
    return parents
