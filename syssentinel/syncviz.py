"""
syncviz.py - Bounded-buffer (producer-consumer) with REAL threads and
counting semaphores, built so the GUI can watch every wait() and signal().

    semaphore mutex = 1, empty = N, full = 0
    Producer: wait(empty); wait(mutex); add;    signal(mutex); signal(full)
    Consumer: wait(full);  wait(mutex); remove; signal(mutex); signal(empty)

"Wrong order" mode swaps the producer's first two waits:
    Producer: wait(mutex); wait(empty); ...
When the buffer is full, a producer holds the mutex while it waits for an empty
slot, and every consumer waits for the mutex: a deadlock, exactly as the
lecture warns. The GUI detects it (every thread blocked, nothing moves).
"""
import threading
import time
from collections import deque


class Semaphore:
    """Textbook counting semaphore. The value may go negative: -k means
    k threads are blocked on it. Built on a Condition so it can be observed."""

    def __init__(self, name, value):
        self.name = name
        self.value = value
        self.cond = threading.Condition()
        self.waiting = []          # names of blocked threads
        self._wakeups = 0

    def wait(self, who, stop):
        with self.cond:
            self.value -= 1
            if self.value < 0:
                self.waiting.append(who)
                while self._wakeups == 0:
                    if stop.is_set():
                        self.waiting.remove(who)
                        self.value += 1
                        return False
                    self.cond.wait(0.1)
                self._wakeups -= 1
                self.waiting.remove(who)
            return True

    def signal(self):
        with self.cond:
            self.value += 1
            if self.value <= 0:
                self._wakeups += 1
                self.cond.notify()


class BoundedBuffer:
    def __init__(self, size=5, producers=2, consumers=2, delay=0.6, wrong_order=False):
        self.size = size
        self.delay = delay
        self.wrong_order = wrong_order
        self.buf = [None] * size
        self.inp = self.out = 0
        self.mutex = Semaphore("mutex", 1)
        self.empty = Semaphore("empty", size)
        self.full = Semaphore("full", 0)
        self.stop = threading.Event()
        self.lock = threading.Lock()                 # protects the fields below for the GUI
        self.state = {}                              # thread name -> text
        self.done = {}                               # thread name -> items produced/consumed
        self.mutex_owner = None
        self.produced = self.consumed = 0
        self.next_item = 1
        self.events = deque(maxlen=200)
        self.last_progress = time.time()
        self.t0 = time.time()
        self.threads = []
        for i in range(producers):
            self.threads.append(threading.Thread(target=self._producer, args=("P%d" % (i + 1),),
                                                 name="producer-%d" % (i + 1), daemon=True))
        for i in range(consumers):
            self.threads.append(threading.Thread(target=self._consumer, args=("C%d" % (i + 1),),
                                                 name="consumer-%d" % (i + 1), daemon=True))

    # ------------------------------------------------------------ helpers
    def _set(self, who, text):
        with self.lock:
            self.state[who] = text

    def _log(self, text):
        with self.lock:
            self.events.append("%6.1fs  %s" % (time.time() - self.t0, text))

    def _sleep(self, k=1.0):
        self.stop.wait(self.delay * k)

    def _p(self, sem, who):
        self._set(who, "waiting on %s" % sem.name)
        ok = sem.wait(who, self.stop)
        if ok and sem is self.mutex:
            with self.lock:
                self.mutex_owner = who
        return ok

    def _v(self, sem, who):
        if sem is self.mutex:
            with self.lock:
                self.mutex_owner = None
        sem.signal()

    # ------------------------------------------------------------ threads
    def _producer(self, who):
        with self.lock:
            self.done[who] = 0
        while not self.stop.is_set():
            self._set(who, "producing an item")
            self._sleep(1.0)
            first, second = (self.mutex, self.empty) if self.wrong_order else (self.empty, self.mutex)
            if not self._p(first, who) or not self._p(second, who):
                break
            with self.lock:
                item = self.next_item
                self.next_item += 1
                self.buf[self.inp] = item
                slot = self.inp
                self.inp = (self.inp + 1) % self.size
                self.produced += 1
                self.done[who] += 1
                self.last_progress = time.time()
                self.state[who] = "in critical section (adding #%d)" % item
            self._log("%s put item #%d in slot %d" % (who, item, slot))
            self._sleep(0.3)
            self._v(self.mutex, who)
            self._v(self.full, who)
        self._set(who, "stopped")

    def _consumer(self, who):
        with self.lock:
            self.done[who] = 0
        while not self.stop.is_set():
            if not self._p(self.full, who) or not self._p(self.mutex, who):
                break
            with self.lock:
                item = self.buf[self.out]
                self.buf[self.out] = None
                slot = self.out
                self.out = (self.out + 1) % self.size
                self.consumed += 1
                self.done[who] += 1
                self.last_progress = time.time()
                self.state[who] = "in critical section (removing #%d)" % item
            self._log("%s took item #%d from slot %d" % (who, item, slot))
            self._sleep(0.3)
            self._v(self.mutex, who)
            self._v(self.empty, who)
            self._set(who, "consuming the item")
            self._sleep(1.4)
        self._set(who, "stopped")

    # ------------------------------------------------------------ control
    def start(self):
        self._log("started: buffer %d, %s order" % (self.size, "WRONG" if self.wrong_order else "correct"))
        for t in self.threads:
            t.start()

    def shutdown(self):
        self.stop.set()
        for t in self.threads:
            t.join(timeout=1.0)

    def snapshot(self):
        with self.lock:
            st = dict(self.state)
            snap = {"buf": list(self.buf), "inp": self.inp, "out": self.out,
                    "mutex": self.mutex.value, "empty": self.empty.value, "full": self.full.value,
                    "mutex_owner": self.mutex_owner, "state": st, "done": dict(self.done),
                    "produced": self.produced, "consumed": self.consumed,
                    "events": list(self.events), "idle_s": time.time() - self.last_progress}
        blocked = [w for w, s in st.items() if s.startswith("waiting")]
        snap["deadlock"] = bool(st) and len(blocked) == len(st) and snap["idle_s"] > 3 * self.delay + 1
        return snap
