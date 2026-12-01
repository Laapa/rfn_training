import queue
import threading
import time
from dataclasses import dataclass


@dataclass
class Snapshot:
    stamp: float
    m: dict = None
    u_set: float = 0.0
    current: float = 0.0
    error: str = ""


class Worker(threading.Thread):
    def __init__(self, trainer, tick_ms):
        super().__init__(daemon=True)
        self.tr = trainer
        self.period = tick_ms / 1000
        self.t0 = time.monotonic()
        self.actions = queue.Queue()
        self.snapshot = None

    def now(self):
        return time.monotonic() - self.t0

    def do(self, func, *args):
        self.actions.put((func, args))

    def busy(self):
        return self.actions.unfinished_tasks > 0

    def run(self):
        next_tick = time.monotonic()
        while True:
            try:
                func, args = self.actions.get(timeout=max(0.0, next_tick - time.monotonic()))
                try:
                    func(*args)
                except Exception as e:
                    self.tr.log(f"Не выполнено: {e}")
                finally:
                    self.actions.task_done()
                continue
            except queue.Empty:
                pass
            next_tick = max(next_tick + self.period, time.monotonic())
            self.tr.tick(self.now())
            self.snapshot = self.read()

    def read(self):
        res = self.tr.res
        try:
            return Snapshot(time.monotonic(), res.read_measurements(), res.read_setpoint(), res.read_current())
        except Exception as e:
            return Snapshot(time.monotonic(), error=str(e))
