"""Small reusable building blocks shared by the pages."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLayout, QMessageBox, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

STATUS_TONE = {"running": "info", "translating": "info", "completed": "success", "interrupted": "warning",
               "failed": "danger"}
STATUS_TEXT = {"running": "Running", "translating": "Translating", "completed": "Completed",
               "interrupted": "Interrupted", "failed": "Failed"}


def set_prop(w: QWidget, name: str, value) -> None:
    """Set a dynamic property used by the stylesheet and re-apply the style."""
    w.setProperty(name, value)
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def button(text: str, kind: str = "", tooltip: str = "", large: bool = False) -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    if large:
        b.setProperty("size", "large")
    if tooltip:
        b.setToolTip(tooltip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def muted(text: str = "", wrap: bool = True) -> QLabel:
    lb = QLabel(text)
    lb.setProperty("muted", True)
    lb.setWordWrap(wrap)
    return lb


def human_duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    s = int(round(seconds))
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m} min {s:02d} s"
    h, m = divmod(m, 60)
    return f"{h} h {m:02d} min"


def human_time(iso: str | None) -> str:
    if not iso:
        return "-"
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y, %H:%M")
    except ValueError:
        return iso


def open_path(path: str | Path, parent: QWidget | None = None) -> None:
    p = Path(path)
    if not p.exists():
        QMessageBox.warning(parent, "Not found", f"{p} does not exist (yet).")
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))


class Page(QWidget):
    """Base for the pages: title, subtitle and an action area on the right."""

    def __init__(self, title: str, subtitle: str = "", scroll: bool = False) -> None:
        super().__init__()
        self.setObjectName("Page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 22)
        outer.setSpacing(16)
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("PageTitle")
        self.title_label.setAccessibleName(title)
        titles.addWidget(self.title_label)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("PageSubtitle")
            sub.setWordWrap(True)
            titles.addWidget(sub)
        head.addLayout(titles, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        head.addLayout(self.actions)
        outer.addLayout(head)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            inner = QWidget()
            inner.setObjectName("ScrollBody")
            self.body = QVBoxLayout(inner)
            self.body.setContentsMargins(0, 0, 6, 0)
            self.body.setSpacing(16)
            area.setWidget(inner)
            outer.addWidget(area, 1)
        else:
            self.body = QVBoxLayout()
            self.body.setSpacing(16)
            outer.addLayout(self.body, 1)


class Card(QFrame):
    def __init__(self, title: str = "", subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(18, 16, 18, 16)
        self.body.setSpacing(10)
        if title:
            head = QHBoxLayout()
            t = QLabel(title)
            t.setObjectName("CardTitle")
            head.addWidget(t, 1)
            self.head_actions = head
            self.body.addLayout(head)
            if subtitle:
                self.body.addWidget(muted(subtitle))

    def add(self, w: QWidget, stretch: int = 0) -> QWidget:
        self.body.addWidget(w, stretch)
        return w


class Pill(QLabel):
    def __init__(self, text: str = "", tone: str = "neutral") -> None:
        super().__init__(text)
        self.setObjectName("Pill")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.set(text, tone)

    def set(self, text: str, tone: str = "neutral") -> None:
        self.setText(text)
        self.setAccessibleName(f"Status: {text}")
        set_prop(self, "tone", tone)

    def set_status(self, status: str) -> None:
        self.set(STATUS_TEXT.get(status, status.capitalize()), STATUS_TONE.get(status, "neutral"))


class StatCard(Card):
    def __init__(self, title: str, value: str = "-", caption: str = "") -> None:
        super().__init__()
        self.body.setSpacing(4)
        t = QLabel(title.upper())
        t.setObjectName("StatTitle")
        self.value = QLabel(value)
        self.value.setObjectName("StatValue")
        self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.caption = muted(caption)
        self.add(t)
        self.add(self.value)
        self.add(self.caption)
        self._title = title

    def set(self, value: str, caption: str | None = None) -> None:
        self.value.setText(value)
        self.setAccessibleName(f"{self._title}: {value}")
        if caption is not None:
            self.caption.setText(caption)


class Banner(QFrame):
    """Coloured notice with a title, text, optional busy indicator and buttons."""

    def __init__(self, tone: str = "info") -> None:
        super().__init__()
        self.setObjectName("Banner")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(6)
        top = QHBoxLayout()
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = QLabel()
        self.title.setObjectName("BannerTitle")
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        texts.addWidget(self.title)
        texts.addWidget(self.text)
        top.addLayout(texts, 1)
        self.buttons = QHBoxLayout()
        top.addLayout(self.buttons)
        lay.addLayout(top)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setProperty("thin", True)
        self.busy.setAccessibleName("Waiting")
        self.busy.hide()
        lay.addWidget(self.busy)
        self.set_tone(tone)

    def set_tone(self, tone: str) -> None:
        set_prop(self, "tone", tone)

    def show_message(self, title: str, text: str, tone: str | None = None, busy: bool = False) -> None:
        if tone:
            self.set_tone(tone)
        self.title.setText(title)
        self.text.setText(text)
        self.setAccessibleName(f"{title}. {text}")
        self.busy.setVisible(busy)
        self.show()


class FlowLayout(QLayout):
    """Lays items left to right and wraps to a new line when the width runs out."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._layout(rect, apply=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _layout(self, rect: QRect, apply: bool) -> int:
        x, y, line_h = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and line_h:
                x, y = rect.x(), y + line_h + self._spacing
                line_h = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y()


