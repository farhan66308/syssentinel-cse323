"""
concepts.py - the "OS concepts" pages of the GUI:

  BankersPage       Ch 7  deadlock avoidance (Banker's algorithm, safety + request)
  PagingPage        Ch 9  page-replacement simulator (FIFO, LRU, OPT, Clock, LFU, MFU)
  SyncPage          Sync  producer-consumer with real threads and semaphores

The algorithms live in bankers.py, paging.py and syncviz.py (pure Python,
unit-tested). This file only draws them. It is imported by app.py after app.py
has loaded, so it can reuse app's colours and widget helpers.
"""
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QPushButton, QSlider, QSpinBox, QSplitter, QTableWidget,
                               QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget)

from . import bankers, paging, syncviz
from .app import C, card, panel, plot

ALG_COLORS = {"FIFO": C["orange"], "LRU": C["blue"], "OPT": C["green"], "Clock": C["aqua"],
              "LFU": C["violet"], "MFU": C["magenta"]}


def header(v, title, text):
    t = QLabel(title); t.setProperty("class", "h"); v.addWidget(t)
    m = QLabel(text); m.setProperty("class", "m"); m.setWordWrap(True); v.addWidget(m)


def item(text, color=None, bold=False, editable=False, center=True):
    it = QTableWidgetItem(str(text))
    if center:
        it.setTextAlignment(Qt.AlignCenter)
    if color:
        it.setForeground(QBrush(QColor(color)))
    if bold:
        f = QFont(); f.setBold(True); it.setFont(f)
    if not editable:
        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    return it


def small_table(rows, cols, editable=True):
    t = QTableWidget(rows, cols)
    t.verticalHeader().setDefaultSectionSize(26)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    t.setEditTriggers(QAbstractItemView.AllEditTriggers if editable else QAbstractItemView.NoEditTriggers)
    return t


def badge(label, text, color):
    label.setText("<span style='background:%s;color:#fff;padding:4px 10px;border-radius:6px;"
                  "font-weight:600'>&nbsp;%s&nbsp;</span>" % (color, text))


