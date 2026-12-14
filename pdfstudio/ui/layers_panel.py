"""Bảng Lớp: danh sách lớp nội dung (OCG) của tài liệu, đánh dấu để hiện/ẩn từng lớp."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from ..core.layers import Layer, tree_parents
from .icons import icon


class LayersPanel(QWidget):
    toggled = Signal(int, bool)          # số lớp, hiện?
    allToggled = Signal(bool)            # hiện tất cả / ẩn tất cả

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.cb_all = QCheckBox("Chọn tất cả")
        self.cb_all.setTristate(True)
        self.cb_all.clicked.connect(self._on_all_clicked)
        top.addWidget(self.cb_all)
        top.addStretch(1)
        lay.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.tree, 1)
        self.empty = QLabel("Tài liệu này không có lớp nội dung.\n\nBản đồ xuất từ ArcGIS, "
                            "QGIS, MapInfo, AutoCAD… thường có nhiều lớp (ranh giới, nhãn, lưới, "
                            "hiện trạng…); khi đó các lớp hiện ở đây để bật/tắt.")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.empty.setStyleSheet("color:#64748b; padding:8px")
        lay.addWidget(self.empty)
        self._layers: list[Layer] = []
        self._items: dict[int, QTreeWidgetItem] = {}
        self._updating = False
        self.set_layers([])

    # ------------------------------------------------------------ hiển thị
    def set_layers(self, layers: list[Layer]) -> None:
        """Dựng lại cây lớp (giữ trạng thái mở/đóng nhóm nếu danh sách không đổi)."""
        same = [(lay.number, lay.text, lay.depth) for lay in layers] == \
               [(lay.number, lay.text, lay.depth) for lay in self._layers]
        self._layers = list(layers)
        has = bool(layers)
        self.tree.setVisible(has)
        self.cb_all.setVisible(has)
        self.empty.setVisible(not has)
        self._updating = True
        try:
            if same and self._items:
                for lay in layers:
                    it = self._items.get(lay.number)
                    if it is not None and lay.kind != "label":
                        it.setCheckState(0, Qt.Checked if lay.on else Qt.Unchecked)
            else:
                self.tree.clear()
                self._items.clear()
                parents = tree_parents(layers)
                bold = QFont()
                bold.setBold(True)
                for lay, parent in zip(layers, parents):
                    p_item = self._items.get(layers[parent].number) if parent is not None else None
                    it = QTreeWidgetItem(p_item) if p_item is not None else QTreeWidgetItem(self.tree)
                    it.setText(0, lay.text)
                    it.setToolTip(0, lay.text)
                    it.setData(0, Qt.UserRole, lay.number)
                    if lay.kind == "label":
                        it.setFont(0, bold)
                        it.setIcon(0, icon("open"))
                        it.setFlags(Qt.ItemIsEnabled)
                    else:
                        flags = Qt.ItemIsEnabled | Qt.ItemIsUserCheckable
                        if lay.locked:
                            flags = Qt.ItemIsUserCheckable
                            it.setToolTip(0, lay.text + " (lớp bị khoá, không bật/tắt được)")
                        it.setFlags(flags)
                        it.setCheckState(0, Qt.Checked if lay.on else Qt.Unchecked)
                        if lay.kind == "radiobox":
                            it.setToolTip(0, lay.text + " (chỉ hiện một lớp trong nhóm)")
                    self._items[lay.number] = it
                self.tree.expandAll()
            self._update_all_box()
        finally:
            self._updating = False

    def _update_all_box(self) -> None:
        vals = [lay.on for lay in self._layers if lay.toggleable]
        if not vals:
            self.cb_all.setEnabled(False)
            self.cb_all.setCheckState(Qt.Unchecked)
            return
        self.cb_all.setEnabled(True)
        state = Qt.Checked if all(vals) else (Qt.Unchecked if not any(vals) else Qt.PartiallyChecked)
        self.cb_all.setCheckState(state)

    # ------------------------------------------------------------ thao tác
    def _on_item_changed(self, item: QTreeWidgetItem, _col: int) -> None:
        if self._updating:
            return
        number = item.data(0, Qt.UserRole)
        if number is None:
            return
        self.toggled.emit(int(number), item.checkState(0) == Qt.Checked)

    def _on_all_clicked(self) -> None:
        # Bấm vào ô đang "một phần" hoặc "bỏ chọn" → hiện tất cả; đang "chọn hết" → ẩn tất cả
        vals = [lay.on for lay in self._layers if lay.toggleable]
        show = not (vals and all(vals))
        self.allToggled.emit(show)
