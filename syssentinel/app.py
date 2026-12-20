"""
app.py - SysSentinel desktop GUI (PySide6 + pyqtgraph).

Threads:
  sampler thread  : Monitor.sample() + Engine.evaluate() once per second
  GUI thread      : QTimer redraws from the shared history (never blocks)
  worker pool     : fixes and deadlock scans (they sleep to measure "after")
"""
import html
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import psutil
import pyqtgraph as pg
from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QObject, QPointF, QSortFilterProxyModel,
                            Qt, QTimer, Signal)
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFileDialog, QFrame,
                               QGraphicsScene, QGraphicsView, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPushButton, QSplitter, QStackedWidget, QTableView,
                               QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget)

from . import deadlock, fixes, lab, winapi
from .detectors import Engine
from .monitor import LOG_PATH, Monitor, log
from .report import write_report

MB = 1024 * 1024
C = {"bg": "#0f1115", "panel": "#171a21", "panel2": "#1e222b", "line": "#2a2f3a", "text": "#efefef",
     "muted": "#9c9c9c", "blue": "#338ced", "orange": "#e76624", "aqua": "#00a888", "yellow": "#d28e05",
     "magenta": "#e24d8b", "violet": "#9887ef", "red": "#eb6263", "green": "#0aac23"}
SEV = {"critical": C["red"], "warning": C["yellow"], "info": C["blue"]}

QSS = """
* { font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 10pt; color: %(text)s; }
QMainWindow, QWidget#root { background: %(bg)s; }
QListWidget#nav { background: %(panel)s; border: none; border-right: 1px solid %(line)s; padding-top: 8px; }
QListWidget#nav::item { padding: 10px 16px; border-radius: 6px; margin: 2px 8px; color: %(muted)s; }
QListWidget#nav::item:selected { background: %(panel2)s; color: %(text)s; border-left: 3px solid %(blue)s; }
QFrame.card { background: %(panel)s; border: 1px solid %(line)s; border-radius: 10px; }
QLabel.k { color: %(muted)s; font-size: 8pt; letter-spacing: 1px; }
QLabel.n { font-size: 19pt; font-weight: 600; }
QLabel.h { font-size: 13pt; font-weight: 600; }
QLabel.m { color: %(muted)s; }
QTableView, QTableWidget { background: %(panel)s; alternate-background-color: %(panel2)s; gridline-color: %(line)s;
    border: 1px solid %(line)s; border-radius: 8px; selection-background-color: #24405f; }
QHeaderView::section { background: %(panel2)s; color: %(muted)s; border: none; padding: 6px; font-weight: 600; }
QPushButton { background: %(panel2)s; border: 1px solid %(line)s; border-radius: 6px; padding: 7px 12px; }
QPushButton:hover { border-color: %(blue)s; }
QPushButton.primary { background: %(blue)s; border: none; font-weight: 600; }
QPushButton.danger { background: #4a1f22; border: 1px solid %(red)s; }
QPushButton:disabled { color: #555; }
QLineEdit, QTextEdit { background: %(panel2)s; border: 1px solid %(line)s; border-radius: 6px; padding: 6px; }
QSplitter::handle { background: %(bg)s; }
QSpinBox, QComboBox { background: %(panel2)s; border: 1px solid %(line)s; border-radius: 6px; padding: 5px 8px;
    min-width: 48px; }
QComboBox QAbstractItemView { background: %(panel2)s; selection-background-color: #24405f; border: 1px solid %(line)s; }
QSpinBox::up-button, QSpinBox::down-button { background: %(line)s; width: 14px; border: none; }
QTableCornerButton::section, QHeaderView { background: %(panel2)s; border: none; }
QSlider::groove:horizontal { height: 4px; background: %(line)s; border-radius: 2px; }
QSlider::handle:horizontal { background: %(blue)s; width: 14px; margin: -6px 0; border-radius: 7px; }
QScrollBar:vertical { background: %(panel)s; width: 10px; }
QScrollBar::handle:vertical { background: %(line)s; border-radius: 5px; min-height: 30px; }
""" % C


def fmt_bytes(b):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(b) < 1024:
            return "%.1f %s" % (b, unit) if unit != "B" else "%d B" % b
        b /= 1024
    return "%.1f PB" % b


def card(title, value="–", sub=""):
    f = QFrame(); f.setProperty("class", "card")
    v = QVBoxLayout(f); v.setContentsMargins(14, 10, 14, 10); v.setSpacing(2)
    k = QLabel(title.upper()); k.setProperty("class", "k")
    n = QLabel(value); n.setProperty("class", "n")
    s = QLabel(sub); s.setProperty("class", "m")
    v.addWidget(k); v.addWidget(n); v.addWidget(s)
    f.n, f.s = n, s
    return f


def panel(title=None):
    f = QFrame(); f.setProperty("class", "card")
    v = QVBoxLayout(f); v.setContentsMargins(14, 12, 14, 12)
    if title:
        t = QLabel(title.upper()); t.setProperty("class", "k"); v.addWidget(t)
    return f, v


def plot(title, unit="", ymax=None):
    w = pg.PlotWidget(background=C["panel"])
    w.setTitle("<span style='color:%s;font-size:9pt'>%s</span>" % (C["muted"], title))
    w.showGrid(x=False, y=True, alpha=0.15)
    w.setMouseEnabled(False, False)
    w.hideButtons()
    w.getAxis("left").setTextPen(C["muted"]); w.getAxis("bottom").setTextPen(C["muted"])
    w.getAxis("left").setPen(C["line"]); w.getAxis("bottom").setPen(C["line"])
    w.setLabel("left", unit, color=C["muted"])
    w.getAxis("left").enableAutoSIPrefix(False)
    if ymax:
        w.setYRange(0, ymax, padding=0)
    w.setMinimumHeight(170)
    w.addLegend(offset=(8, 8), labelTextColor=C["muted"], brush=pg.mkBrush(C["panel"] + "cc"))
    return w