# ===================================================================== Banker's algorithm
class BankersPage(QWidget):
    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(20, 18, 20, 18); v.setSpacing(10)
        header(v, "Deadlock avoidance: Banker's algorithm",
               "Each process declares its maximum need in advance. A request is granted only if the system stays in "
               "a SAFE state: an order exists in which every process can get what it needs, finish and release. "
               "Edit the Allocation, Max and Available cells, then run the safety check or try a request. "
               "Need = Max − Allocation.")

        top = QHBoxLayout()
        top.addWidget(QLabel("Processes")); self.n = QSpinBox(); self.n.setRange(1, 10); top.addWidget(self.n)
        top.addWidget(QLabel("Resource types")); self.m = QSpinBox(); self.m.setRange(1, 6); top.addWidget(self.m)
        b = QPushButton("Resize tables"); b.clicked.connect(self.resize_tables); top.addWidget(b)
        b = QPushButton("Load textbook example"); b.clicked.connect(self.load_textbook); top.addWidget(b)
        top.addStretch()
        b = QPushButton("Run safety algorithm"); b.setProperty("class", "primary"); b.clicked.connect(self.run_safety)
        top.addWidget(b)
        v.addLayout(top)

        grid = QGridLayout(); grid.setSpacing(10)
        self.t_alloc = small_table(5, 3); self.t_max = small_table(5, 3); self.t_need = small_table(5, 3, False)
        self.t_avail = small_table(1, 3); self.t_avail.setFixedHeight(64)
        for col, (title, t) in enumerate([("Allocation (held now)", self.t_alloc), ("Max (declared)", self.t_max),
                                          ("Need = Max − Allocation", self.t_need)]):
            f, fv = panel(title); fv.addWidget(t); grid.addWidget(f, 0, col)
            t.itemChanged.connect(self.update_need)
        f, fv = panel("Available (free instances)"); fv.addWidget(self.t_avail); grid.addWidget(f, 1, 0)
        f, fv = panel("Resource request")
        rq = QHBoxLayout()
        self.req_pid = QComboBox(); rq.addWidget(self.req_pid)
        self.req_vec = QLineEdit(); self.req_vec.setPlaceholderText("e.g. 1 0 2"); rq.addWidget(self.req_vec, 1)
        b = QPushButton("Request"); b.setProperty("class", "primary"); b.clicked.connect(self.run_request)
        rq.addWidget(b)
        self.apply_btn = QPushButton("Apply granted request"); self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self.apply_request); rq.addWidget(self.apply_btn)
        fv.addLayout(rq)
        grid.addWidget(f, 1, 1, 1, 2)
        v.addLayout(grid)

        res = QHBoxLayout()
        self.verdict = QLabel(); self.verdict.setTextFormat(Qt.RichText); res.addWidget(self.verdict)
        self.seq = QLabel(); self.seq.setTextFormat(Qt.RichText); self.seq.setWordWrap(True); res.addWidget(self.seq, 1)
        v.addLayout(res)

        f, fv = panel("Safety algorithm trace (Work starts as Available; a process runs if Need ≤ Work)")
        self.trace = small_table(0, 6, False)
        self.trace.setHorizontalHeaderLabels(["Step", "Process", "Need", "Work before", "Need ≤ Work?", "Work after"])
        self.trace.verticalHeader().hide()
        fv.addWidget(self.trace)
        v.addWidget(f, 1)
        self._pending = None
        self.load_textbook()

    # ------------------------------------------------------------ table plumbing
    def _labels(self):
        n, m = self.n.value(), self.m.value()
        res = [chr(ord("A") + j) for j in range(m)]
        procs = ["P%d" % i for i in range(n)]
        for t in (self.t_alloc, self.t_max, self.t_need):
            t.setHorizontalHeaderLabels(res); t.setVerticalHeaderLabels(procs)
        self.t_avail.setHorizontalHeaderLabels(res); self.t_avail.setVerticalHeaderLabels(["Free"])
        self.req_pid.clear(); self.req_pid.addItems(procs)

    def resize_tables(self):
        n, m = self.n.value(), self.m.value()
        for t in (self.t_alloc, self.t_max, self.t_need):
            t.blockSignals(True); t.setRowCount(n); t.setColumnCount(m)
            for i in range(n):
                for j in range(m):
                    if t.item(i, j) is None:
                        t.setItem(i, j, item(0, editable=t is not self.t_need))
            t.blockSignals(False)
        self.t_avail.setColumnCount(m)
        for j in range(m):
            if self.t_avail.item(0, j) is None:
                self.t_avail.setItem(0, j, item(0, editable=True))
        self._labels(); self.update_need()

    def _fill(self, t, rows):
        t.blockSignals(True)
        for i, r in enumerate(rows):
            for j, val in enumerate(r):
                t.setItem(i, j, item(val, editable=t is not self.t_need))
        t.blockSignals(False)

    def load_textbook(self):
        d = bankers.TEXTBOOK
        self.n.setValue(len(d["max"])); self.m.setValue(len(d["available"]))
        self.resize_tables()
        self._fill(self.t_alloc, d["allocation"]); self._fill(self.t_max, d["max"])
        self._fill(self.t_avail, [d["available"]])
        self.req_pid.setCurrentIndex(1); self.req_vec.setText("1 0 2")
        self.update_need(); self.run_safety()

    def _read(self, t):
        out = []
        for i in range(t.rowCount()):
            row = []
            for j in range(t.columnCount()):
                it = t.item(i, j)
                try:
                    row.append(int(it.text()) if it else 0)
                except ValueError:
                    raise ValueError("%s row %d, column %d is not a whole number." % (
                        {id(self.t_alloc): "Allocation", id(self.t_max): "Max",
                         id(self.t_avail): "Available"}.get(id(t), "Table"), i, j))
            out.append(row)
        return out

    def state(self):
        return self._read(self.t_avail)[0], self._read(self.t_max), self._read(self.t_alloc)

    def update_need(self, *_):
        try:
            _, mx, al = self.state()
        except ValueError:
            return
        need = bankers.need_matrix(mx, al)
        self.t_need.blockSignals(True)
        for i, r in enumerate(need):
            for j, val in enumerate(r):
                self.t_need.setItem(i, j, item(val, C["red"] if val < 0 else C["aqua"], bold=True))
        self.t_need.blockSignals(False)

    # ------------------------------------------------------------ actions
    def _show_trace(self, steps):
        self.trace.setRowCount(len(steps))
        for k, s in enumerate(steps):
            col = C["green"] if s["ok"] else C["muted"]
            vals = [k + 1, "P%d" % s["pid"], s["need"], s["work_before"], "yes → runs, releases" if s["ok"] else
                    "no → wait", s["work_after"]]
            for j, val in enumerate(vals):
                self.trace.setItem(k, j, item(val, col, bold=(j == 1 and s["ok"])))
        self.trace.scrollToBottom()

    def _error(self, msg):
        badge(self.verdict, "INPUT ERROR", C["red"]); self.seq.setText(msg)

    def run_safety(self):
        self.apply_btn.setEnabled(False); self._pending = None
        try:
            av, mx, al = self.state()
        except ValueError as e:
            return self._error(str(e))
        errs = bankers.validate(av, mx, al)
        if errs:
            return self._error(" ".join(errs))
        safe, seq, steps = bankers.safety(av, mx, al)
        self._show_trace(steps)
        if safe:
            badge(self.verdict, "SAFE STATE", C["green"])
            self.seq.setText("Safe sequence: <b>%s</b>. No deadlock can happen if requests follow the Banker's rules."
                             % " → ".join("P%d" % p for p in seq))
        else:
            stuck = sorted(set(range(len(al))) - set(seq))
            badge(self.verdict, "UNSAFE STATE", C["red"])
            self.seq.setText("No safe sequence. %s can never be sure to finish: a deadlock is possible."
                             % ", ".join("P%d" % p for p in stuck))

    def run_request(self):
        self.apply_btn.setEnabled(False); self._pending = None
        try:
            av, mx, al = self.state()
            req = [int(x) for x in self.req_vec.text().replace(",", " ").split()]
        except ValueError as e:
            return self._error(str(e) if "row" in str(e) else "Type the request as whole numbers, e.g. 1 0 2.")
        if len(req) != len(av):
            return self._error("The request needs %d numbers, one per resource type." % len(av))
        pid = self.req_pid.currentIndex()
        r = bankers.request(pid, req, av, mx, al)
        if "steps" in r:
            self._show_trace(r["steps"])
        if r["granted"]:
            badge(self.verdict, "GRANTED", C["green"])
            self._pending = r; self.apply_btn.setEnabled(True)
        else:
            badge(self.verdict, "DENIED" if "UNSAFE" in r["reason"] else "WAIT / ERROR", C["red"])
        self.seq.setText(r["reason"])

    def apply_request(self):
        if not self._pending:
            return
        self._fill(self.t_alloc, self._pending["allocation"]); self._fill(self.t_avail, [self._pending["available"]])
        self.update_need(); self.run_safety()
        self.seq.setText(self.seq.text() + "  (request applied to the tables)")


