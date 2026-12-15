"""Light and dark themes: a Fusion palette for native parts (calendars, menus) plus one stylesheet."""
from __future__ import annotations

from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

LIGHT = dict(
    bg="#F4F6FA", surface="#FFFFFF", surface2="#F8FAFC", border="#E2E8F0", border_strong="#CBD5E1",
    text="#0F172A", muted="#5B6B82", primary="#2563EB", primary_hover="#1D4ED8", primary_text="#FFFFFF",
    success="#15803D", success_bg="#DCFCE7", warning="#B45309", warning_bg="#FEF3C7",
    danger="#B91C1C", danger_bg="#FEE2E2", info="#1D4ED8", info_bg="#DBEAFE", neutral_bg="#E2E8F0",
    sidebar="#0F172A", sidebar_text="#CBD5E1", sidebar_hover="#1E293B",
    console_bg="#0B1020", console_text="#D6DEEB", focus="#60A5FA", input_bg="#FFFFFF",
)
DARK = dict(
    bg="#0B1120", surface="#111827", surface2="#0F172A", border="#1F2937", border_strong="#334155",
    text="#E5E7EB", muted="#9CA3AF", primary="#3B82F6", primary_hover="#60A5FA", primary_text="#FFFFFF",
    success="#4ADE80", success_bg="#052E16", warning="#FBBF24", warning_bg="#3B2305",
    danger="#F87171", danger_bg="#450A0A", info="#93C5FD", info_bg="#172554", neutral_bg="#1F2937",
    sidebar="#060B16", sidebar_text="#9CA3AF", sidebar_hover="#1E293B",
    console_bg="#05080F", console_text="#D6DEEB", focus="#60A5FA", input_bg="#0F172A",
)