class Bridge(QObject):
    fix_done = Signal(object)
    scan_done = Signal(object)


# ===================================================================== process table
class ProcModel(QAbstractTableModel):
    COLS = ["PID", "Name", "CPU %", "Private MB", "Working set MB", "Handles", "Threads", "Faults/s", "Status"]

    def __init__(self):
        super().__init__()
        self.rows = []
        self.pflags = {}

    def rowCount(self, p=QModelIndex()):
        return len(self.rows)

    def columnCount(self, p=QModelIndex()):
        return len(self.COLS)

    def headerData(self, s, o, role=Qt.DisplayRole):
        if o == Qt.Horizontal and role == Qt.DisplayRole:
            return self.COLS[s]

    def data(self, idx, role=Qt.DisplayRole):
        r = self.rows[idx.row()]
        c = idx.column()
        if role == Qt.DisplayRole:
            return [str(r["pid"]), r["name"], "%.1f" % r["cpu_norm"], "%.1f" % (r["private"] / MB),
                    "%.1f" % (r["ws"] / MB), str(r["handles"]), str(r["threads"]), "%.0f" % r["faults_s"],
                    self.pflags.get(r["pid"], "")][c]
        if role == Qt.UserRole:            # numeric sort key
            return [r["pid"], r["name"].lower(), r["cpu_norm"], r["private"], r["ws"], r["handles"],
                    r["threads"], r["faults_s"], self.pflags.get(r["pid"], "")][c]
        if role == Qt.ForegroundRole and self.pflags.get(r["pid"]):
            return QBrush(QColor(C["red"] if "Deadlock" in self.pflags[r["pid"]] or "Hung" in self.pflags[r["pid"]]
                                 else C["yellow"]))
        if role == Qt.TextAlignmentRole and c not in (1, 8):
            return int(Qt.AlignRight | Qt.AlignVCenter)

    def update(self, rows, flags):
        new = sorted(rows.values(), key=lambda r: r["pid"])
        self.pflags = flags
        if [r["pid"] for r in new] == [r["pid"] for r in self.rows]:
            self.rows = new
            self.dataChanged.emit(self.index(0, 0), self.index(len(new) - 1, len(self.COLS) - 1))
        else:
            self.layoutAboutToBeChanged.emit()
            self.rows = new
            self.layoutChanged.emit()


