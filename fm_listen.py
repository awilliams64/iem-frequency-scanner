"""
FM listening for the IEM Frequency Scanner.

Demodulates one IEM channel from the RTL-SDR's IQ stream and plays it on the
PC's sound output, with meters for checking a transmitter by ear and by eye.
It reads the same rtl_tcp session that Real-time Zoom and the Show Monitor
already have open (HopSweeper.read_from), so nothing else has to start.

Signal chain (all numpy, per ~55 ms USB buffer):
    2.4 Msps IQ -> mix the channel to 0 Hz -> 160 kHz channel filter,
    /10 -> 240 kHz -> FM discriminator (composite / MPX, in Hz of deviation)
    -> 19 kHz pilot? stereo (38 kHz L-R) : mono -> 15 kHz low-pass, /5 ->
    48 kHz -> de-emphasis -> squelch -> volume -> sound card

The Galaxy AS-1200 is specified at +/-15 kHz maximum deviation, stereo or
mono, 40 dB separation; the Shure PSM200 is mono at +/-35 kHz. The owner
passes the system's deviation (max_dev_khz) so the meters read against it. Like most analog
wireless, it almost certainly runs a compander, so what you hear here (no
expander) sounds compressed and slightly hissy compared with the bodypack -
fine for "is this my mix, is it clean, is it distorting", not for mixing.
"""
import collections
import math
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any

FS_IN = 2_400_000
DEC1 = 10
FS_IF = FS_IN // DEC1          # 240 kHz composite
DEC2 = 5
FS_AUDIO = FS_IF // DEC2       # 48 kHz
MAX_DEV_HZ = 15_000.0          # default scale: AS-1200 spec +/-15 kHz (PSM200: 35 kHz)
CHAN_HALF_HZ = 80_000          # channel filter half-width (Carson: 15k dev + 53k MPX)
MPX_GAIN = 0.45                # standard stereo MPX: 45 % (L+R), 45 % (L-R), ~10 % pilot
READ_BYTES = 262144            # one rtl_tcp USB buffer, ~55 ms
DEEMPH = {"Off": 0.0, "50 µs": 50e-6, "75 µs": 75e-6}


# ---------------------------------------------------------------------------
# Filters (numpy only - the app doesn't need scipy)
# ---------------------------------------------------------------------------
def lowpass_taps(np, ntaps, cutoff_hz, fs):
    """Windowed-sinc low-pass, unity DC gain, odd length (linear phase)."""
    n = np.arange(ntaps) - (ntaps - 1) / 2
    h = np.sinc(2 * cutoff_hz / fs * n) * np.blackman(ntaps)
    return (h / h.sum()).astype(np.float32)


def analytic_bandpass_taps(np, ntaps, f0_hz, half_bw_hz, fs):
    """Complex band-pass: passes +f0 only, so a real tone in gives its
    analytic (I + jQ) version out - amplitude and phase in one go."""
    n = np.arange(ntaps) - (ntaps - 1) / 2
    lp = lowpass_taps(np, ntaps, half_bw_hz, fs)
    return (2 * lp * np.exp(2j * np.pi * f0_hz / fs * n)).astype(np.complex64)


class Decimator:
    """FIR filter + decimate by D, only computing the kept outputs
    (sliding windows, stepped by D). Keeps its history across blocks."""

    def __init__(self, np, taps, factor, dtype):
        self.np, self.D = np, factor
        self.h = np.ascontiguousarray(taps[::-1]).astype(np.float32)
        self.T = len(taps)
        self.dtype = dtype
        self.reset()

    def reset(self):
        self.hist = self.np.zeros(self.T - 1, dtype=self.dtype)

    def __call__(self, x):
        np = self.np
        x = np.concatenate((self.hist, x.astype(self.dtype, copy=False)))
        n = (len(x) - self.T + 1) // self.D
        if n <= 0:
            self.hist = x
            return np.zeros(0, dtype=self.dtype)
        win = np.lib.stride_tricks.sliding_window_view(x, self.T)[:n * self.D:self.D]
        y = win @ self.h
        self.hist = x[n * self.D:]
        return y.astype(self.dtype, copy=False)