# ===================================================================== page replacement
class PagingPage(QWidget):
    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(20, 18, 20, 18); v.setSpacing(10)
        header(v, "Virtual memory: page-replacement simulator",
               "When a page fault happens and every frame is full, the OS must pick a victim page. Enter a reference "
               "string, choose the number of frames and an algorithm, and compare. Red columns are page faults, "
               "the victim is shown under each fault.")
        top = QHBoxLayout()
        top.addWidget(QLabel("Reference string"))
        self.refs = QLineEdit(" ".join(map(str, paging.TEXTBOOK_REFS))); top.addWidget(self.refs, 1)
        top.addWidget(QLabel("Frames")); self.frames = QSpinBox(); self.frames.setRange(1, 10); self.frames.setValue(3)
        top.addWidget(self.frames)
        self.alg = QComboBox(); self.alg.addItems(paging.ALGORITHMS); top.addWidget(self.alg)
        b = QPushButton("Simulate"); b.setProperty("class", "primary"); b.clicked.connect(self.run); top.addWidget(b)
        v.addLayout(top)
        pre = QHBoxLayout()
        for label, refs, fr, alg in [("Belady's anomaly string", paging.TEXTBOOK_REFS, 3, "FIFO"),
                                     ("Classic 20-reference string", paging.CLASSIC_REFS, 3, "LRU")]:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, r=refs, f=fr, a=alg: self.preset(r, f, a)); pre.addWidget(b)
        self.desc = QLabel(); self.desc.setProperty("class", "m"); self.desc.setWordWrap(True)
        pre.addWidget(self.desc, 1)
        v.addLayout(pre)

        cards = QHBoxLayout()
        self.c_faults = card("Page faults"); self.c_hits = card("Hits"); self.c_ratio = card("Fault rate")
        self.c_eat = card("Effective access time", sub="200 ns memory, 8 ms fault service")
        self.c_belady = card("Belady's anomaly")
        for c in (self.c_faults, self.c_hits, self.c_ratio, self.c_eat, self.c_belady):
            cards.addWidget(c)
        v.addLayout(cards)

        f, fv = panel("Frame contents after each reference")
        self.grid = QTableWidget(); self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.horizontalHeader().setDefaultSectionSize(38); self.grid.verticalHeader().setDefaultSectionSize(28)
        fv.addWidget(self.grid)
        v.addWidget(f)

        charts = QHBoxLayout()
        self.p_bar = plot("Faults at this frame count, all algorithms", "faults")
        self.p_curve = plot("Faults vs number of frames (a rise = Belady's anomaly)", "faults")
        self.p_curve.getAxis("bottom").setLabel("frames", color=C["muted"])
        charts.addWidget(self.p_bar); charts.addWidget(self.p_curve)
        v.addLayout(charts, 1)
        self.alg.currentTextChanged.connect(self.run); self.frames.valueChanged.connect(self.run)
        self.run()

    def preset(self, refs, frames, alg):
        self.refs.setText(" ".join(map(str, refs)))
        self.frames.blockSignals(True); self.frames.setValue(frames); self.frames.blockSignals(False)
        self.alg.blockSignals(True); self.alg.setCurrentText(alg); self.alg.blockSignals(False)
        self.run()

    def run(self, *_):
        alg, nf = self.alg.currentText(), self.frames.value()
        self.desc.setText("<b>%s</b>: %s" % (alg, paging.DESCRIPTIONS[alg]))
        try:
            refs = paging.parse_refs(self.refs.text())
        except ValueError:
            self.desc.setText("<span style='color:%s'>The reference string must be whole numbers separated by "
                              "spaces or commas.</span>" % C["red"])
            return
        steps = paging.simulate(alg, refs, nf)
        nfault = sum(1 for s in steps if not s["hit"])
        p = nfault / len(refs)
        self.c_faults.n.setText(str(nfault)); self.c_hits.n.setText(str(len(refs) - nfault))
        self.c_ratio.n.setText("%.0f %%" % (100 * p))
        eat = paging.eat_ns(p)
        self.c_eat.n.setText(("%.1f µs" % (eat / 1000)) if eat >= 1000 else "%.0f ns" % eat)
        self.c_eat.s.setText("%.0f× slower than RAM" % (eat / 200))

        # grid: one column per reference
        g = self.grid
        g.clear(); g.setColumnCount(len(refs)); g.setRowCount(nf + 2)
        g.setFixedHeight(min(28 * (nf + 2) + 34 + 18, 400))
        g.setHorizontalHeaderLabels([str(r) for r in refs])
        g.setVerticalHeaderLabels(["Frame %d" % (k + 1) for k in range(nf)] + ["Result", "Victim"])
        for c, s in enumerate(steps):
            for k, page in enumerate(s["frames"]):
                it = item("" if page is None else page)
                if k == s["slot"]:
                    it.setBackground(QBrush(QColor("#4a1f22" if not s["hit"] else "#173d27")))
                    f = QFont(); f.setBold(True); it.setFont(f)
                g.setItem(k, c, it)
            g.setItem(nf, c, item("F" if not s["hit"] else "✓", C["red"] if not s["hit"] else C["green"], bold=True))
            g.setItem(nf + 1, c, item("" if s["victim"] is None else s["victim"], C["muted"]))

        # charts
        self.p_bar.clear()
        counts = [paging.faults(a, refs, nf) for a in paging.ALGORITHMS]
        bars = pg.BarGraphItem(x=list(range(len(counts))), height=counts, width=0.6,
                               brushes=[pg.mkBrush(ALG_COLORS[a]) for a in paging.ALGORITHMS])
        self.p_bar.addItem(bars)
        self.p_bar.getAxis("bottom").setTicks([list(enumerate(paging.ALGORITHMS))])
        for i, cnt in enumerate(counts):
            t = pg.TextItem(str(cnt), color=C["text"], anchor=(0.5, 1)); t.setPos(i, cnt); self.p_bar.addItem(t)
        self.p_bar.setYRange(0, max(counts) * 1.2 + 1)

        self.p_curve.clear()
        if self.p_curve.plotItem.legend:
            self.p_curve.plotItem.legend.clear()
        maxf = max(7, nf)
        xs = list(range(1, maxf + 1))
        anomalies = {}
        for a in paging.ALGORITHMS:
            curve = paging.fault_curve(a, refs, maxf)
            w = 3 if a == alg else 1.5
            self.p_curve.plot(xs, curve, pen=pg.mkPen(ALG_COLORS[a], width=w), symbol="o", symbolSize=5,
                              symbolBrush=ALG_COLORS[a], name=a)
            if paging.belady_points(curve):
                anomalies[a] = paging.belady_points(curve)
        if anomalies:
            self.c_belady.n.setText("Yes")
            self.c_belady.s.setText("; ".join("%s at %s frames" % (a, ",".join(map(str, pts)))
                                              for a, pts in anomalies.items()))
            self.c_belady.n.setStyleSheet("color:%s" % C["red"])
        else:
            self.c_belady.n.setText("No"); self.c_belady.s.setText("more frames never hurt on this string")
            self.c_belady.n.setStyleSheet("")


