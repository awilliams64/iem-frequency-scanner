"""
Show Monitor - show-day RF watch for the IEM Frequency Scanner.

Opened from the main app (Show Monitor button) once a frequency plan exists.
It hops the RTL-SDR only over the planned IEM channels and their backups, so
one cycle takes about a second instead of a full-band sweep, and for each
channel it reports:

  IEM channels (transmitter on)
    - carrier present / weak / missing (SNR above the hop's noise floor)
    - new energy in the guard zone beside the carrier, compared with a
      baseline learned when monitoring starts (the IEM's own FM sidebands,
      within +/- the exclusion width, are ignored)
  Backup channels (the rest of the Galaxy group, or the best scan slots)
    - clear / busy right now, how long it has been clear, worst level seen,
      and whether it would land on an intermod product of the active plan
    - ranked, with the best one shown as BEST BACKUP

Alerts change the banner, go to the monitor log and the main Event Log, are
written to monitor_YYYYmmdd_HHMMSS.csv, and can beep. If the rtl_tcp stream
drops, the monitor restarts it on its own (baselines are kept).

Limits: an RTL-SDR can't see an interferer sitting right on top of a live
FM carrier - only what shows up beside it, or a carrier that drops. Levels
are relative dB, not calibrated.

Listening: click an IEM's spectrum (or Listen beside a backup) to hear it.
MonitorEngine is the only thing that drives the tuner, so it parks on that
channel (tuned PARK_OFF above it) instead of hopping, keeps reporting every
target inside the same window, and fm_listen.Listener demodulates the
continuous IQ from the same rtl_tcp session. Channels outside the window
show "paused" until listening stops.
"""
import collections
import csv
import math
import os
import queue
import threading
import time
import tkinter as tk
import traceback
from functools import partial
from typing import Any
from tkinter import ttk

import fm_listen

BIN_HZ = 12500
WIN_K = 24                  # window = +/-24 bins = +/-300 kHz around a target
HOP_REACH = 0.575           # MHz: |target - hop centre| <= this keeps the window in the hop
                            # (a hop keeps -0.9..+0.8875 MHz; the window needs +/-0.3)
DC_KEEP_OUT = 0.05          # MHz: keep carriers off the hop centre (DC is interpolated)
PARK_OFF = 0.3              # MHz: listening tunes this far above the channel
CARRIER_K = 2               # +/-25 kHz: where the carrier peak is measured
BACKUP_K = 8                # +/-100 kHz: what counts as a backup channel's slot
LEARN_CYCLES = 8            # baseline = median of the first cycles ...
LEARN_SECS = 8.0            # ... and at least this long
HISTORY = 900               # cycles kept for sparklines (~15 min at 1 s)
IMD_GUARD = 0.1             # MHz


# ---------------------------------------------------------------------------
# Pure logic (no Tk) - easy to test
# ---------------------------------------------------------------------------
def scale(v, v0, v1, p0, p1, clamp=False):
    """Map v from [v0, v1] onto pixels [p0, p1] (optionally clamping v first).
    Bound per row with functools.partial so the drawing loops build no closures."""
    if clamp:
        v = min(max(v, min(v0, v1)), max(v0, v1))
    return p0 + (p1 - p0) * (v - v0) / (v1 - v0)


class Target:
    """One frequency the monitor watches."""

    def __init__(self, name, mhz, kind, gc=""):
        self.name, self.mhz, self.kind, self.gc = name, round(mhz, 4), kind, gc
        self.tx_on = kind == "iem"     # an IEM marked off is watched like a backup


def plan_hops(freqs, reach=HOP_REACH, dc=DC_KEEP_OUT):
    """Fewest hop centres (MHz, on the 12.5 kHz grid) so every target is
    within `reach` of a centre and none is within `dc` of one."""
    fs = sorted(set(round(f, 4) for f in freqs))
    hops, i = [], 0
    step = BIN_HZ / 1e6
    while i < len(fs):
        j = i
        while j + 1 < len(fs) and fs[j + 1] - fs[i] <= 2 * reach:
            j += 1
        while True:
            grp = fs[i:j + 1]
            lo_c, hi_c = grp[-1] - reach, grp[0] + reach
            c = None
            k = math.floor(hi_c / step)
            while k * step >= lo_c - 1e-9:
                cand = round(k * step, 4)
                if all(abs(f - cand) >= dc - 1e-9 for f in grp):
                    c = cand
                    break
                k -= 1
            if c is not None or j == i:
                if c is None:                 # single target: just offset it
                    c = round(math.floor((grp[0] + 0.3) / step) * step, 4)
                hops.append((c, grp))
                break
            j -= 1
        i = j + 1
    return hops


def imd3(fs):
    """3rd-order products: 2a-b and a+b-c (MHz)."""
    out = set()
    fs = list(fs)
    for a in fs:
        for b in fs:
            if a != b:
                out.add(round(2 * a - b, 4))
                for c in fs:
                    if c != a and c != b and a < b:
                        out.add(round(a + b - c, 4))
    return out


def backup_imd_hit(f, active, others=()):
    """True if backup f sits on a product of the active set, or if adding it
    to the active set makes a new product land on an active carrier."""
    base = list(active) + list(others)
    if any(abs(p - f) <= IMD_GUARD for p in imd3(base)):
        return True
    new = imd3(base + [f]) - imd3(base)
    return any(abs(p - x) <= IMD_GUARD for p in new for x in base)