class Stepper(QWidget):
    """The job's stages as chips: done (tick), active (filled), pending (circle)."""

    def __init__(self) -> None:
        super().__init__()
        self.flow = FlowLayout(self, spacing=6)
        self._chips: dict[str, QLabel] = {}
        self._keys: list[str] = []
        self.setAccessibleName("Job stages")

    def set_state(self, steps: list[tuple[str, str]], current: str, attention: bool = False,
                  final: str | None = None, labels: dict[str, str] | None = None) -> None:
        keys = [k for k, _ in steps]
        if keys != self._keys:
            while (item := self.flow.takeAt(0)) is not None:
                if item.widget():
                    item.widget().deleteLater()
            self._chips.clear()
            for i, key in enumerate(keys):
                if i:
                    sep = QLabel("›")
                    sep.setObjectName("StepSep")
                    self.flow.addWidget(sep)
                chip = QLabel()
                chip.setObjectName("Step")
                self.flow.addWidget(chip)
                self._chips[key] = chip
            self._keys = keys
        cur = keys.index(current) if current in keys else 0
        for i, (key, label) in enumerate(steps):
            text = (labels or {}).get(key, label)
            if current == "done":
                state = {"completed": "done", "interrupted": "warning", "failed": "danger"}.get(final or "", "done") \
                    if key == "done" else "done"
            elif i < cur:
                state = "done"
            elif i == cur:
                state = "attention" if attention else "active"
            else:
                state = "pending"
            mark = {"done": "✓", "active": "●", "attention": "●", "pending": "○",
                    "warning": "!", "danger": "✕"}[state]
            chip = self._chips[key]
            chip.setText(f"{mark}  {text}")
            chip.setAccessibleName(f"{text}: {'current step' if state in ('active', 'attention') else state}")
            set_prop(chip, "state", state)
        self.updateGeometry()


class Collapsible(QWidget):
    toggled = Signal(bool)

    def __init__(self, title: str, content: QWidget, expanded: bool = False) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.head = QHBoxLayout()
        self.toggle = QToolButton()
        self.toggle.setObjectName("Disclosure")
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.toggled.connect(self._on_toggle)
        self.head.addWidget(self.toggle)
        self.head.addStretch(1)
        lay.addLayout(self.head)
        self.content = content
        lay.addWidget(content, 1)
        self.toggle.setChecked(expanded)
        self._on_toggle(expanded)

    def _on_toggle(self, on: bool) -> None:
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.content.setVisible(on)
        self.toggled.emit(on)

    def set_expanded(self, on: bool) -> None:
        self.toggle.setChecked(on)