# ===================================================================== producer-consumer
class SyncPage(QWidget):
    def __init__(self):
        super().__init__()
        self.bb = None
        self.hist = []
        v = QVBoxLayout(self); v.setContentsMargins(20, 18, 20, 18); v.setSpacing(10)
        header(v, "Synchronization: bounded buffer (producer–consumer)",
               "Real threads share a circular buffer, guarded by three counting semaphores: mutex = 1, empty = N, "
               "full = 0. A negative value means that many threads are blocked on it. Switch to the wrong wait() "
               "order to watch the deadlock the lecture warns about.")
        top = QHBoxLayout()
        self.size = QSpinBox(); self.size.setRange(1, 12); self.size.setValue(5)
        self.np = QSpinBox(); self.np.setRange(1, 6); self.np.setValue(2)
        self.nc = QSpinBox(); self.nc.setRange(1, 6); self.nc.setValue(2)
        for lab, w in (("Buffer size N", self.size), ("Producers", self.np), ("Consumers", self.nc)):
            top.addWidget(QLabel(lab)); top.addWidget(w)
        top.addWidget(QLabel("Speed"))
        self.speed = QSlider(Qt.Horizontal); self.speed.setRange(1, 10); self.speed.setValue(5)
        self.speed.setFixedWidth(120); top.addWidget(self.speed)
        self.mode = QComboBox()
        self.mode.addItems(["Correct: wait(empty) then wait(mutex)", "Wrong: wait(mutex) then wait(empty)"])
        top.addWidget(self.mode)
        self.start_btn = QPushButton("Start"); self.start_btn.setProperty("class", "primary")
        self.start_btn.clicked.connect(self.toggle); top.addWidget(self.start_btn)
        top.addStretch()
        v.addLayout(top)

        self.banner = QLabel(); self.banner.setTextFormat(Qt.RichText); self.banner.setWordWrap(True)
        v.addWidget(self.banner)

        f, fv = panel("Buffer (in = next slot a producer fills, out = next slot a consumer empties)")
        self.slot_row = QHBoxLayout(); self.slot_row.setSpacing(6); fv.addLayout(self.slot_row)
        self.slots = []
        v.addWidget(f)

        cards = QHBoxLayout()
        self.c_mutex = card("Semaphore mutex"); self.c_empty = card("Semaphore empty"); self.c_full = card("Semaphore full")
        self.c_prod = card("Produced"); self.c_cons = card("Consumed")
        for c in (self.c_mutex, self.c_empty, self.c_full, self.c_prod, self.c_cons):
            cards.addWidget(c)
        v.addLayout(cards)

        sp = QSplitter()
        left = QWidget(); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 0, 0)
        self.threads = small_table(0, 3, False)
        self.threads.setHorizontalHeaderLabels(["Thread", "State", "Items"]); self.threads.verticalHeader().hide()
        self.threads.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.threads.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.threads.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        lv.addWidget(self.threads, 1)
        self.p_sem = plot("Semaphore values over time", "value")
        self.l_full = self.p_sem.plot(pen=pg.mkPen(C["orange"], width=2), name="full")
        self.l_empty = self.p_sem.plot(pen=pg.mkPen(C["aqua"], width=2), name="empty")
        self.l_mutex = self.p_sem.plot(pen=pg.mkPen(C["violet"], width=2), name="mutex")
        lv.addWidget(self.p_sem, 1)
        sp.addWidget(left)
        self.log = QTextEdit(); self.log.setReadOnly(True); sp.addWidget(self.log)
        sp.setSizes([650, 420])
        v.addWidget(sp, 1)

        self._build_slots(self.size.value())
        self.banner.setText("Press <b>Start</b> to launch the producer and consumer threads.")
        self.timer = QTimer(self); self.timer.timeout.connect(self.refresh)

    def _build_slots(self, n):
        while self.slot_row.count():                  # remove old slots and the old stretch
            it = self.slot_row.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
        self.slots = []
        for i in range(n):
            lab = QLabel(); lab.setAlignment(Qt.AlignCenter); lab.setMinimumSize(58, 58)
            lab.setTextFormat(Qt.RichText)
            self.slot_row.addWidget(lab); self.slots.append(lab)
        self.slot_row.addStretch()

    def toggle(self):
        if self.bb:
            self.stop()
            return
        self._build_slots(self.size.value())
        delay = 1.2 / self.speed.value()
        self.bb = syncviz.BoundedBuffer(self.size.value(), self.np.value(), self.nc.value(), delay,
                                        wrong_order=self.mode.currentIndex() == 1)
        self.hist = []
        self.bb.start()
        self.start_btn.setText("Stop")
        for w in (self.size, self.np, self.nc, self.speed, self.mode):
            w.setEnabled(False)
        self.timer.start(150)

    def stop(self):
        if self.bb:
            self.bb.shutdown()
            self.refresh()
            self.bb = None
        self.timer.stop()
        self.start_btn.setText("Start")
        for w in (self.size, self.np, self.nc, self.speed, self.mode):
            w.setEnabled(True)

    def refresh(self):
        if not self.bb:
            return
        s = self.bb.snapshot()
        for i, lab in enumerate(self.slots):
            val = s["buf"][i]
            marks = []
            if i == s["inp"]:
                marks.append("in")
            if i == s["out"]:
                marks.append("out")
            bg = C["blue"] if val is not None else C["panel2"]
            lab.setStyleSheet("background:%s;border:1px solid %s;border-radius:8px" % (bg, C["line"]))
            lab.setText("<b style='font-size:13pt'>%s</b><br><span style='color:%s;font-size:8pt'>%s</span>"
                        % ("#%d" % val if val is not None else "·", "#fff" if val is not None else C["muted"],
                           " / ".join(marks) or "&nbsp;"))
        owner = s["mutex_owner"]
        self.c_mutex.n.setText(str(s["mutex"]))
        self.c_mutex.s.setText(("held by %s" % owner) if owner else "free")
        self.c_empty.n.setText(str(s["empty"])); self.c_empty.s.setText("free slots (negative = producers blocked)")
        self.c_full.n.setText(str(s["full"])); self.c_full.s.setText("filled slots (negative = consumers blocked)")
        self.c_prod.n.setText(str(s["produced"])); self.c_cons.n.setText(str(s["consumed"]))
        self.c_cons.s.setText("in buffer: %d" % (s["produced"] - s["consumed"]))

        names = sorted(s["state"], key=lambda n: (n[0] != "P", int(n[1:])))
        self.threads.setRowCount(len(names))
        for r, n in enumerate(names):
            st = s["state"][n]
            col = C["red"] if st.startswith("waiting") else C["green"] if "critical" in st else C["text"]
            self.threads.setItem(r, 0, item(("Producer " if n[0] == "P" else "Consumer ") + n, bold=True))
            self.threads.setItem(r, 1, item(st, col, center=False))
            self.threads.setItem(r, 2, item(s["done"].get(n, 0)))

        self.hist.append((s["full"], s["empty"], s["mutex"]))
        self.hist = self.hist[-300:]
        xs = list(range(len(self.hist)))
        self.l_full.setData(xs, [h[0] for h in self.hist])
        self.l_empty.setData(xs, [h[1] for h in self.hist])
        self.l_mutex.setData(xs, [h[2] for h in self.hist])
        self.log.setPlainText("\n".join(reversed(s["events"])))

        if s["deadlock"]:
            self.banner.setText(
                "<span style='background:%s;color:#fff;padding:4px 10px;border-radius:6px;font-weight:600'>"
                "&nbsp;DEADLOCK&nbsp;</span>&nbsp; Every thread is blocked. %s holds the mutex while waiting on "
                "<b>empty</b> (buffer full), and the consumers that would free a slot are waiting on <b>mutex</b>. "
                "That is hold-and-wait plus circular wait. Stop, switch to the correct order, and start again."
                % (C["red"], owner or "A producer"))
        else:
            self.banner.setText(
                "<span style='background:%s;color:#fff;padding:4px 10px;border-radius:6px;font-weight:600'>"
                "&nbsp;RUNNING&nbsp;</span>&nbsp; Mutual exclusion: at most one thread is in the critical section. "
                "Producers block on <b>empty</b> when the buffer is full; consumers block on <b>full</b> when it is "
                "empty." % C["green"])

    def shutdown(self):
        self.stop()