class Analyzer:
    """Turns per-cycle windows into statuses. All dB are relative to the
    hop's noise floor (10th percentile), so gain changes don't matter."""

    def __init__(self, targets, now=time.time):
        self.targets = targets
        self.now = now
        self.excl_khz = 125.0
        self.thresh_db = 10.0
        self.clear_db = 10.0
        self.weak_db = 20.0
        self.lost_db = 10.0
        self.t0 = None
        self.cycles = 0
        self.learn: dict[str, list[Any]] = {t.name: [] for t in targets}
        self.base: dict[str, Any] = {}
        self.st = {t.name: self._fresh() for t in targets}

    @staticmethod
    def _fresh():
        return {"status": "standby", "text": "Learning baseline", "snr": None,
                "guard": None, "guard_off": None, "over": 0, "under": 0,
                "lost": 0, "clear_since": None, "worst": None, "imd": False,
                "win": None, "hist": collections.deque(maxlen=HISTORY)}

    def relearn(self):
        self.t0, self.cycles = None, 0
        self.learn = {t.name: [] for t in self.targets}
        self.base = {}
        for t in self.targets:
            s = self.st[t.name]
            s.update(status="standby", text="Learning baseline", over=0, under=0)

    @property
    def learning(self):
        return not self.base

    def guard_mask(self, np, t):
        k = np.arange(-WIN_K, WIN_K + 1)
        ex = int(math.ceil(self.excl_khz * 1000 / BIN_HZ))
        m = np.abs(k) > ex
        # ignore the other live IEMs' own sidebands if they fall in this window
        for o in self.targets:
            if o is not t and o.kind == "iem" and o.tx_on:
                d = (o.mhz - t.mhz) * 1e6 / BIN_HZ
                m &= np.abs(k - d) > ex
        return m

    def update(self, np, cycle):
        """cycle: {name: (window dB array len 2*WIN_K+1, floor dB)}.
        Returns [(target, old_status, new_status, text)] transitions."""
        now = self.now()
        if self.t0 is None:
            self.t0 = now
        self.cycles += 1
        rel = {n: w - fl for n, (w, fl) in cycle.items()}
        if not self.base:
            for n, r in rel.items():
                self.learn.setdefault(n, []).append(r)
            # done once *every* channel has enough samples - while listening
            # only the parked window is measured, and a channel learned from
            # nothing would never alert
            names = [t.name for t in self.targets]
            if (all(len(self.learn.get(n, ())) >= LEARN_CYCLES for n in names)
                    and now - self.t0 >= LEARN_SECS):
                self.base = {n: np.median(np.array(self.learn[n]), axis=0)
                             for n in names}
                self.learn = {}
        changes = []
        active = [t.mhz for t in self.targets if t.kind == "iem" and t.tx_on]
        for t in self.targets:
            r = rel.get(t.name)
            if r is None:
                continue
            s = self.st[t.name]
            s["win"] = r
            old = s["status"]
            if t.kind == "iem" and t.tx_on:
                self._eval_iem(np, t, s, r)
            else:
                self._eval_backup(t, s, r, now, active)
            s["hist"].append((now, s["snr"], s["guard"]))
            if s["status"] != old:
                changes.append((t, old, s["status"], s["text"]))
        return changes

    def _eval_iem(self, np, t, s, r):
        c = WIN_K
        snr = float(r[c - CARRIER_K:c + CARRIER_K + 1].max())
        s["snr"] = snr
        if self.learning:
            s["status"], s["text"] = "standby", "Learning baseline"
            s["guard"] = None
            return
        m = self.guard_mask(np, t)
        ex = r - self.base.get(t.name, r)
        if m.any():
            i = int(np.argmax(np.where(m, ex, -999)))
            s["guard"], s["guard_off"] = float(ex[i]), (i - WIN_K) * BIN_HZ / 1000
        else:
            s["guard"], s["guard_off"] = 0.0, None
        # carrier first: a dropped transmitter is the worst news
        s["lost"] = s["lost"] + 1 if snr < self.lost_db else 0
        if s["guard"] >= self.thresh_db:
            s["over"], s["under"] = s["over"] + 1, 0
        elif s["guard"] < self.thresh_db - 3:
            s["under"] += 1
            s["over"] = 0
        interf = (s["status"] == "serious" and s["under"] < 3) or s["over"] >= 2
        if s["lost"] >= 2:
            s["status"], s["text"] = "critical", "NO CARRIER - check transmitter / antenna"
        elif s["lost"] == 1:
            s["status"], s["text"] = "caution", f"Carrier dropping ({snr:.0f} dB)"
        elif interf:
            s["status"] = "serious"
            s["text"] = (f"Interference {s['guard_off']:+.0f} kHz "
                         f"(+{max(s['guard'], 0):.0f} dB over baseline)")
        elif snr < self.weak_db:
            s["status"], s["text"] = "caution", f"Weak carrier ({snr:.0f} dB)"
        else:
            s["status"], s["text"] = "normal", "Clear"

    def _eval_backup(self, t, s, r, now, active):
        c = WIN_K
        lvl = float(r[c - BACKUP_K:c + BACKUP_K + 1].max())
        s["snr"], s["guard"] = lvl, None
        s["worst"] = lvl if s["worst"] is None else max(s["worst"], lvl)
        s["imd"] = backup_imd_hit(t.mhz, [f for f in active if f != t.mhz])
        if lvl < self.clear_db:
            if s["clear_since"] is None:
                s["clear_since"] = now
            s["status"] = "caution" if s["imd"] else "normal"
            s["text"] = "Clear (intermod risk)" if s["imd"] else "Clear"
        else:
            s["clear_since"] = None
            s["status"], s["text"] = "serious", f"Busy (+{lvl:.0f} dB)"

    def ranked_backups(self):
        now = self.now()
        rows = []
        for t in self.targets:
            if t.kind == "iem" and t.tx_on:
                continue
            s = self.st[t.name]
            if s["snr"] is None:
                continue
            clear = s["clear_since"] is not None
            dur = now - s["clear_since"] if clear else 0
            rows.append(((0 if clear and not s["imd"] else 1 if clear else 2,
                          -dur, s["worst"] if s["worst"] is not None else 99), t, dur))
        rows.sort(key=lambda x: x[0])
        return [(t, d) for _, t, d in rows]

    def overall(self):
        """Worst status over the transmitting IEMs ('standby' while learning)."""
        rank = ["off", "standby", "normal", "caution", "serious", "critical"]
        sts = [self.st[t.name]["status"] for t in self.targets
               if t.kind == "iem" and t.tx_on]
        if not sts:
            return "off"
        if "standby" in sts:
            return "standby"
        return max(sts, key=rank.index)