class FIR:
    """Full-rate FIR on a real signal with history (output delayed by
    (T-1)/2 samples). Complex taps give a complex output."""

    def __init__(self, np, taps):
        self.np, self.h = np, taps
        self.reset()

    def reset(self):
        self.hist = self.np.zeros(len(self.h) - 1, dtype=self.np.float32)

    def __call__(self, x):
        np = self.np
        if len(x) == 0:          # np.convolve 'valid' would swap its arguments
            return np.zeros(0, np.complex64 if np.iscomplexobj(self.h) else np.float32)
        x = np.concatenate((self.hist, x.astype(np.float32, copy=False)))
        self.hist = x[len(x) - (len(self.h) - 1):]
        if np.iscomplexobj(self.h):
            return (np.convolve(x, self.h.real, mode="valid")
                    + 1j * np.convolve(x, self.h.imag, mode="valid")).astype(np.complex64)
        return np.convolve(x, self.h, mode="valid").astype(np.float32)


class Delay:
    def __init__(self, np, n):
        self.np, self.n = np, n
        self.reset()

    def reset(self):
        self.buf = self.np.zeros(self.n, dtype=self.np.float32)

    def __call__(self, x):
        y = self.np.concatenate((self.buf, x))
        self.buf = y[len(y) - self.n:]
        return y[:len(x)]


class Deemphasis:
    """First-order de-emphasis (tau) as a short FIR of its impulse response."""

    def __init__(self, np, tau, fs=FS_AUDIO):
        self.np = np
        self.set(tau, fs)

    def set(self, tau, fs=FS_AUDIO):
        np = self.np
        self.tau = tau
        if tau <= 0:
            self.h = None
            return
        a = math.exp(-1.0 / (fs * tau))
        n = max(8, int(math.ceil(math.log(1e-6) / math.log(a))))
        h = (1 - a) * a ** np.arange(n)
        self.h = (h / h.sum()).astype(np.float32)
        self.hist = np.zeros((len(self.h) - 1, 2), dtype=np.float32)

    def __call__(self, x):                    # x: (n, 2)
        if self.h is None or len(x) == 0:
            return x
        np = self.np
        xx = np.concatenate((self.hist, x))
        self.hist = xx[len(xx) - (len(self.h) - 1):]
        return np.stack([np.convolve(xx[:, k], self.h, mode="valid")
                         for k in range(2)], axis=1).astype(np.float32)