QSS = Template("""
QWidget { color: $text; font-family: "Segoe UI", "Inter", sans-serif; font-size: 10pt; }
QMainWindow, #Content, #Page { background: $bg; }
QToolTip { background: $surface; color: $text; border: 1px solid $border_strong; padding: 4px 6px; }

#Sidebar { background: $sidebar; }
#Brand { color: #FFFFFF; font-size: 12.5pt; font-weight: 600; }
#BrandSub, #SidebarFoot { color: $sidebar_text; font-size: 8.5pt; }
QPushButton#Nav { text-align: left; padding: 9px 14px; border: 1px solid transparent; border-radius: 8px;
                  color: $sidebar_text; background: transparent; font-size: 10pt; }
QPushButton#Nav:hover { background: $sidebar_hover; color: #FFFFFF; }
QPushButton#Nav:checked { background: $primary; color: #FFFFFF; font-weight: 600; }
QPushButton#Nav:focus { border: 1px solid $focus; }

#PageTitle { font-size: 17pt; font-weight: 600; }
#PageSubtitle, QLabel[muted="true"] { color: $muted; }
#Card { background: $surface; border: 1px solid $border; border-radius: 12px; }
#CardTitle { font-size: 11pt; font-weight: 600; }
#StatValue { font-size: 21pt; font-weight: 600; }
#StatTitle { color: $muted; font-size: 9pt; font-weight: 600; }
#BigPercent { font-size: 26pt; font-weight: 700; }
#SummaryKey { color: $muted; }
#SummaryValue { font-weight: 600; }
#Command { font-family: Consolas, "Cascadia Mono", monospace; font-size: 9pt; background: $surface2;
           border: 1px solid $border; border-radius: 6px; padding: 6px; }
#ErrorText { color: $danger; }

QPushButton { background: $surface; border: 1px solid $border_strong; border-radius: 8px; padding: 7px 14px; }
QPushButton:hover { border-color: $primary; }
QPushButton:focus { border: 1px solid $focus; }
QPushButton:disabled { color: $muted; background: $surface2; border-color: $border; }
QPushButton[kind="primary"] { background: $primary; color: $primary_text; border: 1px solid $primary; font-weight: 600; }
QPushButton[kind="primary"]:hover { background: $primary_hover; border-color: $primary_hover; }
QPushButton[kind="primary"]:disabled { background: $neutral_bg; border-color: $neutral_bg; color: $muted; }
QPushButton[kind="danger"] { color: $danger; border-color: $danger; }
QPushButton[kind="danger"]:hover { background: $danger_bg; }
QPushButton[size="large"] { padding: 11px 18px; font-size: 11pt; }

QLineEdit, QComboBox, QSpinBox, QDateEdit, QPlainTextEdit, QTextEdit {
    background: $input_bg; border: 1px solid $border_strong; border-radius: 6px; padding: 5px 8px;
    selection-background-color: $primary; selection-color: #FFFFFF; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus, QPlainTextEdit:focus { border: 1px solid $primary; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDateEdit:disabled { color: $muted; background: $surface2; }
QComboBox QAbstractItemView { background: $surface; border: 1px solid $border_strong; outline: 0;
    selection-background-color: $primary; selection-color: #FFFFFF; }
QRadioButton, QCheckBox { spacing: 8px; padding: 2px 0; }

QTableView { background: $surface; alternate-background-color: $surface2; border: 1px solid $border;
    border-radius: 8px; gridline-color: $border; selection-background-color: $info_bg; selection-color: $text; }
QHeaderView::section { background: $surface2; color: $muted; border: none; border-bottom: 1px solid $border;
    padding: 6px 8px; font-weight: 600; }
QTableCornerButton::section { background: $surface2; border: none; }

QProgressBar { background: $neutral_bg; border: none; border-radius: 5px; min-height: 10px; max-height: 10px;
    text-align: center; color: transparent; }
QProgressBar::chunk { background: $primary; border-radius: 5px; }
QProgressBar[thin="true"] { min-height: 4px; max-height: 4px; }

#Console { background: $console_bg; color: $console_text; border: 1px solid $border; border-radius: 8px;
    font-family: Consolas, "Cascadia Mono", monospace; font-size: 9pt; }
QToolButton#Disclosure { border: none; font-weight: 600; padding: 4px 0; }

QLabel#Pill { border-radius: 10px; padding: 2px 10px; font-weight: 600; font-size: 9pt; }
QLabel#Pill[tone="success"] { color: $success; background: $success_bg; }
QLabel#Pill[tone="warning"] { color: $warning; background: $warning_bg; }
QLabel#Pill[tone="danger"]  { color: $danger;  background: $danger_bg; }
QLabel#Pill[tone="info"]    { color: $info;    background: $info_bg; }
QLabel#Pill[tone="neutral"] { color: $muted;   background: $neutral_bg; }

QLabel#Step { border-radius: 12px; padding: 4px 11px; font-weight: 600; font-size: 9pt; }
QLabel#Step[state="done"]      { color: $success; background: $success_bg; }
QLabel#Step[state="active"]    { color: #FFFFFF; background: $primary; }
QLabel#Step[state="attention"] { color: $warning; background: $warning_bg; border: 1px solid $warning; }
QLabel#Step[state="pending"]   { color: $muted; background: $neutral_bg; }
QLabel#Step[state="warning"]   { color: $warning; background: $warning_bg; }
QLabel#Step[state="danger"]    { color: $danger; background: $danger_bg; }
QLabel#StepSep { color: $muted; font-size: 12pt; padding: 0 1px; }
QProgressBar[tone="success"]::chunk { background: $success; }
QProgressBar[tone="warning"]::chunk { background: $warning; }
QProgressBar[tone="danger"]::chunk  { background: $danger; }

#Banner { border-radius: 10px; border: 1px solid $border; background: $surface; }
#Banner[tone="warning"] { background: $warning_bg; border-color: $warning; }
#Banner[tone="success"] { background: $success_bg; border-color: $success; }
#Banner[tone="danger"]  { background: $danger_bg;  border-color: $danger; }
#Banner[tone="info"]    { background: $info_bg;    border-color: $info; }
#BannerTitle { font-weight: 700; font-size: 10.5pt; }

QScrollArea { border: none; background: transparent; }
#ScrollBody { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border_strong; border-radius: 4px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border_strong; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QSplitter::handle { background: transparent; }
""")


def is_dark(mode: str) -> bool:
    if mode == "dark":
        return True
    if mode == "light":
        return False
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def colors(mode: str) -> dict:
    return DARK if is_dark(mode) else LIGHT


def apply_theme(app: QApplication, mode: str) -> dict:
    c = colors(mode)
    app.setStyle("Fusion")
    p = QPalette()
    p.setColor(QPalette.ColorRole.Window, QColor(c["bg"]))
    p.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.Base, QColor(c["input_bg"]))
    p.setColor(QPalette.ColorRole.AlternateBase, QColor(c["surface2"]))
    p.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.Button, QColor(c["surface"]))
    p.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.Highlight, QColor(c["primary"]))
    p.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    p.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["surface"]))
    p.setColor(QPalette.ColorRole.ToolTipText, QColor(c["text"]))
    p.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["muted"]))
    p.setColor(QPalette.ColorRole.Link, QColor(c["primary"]))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["muted"]))
    app.setPalette(p)
    app.setStyleSheet(QSS.substitute(c))
    return c