class MonitorEngine:
    """Worker thread: hop over the targets and post one snapshot per cycle."""

    def __init__(self, np, sweeper, targets, out_q):
        self.np, self.sw, self.q = np, sweeper, out_q
        self.hops = plan_hops([t.mhz for t in targets])
        self.by_mhz = collections.defaultdict(list)
        for t in targets:
            self.by_mhz[t.mhz].append(t)
        self.alive = True
        # (MHz, serial) to park on while listening, set by the UI. The serial
        # makes STOP+LISTEN or A->B->A within one poll a new request.
        self.park_req: tuple[float, int] | None = None
        self._serial = 0

    def request_park(self, mhz):
        self._serial += 1
        self.park_req = (mhz, self._serial)
        return self._serial

    def unpark(self):
        self.park_req = None

    def run(self, proc):
        try:
            self.sw.connect(proc)
            self.q.put(("connected", None))
            while self.alive:
                req = self.park_req
                if req is not None:
                    self._park(req)
                    continue
                t0 = time.time()
                cycle: dict[str, Any] = {}
                for c, grp in self.hops:
                    if not self.running() or self.park_req is not None:
                        break
                    freqs, db = self.sw.hop(c)
                    self._windows(freqs, db, grp, cycle)
                else:
                    if self.running():
                        self.q.put(("cycle", (cycle, time.time() - t0)))
        except OSError as e:
            if self.alive:
                self.q.put(("error", str(e)))
        except Exception as e:      # noqa: BLE001 - a dead thread must restart
            traceback.print_exc()
            if self.alive:
                self.q.put(("error", f"{type(e).__name__}: {e}"))

    def _windows(self, freqs, db, grp, cycle):
        """Cut the +/-WIN_K bin window around each target out of a hop."""
        np = self.np
        f = np.asarray(freqs, dtype=np.int64)
        d = np.asarray(db, dtype=np.float32)
        floor = float(np.percentile(d, 10))
        for mhz in grp:
            k0 = int(np.argmin(np.abs(f - int(round(mhz * 1e6)))))
            lo, hi = k0 - WIN_K, k0 + WIN_K + 1
            if lo < 0 or hi > len(d):
                continue
            for t in self.by_mhz[mhz]:
                cycle[t.name] = (d[lo:hi].copy(), floor)

    def _park(self, req):
        """Listening: sit on one channel (tuned PARK_OFF above it, so DC is
        out of the way) for the FM demodulator, and keep reporting every
        target that fits in the same window so their alerts keep working."""
        mhz, serial = req
        lo = round(round((mhz + PARK_OFF) / (BIN_HZ / 1e6)) * (BIN_HZ / 1e6), 4)
        vf = self.sw.tune(lo)
        grp = [f for f in self.by_mhz
               if abs(f - lo) <= HOP_REACH and abs(f - lo) >= DC_KEEP_OUT]
        self.q.put(("parked", (mhz, lo, vf, serial)))
        last = time.time()
        while self.running() and self.park_req is req:
            for _ in range(10):               # 0.5 s, but notice a change fast
                time.sleep(0.05)
                if self.park_req is not req or not self.running():
                    return
            raw = self.sw.latest(self.sw.cap, vf)
            if raw is not None:
                cycle: dict[str, Any] = {}
                freqs, db = self.sw.spectrum(raw, lo)
                self._windows(freqs, db, grp, cycle)
                now = time.time()
                self.q.put(("cycle", (cycle, now - last)))
                last = now

    def running(self):
        return self.alive

    def stop(self):
        self.alive = False
        self.sw.close()


def gc_fmt(groups, g, c):
    """'G5-C2' for a grouped chart (AS-1200), 'Ch 3' for a single-group one
    (PSM200) - same rule as the main app."""
    return f"Ch {c}" if groups and len(groups) == 1 else f"G{g}-C{c}"