# ---------------------------------------------------------------------------
# Demodulator
# ---------------------------------------------------------------------------
class FMDemod:
    """Stateful FM (stereo MPX) demodulator: process(raw IQ bytes) ->
    (audio float32 (n, 2) in -1..1 at full deviation, meters dict)."""

    PILOT_ON_HZ = 800.0         # pilot amplitude (Hz of deviation) to call it stereo
    PILOT_OFF_HZ = 500.0
    SQ_OPEN_HZ = 4700.0         # HF noise (60-100 kHz of the composite), rms Hz:
    SQ_CLOSE_HZ = 7500.0        # quality 10 dB opens, below 6 dB closes

    def __init__(self, np, offset_hz, deemph_s=50e-6, force_mono=False,
                 max_dev_hz=MAX_DEV_HZ):
        self.np = np
        self.max_dev = float(max_dev_hz)  # the system's rated peak deviation
        hc = lowpass_taps(np, 97, CHAN_HALF_HZ, FS_IN)
        self.dec1 = Decimator(np, hc, DEC1, np.complex64)
        # the L-R sidebands at 38 kHz come out a little low: the channel
        # filter droops there, and the phase-difference discriminator acts
        # like a one-sample average (sinc). Left uncorrected they don't
        # cancel fully and separation stops near 28 dB; boost them back.
        k = np.arange(len(hc))
        h38 = abs(complex(np.sum(hc * np.exp(-2j * math.pi * 38_000 / FS_IN * k))))
        h0 = abs(float(np.sum(hc)))
        x = math.pi * 38_000 / FS_IF
        self.s_eq = float(1 / ((h38 / h0) * (math.sin(x) / x)))
        t = 191
        self.pilot = FIR(np, analytic_bandpass_taps(np, t, 19_000, 1_000, FS_IF))
        self.delay = Delay(np, (t - 1) // 2)
        lp = lowpass_taps(np, t, 15_000, FS_IF)
        self.dec_m = Decimator(np, lp, DEC2, np.float32)
        self.dec_s = Decimator(np, lp, DEC2, np.float32)
        self.deemph = Deemphasis(np, deemph_s)
        self.force_mono = force_mono
        self.set_offset(offset_hz)

    def set_offset(self, offset_hz):
        self.offset = float(offset_hz)
        self.w = -2 * math.pi * self.offset / FS_IN
        self.reset()

    def reset(self):
        np = self.np
        self.phase = 0.0
        self.prev = np.complex64(0)
        self.dc = None
        self.pamp = 0.0
        self.stereo = False
        self.sq_open = False
        self.hf = None
        for f in (self.dec1, self.pilot, self.delay, self.dec_m, self.dec_s):
            f.reset()
        self.deemph.set(self.deemph.tau)

    def set_deemph(self, tau):
        self.deemph.set(tau)

    def process(self, raw):
        np = self.np
        if len(raw) % 2:
            raw = raw[:-1]                    # whole I/Q pairs only
        iq = np.frombuffer(raw, dtype=np.uint8).astype(np.float32)
        iq = (iq - 127.4) * (1 / 128.0)
        z = iq[0::2] + 1j * iq[1::2]
        n = len(z)
        ph = self.phase + self.w * np.arange(n)
        z = (z * np.exp(1j * ph)).astype(np.complex64)
        self.phase = math.fmod(self.phase + self.w * n, 2 * math.pi)
        y = self.dec1(z)
        if len(y) < 2:
            return np.zeros((0, 2), np.float32), None
        rssi = 10 * math.log10(float(np.mean(np.abs(y) ** 2)) + 1e-12)
        yy = np.concatenate(([self.prev], y))
        self.prev = y[-1]
        f = np.angle(yy[1:] * np.conj(yy[:-1])).astype(np.float32) * (FS_IF / (2 * math.pi))
        mean = float(f.mean())
        self.dc = mean if self.dc is None else self.dc * 0.9 + mean * 0.1
        mpx = f - np.float32(self.dc)

        # FM noise above the stereo multiplex (60-100 kHz): ~0 with a solid
        # carrier, tens of kHz rms with no carrier -> squelch and quality
        spec = np.abs(np.fft.rfft(mpx * np.hanning(len(mpx)))) ** 2
        fr = np.fft.rfftfreq(len(mpx), 1 / FS_IF)
        band = (fr >= 60_000) & (fr <= 100_000)
        hf = math.sqrt(float(spec[band].sum()) * 2 / (np.hanning(len(mpx)) ** 2).sum()
                       / len(mpx)) if band.any() else 0.0
        # scale: rms over the 40 kHz band, as if spread over the whole composite
        hf *= math.sqrt(FS_IF / 2 / 40_000)
        self.hf = hf if self.hf is None else self.hf * 0.7 + hf * 0.3
        if rssi < -60:                       # no signal at all (dead or stuck
            self.sq_open = False             # stream): FM noise reads ~0 there
        elif self.sq_open and self.hf > self.SQ_CLOSE_HZ:
            self.sq_open = False
        elif not self.sq_open and self.hf < self.SQ_OPEN_HZ:
            self.sq_open = True

        p = self.pilot(mpx)
        d = self.delay(mpx)
        p2 = p * p                               # analytic pilot squared: 2x phase
        amp = math.sqrt(float(np.mean(np.abs(p2))))
        self.pamp = amp if not self.pamp else self.pamp * 0.8 + amp * 0.2
        if self.stereo and self.pamp < self.PILOT_OFF_HZ:
            self.stereo = False
        elif not self.stereo and self.pamp > self.PILOT_ON_HZ and self.sq_open:
            self.stereo = True
        m = self.dec_m(d)
        if self.stereo and not self.force_mono:
            # pilot = sin(wt) -> its analytic form squared is -exp(j2wt), so the
            # 38 kHz sub-carrier sin(2wt) is -Im(p^2)/|p^2|, sample by sample
            sub = -(p2.imag / np.maximum(np.abs(p2), np.float32(1e-3)))
            s = self.dec_s(d * sub.astype(np.float32) * (2 * self.s_eq))
            k = min(len(m), len(s))
            scale = 1 / (2 * MPX_GAIN * self.max_dev)
            left = (m[:k] + s[:k]) * scale
            right = (m[:k] - s[:k]) * scale
        else:
            self.dec_s(d)                       # keep its history in step
            if self.stereo:                     # stereo signal, listened in mono
                left = right = m * (1 / (2 * MPX_GAIN * self.max_dev))
            else:
                left = right = m * (1 / self.max_dev)
        audio = self.deemph(np.stack([left, right], axis=1).astype(np.float32))

        dev = float(np.percentile(np.abs(mpx), 99.5))
        meters = {
            "rssi_db": rssi,
            "dev_khz": dev / 1000,
            "dev_pct": 100 * dev / self.max_dev,
            "max_dev_khz": self.max_dev / 1000,
            "offset_khz": self.dc / 1000,
            "pilot_khz": self.pamp / 1000,
            "stereo": self.stereo,
            "quality_db": 20 * math.log10(self.max_dev / max(self.hf, 1.0)),
            "squelch_open": self.sq_open,
            "l_db": 20 * math.log10(float(np.abs(audio[:, 0]).max()) + 1e-6)
            if len(audio) else -120.0,
            "r_db": 20 * math.log10(float(np.abs(audio[:, 1]).max()) + 1e-6)
            if len(audio) else -120.0,
        }
        return audio, meters


# ---------------------------------------------------------------------------
# Sound output
# ---------------------------------------------------------------------------
class NullAudio:
    ok = False

    def __init__(self, why=""):
        self.why = why
        self.underruns = 0
        self.dropped = 0

    def write(self, block):
        pass

    def fill_s(self):
        return 0.0

    def close(self):
        pass


class AudioOut:
    """sounddevice stream fed from a small queue. The SDR clock and the sound
    card clock drift apart slowly, so the queue is kept between ~0.15 and
    0.6 s: the oldest audio is dropped if it grows, silence fills if it runs dry."""
    ok = True
    PREFILL = 0.15
    MAX_FILL = 0.6

    def __init__(self, sd, fs=FS_AUDIO):
        import numpy as np
        self.np, self.fs = np, fs
        self.q: collections.deque[Any] = collections.deque()
        self.n = 0
        self.lock = threading.Lock()
        self.started = False
        self.underruns = 0
        self.dropped = 0
        self.stream = sd.OutputStream(samplerate=fs, channels=2, dtype="float32",
                                      callback=self._cb, latency="high")
        self.stream.start()

    def write(self, block):
        if not len(block):
            return
        with self.lock:
            self.q.append(block)
            self.n += len(block)
            while self.n > self.MAX_FILL * self.fs and len(self.q) > 1:
                old = self.q.popleft()
                self.n -= len(old)
                self.dropped += 1

    def fill_s(self):
        return self.n / self.fs

    def _cb(self, outdata, frames, _time, _status):
        with self.lock:
            if not self.started and self.n < self.PREFILL * self.fs:
                outdata.fill(0)
                return
            self.started = True
            i = 0
            while i < frames and self.q:
                blk = self.q[0]
                k = min(frames - i, len(blk))
                outdata[i:i + k] = blk[:k]
                i += k
                self.n -= k
                if k == len(blk):
                    self.q.popleft()
                else:
                    self.q[0] = blk[k:]
            if i < frames:
                outdata[i:] = 0
                self.underruns += 1
                self.started = False           # build the cushion up again

    def close(self):
        for step in (self.stream.stop, self.stream.close):
            try:
                step()
            except Exception:      # noqa: BLE001 - close even if stop failed
                pass


def open_audio(parent=None, ask_install=True):
    """AudioOut if the sounddevice package works (offering to pip-install it
    once), else NullAudio with the reason - listening still shows meters."""
    try:
        import sounddevice as sd
    except ImportError:
        if not ask_install or not messagebox.askyesno(
                "Audio output", "Listening needs the sounddevice package for sound "
                "output.\n\nInstall it now with pip?\n\n"
                f"{sys.executable} -m pip install sounddevice", parent=parent):
            return NullAudio("sounddevice not installed - meters only")
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "sounddevice"],
                               capture_output=True, text=True, timeout=600,
                               creationflags=subprocess.CREATE_NO_WINDOW
                               if os.name == "nt" else 0)
        except Exception as e:      # noqa: BLE001
            return NullAudio(f"pip failed: {e}")
        if r.returncode != 0:
            return NullAudio("pip install sounddevice failed")
        try:
            import sounddevice as sd
        except Exception as e:      # noqa: BLE001
            return NullAudio(f"sounddevice installed but won't load: {e}")
    except OSError as e:               # PortAudio library missing
        return NullAudio(f"no sound library: {e}")
    try:
        return AudioOut(sd)
    except Exception as e:      # noqa: BLE001
        return NullAudio(f"no sound output device: {e}")