# ===================================================================== wait-for graph
class WaitGraphView(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setBackgroundBrush(QColor(C["panel"]))
        self.setMinimumHeight(330)
        self.setFrameShape(QFrame.NoFrame)

    def show_result(self, res):
        import math
        sc = self.scene(); sc.clear()
        edges = res["edges"]
        dead = set(res["deadlocked_tids"])
        nodes = sorted({a for a, _ in edges} | {b for _, b in edges})
        if not nodes:
            t = sc.addText("No thread is waiting on another thread.\n%d threads scanned, %d blocked on other objects."
                           % (len(res["threads"]), len(res["blocked"])))
            t.setDefaultTextColor(QColor(C["muted"])); t.setFont(QFont("Segoe UI", 11))
            return
        R = 120 + 12 * len(nodes)
        pos = {n: QPointF(R * math.cos(2 * math.pi * i / len(nodes) - math.pi / 2),
                          R * math.sin(2 * math.pi * i / len(nodes) - math.pi / 2)) for i, n in enumerate(nodes)}
        cyc_edges = set()
        for cyc in res["cycles"]:
            for i in range(len(cyc)):
                cyc_edges.add((cyc[i], cyc[(i + 1) % len(cyc)]))
        for (a, b), label in edges.items():
            col = QColor(C["red"] if (a, b) in cyc_edges else C["muted"])
            pa, pb = pos[a], pos[b]
            d = pb - pa
            L = max(1.0, math.hypot(d.x(), d.y()))
            u = QPointF(d.x() / L, d.y() / L)
            s, e = pa + u * 30, pb - u * 30
            sc.addLine(s.x(), s.y(), e.x(), e.y(), QPen(col, 2.5))
            left = e - u * 12 + QPointF(-u.y(), u.x()) * 6
            right = e - u * 12 - QPointF(-u.y(), u.x()) * 6
            from PySide6.QtGui import QPolygonF
            sc.addPolygon(QPolygonF([e, left, right]), QPen(col), QBrush(col))
            mid = (s + e) / 2
            t = sc.addText(label.split(" ")[0]); t.setDefaultTextColor(col)
            t.setFont(QFont("Segoe UI", 8)); t.setPos(mid.x() - 22, mid.y() - 10)
        for n in nodes:
            p = pos[n]
            col = QColor(C["red"] if n in dead else C["blue"])
            sc.addEllipse(p.x() - 28, p.y() - 28, 56, 56, QPen(QColor(C["bg"]), 2), QBrush(col))
            t = sc.addText("T%d" % n); t.setDefaultTextColor(QColor("#fff"))
            t.setFont(QFont("Segoe UI", 8, QFont.Bold))
            t.setPos(p.x() - t.boundingRect().width() / 2, p.y() - 11)
        self.fitInView(sc.itemsBoundingRect().adjusted(-30, -30, 30, 30), Qt.KeepAspectRatio)


# ===================================================================== main window
class MainWindow(QMainWindow):
    def __init__(self, interval=1.0):
        super().__init__()
        self.setWindowTitle("SysSentinel - Windows System Doctor")
        self.resize(1360, 860)
        self.mon = Monitor(interval)
        self.engine = Engine(self.mon)
        self.mon.listeners.append(self.engine.evaluate)
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.bridge = Bridge()
        self.bridge.fix_done.connect(self.on_fix_done)
        self.bridge.scan_done.connect(self.on_scan_done)
        self.fix_log = []
        self.scans = []
        self.labs = {}            # pid -> (kind, Popen)
        self.selected_pid = None
        self.auto_fixed = set()
        self.last_optimize = 0

        root = QWidget(); root.setObjectName("root")
        h = QHBoxLayout(root); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        self.nav = QListWidget(); self.nav.setObjectName("nav"); self.nav.setFixedWidth(210)
        self.stack = QStackedWidget()
        h.addWidget(self.nav); h.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        brand = QListWidgetItem("  SysSentinel"); brand.setFlags(Qt.NoItemFlags)
        brand.setFont(QFont("Segoe UI", 14, QFont.Bold)); brand.setForeground(QColor(C["blue"]))
        self.nav.addItem(brand)
        from .concepts import BankersPage, PagingPage, SyncPage     # imported late: it reuses app's helpers
        self.bankers_page, self.paging_page, self.sync_page = BankersPage(), PagingPage(), SyncPage()
        self._row_to_page = {}
        sections = [
            ("MONITOR AND FIX", [("Overview", self.page_overview()), ("Processes", self.page_processes()),
                                 ("Problems", self.page_problems()), ("Deadlock analyzer", self.page_deadlock()),
                                 ("Fix log", self.page_fixlog()), ("Problem lab", self.page_lab()),
                                 ("Report", self.page_report())]),
            ("OS CONCEPTS LAB", [("Banker's algorithm", self.bankers_page),
                                 ("Page replacement", self.paging_page),
                                 ("Producer–consumer", self.sync_page)]),
        ]
        for section, pages in sections:
            hdr = QListWidgetItem("  " + section); hdr.setFlags(Qt.NoItemFlags)
            hdr.setFont(QFont("Segoe UI", 7, QFont.Bold)); hdr.setForeground(QColor(C["muted"]))
            self.nav.addItem(hdr)
            for name, page in pages:
                self._row_to_page[self.nav.count()] = self.stack.count()
                self.nav.addItem(QListWidgetItem(name))
                self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(
            lambda r: r in self._row_to_page and self.stack.setCurrentIndex(self._row_to_page[r]))
        self.nav.setCurrentRow(min(self._row_to_page))

        if winapi.is_admin():
            winapi.enable_debug_privilege()
        self.mon.start()
        self.timer = QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(int(interval * 1000))
        self.statusBar().setStyleSheet("color:%s" % C["muted"])

    # ------------------------------------------------------------------ pages
    def page_overview(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(20, 18, 20, 18); v.setSpacing(14)
        t = QLabel("System overview"); t.setProperty("class", "h"); v.addWidget(t)
        g = QGridLayout(); g.setSpacing(12)
        self.c_health = card("Health score"); self.c_cpu = card("CPU"); self.c_mem = card("Memory")
        self.c_commit = card("Commit charge"); self.c_counts = card("Processes / threads")
        self.c_self = card("SysSentinel overhead")
        for i, c in enumerate([self.c_health, self.c_cpu, self.c_mem, self.c_commit, self.c_counts, self.c_self]):
            g.addWidget(c, 0, i)
        v.addLayout(g)
        grid = QGridLayout(); grid.setSpacing(12)
        self.p_cpu = plot("CPU usage (%)", "%", 100)
        self.cpu_cores = []
        self.cpu_line = self.p_cpu.plot(pen=pg.mkPen(C["blue"], width=2.5), name="total")
        self.p_mem = plot("Memory (GB)", "GB")
        self.mem_used = self.p_mem.plot(pen=pg.mkPen(C["blue"], width=2.5), name="RAM in use")
        self.mem_commit = self.p_mem.plot(pen=pg.mkPen(C["orange"], width=2), name="commit charge")
        self.mem_total = self.p_mem.plot(pen=pg.mkPen(C["muted"], width=1, style=Qt.DashLine), name="physical RAM")
        self.p_disk = plot("Disk I/O (MB/s)", "MB/s")
        self.disk_r = self.p_disk.plot(pen=pg.mkPen(C["aqua"], width=2), name="read")
        self.disk_w = self.p_disk.plot(pen=pg.mkPen(C["orange"], width=2), name="write")
        self.p_net = plot("Network (MB/s)", "MB/s")
        self.net_rx = self.p_net.plot(pen=pg.mkPen(C["blue"], width=2), name="receive")
        self.net_tx = self.p_net.plot(pen=pg.mkPen(C["magenta"], width=2), name="send")
        grid.addWidget(self.p_cpu, 0, 0); grid.addWidget(self.p_mem, 0, 1)
        grid.addWidget(self.p_disk, 1, 0); grid.addWidget(self.p_net, 1, 1)
        v.addLayout(grid, 1)
        f, fv = panel("Active problems")
        self.ov_problems = QLabel("No problems detected."); self.ov_problems.setWordWrap(True)
        self.ov_problems.setTextFormat(Qt.RichText)
        fv.addWidget(self.ov_problems)
        v.addWidget(f)
        return w

    def page_processes(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(20, 18, 20, 18)
        top = QHBoxLayout()
        t = QLabel("Processes"); t.setProperty("class", "h"); top.addWidget(t); top.addStretch()
        self.filter = QLineEdit(); self.filter.setPlaceholderText("Filter by name or PID…"); self.filter.setFixedWidth(260)
        top.addWidget(self.filter)
        v.addLayout(top)
        self.pmodel = ProcModel()
        self.proxy = QSortFilterProxyModel(); self.proxy.setSourceModel(self.pmodel)
        self.proxy.setSortRole(Qt.UserRole); self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive); self.proxy.setDynamicSortFilter(True)
        self.filter.textChanged.connect(self.proxy.setFilterFixedString)
        self.ptable = QTableView(); self.ptable.setModel(self.proxy); self.ptable.setSortingEnabled(True)
        self.ptable.sortByColumn(2, Qt.DescendingOrder)
        self.ptable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.ptable.setSelectionMode(QAbstractItemView.SingleSelection)
        self.ptable.setAlternatingRowColors(True); self.ptable.verticalHeader().hide()
        self.ptable.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.ptable.selectionModel().selectionChanged.connect(self.on_select)
        sp = QSplitter(Qt.Vertical); sp.addWidget(self.ptable)
        det = QWidget(); dv = QVBoxLayout(det); dv.setContentsMargins(0, 8, 0, 0)
        self.sel_label = QLabel("Select a process to see its history and fix it."); self.sel_label.setProperty("class", "h")
        dv.addWidget(self.sel_label)
        hb = QHBoxLayout()
        self.d_cpu = plot("CPU (% of machine)", "%")
        self.d_cpu_line = self.d_cpu.plot(pen=pg.mkPen(C["blue"], width=2), name="cpu")
        self.d_mem = plot("Private memory (MB)", "MB")
        self.d_mem_line = self.d_mem.plot(pen=pg.mkPen(C["orange"], width=2), name="private bytes")
        self.d_mem_fit = self.d_mem.plot(pen=pg.mkPen(C["red"], width=1.5, style=Qt.DashLine), name="leak trend")
        self.d_hnd = plot("Handles", "")
        self.d_hnd_line = self.d_hnd.plot(pen=pg.mkPen(C["aqua"], width=2), name="handles")
        for p in (self.d_cpu, self.d_mem, self.d_hnd):
            hb.addWidget(p)
        dv.addLayout(hb)
        bb = QHBoxLayout()
        self.act_buttons = []
        for key, label in [("eco", "Efficiency mode"), ("affinity", "Limit to 1 core"), ("priority", "Lower priority"),
                           ("trim", "Trim memory"), ("suspend", "Suspend"), ("resume", "Resume"),
                           ("restore", "Restore defaults"), ("scan", "Scan for deadlock"), ("kill", "Terminate")]:
            b = QPushButton(label)
            if key == "kill":
                b.setProperty("class", "danger")
            b.clicked.connect(lambda _=False, k=key: self.act_on_selected(k))
            bb.addWidget(b); self.act_buttons.append(b)
        dv.addLayout(bb)
        sp.addWidget(det); sp.setSizes([420, 330])
        v.addWidget(sp, 1)
        return w

    def page_problems(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(20, 18, 20, 18)
        top = QHBoxLayout()
        t = QLabel("Detected problems"); t.setProperty("class", "h"); top.addWidget(t); top.addStretch()
        self.auto_fix = QCheckBox("Auto-fix (Efficiency mode for runaway CPU, memory optimization under pressure)")
        top.addWidget(self.auto_fix)
        v.addLayout(top)
        self.itable = QTableWidget(0, 6)
        self.itable.setHorizontalHeaderLabels(["Since", "Severity", "Problem", "Process", "Diagnosis", "State"])
        self.itable.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.itable.setSelectionBehavior(QAbstractItemView.SelectRows); self.itable.verticalHeader().hide()
        self.itable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.itable.itemSelectionChanged.connect(self.on_incident_select)
        v.addWidget(self.itable, 1)
        f, fv = panel("Evidence and fixes")
        self.inc_detail = QLabel("Select a problem."); self.inc_detail.setWordWrap(True); self.inc_detail.setTextFormat(Qt.RichText)
        fv.addWidget(self.inc_detail)
        self.inc_btn_host = QVBoxLayout(); fv.addLayout(self.inc_btn_host)
        self.inc_btn_box = None
        v.addWidget(f)
        self._inc_rows = []
        return w

    def page_deadlock(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(20, 18, 20, 18)
        t = QLabel("Deadlock analyzer (Wait Chain Traversal)"); t.setProperty("class", "h"); v.addWidget(t)
        m = QLabel("Asks the kernel what every thread is waiting for and who owns it, builds the wait-for graph, "
                   "and finds cycles with Tarjan's algorithm. A cycle is the circular-wait condition: a deadlock.")
        m.setProperty("class", "m"); m.setWordWrap(True); v.addWidget(m)
        hb = QHBoxLayout()
        self.dl_pid = QLineEdit(); self.dl_pid.setPlaceholderText("PID"); self.dl_pid.setFixedWidth(120)
        b = QPushButton("Scan process"); b.setProperty("class", "primary"); b.clicked.connect(self.scan_from_field)
        b2 = QPushButton("Scan all hung / lab processes"); b2.clicked.connect(self.scan_suspects)
        hb.addWidget(self.dl_pid); hb.addWidget(b); hb.addWidget(b2); hb.addStretch()
        v.addLayout(hb)
        sp = QSplitter()
        self.graph = WaitGraphView(); sp.addWidget(self.graph)
        self.dl_text = QTextEdit(); self.dl_text.setReadOnly(True); sp.addWidget(self.dl_text)
        sp.setSizes([700, 420])
        v.addWidget(sp, 1)
        return w

    def page_fixlog(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(20, 18, 20, 18)
        t = QLabel("Fix log: every action, measured before and after"); t.setProperty("class", "h"); v.addWidget(t)
        self.ftable = QTableWidget(0, 6)
        self.ftable.setHorizontalHeaderLabels(["Time", "Action", "Target", "Result (before → after)", "System calls", "By"])
        self.ftable.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.ftable.verticalHeader().hide(); self.ftable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.ftable.setWordWrap(True)
        v.addWidget(self.ftable, 1)
        hb = QHBoxLayout()
        b = QPushButton("Optimize memory now"); b.setProperty("class", "primary")
        b.clicked.connect(lambda: self.run_fix("optimize", None, by="user"))
        hb.addWidget(b)
        m = QLabel("Trims the working sets of idle background processes (K32EmptyWorkingSet). "
                   "The foreground app is never touched."); m.setProperty("class", "m")
        hb.addWidget(m); hb.addStretch()
        v.addLayout(hb)
        return w

    def page_lab(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(20, 18, 20, 18)
        t = QLabel("Problem lab"); t.setProperty("class", "h"); v.addWidget(t)
        m = QLabel("Start a program that misbehaves on purpose, then watch SysSentinel detect it on the Problems page "
                   "and fix it. Lab programs are separate processes and are stopped when SysSentinel closes.")
        m.setProperty("class", "m"); m.setWordWrap(True); v.addWidget(m)
        g = QGridLayout(); g.setSpacing(12)
        desc = {"leak": "Allocates and touches 8 MB per second and never frees it. Detected by linear regression on private bytes.",
                "handles": "Creates 200 kernel event objects per second without CloseHandle.",
                "cpu": "Multithreaded matrix multiplication on every core. Fix it with Efficiency mode or affinity.",
                "hang": "Opens a window whose thread then blocks: Windows marks it Not Responding.",
                "deadlock": "Five dining philosophers each hold their left fork (a Win32 mutex) and wait for the right one.",
                "deadlock_fixed": "Deadlock PREVENTION: the same philosophers pick up the lower-numbered fork first "
                                  "(total ordering breaks circular wait). They keep eating; a scan finds 0 cycles."}
        for i, (k, label) in enumerate(lab.KINDS.items()):
            f, fv = panel(label)
            d = QLabel(desc[k]); d.setWordWrap(True); d.setProperty("class", "m"); fv.addWidget(d)
            b = QPushButton("Start"); b.setProperty("class", "primary")
            b.clicked.connect(lambda _=False, kind=k: self.start_lab(kind))
            fv.addWidget(b)
            g.addWidget(f, i // 3, i % 3)
        v.addLayout(g)
        self.lab_list = QLabel("No lab programs running."); self.lab_list.setTextFormat(Qt.RichText)
        v.addWidget(self.lab_list)
        b = QPushButton("Stop all lab programs"); b.clicked.connect(self.stop_labs); b.setFixedWidth(220)
        v.addWidget(b); v.addStretch()
        return w

    def page_report(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(20, 18, 20, 18)
        t = QLabel("Session report"); t.setProperty("class", "h"); v.addWidget(t)
        self.rep_text = QLabel(); self.rep_text.setTextFormat(Qt.RichText); self.rep_text.setWordWrap(True)
        v.addWidget(self.rep_text)
        b = QPushButton("Export HTML report…"); b.setProperty("class", "primary"); b.setFixedWidth(240)
        b.clicked.connect(self.export_report)
        v.addWidget(b); v.addStretch()
        return w

    # ------------------------------------------------------------------ refresh
    def refresh(self):
        """Timer slot. Any error is logged and shown instead of silently freezing the graphs."""
        try:
            self._refresh()
            self._gui_error = None
        except Exception as e:
            msg = "%s: %s" % (type(e).__name__, e)
            if msg != getattr(self, "_gui_error", None):
                log.error("gui refresh: %s\n%s", msg, traceback.format_exc())
            self._gui_error = msg
            self.statusBar().showMessage("Display error: %s  (details in %s)" % (msg, LOG_PATH))
            self.statusBar().setStyleSheet("color:%s" % C["red"])

    def _refresh(self):
        with self.mon.lock:
            hist = list(self.mon.sys_hist)
            rows = dict(self.mon.procs)
        if not hist:
            err = self.mon.last_error
            self.statusBar().showMessage(
                ("Sampler error: %s  (details in %s)" % (err, LOG_PATH)) if err else "Collecting first sample…")
            self.statusBar().setStyleSheet("color:%s" % (C["red"] if err else C["muted"]))
            if err:
                self.ov_problems.setText("<span style='color:%s'>●</span> <b>Sampler error</b> · %s"
                                         % (C["red"], html.escape(err)))
            return
        self.statusBar().setStyleSheet("color:%s" % C["muted"])
        s = hist[-1]
        t0 = hist[0]["t"]
        xs = [h["t"] - s["t"] for h in hist]
        # cards
        active = self.engine.active()
        crit = sum(1 for i in active if i.severity == "critical")
        warn = len(active) - crit
        score = max(0, 100 - 25 * crit - 10 * warn - (10 if s["cpu"] > 90 else 0) - (15 if s["mem_percent"] > 90 else 0))
        col = C["green"] if score >= 80 else C["yellow"] if score >= 50 else C["red"]
        self.c_health.n.setText("%d" % score); self.c_health.n.setStyleSheet("color:%s" % col)
        self.c_health.s.setText("%d critical, %d warnings" % (crit, warn))
        self.c_cpu.n.setText("%.0f%%" % s["cpu"]); self.c_cpu.s.setText("%d logical cores" % self.mon.ncpu)
        self.c_mem.n.setText("%.0f%%" % s["mem_percent"])
        self.c_mem.s.setText("%s of %s" % (fmt_bytes(s["mem_used"]), fmt_bytes(s["mem_total"])))
        if "commit_limit" in s:
            self.c_commit.n.setText("%.0f%%" % (100 * s["commit_total"] / s["commit_limit"]))
            self.c_commit.s.setText("%s of %s" % (fmt_bytes(s["commit_total"]), fmt_bytes(s["commit_limit"])))
            self.c_counts.s.setText("%d threads, %d handles" % (s["threads"], s["handles"]))
        else:
            self.c_commit.n.setText("%.0f%%" % (100 * s["swap_used"] / s["swap_total"] if s["swap_total"] else 0))
            self.c_commit.s.setText("swap (commit needs Windows)")
            self.c_counts.s.setText("")
        self.c_counts.n.setText("%d" % s["nprocs"])
        self.c_self.n.setText("%.1f%%" % s["self_cpu"])
        self.c_self.s.setText("CPU · sample %.0f ms · detect %.1f ms" % (s["sample_ms"], self.engine.stats["last_ms"]))
        # graphs
        self.cpu_line.setData(xs, [h["cpu"] for h in hist])
        ncore = len(s["per_core"])
        if len(self.cpu_cores) != ncore:
            for c in self.cpu_cores:
                self.p_cpu.removeItem(c)
            self.cpu_cores = [self.p_cpu.plot(pen=pg.mkPen(QColor(51, 140, 237, 50), width=1)) for _ in range(ncore)]
        for i, c in enumerate(self.cpu_cores):
            c.setData(xs, [h["per_core"][i] if i < len(h["per_core"]) else 0 for h in hist])
        gb = 1024 ** 3
        self.mem_used.setData(xs, [h["mem_used"] / gb for h in hist])
        self.mem_total.setData(xs, [h["mem_total"] / gb for h in hist])
        if "commit_total" in s:
            self.mem_commit.setData(xs, [h.get("commit_total", 0) / gb for h in hist])
        self.disk_r.setData(xs, [h["disk_read"] / MB for h in hist])
        self.disk_w.setData(xs, [h["disk_write"] / MB for h in hist])
        self.net_rx.setData(xs, [h["net_rx"] / MB for h in hist])
        self.net_tx.setData(xs, [h["net_tx"] / MB for h in hist])
        # problems
        if active:
            self.ov_problems.setText("<br>".join("<span style='color:%s'>●</span> <b>%s</b> · %s" %
                                                 (SEV[i.severity], i.kind, html.escape(i.summary)) for i in active))
        else:
            self.ov_problems.setText("<span style='color:%s'>●</span> No problems detected." % C["green"])
        flags = {}
        for i in active:
            if i.pid is not None:
                flags[i.pid] = (flags.get(i.pid, "") + " " + i.kind).strip()
        for pid, (kind, _) in self.labs.items():
            flags[pid] = (flags.get(pid, "") + " [lab:%s]" % kind).strip()
        self.pmodel.update(rows, flags)
        self.update_detail()
        self.update_incidents()
        self.update_labs()
        self.auto_fix_step()
        self.update_report_text()
        msg = ("Sampling %d processes every %.1f s · %d regressions run, %d skipped by prefilter · %s"
               % (s["nprocs"], self.mon.interval, self.engine.stats["regressions"], self.engine.stats["skipped_prefilter"],
                  "Administrator" if winapi.is_admin() else "Standard user (run as administrator to fix system processes)"))
        if self.mon.last_error:
            msg += " · last warning: " + self.mon.last_error
        self.statusBar().showMessage(msg)

    def on_select(self):
        idx = self.ptable.selectionModel().selectedRows()
        if idx:
            src = self.proxy.mapToSource(idx[0])
            self.selected_pid = self.pmodel.rows[src.row()]["pid"]
            self.dl_pid.setText(str(self.selected_pid))
            self.update_detail()

    def update_detail(self):
        pid = self.selected_pid
        if pid is None:
            return
        h = self.mon.history(pid)
        if not h:
            self.sel_label.setText("Process %d has exited." % pid)
            return
        r = self.mon.procs.get(pid, {})
        try:
            pr = winapi.get_priority(pid) if winapi.IS_WINDOWS else "n/a"
        except OSError:
            pr = "access denied"
        self.sel_label.setText("%s  ·  PID %d  ·  %s private  ·  %d threads  ·  priority %s"
                               % (h["name"], pid, fmt_bytes(r.get("private", 0)), r.get("threads", 0), pr))
        now = h["t"][-1]
        xs = [t - now for t in h["t"]]
        self.d_cpu_line.setData(xs, [c / self.mon.ncpu for c in h["cpu"]])
        self.d_mem_line.setData(xs, [p / MB for p in h["private"]])
        self.d_hnd_line.setData(xs, h["handles"])
        inc = self.engine.incidents.get(("MemoryLeak", pid))
        if inc and inc.active and "fit" in inc.evidence:
            icpt, slope, tstart = inc.evidence["fit"]
            x0 = tstart - now
            x1 = -x0 / 3                                   # project a third of the window ahead
            self.d_mem_fit.setData([x0, x1], [icpt / MB, (icpt + slope * (x1 - x0)) / MB])
        else:
            self.d_mem_fit.setData([], [])

    def update_incidents(self):
        incs = sorted(self.engine.history, key=lambda i: (not i.active, -i.last_seen))[:200]
        sel = self.itable.currentRow()
        sel_id = self._inc_rows[sel].id if 0 <= sel < len(self._inc_rows) else None
        self._inc_rows = incs
        self.itable.setRowCount(len(incs))
        for r, i in enumerate(incs):
            vals = [time.strftime("%H:%M:%S", time.localtime(i.first_seen)), i.severity, i.kind,
                    "%s (%s)" % (i.name, i.pid) if i.pid is not None else i.name, i.summary,
                    "active" if i.active else "resolved"]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if c == 1:
                    it.setForeground(QColor(SEV[i.severity]))
                if not i.active:
                    it.setForeground(QColor(C["muted"]))
                self.itable.setItem(r, c, it)
        if sel_id is not None:
            for r, i in enumerate(incs):
                if i.id == sel_id:
                    self.itable.blockSignals(True); self.itable.selectRow(r); self.itable.blockSignals(False)

    def on_incident_select(self):
        r = self.itable.currentRow()
        if not (0 <= r < len(self._inc_rows)):
            return
        i = self._inc_rows[r]
        ev = {k: v for k, v in i.evidence.items() if k != "fit"}
        rows = "".join("<tr><td style='color:%s;padding-right:14px'>%s</td><td>%s</td></tr>"
                       % (C["muted"], html.escape(k.replace("_", " ")), html.escape(str(v))) for k, v in ev.items())
        self.inc_detail.setText("<b style='color:%s'>%s</b> · %s<br><table>%s</table>"
                                % (SEV[i.severity], i.kind, html.escape(i.summary), rows))
        if self.inc_btn_box is not None:
            self.inc_btn_host.removeWidget(self.inc_btn_box)
            self.inc_btn_box.setParent(None)
            self.inc_btn_box.deleteLater()
        self.inc_btn_box = QWidget()
        row = QHBoxLayout(self.inc_btn_box); row.setContentsMargins(0, 6, 0, 0)
        self.inc_btn_host.addWidget(self.inc_btn_box)
        for key in i.fixes:
            label = {"optimize": "Optimize memory", "deadlock_scan": "Scan for deadlock"}.get(key) or fixes.ACTIONS[key][0]
            b = QPushButton(label); b.setProperty("class", "danger" if key == "kill" else "primary")
            b.setEnabled(i.active)
            b.clicked.connect(lambda _=False, k=key, pid=i.pid: self.run_fix(k, pid, by="user"))
            row.addWidget(b)
        row.addStretch()

    def update_labs(self):
        for pid, (kind, p) in list(self.labs.items()):
            if p.poll() is not None:
                del self.labs[pid]
        if self.labs:
            self.lab_list.setText("Running: " + ", ".join("<b>%s</b> (PID %d)" % (lab.KINDS[k], pid)
                                                         for pid, (k, _) in self.labs.items()))
        else:
            self.lab_list.setText("No lab programs running.")

    def update_report_text(self):
        hist = self.engine.history
        kinds = {}
        for i in hist:
            kinds[i.kind] = kinds.get(i.kind, 0) + 1
        ok = sum(1 for f in self.fix_log if f.ok)
        self.rep_text.setText(
            "Monitoring for <b>%s</b> · <b>%d</b> problems detected (%s) · <b>%d</b> fixes applied, %d failed · "
            "<b>%d</b> deadlock scans" % (time.strftime("%H:%M:%S", time.gmtime(time.time() - self.mon.start_time)),
                                          len(hist), ", ".join("%s %d" % kv for kv in kinds.items()) or "none",
                                          ok, len(self.fix_log) - ok, len(self.scans)))

    # ------------------------------------------------------------------ actions
    def act_on_selected(self, key):
        if self.selected_pid is None:
            return
        if key == "scan":
            self.nav.setCurrentRow(4)
            self.start_scan(self.selected_pid)
            return
        self.run_fix(key, self.selected_pid, by="user")

    def run_fix(self, key, pid, by="user"):
        if key == "deadlock_scan":
            self.nav.setCurrentRow(4); self.start_scan(pid); return
        if key == "kill" and by == "user":
            name = self.mon.procs.get(pid, {}).get("name", "?")
            if QMessageBox.question(self, "Terminate", "Terminate %s (PID %s)? Unsaved work in it will be lost."
                                    % (name, pid)) != QMessageBox.Yes:
                return
        if not winapi.IS_WINDOWS:
            QMessageBox.information(self, "Windows only", "Fixes call Windows system calls; run SysSentinel on Windows.")
            return
        self.statusBar().showMessage("Applying %s…" % key)

        def job():
            if key == "optimize":
                busy = {p for p, r in self.mon.procs.items() if r["cpu"] > 5}
                r = fixes.optimize_memory(protect={os.getpid()}, busy=busy)
            else:
                r = fixes.ACTIONS[key][1](pid)
            r.by = by
            return r

        fut = self.pool.submit(job)
        fut.add_done_callback(lambda f: self.bridge.fix_done.emit(f.result() if not f.exception() else
                                                                  fixes.FixResult(key, str(pid), False, str(f.exception()))))

    def on_fix_done(self, r):
        if not hasattr(r, "by"):
            r.by = "user"
        self.fix_log.append(r)
        row = self.ftable.rowCount(); self.ftable.insertRow(row)
        vals = [time.strftime("%H:%M:%S", time.localtime(r.t)), r.action, r.target,
                ("✔ " if r.ok else "✘ ") + r.message, ", ".join(r.syscalls), r.by]
        for c, val in enumerate(vals):
            it = QTableWidgetItem(val)
            if c == 3:
                it.setForeground(QColor(C["green"] if r.ok else C["red"]))
            self.ftable.setItem(row, c, it)
        self.ftable.resizeRowsToContents()
        self.statusBar().showMessage("%s: %s" % (r.action, r.message), 8000)

    def auto_fix_step(self):
        if not self.auto_fix.isChecked() or not winapi.IS_WINDOWS:
            return
        fg = winapi.foreground_pid()
        for i in self.engine.active():
            if i.kind == "RunawayCpu" and i.pid not in self.auto_fixed and i.pid != fg and i.pid != os.getpid():
                self.auto_fixed.add(i.pid)
                self.run_fix("eco", i.pid, by="auto")
            if i.kind == "MemoryPressure" and time.time() - self.last_optimize > 120:
                self.last_optimize = time.time()
                self.run_fix("optimize", None, by="auto")

    # ------------------------------------------------------------------ deadlock
    def scan_from_field(self):
        try:
            self.start_scan(int(self.dl_pid.text()))
        except ValueError:
            pass

    def scan_suspects(self):
        pids = {i.pid for i in self.engine.active() if i.kind == "HungWindow"} | set(self.labs)
        for pid in pids:
            self.start_scan(pid)
        if not pids:
            self.dl_text.setPlainText("No hung or lab processes to scan. Enter a PID or start the deadlock lab.")

    def start_scan(self, pid):
        if not winapi.IS_WINDOWS:
            self.dl_text.setPlainText("Wait Chain Traversal needs Windows.")
            return
        self.dl_text.setPlainText("Scanning PID %d…" % pid)

        def job():
            return deadlock.scan_process(pid)

        fut = self.pool.submit(job)
        fut.add_done_callback(lambda f: self.bridge.scan_done.emit(
            f.result() if not f.exception() else {"pid": pid, "error": str(f.exception())}))

    def on_scan_done(self, res):
        pid = res["pid"]
        if "error" in res:
            self.dl_text.setPlainText("Scan of PID %d failed: %s" % (pid, res["error"]))
            return
        self.scans.append(res)
        name = self.mon.procs.get(pid, {}).get("name", "?")
        self.engine.report_deadlock(pid, name, res)
        self.graph.show_result(res)
        lines = ["%s (PID %d): %d threads scanned in %.1f ms" % (name, pid, len(res["threads"]), res["ms"]),
                 "%d threads blocked" % len(res["blocked"]), ""]
        if res["cycles"]:
            lines.append("DEADLOCK: %d wait cycle(s) found" % len(res["cycles"]))
            for cyc in res["cycles"]:
                parts = []
                for i, a in enumerate(cyc):
                    b = cyc[(i + 1) % len(cyc)]
                    parts.append("T%d waits for %s owned by T%d" % (a, res["edges"].get((a, b), "?"), b))
                lines += ["  " + p for p in parts]
            lines += ["", "Circular wait = all four Coffman conditions hold. These threads can never continue;",
                      "the only recovery is to terminate the process (or kill one thread in the cycle)."]
        else:
            lines.append("No wait cycle: no deadlock in this process.")
        lines.append("")
        for tid, nodes in list(res["chains"].items())[:40]:
            desc = " → ".join("T%d[%s]" % (n["tid"], n["status"]) if n["kind"] == "thread"
                              else "%s[%s]" % (n["type"], n["status"]) for n in nodes)
            lines.append(desc)
        self.dl_text.setPlainText("\n".join(lines))

    # ------------------------------------------------------------------ lab
    def start_lab(self, kind):
        p = lab.spawn(kind)
        self.labs[p.pid] = (kind, p)
        self.update_labs()

    def stop_labs(self):
        for pid, (_, p) in list(self.labs.items()):
            try:
                psutil.Process(pid).kill()
            except psutil.Error:
                pass
        self.labs.clear()
        self.update_labs()

    # ------------------------------------------------------------------ report
    def export_report(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save report", "SysSentinel_report.html", "HTML (*.html)")
        if path:
            write_report(path, self.mon, self.engine, self.fix_log, self.scans)
            self.statusBar().showMessage("Report saved to " + path, 8000)

    def closeEvent(self, e):
        self.stop_labs()
        self.sync_page.shutdown()
        self.mon.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
        e.accept()


def _excepthook(tp, val, tb):
    log.error("uncaught: %s", "".join(traceback.format_exception(tp, val, tb)))
    sys.__excepthook__(tp, val, tb)


def main():
    sys.excepthook = _excepthook
    import platform
    log.info("start: Python %s, %s, psutil %s, admin=%s", platform.python_version(), platform.platform(),
             psutil.__version__, winapi.is_admin() if winapi.IS_WINDOWS else "n/a")
    pg.setConfigOptions(antialias=True)
    app = QApplication(sys.argv)
    app.setStyleSheet(QSS)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