def build_targets(plan, groups, result, n_backup=12, fmt=None):
    """IEMs from the plan, then backups: the rest of the Galaxy group, or the
    best-scoring scan slots for any-frequency / custom plans."""
    gc_fmt_ = fmt or gc_fmt            # the app passes its own (knows channel names)
    out = []
    for i, f in enumerate(plan["freqs"], 1):
        gc = (gc_fmt_(groups, plan["group"], plan["chans"][i - 1]) if plan.get("group")
              else "")
        out.append(Target(f"IEM {i}", f, "iem", gc))
    used = {round(f, 4) for f in plan["freqs"]}
    cands = []
    if plan.get("group") and groups:
        cands = [(gc_fmt_(groups, plan["group"], c), f)
                 for c, f in enumerate(groups[plan["group"]], 1)]
    elif result:
        cands = [("", s[1]) for s in result.get("slots", [])]
    k = 0
    for gc, f in cands:
        if round(f, 4) in used or k >= n_backup:
            continue
        used.add(round(f, 4))
        k += 1
        out.append(Target(f"Backup {gc or f'{f:.3f}'}", f, "backup", gc))
    return out


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------
class ShowMonitor(tk.Toplevel):
    MAX_RESTARTS = 5            # per 10 minutes

    def __init__(self, app, targets, gain, deps):
        super().__init__(app)
        self.app, self.targets, self.gain, self.d = app, targets, gain, deps
        self.A = A = deps.A
        self.np = app.np
        self.title("Show Monitor - IEM Frequency Scanner")
        self.geometry("1180x760")
        self.minsize(900, 560)
        self.configure(bg=A["base"])
        self.q: queue.Queue[Any] = queue.Queue()
        self.an = Analyzer(targets)
        self.engine = None
        self.proc = None
        self.closing = False
        self.restarts: collections.deque[float] = collections.deque()
        self.cycle_s = None
        self.started = time.time()
        self.last_cycle = None
        self.sdr_state = "connecting"   # connecting/running/restarting/error
        self.listen_t: Target | None = None     # channel being listened to
        self.park_serial = 0
        self._restart_id = None                  # pending _start_stream after-id
        self.listener: fm_listen.Listener | None = None
        self.audio: Any = None
        self.seen: dict[str, float] = {}         # target name -> last time measured
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.csv_path: str | None = os.path.join(deps.APP_DIR, f"monitor_{stamp}.csv")
        self._csv_header()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.log(f"Monitoring {sum(t.kind == 'iem' for t in targets)} IEM(s) and "
                 f"{sum(t.kind == 'backup' for t in targets)} backup(s) in "
                 f"{len(plan_hops([t.mhz for t in targets]))} hop(s) per cycle, "
                 f"gain {gain:g} dB", "normal")
        self.log("Learning baseline - keep your IEMs transmitting normally", "standby")
        self._start_stream()
        self.after(150, self._poll)

    # ---- stream lifecycle ------------------------------------------------
    def _start_stream(self):
        hops = plan_hops([t.mhz for t in self.targets])
        try:
            self.proc, port = self.app.monitor_spawn(self.gain, hops[0][0])
        except OSError as e:
            self.log(f"Could not start rtl_tcp: {e}", "critical")
            self.sdr_state = "error"
            return
        sw = self.d.HopSweeper(self.np, port, self.gain)
        self.engine = MonitorEngine(self.np, sw, self.targets, self.q)
        threading.Thread(target=self.engine.run, args=(self.proc,), daemon=True).start()
        self.sdr_state = "connecting"

    def _stop_stream(self):
        self._stop_listener()
        if self.engine:
            self.engine.stop()
            self.engine = None
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None

    def _restart(self, why):
        now = time.time()
        while self.restarts and now - self.restarts[0] > 600:
            self.restarts.popleft()
        self._stop_stream()
        if len(self.restarts) >= self.MAX_RESTARTS:
            self.sdr_state = "error"
            self.log(f"SDR stream lost ({why}) - gave up after {self.MAX_RESTARTS} "
                     "restarts in 10 min. Check the USB cable, then press Restart SDR.",
                     "critical")
            self._event("SDR", "", "critical", f"stream lost: {why}")
            self._beep()
            return
        self.restarts.append(now)
        self.sdr_state = "restarting"
        self.log(f"SDR stream lost ({why}) - restarting", "serious")
        self._event("SDR", "", "serious", f"restart: {why}")
        self._schedule_start(1200)

    def _schedule_start(self, ms):
        """One pending (re)start at a time - a second click or error while
        one is waiting would otherwise start a second engine and rtl_tcp."""
        if self._restart_id is not None:
            try:
                self.after_cancel(self._restart_id)
            except tk.TclError:
                pass
        self._restart_id = self.after(ms, self._delayed_start)

    def _delayed_start(self):
        self._restart_id = None
        if not self.closing:
            self._start_stream()

    def manual_restart(self):
        self.restarts.clear()
        self._stop_stream()
        self.sdr_state = "restarting"
        self.log("Restarting SDR stream", "standby")
        self._schedule_start(600)

    def close(self):
        self.closing = True
        if self._restart_id is not None:
            try:
                self.after_cancel(self._restart_id)
            except tk.TclError:
                pass
        self._stop_stream()
        if self.audio:
            self.audio.close()
            self.audio = None
        self.app.monitor_closed()
        self.destroy()

    # ---- polling ------------------------------------------------------------
    def _poll(self):
        if self.closing:
            return
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "connected":
                    self.sdr_state = "running"
                    self.log("SDR connected", "normal")
                    if self.listen_t and self.engine:      # after a restart
                        self.park_serial = self.engine.request_park(self.listen_t.mhz)
                elif kind == "parked":
                    self._parked(*data)
                elif kind == "error":
                    self._restart(data)
                elif kind == "cycle":
                    try:
                        self._on_cycle(*data)
                    except Exception as e:      # noqa: BLE001 - keep polling
                        traceback.print_exc()
                        self.log(f"Monitor error (still running): {e}", "caution")
        except queue.Empty:
            pass
        # watchdog: no cycle in 10 s while running
        if (self.sdr_state == "running" and self.last_cycle
                and time.time() - self.last_cycle > 10):
            self.last_cycle = None
            self._restart("no data for 10 s")
        if self.listen_t:
            lis = self.listener
            self.lpanel.show(lis.meters if lis else None)
        self._draw_banner()
        self.after(200, self._poll)

    def _on_cycle(self, cycle, secs):
        self.last_cycle = time.time()
        for n in cycle:
            self.seen[n] = self.last_cycle
        self.cycle_s = secs if self.cycle_s is None else self.cycle_s * 0.8 + secs * 0.2
        was_learning = self.an.learning
        changes = self.an.update(self.np, cycle)
        if was_learning and not self.an.learning:
            self.log("Baseline learned - monitoring", "normal")
        for t, old, new, text in changes:
            if old == "standby" and new == "normal":
                continue
            if t.kind == "iem" and t.tx_on:
                self.log(f"{t.name} {t.mhz:.3f}: {text}", new)
                if new in ("serious", "critical"):
                    self._beep()
            self._event(t.name, t.mhz, new, text)
        self._redraw()

    # ---- listening ----------------------------------------------------------
    def listen(self, t, _e=None):
        """Toggle listening to target t (click again, or ■ Stop, to resume hopping)."""
        if self.listen_t is t:
            self.stop_listening()
            return
        if self.audio is None:
            self.audio = fm_listen.open_audio(self)
            if not self.audio.ok:
                self.log(f"No sound output ({self.audio.why}) - showing meters only",
                         "caution")
        self._stop_listener()
        self.listen_t = t
        self.lpanel.set_listening(True, f"{t.name}  {t.gc}  {t.mhz:.3f} MHz",
                                  "tuning…")
        if self.engine:
            self.park_serial = self.engine.request_park(t.mhz)
        self.log(f"Listening to {t.name} {t.mhz:.3f} - channels outside "
                 f"±{HOP_REACH:.1f} MHz are paused", "standby")
        self._redraw()

    def stop_listening(self):
        if not self.listen_t:
            return
        t = self.listen_t
        self.listen_t = None
        self._stop_listener()
        if self.engine:
            self.engine.unpark()
        self.lpanel.set_listening(False, "Click an IEM's spectrum (or Listen beside "
                                  "a backup) to hear it")
        self.log(f"Stopped listening to {t.name} - hopping all channels again", "standby")
        self._redraw()

    def _toggle_listen_btn(self):
        if self.listen_t:
            self.stop_listening()
        else:
            iems = [t for t in self.targets if t.kind == "iem"]
            if iems:
                self.listen(iems[0])

    def _parked(self, mhz, lo, vf, serial=None):
        t = self.listen_t
        if (not t or abs(t.mhz - mhz) > 1e-6 or not self.engine
                or (serial is not None and serial != self.park_serial)):
            return                            # an older request
        self._stop_listener()
        self.listener = fm_listen.Listener(self.np, self.engine.sw, lo * 1e6,
                                           mhz * 1e6, vf, self.audio,
                                           self.lpanel.options())
        self.lpanel.set_listening(True, f"{t.name}  {t.gc}  {t.mhz:.3f} MHz")

    def _stop_listener(self):
        if self.listener:
            self.listener.stop()
            self.listener = None

    def _listen_opts(self, opts):
        if self.listener:
            self.listener.set_options(opts)

    def _ranked(self):
        """Backups best first, with ones not measured lately (paused while
        listening) moved to the end - their 'clear' is out of date."""
        r = self.an.ranked_backups()
        return ([x for x in r if not self.paused(x[0])]
                + [x for x in r if self.paused(x[0])])

    def paused(self, t):
        """True while listening and t hasn't been measured for a few seconds."""
        return bool(self.listen_t) and time.time() - self.seen.get(t.name, 0) > 3

    # ---- logging ------------------------------------------------------------
    def _csv_header(self):
        if not self.csv_path:
            return
        try:
            with open(self.csv_path, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(["utc", "local", "target", "mhz", "status",
                                        "detail"])
        except OSError:
            self.csv_path = None

    def _event(self, name, mhz, status, text):
        if not self.csv_path:
            return
        try:
            with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
                                        time.strftime("%H:%M:%S"), name,
                                        f"{mhz:.3f}" if mhz != "" else "", status, text])
        except OSError:
            pass

    def log(self, msg, level="standby"):
        t = time.strftime("%H:%M:%S", time.gmtime())
        L = self.logt
        L.configure(state="normal")
        L.insert("1.0", "\n")
        L.insert("1.0", "  " + msg, level if level in ("serious", "critical") else "")
        cv = tk.Canvas(L, width=16, height=14, bg=L.cget("bg"), highlightthickness=0)
        self.d.draw_status(cv, 8, 7, level, 12)
        L.window_create("1.0", window=cv, align="center", padx=2)
        L.insert("1.0", t + "  ", "time")
        if int(L.index("end-1c").split(".")[0]) > 400:
            L.delete("300.0", "end")
        L.configure(state="disabled")
        try:
            self.app.status(f"Monitor: {msg}", level)
        except Exception:      # noqa: BLE001
            pass

    def _beep(self):
        if self.beep_var.get():
            try:
                if os.name == "nt":
                    import winsound
                    threading.Thread(target=winsound.Beep, args=(1400, 350),
                                     daemon=True).start()
                else:
                    self.bell()
            except Exception:      # noqa: BLE001
                self.bell()

    # ---- layout ---------------------------------------------------------------
    def _build(self):
        A, F = self.A, self.app.F
        # banner
        ban = tk.Frame(self, bg=A["base_header"], height=86)
        ban.pack(fill="x")
        ban.pack_propagate(False)
        self.ban_sym = tk.Canvas(ban, width=56, height=56, bg=A["base_header"],
                                 highlightthickness=0)
        self.ban_sym.pack(side="left", padx=(20, 10))
        txt = tk.Frame(ban, bg=A["base_header"])
        self.ban_txt = tk.Label(txt, text="CONNECTING", bg=A["base_header"], fg=A["text"],
                                font=(self.app.SANS, 26, "bold"))
        self.ban_txt.pack(anchor="w")
        self.ban_sub = tk.Label(txt, text="", bg=A["base_header"], fg=A["text2"],
                                font=F["body"])
        self.ban_sub.pack(anchor="w")
        ctl = tk.Frame(ban, bg=A["base_header"])
        ctl.pack(side="right", padx=16)
        self.beep_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(ctl, text="Beep on alerts", variable=self.beep_var,
                        style="Mon.TCheckbutton").grid(row=0, column=0, columnspan=2,
                                                       sticky="w")
        tk.Label(ctl, text="Alert at (dB over baseline)", bg=A["base_header"],
                 fg=A["text2"], font=F["tiny"]).grid(row=1, column=0, sticky="w")
        tk.Label(ctl, text="Ignore ± (kHz, IEM sidebands)", bg=A["base_header"],
                 fg=A["text2"], font=F["tiny"]).grid(row=1, column=1, sticky="w", padx=(8, 0))
        self.thr_var = tk.StringVar(value="10")
        self.exc_var = tk.StringVar(value="125")
        for col, var in ((0, self.thr_var), (1, self.exc_var)):
            sp = ttk.Spinbox(ctl, from_=3 if col == 0 else 50, to=30 if col == 0 else 250,
                             increment=1 if col == 0 else 25, width=6, textvariable=var,
                             command=self._settings)
            sp.grid(row=2, column=col, sticky="w", padx=(8 if col else 0, 0))
            sp.bind("<Return>", lambda e: self._settings())
        btns = tk.Frame(ban, bg=A["base_header"])
        btns.pack(side="right", padx=8)
        ttk.Button(btns, text="Re-learn Baseline", command=self._relearn).pack(
            fill="x", pady=2)
        ttk.Button(btns, text="Restart SDR", command=self.manual_restart).pack(
            fill="x", pady=2)
        txt.pack(side="left", fill="x", expand=True)
        self.ban_sub.config(wraplength=520, justify="left")

        lp = tk.Frame(self, bg=A["base_header"])
        lp.pack(fill="x", padx=8, pady=(8, 0))
        self.lpanel = fm_listen.ListenPanel(
            lp, A, F, self._toggle_listen_btn, self._listen_opts,
            hint="Click an IEM's spectrum (or Listen beside a backup) to hear it")
        self.lpanel.pack(fill="x", padx=1, pady=1)
        self.app.attach_help(self.lpanel)
        sysf = getattr(self.d, "system_for", None)   # deviation scale for the meters
        if sysf:
            sysi = sysf(self.app.mode_var.get())
            self.lpanel.set_system(sysi["max_dev_khz"], sysi.get("dev_rated", True))

        main = tk.PanedWindow(self, orient="vertical", bg=A["base"], sashwidth=8, bd=0)
        main.pack(fill="both", expand=True, padx=8, pady=8)
        iem = self.d.Card(main, "IEM Channels", F)
        main.add(iem, minsize=140, stretch="always")
        tk.Label(iem.right, text="click TX to mark a pack unused · spectrum ±300 kHz, "
                 "dashed = baseline", bg=A["base_header"], fg=A["placeholder"],
                 font=F["tiny"]).pack()
        self.cv = tk.Canvas(iem.body, bg=A["base"], highlightthickness=0)
        self.cv.pack(fill="both", expand=True, padx=1, pady=1)
        self.cv.bind("<Configure>", lambda e: self._redraw())

        low = tk.PanedWindow(main, orient="horizontal", bg=A["base"], sashwidth=8, bd=0)
        main.add(low, minsize=150, height=260)
        bk = self.d.Card(low, "Backup Channels", F)
        low.add(bk, minsize=320, width=560, stretch="always")
        self.bcv = tk.Canvas(bk.body, bg=A["base"], highlightthickness=0)
        self.bcv.pack(fill="both", expand=True, padx=1, pady=1)
        self.bcv.bind("<Configure>", lambda e: self._redraw())
        lg = self.d.Card(low, "Monitor Log", F)
        low.add(lg, minsize=260, stretch="always")
        self.logt = tk.Text(lg.body, bg=A["surface"], fg=A["text2"], relief="flat",
                            font=F["small"], wrap="word", padx=10, pady=6,
                            highlightthickness=0, cursor="arrow", height=8)
        sb = ttk.Scrollbar(lg.body, orient="vertical", command=self.logt.yview)
        self.logt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.logt.pack(fill="both", expand=True)
        self.logt.tag_configure("time", foreground=A["placeholder"], font=F["mono"])
        for s in ("serious", "critical"):
            self.logt.tag_configure(s, foreground=A[s])
        st = ttk.Style(self)
        st.configure("Mon.TCheckbutton", background=A["base_header"])
        st.map("Mon.TCheckbutton", background=[("active", A["base_header"])])

    def _settings(self):
        try:
            self.an.thresh_db = max(3.0, float(self.thr_var.get()))
            self.an.excl_khz = max(25.0, float(self.exc_var.get()))
        except ValueError:
            return
        self._redraw()

    def _relearn(self):
        self.an.relearn()
        self.log(f"Re-learning baseline ({LEARN_CYCLES} cycles)", "standby")

    def _tx_click(self, t, _e=None):
        self._toggle_tx(t)

    def _toggle_tx(self, t):
        t.tx_on = not t.tx_on
        self.an.st[t.name].update(status="standby", text="", over=0, under=0, lost=0,
                                  clear_since=None, worst=None)
        self.log(f"{t.name} {t.mhz:.3f} marked "
                 f"{'transmitting' if t.tx_on else 'not in use (watched as a spare)'}",
                 "standby")
        self._redraw()

    # ---- drawing ------------------------------------------------------------
    def _draw_banner(self):
        A = self.A
        if self.sdr_state in ("connecting", "restarting"):
            st, txt = "standby", "CONNECTING" if self.sdr_state == "connecting" else "RESTARTING SDR"
        elif self.sdr_state == "error":
            st, txt = "critical", "SDR OFFLINE"
        elif self.an.learning:
            st, txt = "standby", "LEARNING BASELINE"
        else:
            st = self.an.overall()
            txt = {"normal": "ALL CLEAR", "caution": "CAUTION", "serious": "INTERFERENCE",
                   "critical": "CARRIER LOST"}.get(st, "MONITORING")
        if getattr(self, "_ban_last", None) != (st, txt):
            self._ban_last = (st, txt)
            self.ban_sym.delete("all")
            self.d.draw_status(self.ban_sym, 28, 28, st, 46)
            self.ban_txt.config(text=txt, fg=A[st] if st in ("caution", "serious",
                                                              "critical") else A["text"])
        up = int(time.time() - self.started)
        sub = f"Up {up // 3600}:{up % 3600 // 60:02d}:{up % 60:02d}"
        if self.cycle_s:
            sub += f"  ·  cycle {self.cycle_s:.1f} s"
        if self.csv_path:
            sub += f"  ·  logging to {os.path.basename(self.csv_path)}"
        if self.listen_t:
            sub += (f"  ·  LISTENING to {self.listen_t.name} {self.listen_t.mhz:.3f}"
                    " - channels outside its window are paused")
        best = self._ranked()
        if best and not self.an.learning:
            t, _ = best[0]
            if self.an.st[t.name]["clear_since"] is not None and not self.paused(t):
                sub += f"  ·  best backup {t.gc or t.name} {t.mhz:.3f}"
        self.ban_sub.config(text=sub)

    def _redraw(self):
        if self.closing:
            return
        self._draw_iems()
        self._draw_backups()

    def _draw_iems(self):
        A, F, c, np = self.A, self.app.F, self.cv, self.np
        c.delete("all")
        W, H = c.winfo_width(), c.winfo_height()
        rows = [t for t in self.targets if t.kind == "iem"]
        if W < 200 or not rows:
            return
        rh = max(56, min(110, (H - 8) // max(1, len(rows))))
        sx0 = 470                               # mini spectrum
        sx1 = sx0 + max(160, int((W - sx0) * 0.45))
        hx0, hx1 = sx1 + 24, W - 14             # history sparkline
        for i, t in enumerate(rows):
            s = self.an.st[t.name]
            y0 = 4 + i * rh
            y1 = y0 + rh - 6
            ym = (y0 + y1) / 2
            c.create_rectangle(4, y0, W - 4, y1, fill=A["surface"], outline=A["base_header"])
            st = s["status"] if t.tx_on else "off"
            paused = self.paused(t)
            if paused:
                st = "off"
            self.d.draw_status(c, 24, ym, st, 18)
            c.create_text(44, y0 + 8, anchor="nw", text=f"{t.name}  {t.gc}",
                          fill=A["text"], font=F["h"])
            c.create_text(44, y0 + 28, anchor="nw", text=f"{t.mhz:.3f} MHz",
                          fill=A["text2"], font=F["mono_b"])
            tag = f"tx{i}"
            c.create_text(160, y0 + 30, anchor="nw",
                          text="TX ON" if t.tx_on else "TX OFF (spare)",
                          fill=A["normal"] if t.tx_on else A["off"],
                          font=F["tiny"], tags=tag)
            c.tag_bind(tag, "<Button-1>", partial(self._tx_click, t))
            c.tag_bind(tag, "<Enter>", lambda e: c.config(cursor="hand2"))
            c.tag_bind(tag, "<Leave>", lambda e: c.config(cursor=""))
            txt = s["text"] if t.tx_on else (f"Spare: {s['text']}" if s["text"] else "Spare")
            if paused:
                txt = "Paused while listening to another channel"
            c.create_text(250, y0 + 8, anchor="nw", text=txt, width=sx0 - 262,
                          fill=A[st] if st in ("caution", "serious", "critical") else A["text2"],
                          font=F["bold"])
            # carrier bar
            if s["snr"] is not None:
                bx0, bx1, by = 250, sx0 - 16, y1 - 16
                frac = max(0.0, min(1.0, s["snr"] / 50))
                c.create_rectangle(bx0, by, bx1, by + 8, fill=A["input"], outline=A["muted"])
                col = A["normal"] if s["snr"] >= self.an.weak_db else (
                    A["caution"] if s["snr"] >= self.an.lost_db else A["critical"])
                if not t.tx_on:
                    col = A["muted"]
                c.create_rectangle(bx0, by, bx0 + (bx1 - bx0) * frac, by + 8, fill=col,
                                   outline="")
                lab = (f"carrier {s['snr']:.0f} dB" if t.tx_on else
                       f"level {s['snr']:.0f} dB")
                if t.tx_on and s["guard"] is not None:
                    lab += f"   ·   beside it {s['guard']:+.0f} dB"
                c.create_text(bx0, by - 3, anchor="sw", text=lab, fill=A["placeholder"],
                              font=F["tiny"])
            # mini spectrum (click it to listen)
            w = s["win"]
            on = self.listen_t is t
            stag = f"sp{i}"
            c.create_rectangle(sx0, y0 + 4, sx1, y1 - 4, fill=A["base"],
                               outline=A["normal"] if on else A["muted"],
                               width=2 if on else 1, tags=stag)
            if w is not None:
                lo_db, hi_db = -5.0, max(40.0, float(w.max()) + 3)
                n = len(w)
                X = partial(scale, v0=0, v1=n - 1, p0=sx0 + 2, p1=sx1 - 2)
                Y = partial(scale, v0=lo_db, v1=hi_db, p0=y1 - 6, p1=y0 + 6, clamp=True)
                if t.tx_on:                      # ignored zone
                    ex = self.an.excl_khz * 1000 / BIN_HZ
                    c.create_rectangle(X(WIN_K - ex), y0 + 5, X(WIN_K + ex), y1 - 5,
                                       fill=A["base_hover"], outline="")
                    thr = self.an.thresh_db
                    base = self.an.base.get(t.name)
                    if base is not None:
                        pts = []
                        for k in range(n):
                            pts += [X(k), Y(base[k])]
                        c.create_line(*pts, fill=A["placeholder"], dash=(2, 2))
                        m = self.an.guard_mask(np, t)
                        hot = [k for k in range(n) if m[k] and w[k] - base[k] >= thr]
                        for k in hot:
                            c.create_line(X(k), Y(base[k]), X(k), Y(w[k]),
                                          fill=A["serious"], width=2)
                pts = []
                for k in range(n):
                    pts += [X(k), Y(float(w[k]))]
                c.create_line(*pts, fill=A["interactive"], width=1.5)
                c.create_line(X(WIN_K), y0 + 5, X(WIN_K), y1 - 5, fill=A["muted"])
            c.create_text(sx1 - 4, y0 + 7, anchor="ne", tags=stag,
                          text="■ STOP" if on else "▶ LISTEN",
                          fill=A["normal"] if on else A["interactive"], font=F["tiny"])
            c.tag_bind(stag, "<Button-1>", partial(self.listen, t))
            c.tag_bind(stag, "<Enter>", lambda e: c.config(cursor="hand2"))
            c.tag_bind(stag, "<Leave>", lambda e: c.config(cursor=""))
            c.create_text(sx0 + 3, y1 - 5, anchor="sw", text="-300", fill=A["placeholder"],
                          font=F["tiny"])
            c.create_text(sx1 - 3, y1 - 5, anchor="se", text="+300 kHz",
                          fill=A["placeholder"], font=F["tiny"])
            # history: carrier (blue) and guard excess (orange) over time
            hist = list(s["hist"])
            if hx1 - hx0 > 60:
                c.create_rectangle(hx0, y0 + 4, hx1, y1 - 4, fill=A["base"],
                                   outline=A["muted"])
                span = max(60.0, min(900.0, (hist[-1][0] - hist[0][0]) if hist else 60.0))
                c.create_text(hx0 + 3, y0 + 6, anchor="nw", fill=A["placeholder"],
                              font=F["tiny"], text=f"last {span / 60:.0f} min  "
                              "· blue carrier · orange beside")
                if len(hist) > 1:
                    t_end = hist[-1][0]
                    HX = partial(scale, v0=t_end - span, v1=t_end, p0=hx0 + 2, p1=hx1 - 2)
                    HY = partial(scale, v0=-10, v1=50, p0=y1 - 6, p1=y0 + 6, clamp=True)
                    for idx, col in ((1, A["interactive"]), (2, A["serious"])):
                        pts = []
                        for tt, *vals in hist:
                            v = vals[idx - 1]
                            if v is None or t_end - tt > span:
                                continue
                            pts += [HX(tt), HY(v)]
                        if len(pts) >= 4:
                            c.create_line(*pts, fill=col, width=1)
                    if t.tx_on:
                        yt = HY(self.an.thresh_db)
                        c.create_line(hx0 + 2, yt, hx1 - 2, yt, fill=A["serious"],
                                      dash=(1, 3))

    def _draw_backups(self):
        A, F, c = self.A, self.app.F, self.bcv
        c.delete("all")
        W, H = c.winfo_width(), c.winfo_height()
        if W < 100:
            return
        if self.an.learning and self.an.cycles == 0:
            c.create_text(14, 14, anchor="nw", text="Waiting for the first cycle…",
                          fill=A["placeholder"], font=F["small"])
            return
        cols = (14, 40, 160, 250, 380, 470, 530)
        heads = ("", "Channel", "MHz", "Now", "Clear for", "Worst", "Listen")
        for x, h in zip(cols, heads):
            c.create_text(x, 8, anchor="nw", text=h, fill=A["placeholder"], font=F["tiny"])
        y = 26
        for rank, (t, dur) in enumerate(self._ranked()):
            if y > H - 18:
                break
            s = self.an.st[t.name]
            best = (rank == 0 and s["clear_since"] is not None and not s["imd"]
                    and not self.paused(t))
            if best:
                c.create_rectangle(4, y - 3, W - 4, y + 19, fill=A["selected"], outline="")
            paused = self.paused(t)
            self.d.draw_status(c, cols[0] + 6, y + 8, "off" if paused else s["status"], 12)
            name = t.gc or (t.name if t.kind == "backup" else f"{t.name} (spare)")
            if t.kind == "iem":
                name += " (spare)"
            c.create_text(cols[1], y + 8, anchor="w", text=name, fill=A["text"],
                          font=F["small"])
            c.create_text(cols[2], y + 8, anchor="w", text=f"{t.mhz:.3f}",
                          fill=A["text2"], font=F["mono"])
            c.create_text(cols[3], y + 8, anchor="w",
                          text="paused" if paused else "BEST BACKUP" if best
                          else s["text"],
                          fill=A["normal"] if best else A[s["status"]]
                          if s["status"] in ("caution", "serious") else A["text2"],
                          font=F["small_b"] if best else F["small"])
            c.create_text(cols[4], y + 8, anchor="w",
                          text=f"{int(dur) // 60}:{int(dur) % 60:02d}"
                          if s["clear_since"] else "—", fill=A["text2"], font=F["mono"])
            c.create_text(cols[5], y + 8, anchor="w",
                          text=f"{s['worst']:+.0f} dB" if s["worst"] is not None else "",
                          fill=A["text2"], font=F["mono"])
            ltag = f"bl{rank}"
            on = self.listen_t is t
            c.create_text(cols[6], y + 8, anchor="w", tags=ltag,
                          text="Stop" if on else "Listen",
                          fill=A["normal"] if on else A["interactive"], font=F["small"])
            c.tag_bind(ltag, "<Button-1>", partial(self.listen, t))
            c.tag_bind(ltag, "<Enter>", lambda e: c.config(cursor="hand2"))
            c.tag_bind(ltag, "<Leave>", lambda e: c.config(cursor=""))
            y += 24