# ---------------------------------------------------------------------------
# Listener thread
# ---------------------------------------------------------------------------
class Listener:
    """Reads the sweeper's IQ stream continuously from `valid_from`, demodulates
    and writes to the audio sink. The tuner is driven by the owner (zoom or
    monitor); retune() just tells the listener where the channel now is."""

    def __init__(self, np, sweeper, lo_hz, chan_hz, valid_from, audio, opts):
        self.np, self.sw, self.audio = np, sweeper, audio
        self.demod = FMDemod(np, chan_hz - lo_hz, DEEMPH.get(opts.get("deemph"), 50e-6),
                             opts.get("mono", False),
                             float(opts.get("max_dev_khz", MAX_DEV_HZ / 1000)) * 1000)
        self.chan_hz = chan_hz
        self.volume = float(opts.get("volume", 1.0))
        self.squelch = bool(opts.get("squelch", True))
        self.pos = valid_from - valid_from % 2
        self.pending: Any = None
        self.lock = threading.Lock()
        self.alive = True
        self.err = None
        self.meters: dict[str, Any] | None = None
        self.gaps = 0
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def retune(self, lo_hz, chan_hz, valid_from):
        with self.lock:
            self.pending = (lo_hz, chan_hz, valid_from - valid_from % 2)

    def set_options(self, opts):
        with self.lock:
            self.volume = float(opts.get("volume", self.volume))
            self.squelch = bool(opts.get("squelch", self.squelch))
            self.demod.force_mono = bool(opts.get("mono", self.demod.force_mono))
            if opts.get("max_dev_khz"):
                self.demod.max_dev = float(opts["max_dev_khz"]) * 1000
            tau = DEEMPH.get(opts.get("deemph"), self.demod.deemph.tau)
            if tau != self.demod.deemph.tau:
                self.demod.set_deemph(tau)

    def stop(self):
        self.alive = False

    def _run(self):
        try:
            self._loop()
        except Exception as e:      # noqa: BLE001 - report, don't die silently
            import traceback
            traceback.print_exc()
            self.err = f"{type(e).__name__}: {e}"
            self.alive = False

    def _loop(self):
        np = self.np
        while self.alive:
            with self.lock:
                if self.pending:
                    lo, ch, vf = self.pending
                    self.pending = None
                    self.chan_hz = ch
                    self.demod.set_offset(ch - lo)
                    self.pos = vf
                    self.meters = None
            try:
                data, self.pos, gap = self.sw.read_from(self.pos, READ_BYTES, timeout=1.0)
            except OSError as e:
                if self.alive:
                    self.err = str(e)
                self.alive = False
                break
            if gap:
                self.gaps += 1
                with self.lock:
                    self.demod.reset()
            if not data:
                continue
            with self.lock:
                audio, m = self.demod.process(data)
                vol, sq = self.volume, self.squelch
            if m is None:
                continue
            if sq and not m["squelch_open"]:
                audio = np.zeros_like(audio)
            else:
                audio = np.clip(audio * vol, -1.0, 1.0)
            self.audio.write(audio)
            m["muted"] = sq and not m["squelch_open"]
            m["buffer_s"] = self.audio.fill_s()
            m["underruns"] = self.audio.underruns
            m["gaps"] = self.gaps
            self.meters = m


