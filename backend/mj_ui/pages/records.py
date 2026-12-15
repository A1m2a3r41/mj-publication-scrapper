"""Extracted records: read the scraper's CSV/JSON output and browse it (search, filter, sort, paginate)."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QScrollArea, QTableView, QVBoxLayout, QWidget)

from ..bridge import field_label, resolve_out_dir
from ..output_check import load_records
from ..store import Store
from ..widgets import Card, Page, button, muted, open_path

PREFERRED = ["publication_date", "publication_type", "entity_name", "nif_nipc", "legal_nature", "capital",
             "publication_content"]
CELL_MAX = 160


_DMY = re.compile(r"^(\d{2})[/.-](\d{2})[/.-](\d{4})")
_NUM = re.compile(r"^[\d\s.,]+")


def sort_key(value: str):
    """Dates dd/mm/yyyy sort chronologically, amounts numerically, the rest alphabetically."""
    v = value.strip()
    if m := _DMY.match(v):
        return (0, f"{m.group(3)}{m.group(2)}{m.group(1)}", "")
    if v and (m := _NUM.match(v)) and any(ch.isdigit() for ch in m.group(0)):
        num = m.group(0).replace(" ", "").replace(".", "").replace(",", ".")
        try:
            return (1, f"{float(num):020.2f}", v.lower())
        except ValueError:
            pass
    return (2, v.lower(), "")


class RecordModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.columns: list[str] = []
        self.rows: list[dict] = []

    def set_data(self, columns: list[str], rows: list[dict]) -> None:
        self.beginResetModel()
        self.columns, self.rows = columns, rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        value = self.rows[index.row()].get(self.columns[index.column()], "")
        if role == Qt.ItemDataRole.DisplayRole:
            v = " ".join(value.split())
            return v if len(v) <= CELL_MAX else v[:CELL_MAX] + "…"
        if role == Qt.ItemDataRole.ToolTipRole and len(value) > 60:
            return value[:1500]
        return None

    def headerData(self, section: int, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return field_label(self.columns[section])
        return None


class RecordDialog(QDialog):
    def __init__(self, record: dict, columns: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(record.get("entity_name") or record.get("company_name") or "Publication")
        self.resize(760, 640)
        v = QVBoxLayout(self)
        area = QScrollArea()
        area.setWidgetResizable(True)
        inner = QWidget()
        f = QFormLayout(inner)
        f.setHorizontalSpacing(16)
        for col in columns:
            value = record.get(col, "")
            k = QLabel(field_label(col))
            k.setObjectName("SummaryKey")
            if len(value) > 120 or "\n" in value:
                w = QPlainTextEdit(value)
                w.setReadOnly(True)
                w.setMinimumHeight(160 if col.startswith("publication_content") else 80)
            else:
                w = QLabel(value or "-")
                w.setWordWrap(True)
                w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            w.setAccessibleName(field_label(col))
            f.addRow(k, w)
        area.setWidget(inner)
        v.addWidget(area, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copy = bb.addButton("Copy as JSON", QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(
            json.dumps({c: record.get(c, "") for c in columns}, ensure_ascii=False, indent=2)))
        bb.rejected.connect(self.reject)
        v.addWidget(bb)


class RecordsPage(Page):
    translate_file = Signal(str)

    def __init__(self, store: Store) -> None:
        super().__init__("Extracted records", "Browse the CSV and JSON files written by the scraper. The files "
                                              "themselves are never changed here.")
        self.store = store
        self.path: Path | None = None
        self.all_rows: list[dict] = []
        self.columns: list[str] = []
        self.view_rows: list[dict] = []
        self.sort_col: int | None = None
        self.sort_desc = False
        self.page = 0

        # file row
        src = Card()
        fr = QHBoxLayout()
        self.file_combo = QComboBox()
        self.file_combo.setAccessibleName("Output file")
        self.file_combo.setMinimumWidth(360)
        self.file_combo.activated.connect(lambda *_: self.load(self.file_combo.currentData()))
        b_browse = button("Open file...")
        b_reload = button("Reload", tooltip="Read the file again (it grows while a job is running).")
        b_folder = button("Open output folder")
        b_translate = button("Translate...")
        fr.addWidget(QLabel("File"))
        fr.addWidget(self.file_combo, 1)
        for b in (b_reload, b_browse, b_folder, b_translate):
            fr.addWidget(b)
        src.body.addLayout(fr)
        b_browse.clicked.connect(self._browse)
        b_reload.clicked.connect(lambda: self.load(str(self.path)) if self.path else self.refresh_files())
        b_folder.clicked.connect(self._open_folder)
        b_translate.clicked.connect(lambda: self.translate_file.emit(str(self.path)) if self.path else None)

        # filters row
        flt = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search all fields...")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search records")
        self.f_type = QComboBox()
        self.f_type.setAccessibleName("Filter by publication type")
        self.f_nature = QComboBox()
        self.f_nature.setAccessibleName("Filter by legal nature")
        self.page_size = QComboBox()
        self.page_size.setAccessibleName("Rows per page")
        for n in (25, 50, 100, 250):
            self.page_size.addItem(f"{n} per page", n)
        self.page_size.setCurrentIndex(1)
        self.search.setMinimumWidth(200)
        for combo in (self.f_type, self.f_nature):  # long type names must not squeeze the search box
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(14)
        flt.addWidget(self.search, 2)
        flt.addWidget(self.f_type, 1)
        flt.addWidget(self.f_nature, 1)
        flt.addWidget(self.page_size)
        src.body.addLayout(flt)
        self.body.addWidget(src)
        self.search.textChanged.connect(self._apply)
        self.f_type.currentIndexChanged.connect(self._apply)
        self.f_nature.currentIndexChanged.connect(self._apply)
        self.page_size.currentIndexChanged.connect(lambda *_: self._show_page(0))

        # table
        self.model = RecordModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        self.table.setAccessibleName("Records table. Press Enter or double-click a row for details.")
        hh = self.table.horizontalHeader()
        hh.setSectionsClickable(True)
        hh.setSortIndicatorShown(True)
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        hh.sectionClicked.connect(self._sort_by)
        self.table.doubleClicked.connect(self._details)
        self.table.activated.connect(self._details)
        self.body.addWidget(self.table, 1)

        # pager + export
        pg = QHBoxLayout()
        self.count = muted(wrap=False)
        self.prev_btn = button("‹ Previous")
        self.next_btn = button("Next ›")
        self.page_label = QLabel()
        b_detail = button("Details")
        b_csv = button("Export CSV...")
        b_json = button("Export JSON...")
        pg.addWidget(self.count, 1)
        for w in (b_detail, b_csv, b_json, self.prev_btn, self.page_label, self.next_btn):
            pg.addWidget(w)
        self.body.addLayout(pg)
        self.prev_btn.clicked.connect(lambda: self._show_page(self.page - 1))
        self.next_btn.clicked.connect(lambda: self._show_page(self.page + 1))
        b_detail.clicked.connect(lambda: self._details(self.table.currentIndex()))
        b_csv.clicked.connect(lambda: self._export("csv"))
        b_json.clicked.connect(lambda: self._export("json"))

        self.refresh_files()
        self._update_pager()

    # ----------------------------------------------------------------------------------------------- files
    def refresh_files(self, select: str | None = None) -> None:
        current = select or (str(self.path) if self.path else "")
        paths: dict[str, None] = {}
        for job in self.store.jobs:
            for p in [job.get("csv_path"), job.get("json_path"), *(job.get("translated_files") or [])]:
                if p and Path(p).is_file():
                    paths[str(Path(p))] = None
        out = resolve_out_dir(self.store.get("out_dir"))
        if out.is_dir():
            for p in sorted(out.glob("publications_*.*"), key=lambda x: x.stat().st_mtime, reverse=True):
                if p.suffix.lower() in (".csv", ".json"):
                    paths.setdefault(str(p), None)
        if current:
            paths.setdefault(str(Path(current)), None)
        self.file_combo.blockSignals(True)
        self.file_combo.clear()
        if not paths:
            self.file_combo.addItem("No output files yet", "")
        for p in paths:
            self.file_combo.addItem(f"{Path(p).name}   —   {Path(p).parent}", p)
        if current:
            i = self.file_combo.findData(str(Path(current)))
            if i >= 0:
                self.file_combo.setCurrentIndex(i)
        self.file_combo.blockSignals(False)
        if not self.path and paths:
            self.load(next(iter(paths)))

    def _browse(self) -> None:
        start = str(resolve_out_dir(self.store.get("out_dir")))
        p, _ = QFileDialog.getOpenFileName(self, "Open scraper output", start, "Scraper output (*.csv *.json)")
        if p:
            self.load(p)

    def _open_folder(self) -> None:
        folder = self.path.parent if self.path else resolve_out_dir(self.store.get("out_dir"))
        folder.mkdir(parents=True, exist_ok=True)
        open_path(folder, self)

    def load(self, path: str | None) -> None:
        if not path:
            return
        p = Path(path)
        try:
            rows, columns = load_records(p)
        except (OSError, ValueError, csv.Error) as e:
            QMessageBox.warning(self, "Cannot read file", f"{p}\n\n{e}")
            return
        self.path = p
        self.all_rows = rows
        self.columns = [c for c in PREFERRED if c in columns] + [c for c in columns if c not in PREFERRED]
        self.sort_col, self.sort_desc = None, False
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self._fill_filter(self.f_type, "publication_type", "All publication types")
        self._fill_filter(self.f_nature, "legal_nature", "All legal natures")
        self.refresh_files(select=str(p))
        self._apply()
        self.table.resizeColumnsToContents()
        for i in range(self.model.columnCount()):
            self.table.setColumnWidth(i, min(max(self.table.columnWidth(i), 90), 320))

    def _fill_filter(self, combo: QComboBox, column: str, all_text: str) -> None:
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(all_text, None)
        values = sorted({r.get(column, "") for r in self.all_rows if r.get(column)}, key=str.lower)
        for v in values:
            combo.addItem(v if len(v) < 70 else v[:70] + "…", v)
        combo.setEnabled(bool(values))
        combo.blockSignals(False)

    # ------------------------------------------------------------------------------------------ view rows
    def _apply(self, *_) -> None:
        q = self.search.text().strip().lower()
        t, n = self.f_type.currentData(), self.f_nature.currentData()
        rows = self.all_rows
        if t is not None:
            rows = [r for r in rows if r.get("publication_type") == t]
        if n is not None:
            rows = [r for r in rows if r.get("legal_nature") == n]
        if q:
            terms = q.split()
            rows = [r for r in rows if all(term in " ".join(r.values()).lower() for term in terms)]
        if self.sort_col is not None and self.sort_col < len(self.columns):
            col = self.columns[self.sort_col]
            rows = sorted(rows, key=lambda r: sort_key(r.get(col, "")), reverse=self.sort_desc)
        self.view_rows = rows
        self._show_page(0)

    def _sort_by(self, section: int) -> None:
        if self.sort_col == section:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_col, self.sort_desc = section, False
        self.table.horizontalHeader().setSortIndicator(
            section, Qt.SortOrder.DescendingOrder if self.sort_desc else Qt.SortOrder.AscendingOrder)
        self._apply()

    def _pages(self) -> int:
        size = self.page_size.currentData()
        return max(1, -(-len(self.view_rows) // size))

    def _show_page(self, n: int) -> None:
        size = self.page_size.currentData()
        self.page = min(max(n, 0), self._pages() - 1)
        start = self.page * size
        self.model.set_data(self.columns, self.view_rows[start:start + size])
        self._update_pager()

    def _update_pager(self) -> None:
        total, shown = len(self.all_rows), len(self.view_rows)
        if not self.path:
            self.count.setText("No file loaded.")
        else:
            self.count.setText(f"{shown:,} of {total:,} record(s)" + ("" if shown == total else " match")
                               + f"  ·  {self.path.name}")
        self.page_label.setText(f"Page {self.page + 1} of {self._pages()}")
        self.prev_btn.setEnabled(self.page > 0)
        self.next_btn.setEnabled(self.page < self._pages() - 1)

    # --------------------------------------------------------------------------------------------- actions
    def _details(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        RecordDialog(self.model.rows[index.row()], self.columns, self).exec()

    def _export(self, kind: str) -> None:
        if not self.view_rows:
            QMessageBox.information(self, "Nothing to export", "There are no records to export.")
            return
        suffix = "" if len(self.view_rows) == len(self.all_rows) else "_filtered"
        default = (self.path.parent / f"{self.path.stem}{suffix}.{kind}") if self.path else Path(f"records.{kind}")
        p, _ = QFileDialog.getSaveFileName(self, f"Export {kind.upper()}", str(default),
                                           f"{kind.upper()} (*.{kind})")
        if not p:
            return
        target = Path(p)
        if self.path and target.resolve() == self.path.resolve():
            QMessageBox.warning(self, "Choose another name", "Exporting over the source file is not allowed.")
            return
        try:
            if kind == "json":
                target.write_text(json.dumps(self.view_rows, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                with target.open("w", newline="", encoding="utf-8-sig") as f:
                    w = csv.DictWriter(f, fieldnames=self.columns, extrasaction="ignore")
                    w.writeheader()
                    w.writerows(self.view_rows)
        except OSError as e:
            QMessageBox.warning(self, "Export failed", str(e))
            return
        QMessageBox.information(self, "Exported", f"{len(self.view_rows):,} record(s) written to\n{target}")