# ---------------------------------------------------------------------------
# Controls + meters (used by Real-time Zoom and the Show Monitor)
# ---------------------------------------------------------------------------
class ListenPanel(tk.Frame):
    """[Listen] button, what's playing, volume / de-emphasis / mono / squelch,
    and meters: L/R audio, deviation against the system's limit (AS-1200
    +/-15 kHz, PSM200 +/-35 kHz), stereo pilot,
    carrier quality, tuning offset."""

    def __init__(self, parent, A, F, on_toggle, on_options, hint="", stacked=False):
        super().__init__(parent, bg=A["surface"])
        self.A, self.F = A, F
        self.on_toggle, self.on_options = on_toggle, on_options
        self.listening = False
        self.btn = ttk.Button(self, text="▶ Listen", width=10, command=on_toggle)
        self.btn.pack(side="left", padx=(12, 8), pady=4)
        self.what = tk.Label(self, text=hint, bg=A["surface"], fg=A["placeholder"],
                             font=F["small"], width=30, anchor="w", justify="left",
                             wraplength=230)
        self.what.pack(side="left")
        ctl = tk.Frame(self, bg=A["surface"])
        ctl.pack(side="left", padx=6)
        tk.Label(ctl, text="Volume", bg=A["surface"], fg=A["text2"],
                 font=F["tiny"]).grid(row=0, column=0, sticky="w")
        self.vol = tk.DoubleVar(value=100)
        ttk.Scale(ctl, from_=0, to=300, variable=self.vol, length=110,
                  command=lambda _v: self._changed()).grid(row=1, column=0, sticky="w")
        tk.Label(ctl, text="De-emphasis", bg=A["surface"], fg=A["text2"],
                 font=F["tiny"]).grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.de = tk.StringVar(value="50 µs")
        cb = ttk.Combobox(ctl, textvariable=self.de, values=list(DEEMPH), width=6,
                          state="readonly")
        cb.grid(row=1, column=1, sticky="w", padx=(10, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._changed())
        self.mono = tk.BooleanVar(value=False)
        self.sq = tk.BooleanVar(value=True)
        ttk.Checkbutton(ctl, text="Mono", variable=self.mono,
                        command=self._changed).grid(row=0, column=2, sticky="w",
                                                    padx=(10, 0))
        ttk.Checkbutton(ctl, text="Squelch", variable=self.sq,
                        command=self._changed).grid(row=1, column=2, sticky="w",
                                                    padx=(10, 0))
        self.cv = tk.Canvas(self, height=46, bg=A["base"], highlightthickness=0)
        if stacked:                  # narrow host (zoom): meters on their own row
            self.cv.pack(side="bottom", fill="x", padx=12, pady=(0, 4), before=self.btn)
        else:
            self.cv.pack(side="left", fill="x", expand=True, padx=(10, 12), pady=4)
        self.cv.bind("<Configure>", lambda e: self.show(None))
        self._last: dict[str, Any] | None = None
        self.max_dev_khz = MAX_DEV_HZ / 1000       # shown before the first reading
        self.dev_rated = True    # False: maker publishes no limit, scale is a typical one
        self._peaks = [-60.0, -60.0, 0.0]

    def options(self):
        return {"volume": self.vol.get() / 100, "deemph": self.de.get(),
                "mono": self.mono.get(), "squelch": self.sq.get(),
                "max_dev_khz": self.max_dev_khz}

    def set_system(self, max_dev_khz, rated=True):
        """Peak deviation of the system being listened to (meter scale).
        rated=False: no published limit - the meter shows kHz against a typical
        scale without the green/yellow/red judgement."""
        changed = float(max_dev_khz) != self.max_dev_khz
        self.max_dev_khz = float(max_dev_khz)
        self.dev_rated = bool(rated)
        self.show(None)
        if changed:
            self._changed()       # a running demodulator rescales too

    def _changed(self):
        self.on_options(self.options())

    def set_listening(self, on, label="", note=""):
        self.listening = on
        self.btn.config(text="■ Stop" if on else "▶ Listen")
        self.what.config(text=(label + (f"\n{note}" if note else "")) if on or note
                         else label, fg=self.A["text"] if on else self.A["placeholder"])
        if not on:
            self._peaks = [-60.0, -60.0, 0.0]
        self.show(None)

    def show(self, m):
        A, F, c = self.A, self.F, self.cv
        c.delete("all")
        W = c.winfo_width()
        if W < 120:
            return
        if m is None and self.listening:
            m = self._last
        self._last = m if self.listening else None
        bx0, bx1 = 30, max(120, int(W * 0.42))
        # L / R audio bars (dBFS, -40..0) with peak hold
        for i, (lab, key) in enumerate((("L", "l_db"), ("R", "r_db"))):
            y = 6 + i * 13
            c.create_text(bx0 - 8, y + 4, text=lab, fill=A["placeholder"], font=F["tiny"])
            c.create_rectangle(bx0, y, bx1, y + 8, fill=A["input"], outline=A["muted"])
            if m and not m.get("muted"):
                v = max(-40.0, min(0.0, m[key]))
                self._peaks[i] = max(v, self._peaks[i] - 0.8)
                x = bx0 + (bx1 - bx0) * (v + 40) / 40
                col = A["normal"] if v < -6 else (A["caution"] if v < -1 else A["critical"])
                c.create_rectangle(bx0, y, x, y + 8, fill=col, outline="")
                xp = bx0 + (bx1 - bx0) * (self._peaks[i] + 40) / 40
                c.create_line(xp, y, xp, y + 8, fill=A["text"])
        # deviation bar, 0..150 % of the system's rated deviation
        y = 32
        c.create_text(bx0 - 8, y + 4, text="Dev", fill=A["placeholder"], font=F["tiny"],
                      anchor="e")
        c.create_rectangle(bx0, y, bx1, y + 8, fill=A["input"], outline=A["muted"])
        x100 = bx0 + (bx1 - bx0) / 1.5
        if m:
            pct = max(0.0, min(150.0, m["dev_pct"]))
            self._peaks[2] = max(pct, self._peaks[2] - 1.0)
            col = (A["normal"] if pct < 90 or not self.dev_rated
                   else A["caution"] if pct <= 105 else A["critical"])
            c.create_rectangle(bx0, y, bx0 + (bx1 - bx0) * pct / 150, y + 8, fill=col,
                               outline="")
            xp = bx0 + (bx1 - bx0) * self._peaks[2] / 150
            c.create_line(xp, y, xp, y + 8, fill=A["text"])
        c.create_line(x100, y - 2, x100, y + 10, fill=A["text2"])
        lim = (m or {}).get("max_dev_khz", self.max_dev_khz)
        c.create_text(x100 + 3, y - 1, anchor="sw",
                      text=f"±{lim:.0f}k" if self.dev_rated else f"~±{lim:.0f}k (not rated)",
                      fill=A["placeholder"],
                      font=F["tiny"])
        # text readouts
        tx = bx1 + 16
        if not self.listening:
            c.create_text(tx, 23, anchor="w", fill=A["placeholder"], font=F["small"],
                          text="Not listening")
            return
        if not m:
            c.create_text(tx, 23, anchor="w", fill=A["placeholder"], font=F["small"],
                          text="Waiting for samples…")
            return
        if m.get("muted"):
            l1, col1 = "NO CARRIER (squelched)", A["caution"]
        else:
            l1 = ("STEREO" if m["stereo"] else "MONO") + f"   dev {m['dev_khz']:.1f} kHz" + \
                 (f" ({m['dev_pct']:.0f} %)" if self.dev_rated else "")
            col1 = A["critical"] if self.dev_rated and m["dev_pct"] > 105 else A["text"]
        c.create_text(tx, 9, anchor="w", fill=col1, font=F["bold"], text=l1)
        l2 = (f"quality {m['quality_db']:.0f} dB   offset {m['offset_khz']:+.1f} kHz   "
              f"pilot {m['pilot_khz']:.1f} kHz")
        c.create_text(tx, 25, anchor="w", fill=A["text2"], font=F["tiny"], text=l2)
        l3 = f"RF {m['rssi_db']:.0f} dBFS   buffer {m['buffer_s'] * 1000:.0f} ms"
        if m.get("underruns"):
            l3 += f"   underruns {m['underruns']}"
        if m.get("gaps"):
            l3 += f"   gaps {m['gaps']}"
        c.create_text(tx, 39, anchor="w", fill=A["placeholder"], font=F["tiny"], text=l3)
