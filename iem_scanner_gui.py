#!/usr/bin/env python3
"""
IEM Frequency Scanner - find clean in-ear-monitor frequencies with an
RTL-SDR (built on rtl_power), with Galaxy Audio AS-1200 group/channel and
Shure PSM200 channel planning.

Features
- Runs rtl_power (or loads an existing rtl_power CSV); live spectrum
  (peak-hold + average) and a waterfall to spot intermittent signals
- AS-1200 D / N / P4 band charts built in: recommends one group and a
  channel for each IEM (1-14); Shure PSM200 H2 (8 fixed channels, up to
  four systems); or any-frequency / custom preset planning
- Other wireless coordination: keeps IEMs and intermod products off
  mics or other systems you list
- Overload check: compares two gain settings to flag false signals the
  dongle creates itself
- Wireless Workbench scan export

Styled after the Astro UX Design System (astrouxds.com) dark theme.
Standard library only (tkinter ships with python.org installs). Close SDR#
before scanning - only one program can use the dongle at a time.
"""
import bisect
import collections
import math
import socket
import struct
from array import array
import csv
import itertools
import queue
import re
import urllib.parse
import urllib.request
import webbrowser
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from collections import defaultdict
from functools import partial
from typing import Any, Callable
from tkinter import filedialog, messagebox, ttk

APP_VERSION = "4.2"   # 3.0 Astro UI · 3.1 auto overload · 3.2 live/zoom · 3.3 tuner cursor + TV · 3.4 scans use tuner cursor · 3.5 retune-safe capture + verify · 3.7 QC pass · 3.8 glossary + show monitor · 3.9 merge · 4.0 listen (FM demod) + keep/discard scans · 4.1 Shure PSM300 + PSM200 · 4.2 identify signals, in-use channels
APP_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
SETTINGS = os.path.join(APP_DIR, "iem_scanner_settings.json")

# US TV channels 14-36 (6 MHz each starting at 470 MHz)
TV_CHANNELS = {ch: (470 + 6 * (ch - 14), 476 + 6 * (ch - 14)) for ch in range(14, 37)}

# ---------------------------------------------------------------------------
# Galaxy Audio AS-1200 frequency charts (MHz).
# Source: galaxyaudio.com/wp-content/uploads/2023/03/AS-1200-Frequencies.jpg
# TABLE[group] = [channel 1 .. channel 14]. Channels within one group are
# Galaxy's compatible set.
# ---------------------------------------------------------------------------
AS1200_D = {
    1:  [584.475, 585.35, 586.85, 587.925, 589.75, 590.925, 593.125, 598.975,
         600.4, 601.325, 603.175, 604.125, 605.55, 606.475],
    2:  [586.125, 586.925, 588.65, 590.775, 592.45, 593.7, 597.525, 599.45,
         600.875, 601.9, 603.55, 604.8, 605.6, 606.95],
    3:  [584.075, 584.9, 586.25, 588.825, 590.05, 590.85, 592.35, 594.25,
         597.225, 599.1, 601.425, 602.875, 604.9, 606.25],
    4:  [584.875, 585.675, 587.4, 588.2, 590.325, 591.95, 594.175, 597.625,
         599.75, 601.475, 602.275, 604.2, 605.725, 606.525],
    5:  [585.975, 587.325, 588.2, 590.025, 591.35, 592.25, 594.9, 598.95,
         600.25, 602.025, 603.4, 604.25, 606.075, 606.95],
    6:  [584.45, 587.4, 588.325, 589.875, 590.95, 592.9, 594.1, 597.875,
         599.425, 600.325, 602.125, 604.35, 605.425, 606.975],
    7:  [590.625, 591.25, 592.5, 593.175, 594.725, 596.575, 597.325, 600.3,
         601.1, 602.975, 604.425, 605.175, 606.3, 606.975],
    8:  [590.725, 591.4, 592.825, 593.775, 595.825, 596.5, 597.525, 598.25,
         599.6, 603.025, 604.025, 604.7, 606.075, 606.85],
    9:  [584.1, 584.95, 586.25, 587.975, 589.1, 596.65, 597.475, 598.7,
         600.35, 601.375, 602.825, 603.65, 604.875, 606.5],
    10: [584.425, 585.65, 586.475, 587.825, 589.6, 596.925, 598.55, 599.375,
         600.6, 602.225, 603.25, 604.675, 605.5, 606.725],
    11: [585.725, 586.375, 588.35, 589.275, 589.875, 596.575, 597.5, 598.925,
         600.025, 600.65, 602.05, 602.95, 604.375, 606.3],
    12: [585.125, 586.975, 588.5, 589.4, 590.7, 591.45, 592.5, 593.975,
         594.925, 602.3, 603.325, 604.05, 606.1, 606.75],
    13: [586.575, 587.8, 588.65, 590.025, 591.05, 591.7, 593.0, 593.775,
         602.3, 602.95, 604.225, 604.85, 605.825, 606.45],
    14: [584.15, 584.875, 585.975, 586.575, 589.325, 589.925, 591.45, 595.4,
         596.025, 597.375, 599.05, 599.775, 601.175, 601.775],
    15: [584.375, 585.275, 586.725, 587.875, 588.65, 590.025, 591.025, 591.7,
         593.825, 597.325, 598.625, 599.375, 600.425, 601.775],
}

AS1200_N = {
    1:  [519.1, 520.075, 521.725, 522.55, 523.775, 525.425, 526.6, 529.925,
         532.45, 535.6, 536.875, 537.7, 540.3, 541.775],
    2:  [518.1, 519.2, 520.7, 521.7, 523.7, 524.9, 532.475, 534.125,
         535.15, 536.9, 538.25, 539.175, 540.85, 541.95],
    3:  [518.825, 520.375, 521.45, 523.175, 524.475, 525.375, 531.325, 533.275,
         534.8, 535.925, 537.725, 539.075, 539.95, 541.675],
    4:  [518.175, 519.525, 521.4, 522.2, 524.05, 525.3, 527.75, 530.675,
         532.0, 532.85, 534.625, 535.425, 539.55, 540.95],
    5:  [518.175, 520.125, 522.9, 523.825, 526.25, 528.15, 529.075, 531.175,
         533.8, 535.7, 536.825, 539.05, 540.725, 541.825],
    6:  [518.225, 519.3, 521.025, 522.275, 524.325, 525.65, 528.425, 531.6,
         533.775, 535.4, 536.35, 538.05, 540.175, 541.5],
    7:  [525.325, 525.95, 527.125, 527.925, 529.225, 530.2, 532.15, 534.75,
         535.425, 536.875, 537.7, 539.625, 541.225, 541.975],
    8:  [524.275, 525.35, 527.35, 527.975, 529.0, 529.675, 531.0, 533.375,
         536.225, 537.375, 538.2, 539.85, 540.5, 541.9],
    9:  [518.675, 519.95, 521.7, 522.575, 523.875, 531.3, 532.575, 533.425,
         535.15, 536.3, 538.2, 539.575, 540.5, 541.85],
    10: [518.35, 519.2, 520.6, 521.55, 523.425, 530.775, 531.725, 533.325,
         534.475, 536.375, 537.725, 538.675, 540.55, 541.5],
    11: [518.025, 518.85, 520.525, 521.35, 522.6, 523.45, 530.75, 531.825,
         533.55, 534.875, 536.95, 538.5, 539.5, 541.575],
    12: [518.675, 519.55, 521.9, 522.975, 524.725, 526.0, 526.875, 528.625,
         529.475, 536.525, 538.975, 539.8, 541.025, 541.85],
    13: [518.125, 519.025, 520.375, 522.225, 523.35, 525.025, 525.9, 527.225,
         528.975, 537.175, 538.475, 539.325, 541.0, 541.9],
    14: [518.35, 519.0, 520.125, 520.825, 522.275, 524.05, 525.125, 526.9,
         530.625, 532.475, 533.375, 533.975, 535.1, 535.8],
    15: [518.75, 519.9, 520.5, 521.425, 522.65, 523.375, 528.425, 529.475,
         530.175, 531.525, 532.5, 533.175, 535.125, 535.875],
}

AS1200_P4 = {
    1:  [470.1, 471.975, 473.4, 474.35, 475.9, 478.0, 480.875, 485.35,
         487.0, 487.85, 489.275, 491.125, 492.1, 493.85],
    2:  [470.3, 471.3, 473.475, 474.425, 476.075, 478.125, 483.275, 484.525,
         485.375, 486.95, 488.95, 489.9, 491.625, 493.875],
    3:  [470.025, 471.45, 472.475, 473.925, 475.975, 476.975, 483.5, 484.475,
         486.1, 487.325, 489.575, 490.6, 492.375, 493.475],
    4:  [470.625, 471.65, 473.6, 474.475, 475.975, 478.8, 482.575, 484.625,
         485.45, 487.475, 489.9, 491.075, 492.875, 493.9],
    5:  [470.0, 471.375, 472.325, 473.85, 475.8, 476.9, 478.875, 483.25,
         485.975, 486.8, 488.2, 491.125, 491.95, 493.575],
    6:  [471.6, 473.775, 474.875, 476.65, 477.625, 479.95, 481.075, 484.05,
         486.55, 487.75, 489.925, 491.05, 492.75, 493.75],
    7:  [476.2, 477.2, 477.875, 479.05, 480.525, 481.6, 482.35, 487.8,
         488.85, 489.525, 490.925, 492.0, 492.675, 493.65],
    8:  [476.55, 477.625, 478.35, 479.75, 480.45, 481.55, 483.65, 487.2,
         487.9, 489.375, 490.025, 491.2, 491.85, 493.35],
    9:  [470.05, 470.9, 472.325, 473.125, 475.75, 483.875, 484.9, 486.325,
         487.15, 488.375, 490.0, 491.025, 492.45, 493.275],
    10: [470.05, 470.9, 473.075, 473.975, 475.7, 482.75, 484.1, 484.95,
         486.3, 488.075, 489.15, 490.7, 492.9, 493.8],
    11: [470.1, 470.95, 473.75, 474.575, 475.85, 483.25, 484.675, 485.5,
         487.1, 488.275, 490.075, 491.45, 492.35, 493.95],
    12: [470.3, 472.45, 473.975, 475.05, 476.75, 478.05, 478.85, 480.475,
         481.675, 488.95, 489.9, 491.6, 492.4, 493.825],
    13: [470.0, 470.825, 472.3, 475.0, 476.45, 477.25, 478.475, 481.075,
         488.325, 489.125, 490.925, 491.725, 493.125, 493.925],
    14: [470.35, 471.85, 472.525, 473.7, 474.375, 475.875, 476.55, 481.75,
         482.45, 483.475, 484.15, 485.55, 486.2, 487.3],
    15: [470.0, 470.875, 472.075, 472.725, 473.725, 475.075, 476.075, 480.925,
         481.6, 483.25, 484.5, 485.225, 486.3, 487.775],
}

# ---------------------------------------------------------------------------
# Shure PSM200 (P2T TransMixer / P2R), H2 band 518-554 MHz, the band sold for
# North America. Eight fixed channels and no groups; Shure says up to four
# systems at once, each on its own channel. Source: PSM200 user guide,
# "PSM200 Channel Frequencies" (27A15805, 2011; same in the 2002 and 2008
# editions). All eight are third-order-intermod-free with each other.
# The other PSM200 bands (Q3 748-784, R8 800-814, S5 842-865) are Europe /
# Australia only and not legal in the US, so they're left out.
# ---------------------------------------------------------------------------
PSM200_H2 = {
    1: [518.750, 524.875, 525.625, 534.375, 536.875, 538.500, 551.000, 553.250],
}

# ---------------------------------------------------------------------------
# Shure PSM300 (P3T / P3TR transmitter, P3R / P3RA bodypack), stereo.
# Source: Shure "PSM300 System Compatibility Guide" frequency supplement
# (2014), bands G20 488-512 and J13 566-590 MHz. 9 groups x 15 channels;
# the unit names channels 1-9, A-F. In groups 1-4 channels 1-7 sit inside
# one TV channel (5-8: two); channels 8-F spread over the rest of the band.
# Group 9 covers the whole band with wider ("robust") spacing. The chart's K12 (614-638) is UK-only and not usable in the US.
# H20 (518-542) isn't in this supplement, so it isn't built in yet.
# ---------------------------------------------------------------------------
PSM300_G20 = {
    1: [488.150, 488.950, 489.450, 491.850, 492.275, 493.425, 493.800,
         502.975, 504.275, 505.875, 506.500, 508.025, 508.425, 510.650,
         511.350],
    2: [494.125, 494.550, 495.675, 497.600, 498.225, 499.225, 499.850,
         489.550, 490.325, 507.250, 507.725, 509.850, 511.050, 511.550,
         506.500],
    3: [500.200, 500.600, 501.625, 502.000, 504.275, 505.225, 505.850,
         488.600, 489.225, 491.675, 492.775, 493.575, 509.225, 510.775,
         490.875],
    4: [506.150, 506.775, 507.775, 510.025, 510.425, 511.475, 511.850,
         488.575, 489.175, 490.075, 492.600, 493.375, 497.050, 498.625,
         499.125],
    5: [488.475, 489.500, 490.150, 492.150, 492.550, 495.275, 497.050,
         497.700, 499.200, 499.800, 506.600, 507.750, 510.400, 511.475,
         511.850],
    6: [494.775, 495.375, 497.075, 497.750, 499.700, 501.975, 502.975,
         503.350, 505.400, 505.800, 489.075, 510.025, 490.075, 491.500,
         511.625],
    7: [500.125, 500.650, 501.475, 504.800, 506.975, 507.650, 508.625,
         509.950, 510.975, 511.700, 488.250, 488.925, 489.950, 493.975,
         490.625],
    8: [488.200, 489.225, 491.675, 492.075, 493.300, 493.800, 506.200,
         507.075, 507.625, 509.850, 510.275, 511.375, 511.775, 496.350,
         496.875],
    9: [488.900, 490.025, 491.975, 492.475, 494.575, 496.375, 497.625,
         504.925, 505.650, 506.675, 507.300, 509.350, 509.975, 511.000,
         511.725],
}
PSM300_J13 = {
    1: [566.175, 567.050, 567.625, 569.875, 570.325, 571.425, 571.825,
         581.000, 582.250, 582.700, 583.825, 587.275, 587.850, 588.725,
         589.275],
    2: [572.150, 572.550, 573.650, 574.100, 576.350, 576.900, 577.800,
         566.925, 584.250, 584.975, 587.600, 588.050, 589.450, 589.825,
         569.125],
    3: [578.225, 578.625, 579.625, 581.825, 582.200, 583.325, 583.725,
         566.200, 567.700, 568.700, 570.075, 570.500, 571.750, 589.850,
         576.500],
    4: [584.375, 584.975, 585.875, 586.475, 588.275, 589.275, 589.675,
         566.550, 567.300, 568.600, 569.150, 571.450, 572.175, 573.300,
         574.825],
    5: [566.475, 567.500, 568.150, 570.150, 570.550, 573.275, 575.050,
         575.700, 577.200, 577.800, 584.600, 585.750, 588.400, 589.475,
         589.850],
    6: [572.350, 573.375, 574.000, 576.950, 577.550, 578.550, 578.950,
         582.075, 582.450, 583.400, 566.475, 566.850, 568.675, 588.925,
         589.550],
    7: [576.125, 578.950, 579.475, 580.300, 582.800, 583.275, 584.925,
         588.025, 588.750, 589.850, 566.825, 567.200, 568.725, 572.150,
         574.325],
    8: [566.200, 567.225, 569.675, 570.075, 571.300, 571.800, 584.200,
         585.075, 585.625, 587.850, 588.275, 589.375, 589.775, 574.350,
         574.875],
    9: [566.900, 568.025, 569.975, 570.475, 572.575, 574.375, 575.625,
         582.925, 583.650, 584.675, 585.300, 587.350, 587.975, 589.000,
         589.725],
}

# mode name -> (low MHz, high MHz, group table or None). None = a tunable
# system whose factory chart isn't built in: the app plans any frequency in
# the band (the units tune in 25 kHz steps), like "Any frequency".
BANDS: dict[str, tuple[float, float, dict[int, list[float]] | None]] = {
    "AS-1200 D band (584-607)": (584.0, 607.0, AS1200_D),
    "AS-1200 N band (518-542)": (518.0, 542.0, AS1200_N),
    "AS-1200 P4 band (470-494)": (470.0, 494.0, AS1200_P4),
    "Shure PSM200 H2 (518-554)": (518.0, 554.0, PSM200_H2),
    "Shure PSM300 G20 (488-512)": (488.0, 512.0, PSM300_G20),
    "Shure PSM300 J13 (566-590)": (566.0, 590.0, PSM300_J13),
    # tunable systems, band only until their factory charts are verified
    "Shure PSM300 H20 (518-542)": (518.0, 542.0, None),
    "Shure PSM900 G6 (470-506)": (470.0, 506.0, None),
    "Shure PSM900 G7 (506-542)": (506.0, 542.0, None),
    "Shure PSM1000 G10 (470-542)": (470.0, 542.0, None),
    "Shure PSM1000 J8A (554-608)": (554.0, 608.0, None),
    "Sennheiser ew IEM G4 A1 (470-516)": (470.0, 516.0, None),
    "Sennheiser ew IEM G4 A (516-558)": (516.0, 558.0, None),
    "Sennheiser ew IEM G4 G (566-608)": (566.0, 608.0, None),
    "Sennheiser XSW IEM A (476-500)": (476.0, 500.0, None),
    "Sennheiser XSW IEM B (572-596)": (572.0, 596.0, None),
    "Audio-Technica 3000 IEM DF2 (470-608)": (470.125, 607.875, None),
    "Phenyx Pro PTM-33 UHF (542-580)": (542.55, 579.8, None),
    "Galaxy AS-1400 M (516-558)": (516.0, 558.0, None),
}

# what each system's band implies beyond its chart
SYSTEM = {   # mode name -> system facts
    "Shure PSM200 H2 (518-554)": {"name": "Shure PSM200", "unit": "P2T",
                                  "max_tx": 4, "max_dev_khz": 35.0, "stereo": False},
    "Shure PSM300 G20 (488-512)": {"name": "Shure PSM300", "unit": "P3T",
                                   "max_tx": None, "max_dev_khz": 34.0, "stereo": True,
                                   "group_notes": {1: 'ch 1-7 in TV 17', 2: 'ch 1-7 in TV 18', 3: 'ch 1-7 in TV 19', 4: 'ch 1-7 in TV 20', 5: 'ch 1-7 in TV 17-18', 6: 'ch 1-7 in TV 18-19', 7: 'ch 1-7 in TV 19-20', 8: 'ch 1-7 in TV 17 + 20', 9: 'full band, robust'}},
    "Shure PSM300 J13 (566-590)": {"name": "Shure PSM300", "unit": "P3T",
                                   "max_tx": None, "max_dev_khz": 34.0, "stereo": True,
                                   "group_notes": {1: 'ch 1-7 in TV 30', 2: 'ch 1-7 in TV 31', 3: 'ch 1-7 in TV 32', 4: 'ch 1-7 in TV 33', 5: 'ch 1-7 in TV 30-31', 6: 'ch 1-7 in TV 31-32', 7: 'ch 1-7 in TV 32-33', 8: 'ch 1-7 in TV 30 + 33', 9: 'full band, robust'}},
}
_SH300 = {"name": "Shure PSM300", "unit": "P3T", "max_tx": None, "max_dev_khz": 34.0,
          "stereo": True}
_SH900 = {"name": "Shure PSM900", "unit": "P9T", "max_tx": None, "max_dev_khz": 34.0,
          "stereo": True, "dev_rated": False}
_SH1000 = {"name": "Shure PSM1000", "unit": "P10T", "max_tx": None, "max_dev_khz": 34.0,
           "stereo": True, "dev_rated": False}
_G4 = {"name": "Sennheiser ew IEM G4", "unit": "SR IEM G4", "max_tx": None,
       "max_dev_khz": 48.0, "stereo": True}   # spec SP_1158: +/-48 kHz peak
_XSW = {"name": "Sennheiser XSW IEM", "unit": "XSW IEM SR", "max_tx": 12,
        "max_dev_khz": 24.0, "stereo": True}   # manual: +/-24 kHz peak, 12 per range
_AT3 = {"name": "Audio-Technica 3000 IEM", "unit": "ATW-T3205", "max_tx": None,
        "max_dev_khz": 45.0, "stereo": True, "dev_rated": False}
_PHX = {"name": "Phenyx Pro PTM-33", "unit": "transmitter", "max_tx": None,
        "max_dev_khz": 40.0, "stereo": False, "dev_rated": False}
SYSTEM.update({
    "Shure PSM300 H20 (518-542)": _SH300,
    "Shure PSM900 G6 (470-506)": _SH900, "Shure PSM900 G7 (506-542)": _SH900,
    "Shure PSM1000 G10 (470-542)": _SH1000, "Shure PSM1000 J8A (554-608)": _SH1000,
    "Sennheiser ew IEM G4 A1 (470-516)": _G4, "Sennheiser ew IEM G4 A (516-558)": _G4,
    "Sennheiser ew IEM G4 G (566-608)": _G4,
    "Sennheiser XSW IEM A (476-500)": _XSW, "Sennheiser XSW IEM B (572-596)": _XSW,
    "Audio-Technica 3000 IEM DF2 (470-608)": _AT3,
    "Phenyx Pro PTM-33 UHF (542-580)": _PHX,
    # AS-1400 manual / datasheet: code M 516-558 MHz, peak deviation +/-68 kHz
    "Galaxy AS-1400 M (516-558)": {"name": "Galaxy AS-1400", "unit": "AS-1400T",
                                   "max_tx": None, "max_dev_khz": 68.0, "stereo": True},
})
# how each chart's unit names its channels (default 1, 2, 3 ...)
CHAN_NAMES = {id(PSM300_G20): "123456789ABCDEF", id(PSM300_J13): "123456789ABCDEF"}
GALAXY = {"name": "Galaxy AS-1200", "unit": "transmitter", "max_tx": None,
          "max_dev_khz": 15.0, "stereo": True}


def system_for(mode):
    """System facts for a tuning-band choice (Galaxy for its bands and the
    generic modes)."""
    return SYSTEM.get(mode, GALAXY)


def dev_scale(sysi):
    """(meter scale kHz, rated?) for a system's listen meter."""
    return sysi["max_dev_khz"], sysi.get("dev_rated", True)


def gc_fmt(groups, g, c):
    """How the unit shows a channel: 'G5-C2' with groups, 'Ch 3' without
    (a chart with a single group, like the PSM200's); the PSM300 names its
    channels 1-9, A-F, so G3-CA."""
    names = CHAN_NAMES.get(id(groups)) if groups else None
    cn = names[c - 1] if names and 0 < c <= len(names) else str(c)
    if groups and len(groups) == 1:
        return f"Ch {cn}"
    return f"G{g}-C{cn}"
MODE_ANY = "Any frequency (use Low/High)"
MODE_CUSTOM = "Custom preset list"

OTHER_GUARD = 0.4     # MHz: keep IEMs this far from other wireless
IMD_GUARD = 0.1       # MHz: an intermod product this close to a carrier = hit


def gc_labels(freq, groups):
    """All 'G#-C#' settings on the unit that tune to this frequency."""
    if not groups:
        return ""
    return ", ".join(gc_fmt(groups, g, c) for g, chans in groups.items()
                     for c, f in enumerate(chans, 1) if abs(f - freq) < 0.001)


# ---------------------------------------------------------------------------
# rtl_power data
# ---------------------------------------------------------------------------
def load_rtl_power(path):
    """Parse an rtl_power CSV.

    Returns (bins, sweeps):
      bins   {freq_hz: [levels across sweeps]}
      sweeps [(time_str, {freq_hz: db}), ...] in time order
    """
    bins: defaultdict[int, list[float]] = defaultdict(list)
    sweeps: list[tuple[str, dict[int, float]]] = []
    last_lo: float | None = None
    try:
        with open(path, newline="", encoding="utf-8", errors="replace") as f:
            for row in csv.reader(f):
                if len(row) < 7:
                    continue
                try:
                    lo = float(row[2])
                    step = float(row[4])
                except ValueError:
                    continue
                levels = []              # keep each cell's position: a skipped
                for x in row[6:]:        # nan must not shift later bins
                    try:
                        v = float(x)
                    except ValueError:   # '', '-nan(ind)' (MSVC) ...
                        v = math.nan
                    levels.append(v)
                # rtl_power hops upward each sweep; a lower start = new sweep
                if last_lo is None or lo <= last_lo:
                    sweeps.append((row[1].strip(), {}))
                last_lo = lo
                cur = sweeps[-1][1]
                for i, db in enumerate(levels):
                    if not math.isfinite(db):
                        continue
                    fr = round(lo + i * step)
                    bins[fr].append(db)
                    cur[fr] = db
    except (FileNotFoundError, PermissionError):
        pass
    return bins, sweeps


class RunStats:
    """Running max / mean / count for one frequency bin (live mode)."""
    __slots__ = ("mx", "sm", "n")

    def __init__(self):
        self.mx, self.sm, self.n = -999.0, 0.0, 0

    def add(self, v):
        if not math.isfinite(v):
            return
        if v > self.mx:
            self.mx = v
        self.sm += v
        self.n += 1


def v_max(v):
    return v.mx if isinstance(v, RunStats) else max(v)


def v_avg(v):
    n = v.n if isinstance(v, RunStats) else len(v)
    if not n:
        return -999.0
    return v.sm / n if isinstance(v, RunStats) else sum(v) / n


def v_n(v):
    return v.n if isinstance(v, RunStats) else len(v)


def noise_floor(bins, low, high):
    vals = sorted(v_avg(v) for f, v in bins.items()
                  if low * 1e6 <= f <= high * 1e6)
    return vals[len(vals) // 10] if vals else None


# ---------------------------------------------------------------------------
# Analysis / planning
# ---------------------------------------------------------------------------
def imd_products(fs):
    """3rd-order intermod products (MHz): 2-tx (2a-b) and 3-tx (a+b-c)."""
    out = set()
    for a in fs:
        for b in fs:
            if a != b:
                out.add(round(2 * a - b, 3))
                if a < b:
                    for c in fs:
                        if c != a and c != b:
                            out.add(round(a + b - c, 3))
    # a product exactly on another carrier (equal spacing: 2b-a == c) is the
    # worst case, so it stays in; none can equal a carrier that made it
    return sorted(out)


def imd_2tx(fs):
    return [round(2 * a - b, 3) for a in fs for b in fs if a != b]


def near(x, sorted_list, tol):
    i = bisect.bisect_left(sorted_list, x - tol)
    return i < len(sorted_list) and sorted_list[i] <= x + tol


def analyze(bins, low, high, slot, step, spacing, channels=None, top=15,
            groups=None, n_iem=2, others=(), pinned=()):
    freqs = sorted(bins)
    if not freqs:
        return None
    peak = [v_max(bins[f]) for f in freqs]
    avg = [v_avg(bins[f]) for f in freqs]
    floor = noise_floor(bins, low, high)
    if floor is None:
        return None
    in_rng = [v_n(v) for f, v in bins.items() if low * 1e6 <= f <= high * 1e6]
    sweeps = min(in_rng) if in_rng else min(v_n(v) for v in bins.values())
    half_hz = slot * 1e6 / 2

    def slot_stats(center_hz):
        i = bisect.bisect_left(freqs, center_hz - half_hz)
        j = bisect.bisect_right(freqs, center_hz + half_hz)
        if i >= j:
            return None
        return max(peak[i:j]), sum(avg[i:j]) / (j - i)

    busy_cache = {}

    def busy(mhz):
        key = round(mhz, 3)
        if key not in busy_cache:
            s = slot_stats(key * 1e6)
            busy_cache[key] = bool(s and s[0] > floor + 10)
        return busy_cache[key]

    others = sorted(others)
    if groups:
        cands = sorted({f for chans in groups.values() for f in chans
                        if low <= f <= high})
    elif channels is not None:          # custom list (empty = nothing to plan)
        cands = [c for c in channels if low <= c <= high]
    else:
        n = int(round((high - low) / step))
        half = slot / 2
        cands = [round(low + i * step, 4) for i in range(n + 1)]
        cands = [c for c in cands if c - half >= low and c + half <= high]
    # never use a frequency on top of other wireless
    cands = [c for c in cands if not near(c, others, OTHER_GUARD - 1e-9)]

    scored = []
    for c in cands:
        s = slot_stats(c * 1e6)
        if s:
            pk, av = s
            scored.append((pk + 0.5 * av, c, pk, av))
    scored.sort()
    level = {c: (pk, av) for _, c, pk, av in scored}

    pinned = [p for p in pinned if low <= p <= high]    # a label from another band
    # a channel marked as my IEM in use isn't also "other wireless" to avoid
    others = [o for o in others if all(abs(o - p) >= 0.05 for p in pinned)]
    plan = plan_channels(scored, level, busy, n_iem, spacing, groups, others, pinned)
    return {"freqs": freqs, "peak": peak, "avg": avg, "floor": floor,
            "sweeps": sweeps, "slots": scored[:top], "level": level,
            "plan": plan}


def plan_channels(scored, level, busy, n, spacing, groups=None, others=(), pinned=()):
    """Pick n compatible IEM frequencies (see module doc).

    pinned: frequencies of IEMs already in use (the user said so). They stay
    in the plan and the rest are chosen around them; their own carriers don't
    count as busy. With a chart, only groups holding every pinned frequency
    qualify; if none does, they're treated as other wireless instead and the
    result says so (pin_miss)."""
    if n < 1:
        return None
    others = sorted(others)
    pinned = sorted({round(f, 4) for f in pinned})
    pin_miss = False

    def on_chart(f, chans):
        return next((c for c, x in enumerate(chans, 1) if abs(x - f) < 0.002), None)

    if groups and pinned and not any(all(on_chart(f, ch) for f in pinned)
                                     for ch in groups.values()):
        pin_miss = True                      # can't keep them in one group:
        others = sorted(set(others) | set(pinned))   # avoid them instead
        pinned = []
    n = max(n, len(pinned))

    def other_hits(fs):
        """Intermod hits involving other wireless (2-tx, fast)."""
        allf = sorted(fs + list(others))
        hits = 0
        for p in imd_2tx(allf):
            if near(p, allf, IMD_GUARD):
                hits += 1
        return hits

    if groups:
        # One pass over every group. A clean channel beats spacing: a busy
        # channel (signal >10 dB over the floor) costs far more than using the
        # maker's own closer spacing, so two clean channels 0.75 MHz apart win
        # over one clean + one on a TV station. Spacing tighter than the
        # setting is still allowed only because every pair in a chart group is
        # built to work together.
        best: tuple[Any, ...] | None = None
        k = n - len(pinned)                  # channels still to choose
        for g, chans in groups.items():
            pin_ch = {f: on_chart(f, chans) for f in pinned}
            if not all(pin_ch.values()):
                continue
            usable = sorted((level[f][0], c, f) for c, f in enumerate(chans, 1)
                            if f in level and not any(abs(f - q) < 0.002 for q in pinned)
                            and not (pin_miss and near(f, others, OTHER_GUARD - 1e-9)))
            if len(usable) < k:
                continue
            pool = usable[:min(len(usable), k + 5)]
            for combo in itertools.combinations(pool, k):
                fs = sorted([x[2] for x in combo] + list(pinned))
                tight = any(b - a < spacing for a, b in zip(fs, fs[1:]))
                score = sum(x[0] for x in combo)
                score += 1000 * sum(1 for x in combo if busy(x[2]))
                score += 30 if tight else 0
                if n > 1:
                    score += 20 * sum(1 for p in imd_2tx(fs) if busy(p))
                if others:
                    score += 50 * other_hits(fs)
                if best is None or score < best[0]:
                    chmap = {x[2]: x[1] for x in combo}
                    chmap.update(pin_ch)
                    best = (score, fs, [chmap[f] for f in fs], g, tight)
        if not best:
            return None
        _, fs, chs, g, relaxed = best
    else:
        fs = list(pinned)
        for _, c, _, _ in scored:
            if len(fs) == n:
                break
            if any(abs(c - f) < spacing for f in fs):
                continue
            trial = sorted(fs + [c])
            allf = sorted(trial + list(others))
            base = sorted(fs + list(others))
            hits = {p for p in (imd_products(allf) if len(allf) > 1 else [])
                    if near(p, allf, IMD_GUARD)}
            had = {p for p in (imd_products(base) if len(base) > 1 else [])
                   if near(p, base, IMD_GUARD)}
            if hits - had:               # only conflicts this candidate brings
                continue
            fs = trial
        if not fs:
            return None
        chs, g, relaxed = [None] * len(fs), None, False

    allf = sorted(fs + list(others))
    prods = imd_products(fs) if len(fs) > 1 else []
    all_prods = imd_products(allf) if len(allf) > 1 else []
    return {"freqs": fs, "chans": chs, "group": g, "relaxed": relaxed,
            "imd": prods, "imd_busy": [p for p in prods if busy(p)],
            "other_hits": sorted({p for p in all_prods if near(p, allf, IMD_GUARD)}),
            "busy": [f for f in fs if busy(f) and f not in pinned],  # no clean choice left
            "pinned": list(pinned), "pin_miss": pin_miss,
            "short": len(fs) < n}


def overload_compare(hi_csv, lo_csv, low, high, gain_drop=15.0):
    """Compare a scan at high gain with one at low gain.

    A real signal's level drops by the gain change; an overload product (made
    inside the dongle) drops about three times as fast, or vanishes. What a
    real signal does to its height *above the floor* depends on the floor:
    at high gain the floor is outside noise and drops with the gain, so the
    height stays put; at low gain the floor is the dongle's own noise and
    barely moves, so a real signal's height shrinks by up to the gain change.
    So the expected low-gain height of a real signal is
        snr_hi - gain_drop + (floor_hi - floor_lo)
    and only a signal at least 10 dB below that is flagged. (Comparing heights
    directly flagged real TV and IEM carriers at low gain settings.)
    Returns (floor_hi, floor_lo, [(mhz, snr_hi, snr_lo, suspect)]).
    """
    bh, _ = load_rtl_power(hi_csv)
    bl, _ = load_rtl_power(lo_csv)
    if not bh or not bl:
        return None
    fh, fl = noise_floor(bh, low, high), noise_floor(bl, low, high)
    hi = {f: max(v) for f, v in bh.items() if low * 1e6 <= f <= high * 1e6}
    lo = {f: max(v) for f, v in bl.items()}
    lo_f = sorted(lo)
    # group bins >=15 dB over floor into signals
    sigs: list[list[float]] = []
    cur: list[float] = []
    for f in sorted(hi):
        if hi[f] - fh >= 15:
            if cur and f - cur[-1] > 50e3:
                sigs.append(cur)
                cur = []
            cur.append(f)
    if cur:
        sigs.append(cur)
    out = []
    for s in sigs:
        pk_f = max(s, key=lambda f: hi[f])
        snr_hi = hi[pk_f] - fh
        i = bisect.bisect_left(lo_f, s[0] - 25e3)
        j = bisect.bisect_right(lo_f, s[-1] + 25e3)
        snr_lo = (max(lo[x] for x in lo_f[i:j]) - fl) if i < j else 0.0
        expect = snr_hi - gain_drop + min(gain_drop, max(0.0, fh - fl))
        # a product falls ~2x gain_drop below a real signal; with a small
        # drop (gain already low) a fixed 10 dB margin would miss it
        out.append((pk_f / 1e6, snr_hi, snr_lo, snr_lo < expect - min(10.0, gain_drop)))
    return fh, fl, out


def _atsc_pilot(mhz, tol=0.012):
    """True if mhz is within tol of a US UHF TV pilot (channel edge + 309 kHz)."""
    ch = round((mhz - 470.309) / 6) + 14
    return 14 <= ch <= 36 and abs(mhz - (470.309 + 6 * (ch - 14))) <= tol


def detect_carriers(r, low, high, min_db=15.0, burst_db=25.0, max_bw_khz=300.0):
    """Obvious narrow carriers in a scan result - the kind an IEM or wireless
    mic makes - that aren't part of a wideband signal such as a TV station
    (its pilot is narrow too). 'steady': average >= min_db over the floor;
    'intermittent': peak >= burst_db but a low average (on for part of the
    scan). Evenly spaced runs of four or more are tagged 'comb' - usually a
    switching power supply or LED driver, not a transmitter.

    Height is measured against the *local* floor (median within 1.5 MHz,
    leaving out the carrier itself), so a strong carrier sitting on a raised
    patch - another wideband signal, the dongle's skirt - is still found if it
    stands 25 dB clear of it, while a TV pilot (about 10-15 dB over its
    station's pedestal, at channel edge + 309 kHz) is not.
    Returns [(mhz, height_db, kind)]."""
    f, avg, pk, fl = r["freqs"], r["avg"], r["peak"], r["floor"]
    idx = [i for i, x in enumerate(f) if low * 1e6 <= x <= high * 1e6]
    gaps = sorted(f[i + 1] - f[i] for i in range(len(f) - 1))
    step = gaps[len(gaps) // 2] if gaps else 12.5e3    # typical bin width

    def local(c):
        lo_i = bisect.bisect_left(f, c - 1.5e6)
        hi_i = bisect.bisect_right(f, c + 1.5e6)
        around = sorted(avg[i] for i in range(lo_i, hi_i) if abs(f[i] - c) > 250e3)
        return around[len(around) // 2] if around else fl

    runs: list[list[int]] = []
    for i in idx:
        if avg[i] - fl >= min_db or pk[i] - fl >= burst_db:
            if runs and f[i] - f[runs[-1][-1]] <= 25e3:
                runs[-1].append(i)
            else:
                runs.append([i])
    out = []
    for run in runs:
        wide = f[run[-1]] - f[run[0]] > max_bw_khz * 1e3
        k = max(run, key=lambda i: (avg[i], pk[i]))
        c = f[k]
        base = local(c)
        raised = base > fl + 6
        if wide or raised:
            # on (or part of) something wide: only a clear spike counts
            if max(avg[k], pk[k]) - base < burst_db:
                continue
        if base > fl + 3 and _atsc_pilot(c / 1e6):
            continue                          # TV pilot on a weak station
        ref = base if raised else fl          # small wobble: global floor
        steady = avg[k] - ref >= min_db
        if not steady and pk[k] - ref < burst_db:
            continue
        out.append([c / 1e6, (avg[k] if steady else pk[k]) - ref,
                    "steady" if steady else "intermittent"])
    # 4+ on one evenly spaced grid, mostly consecutive -> comb
    tol = max(0.005, 1.5 * step / 1e6)
    fs = [o[0] for o in out]
    for i in range(len(fs)):
        for j in range(i + 1, len(fs)):
            d = fs[j] - fs[i]
            if not 0.1 <= d <= 2.0:
                continue
            pos = {}
            for k2 in range(len(fs)):
                m = round((fs[k2] - fs[i]) / d)
                if 0 <= m <= 8 and abs((fs[k2] - fs[i]) - m * d) <= tol:
                    pos[m] = k2
            if len(pos) >= 4:
                span = max(pos) - min(pos) + 1
                if span - len(pos) <= len(pos) // 2:     # few gaps
                    for c2 in pos.values():
                        out[c2][2] = "comb"
    return [tuple(o) for o in out]


# ---------------------------------------------------------------------------
# TV stations: FCC TV Query (location + radius) with free geocoding
# ---------------------------------------------------------------------------
FCC_TVQ = ["https://transition.fcc.gov/fcc-bin/tvq", "https://www.fcc.gov/fcc-bin/tvq"]
UA = {"User-Agent": f"IEM-Frequency-Scanner/{APP_VERSION} (church/stage wireless planning)"}
# fcc.gov's firewall answers 403 to non-browser clients, so look like one there
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Accept-Language": "en-US,en;q=0.9"}
SERVICE_RANK = {"DTV": 0, "DCA": 0, "DD": 0, "LD": 1, "LPD": 1, "DC": 1,
                "DT": 2, "LPT": 2, "DRT": 2, "TX": 2}


def _get(url, timeout=20, headers=None):
    req = urllib.request.Request(url, headers=headers or UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def geocode(q):
    """'lat, lon', a 5-digit ZIP, or 'City, ST' -> (lat, lon, label)."""
    q = q.strip()
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", q)
    if m:
        return float(m.group(1)), float(m.group(2)), q
    if re.fullmatch(r"\d{5}", q):
        try:
            d = json.loads(_get(f"https://api.zippopotam.us/us/{q}"))
        except Exception as e:      # noqa: BLE001
            raise RuntimeError(f"ZIP lookup (zippopotam.us) failed: {e}") from e
        pl = d["places"][0]
        return (float(pl["latitude"]), float(pl["longitude"]),
                f"{pl['place name']}, {pl['state abbreviation']} {q}")
    try:
        d = json.loads(_get("https://nominatim.openstreetmap.org/search?" +
                            urllib.parse.urlencode({"q": q, "format": "json", "limit": 1,
                                                    "countrycodes": "us"})))
    except Exception as e:      # noqa: BLE001
        raise RuntimeError(f"City lookup (OpenStreetMap) failed: {e} - "
                           "try a 5-digit ZIP code") from e
    if not d:
        raise ValueError(f"Location not found: {q} - try a 5-digit ZIP code")
    return float(d[0]["lat"]), float(d[0]["lon"]), d[0].get("display_name", q)[:60]


def _dms(x):
    t = int(round(abs(x) * 3600))         # whole seconds, no 60.0 carry issues
    return t // 3600, (t % 3600) // 60, t % 60


def fcc_query_url(lat, lon, ch_lo, ch_hi, km, base=None):
    dl, ml, sl = _dms(lat)
    dg, mg, sg = _dms(lon)
    q = urllib.parse.urlencode({
        "chan": ch_lo, "cha2": ch_hi, "list": 4, "size": 9, "dist": int(km),
        "dlat2": dl, "mlat2": ml, "slat2": sl, "NS": "N" if lat >= 0 else "S",
        "dlon2": dg, "mlon2": mg, "slon2": sg, "EW": "W" if lon < 0 else "E"})
    return f"{base or FCC_TVQ[0]}?{q}"


def fcc_tv_stations(lat, lon, ch_lo, ch_hi, km):
    """FCC TV Query: stations on RF channels ch_lo..ch_hi within km of a point."""
    errs = []
    for base in FCC_TVQ:
        try:
            text = _get(fcc_query_url(lat, lon, ch_lo, ch_hi, km, base), timeout=40,
                        headers=BROWSER)
            break
        except Exception as e:      # noqa: BLE001
            errs.append(f"{base.split('/')[2]}: {e}")
    else:
        raise RuntimeError("FCC TV Query refused the request (" + "; ".join(errs) +
                           ").\nUse 'Open FCC Page' then 'Paste Results' instead.")
    return parse_tvq(text)


def parse_tvq(text):
    """Parse FCC TV Query pipe-delimited output (list=4)."""
    out: dict[Any, Any] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        f = [x.strip() for x in line.strip("|").split("|")]
        if len(f) < 30:
            continue
        try:
            ch = int(f[3])
            erp = float(f[13].split()[0]) if f[13] not in ("-", "") else 0.0
            dist = float(f[27].split()[0])
        except (ValueError, IndexError):
            continue
        st = {"call": f[0], "svc": f[2], "ch": ch, "status": f[8], "city": f[9].title(),
              "state": f[10], "erp": erp, "km": dist, "bearing": f[29]}
        key = (st["call"], ch)
        old = out.get(key)                      # prefer the licence over a CP/STA
        if old is None or (old["status"] != "LIC" and st["status"] == "LIC"):
            out[key] = st
    res: dict[Any, Any] = {}
    for st in out.values():
        st["full"] = SERVICE_RANK.get(st["svc"], 2) == 0
        st["score"] = (st["erp"] + 0.01) / max(1.0, st["km"]) ** 2
        res.setdefault(st["ch"], []).append(st)
    for ch in res:
        res[ch].sort(key=lambda x: (-x["score"]))
    return res


def tv_station_text(st):
    mi = st["km"] * 0.621371
    erp = f"{st['erp']:g} kW" if st["erp"] else "? kW"
    return f"{st['call']} ({st['svc']}) {st['city']} {mi:.0f} mi {erp}"


# ---------------------------------------------------------------------------
# Hop sweeper: our own band sweep over rtl_tcp (real tuner position known)
# ---------------------------------------------------------------------------
class HopSweeper:
    """Connects to rtl_tcp, keeps reading the IQ stream in a thread, and for
    each hop retunes, skips everything that could predate the retune, then
    FFTs a fresh block. rtl_tcp delivers 262144-byte USB buffers (~54 ms), so
    after a retune we drop whatever is already queued plus two whole buffers
    before measuring - that guarantees the samples were taken after the tuner
    moved (the fixed-delay approach could drift into stale data)."""

    RATE = 2_400_000
    NFFT = 192               # 12.5 kHz bins, same grid as rtl_power
    FRAMES = 170             # FFT frames per hop (~13.6 ms of samples)
    HALF = 0.9               # MHz each side of a hop centre that is kept
    USB_BUF = 262144
    SKIP = 2 * USB_BUF + 96000          # ~129 ms of samples after each retune
    RING_MAX = 8 << 20

    def __init__(self, np, port, gain):
        self.np, self.port, self.gain = np, port, gain
        self.sock: Any = None
        self.buf = bytearray()
        self.base = 0          # absolute stream offset of buf[0]
        self.total = 0         # bytes received so far
        self.cv = threading.Condition()
        self.err = None
        self.alive = True
        N = self.NFFT
        self.win = np.hanning(N).astype(np.float32)
        self.norm = float((self.win ** 2).sum()) * N
        k = np.arange(N) - N // 2
        # [-HALF, +HALF): exactly one hop step wide, so adjacent hops tile
        # the band with no missing or duplicated bin
        self.keep = (k * 12500 >= -self.HALF * 1e6 - 1) & (k * 12500 < self.HALF * 1e6 - 1)
        self.offs = (k[self.keep] * 12500).astype(np.int64)
        self.cap = N * self.FRAMES * 2

    def connect(self, proc, tries=60):
        for _ in range(tries):
            if not self.alive:
                raise OSError("cancelled")
            if proc is not None and proc.poll() is not None:
                raise OSError("rtl_tcp exited")
            try:
                self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        if not self.sock:
            raise OSError("could not connect to rtl_tcp (it never started listening)")
        self.sock.settimeout(5)
        hdr = b""
        try:
            while len(hdr) < 12:
                d = self.sock.recv(12 - len(hdr))
                if not d:
                    raise OSError("rtl_tcp closed the connection before its header")
                hdr += d
        except socket.timeout:
            raise OSError(f"connected, but rtl_tcp sent no header in 5 s "
                          f"({len(hdr)}/12 bytes)") from None
        if hdr[:4] != b"RTL0":
            raise OSError("bad rtl_tcp header")
        self.cmd(0x02, self.RATE)
        self.cmd(0x03, 1)                       # manual gain
        self.cmd(0x04, int(round(self.gain * 10)))
        self.cmd(0x08, 0)                       # RTL AGC off
        threading.Thread(target=self._reader, daemon=True).start()

    def cmd(self, c, v):
        self.sock.sendall(struct.pack(">BI", c, int(v) & 0xFFFFFFFF))

    def _reader(self):
        try:
            while self.alive:
                try:
                    d = self.sock.recv(262144)
                except socket.timeout:
                    raise OSError(f"rtl_tcp stopped sending samples "
                                  f"({self.total} bytes received so far)") from None
                if not d:
                    raise OSError("stream ended")
                with self.cv:
                    self.buf += d
                    self.total += len(d)
                    if len(self.buf) > self.RING_MAX:
                        drop = len(self.buf) - self.RING_MAX // 2
                        del self.buf[:drop]
                        self.base += drop
                    self.cv.notify_all()
        except OSError as e:
            with self.cv:
                if self.alive:
                    self.err = str(e)
                self.cv.notify_all()

    def capture(self, center_mhz):
        """Retune, then return a block of IQ guaranteed to post-date it."""
        with self.cv:
            mark = self.total
        self.cmd(0x01, int(round(center_mhz * 1e6)))
        start = mark + self.SKIP
        start += start % 2              # recv sizes can be odd: start on an I byte
        end = start + self.cap
        deadline = time.time() + 3
        with self.cv:
            while self.total < end and self.err is None and self.alive:
                if not self.cv.wait(timeout=max(0.05, deadline - time.time())):
                    if time.time() > deadline:
                        raise OSError("no data from rtl_tcp")
            if self.err:
                raise OSError(self.err)
            if not self.alive:
                raise OSError("cancelled")
            return bytes(self.buf[start - self.base:end - self.base])

    def tune(self, center_mhz):
        """Retune without waiting; returns the stream offset from which data
        is guaranteed to be at the new frequency."""
        with self.cv:
            mark = self.total
        self.cmd(0x01, int(round(center_mhz * 1e6)))
        return mark + self.SKIP

    def latest(self, nbytes, valid_from=0):
        """Newest nbytes of IQ (even-aligned), or None if not yet available
        after valid_from. Raises if the stream failed."""
        with self.cv:
            if self.err:
                raise OSError(self.err)
            if self.total - max(valid_from, self.base) < nbytes:
                return None
            end = self.total - (self.total % 2)
            return bytes(self.buf[end - nbytes - self.base:end - self.base])

    def read_from(self, pos, max_bytes, timeout=1.0):
        """Continuous reader (FM listening): IQ from absolute stream offset
        `pos` onward, up to max_bytes, waiting up to `timeout` for some.
        Returns (data, next_pos, gap) - gap is True if the ring buffer had
        already dropped data at pos (the reader fell behind)."""
        pos -= pos % 2
        deadline = time.time() + timeout
        with self.cv:
            while self.total - pos < 2 and self.err is None and self.alive:
                left = deadline - time.time()
                if left <= 0:
                    return b"", pos, False
                self.cv.wait(timeout=left)
            if self.err:
                raise OSError(self.err)
            if not self.alive:
                raise OSError("stream closed")
            gap = pos < self.base
            if gap:
                pos = self.base + (self.base % 2)
            end = min(self.total, pos + max_bytes)
            end -= (end - pos) % 2
            return bytes(self.buf[pos - self.base:end - self.base]), end, gap

    def hop(self, center_mhz):
        """One hop -> (list of bin freqs in Hz, list of dB)."""
        return self.spectrum(self.capture(center_mhz), center_mhz)

    def spectrum(self, raw, center_mhz):
        """Averaged FFT of a captured block -> (bin freqs in Hz, dB), the
        +/-HALF MHz around center_mhz."""
        np = self.np
        iq = np.frombuffer(raw, dtype=np.uint8).astype(np.float32)
        iq = (iq - 127.4) / 128.0
        z = (iq[0::2] + 1j * iq[1::2]).reshape(-1, self.NFFT)
        sp = np.fft.fftshift(np.fft.fft(z * self.win, axis=1), axes=1)
        pw = (np.abs(sp) ** 2).mean(axis=0) / self.norm
        db = 10 * np.log10(pw + 1e-15)
        m = self.NFFT // 2                      # DC spike -> neighbours
        db[m] = (db[m - 2] + db[m + 2]) / 2
        db[m - 1] = (db[m - 1] + db[m - 2]) / 2
        db[m + 1] = (db[m + 1] + db[m + 2]) / 2
        base = int(round(center_mhz * 1e6))
        return (base + self.offs).tolist(), db[self.keep].tolist()

    def centres(self, lo, hi, sweep_no=0):
        """Hop centres covering lo..hi; the grid shifts by one hop-half on odd
        sweeps so the (interpolated) DC bin lands somewhere different."""
        step = 2 * self.HALF
        c = lo + self.HALF + (0.0 if sweep_no % 2 == 0 else -self.HALF)
        out = []
        while c - self.HALF < hi:
            out.append(round(round(c / 0.0125) * 0.0125, 4))
            c += step
        return out

    def close(self):
        self.alive = False
        with self.cv:
            self.cv.notify_all()
        try:
            if self.sock:
                self.sock.close()
        except OSError:
            pass


def compare_spectra(ref, test, low, high, bin_khz=50):
    """Compare two {freq_hz: dB} sweeps (different dB scales are fine).
    Returns dict(corr, ref_peaks, test_peaks, both, only_ref, only_test,
    series=[(mhz, ref_rel, test_rel)])."""
    def grid(d):
        g: dict[Any, Any] = {}
        for f, v in d.items():
            if low * 1e6 <= f <= high * 1e6:
                k = int(f // (bin_khz * 1000))
                if k not in g or v > g[k]:
                    g[k] = v
        return g
    a, b = grid(ref), grid(test)
    keys = sorted(set(a) & set(b))
    if len(keys) < 20:
        return None
    fa = sorted(a[k] for k in keys)[len(keys) // 10]
    fb = sorted(b[k] for k in keys)[len(keys) // 10]
    ra = [a[k] - fa for k in keys]
    rb = [b[k] - fb for k in keys]
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = math.sqrt(sum((x - ma) ** 2 for x in ra))
    vb = math.sqrt(sum((y - mb) ** 2 for y in rb))
    corr = cov / (va * vb) if va and vb else 0.0

    def peaks(r):
        out = []
        for i in range(1, len(r) - 1):
            if r[i] >= 10 and r[i] >= r[i - 1] and r[i] >= r[i + 1]:
                out.append(keys[i] * bin_khz / 1000 + bin_khz / 2000)
        return out
    pa, pb = peaks(ra), peaks(rb)
    both = [p for p in pa if any(abs(p - q) <= 0.15 for q in pb)]
    only_a = [p for p in pa if p not in both]
    only_b = [q for q in pb if not any(abs(q - p) <= 0.15 for p in pa)]
    series = [(k * bin_khz / 1000 + bin_khz / 2000, x, y) for k, x, y in zip(keys, ra, rb)]
    return {"corr": corr, "ref_peaks": pa, "test_peaks": pb, "both": both,
            "only_ref": only_a, "only_test": only_b, "series": series}


def unique_path(path):
    """path, or path with _2, _3 ... before the extension if it exists (two
    scans started in the same second would otherwise share a file)."""
    base, ext = os.path.splitext(path)
    for k in range(2, 1000):
        if not os.path.exists(path):
            break
        path = f"{base}_{k}{ext}"
    return path


def free_port():
    """A free localhost TCP port, so every rtl_tcp session gets its own."""
    s_ = socket.socket()
    s_.bind(("127.0.0.1", 0))
    port = s_.getsockname()[1]
    s_.close()
    return port


class _KillOnCloseJob:
    """Windows job object: child processes (rtl_tcp / rtl_power) are killed
    automatically when this app ends - even if Thonny stops it abruptly - so
    no orphan keeps the dongle or the TCP port busy."""

    def __init__(self):
        self.job = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                    ctypes.c_void_p, wintypes.DWORD]
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]

            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                            ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD),
                            ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t),
                            ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t),
                            ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class IOC(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in (
                    "Read", "Write", "Other", "ReadT", "WriteT", "OtherT")]

            class EXT(ctypes.Structure):
                _fields_ = [("Basic", BASIC), ("Io", IOC),
                            ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]
            job = k32.CreateJobObjectW(None, None)
            if not job:
                return
            info = EXT()
            info.Basic.LimitFlags = 0x2000          # KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(job, 9, ctypes.byref(info),
                                               ctypes.sizeof(info)):
                return
            self.k32, self.job = k32, job
        except Exception:      # noqa: BLE001 - best effort only
            self.job = None

    def add(self, proc):
        if self.job:
            try:
                self.k32.AssignProcessToJobObject(self.job, int(proc._handle))  # pylint: disable=protected-access
            except Exception:      # noqa: BLE001
                pass


def leftover_sdr_processes():
    """Names of rtl_tcp / rtl_power processes still running (Windows)."""
    if os.name != "nt":
        return []
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=10,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except Exception:      # noqa: BLE001
        return []
    names = []
    for line in out.splitlines():
        n = line.split(",")[0].strip('"').lower()
        if n in ("rtl_tcp.exe", "rtl_power.exe", "rtl_sdr.exe"):
            names.append(n)
    return names


def find_rtl_power():
    """Look for rtl_power next to this app, on PATH, or in common spots."""
    exe = "rtl_power.exe" if os.name == "nt" else "rtl_power"
    hit = shutil.which("rtl_power")
    if hit:
        return hit
    roots = [APP_DIR, os.path.expanduser("~/Documents"),
             os.path.expanduser("~/Downloads"), os.path.expanduser("~/Desktop")]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if dirpath[len(root):].count(os.sep) > 3:
                dirnames[:] = []
                continue
            if exe in filenames:
                # prefer the 64-bit build if both exist
                p = os.path.join(dirpath, exe)
                if "x86" not in dirpath.lower():
                    return p
                hit = hit or p
    return hit or ""


def heat(t):
    """0..1 -> waterfall colour (Astro base -> interactive blue -> caution -> critical)."""
    t = max(0.0, min(1.0, t))
    stops = [(0.0, (8, 12, 17)), (0.3, (27, 45, 62)), (0.55, (43, 101, 155)),
             (0.75, (77, 172, 255)), (0.9, (252, 232, 58)), (1.0, (255, 56, 56))]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            k = (t - t0) / (t1 - t0)
            return "#%02x%02x%02x" % tuple(int(a + (b - a) * k) for a, b in zip(c0, c1))
    return "#ff3838"


HEAT = [heat(i / 63) for i in range(64)]


def waterfall_matrix(sweeps, low, high, W, H, floor, span=30.0):
    """Turn sweeps into at most H rows x W columns of colour indices (0-63,
    -1 = no data). Row 0 is the newest. Several sweeps per row are merged
    by max-hold so short bursts still show. Returns (rows, row_times)."""
    if not sweeps:
        return [], []
    swp = sweeps[-3000:]
    allf = sorted({f for _, d in swp for f in d})
    edges = [(low + (high - low) * x / W) * 1e6 for x in range(W + 1)]
    cols = [(bisect.bisect_left(allf, edges[x]), bisect.bisect_left(allf, edges[x + 1]))
            for x in range(W)]
    # per sweep: column max
    sw_cols = []
    for _, d in swp:
        vals = []
        for i, j in cols:
            best: float | None = None
            for k in range(i, j):
                v = d.get(allf[k])
                if v is not None and (best is None or v > best):
                    best = v
            vals.append(best)
        sw_cols.append(vals)
    n = len(swp)
    rows_n = min(H, n)
    rows, times = [], []
    for rr in range(rows_n):                      # 0 = newest
        end = n - int(rr * n / rows_n)
        start = max(0, n - int((rr + 1) * n / rows_n))
        if start >= end:
            start = end - 1
        grp = sw_cols[start:end]
        row = []
        for x in range(W):
            vs = [g[x] for g in grp if g[x] is not None]
            if vs:
                row.append(int(max(0, min(63, (max(v for v in vs if v is not None) - floor)
                                           / span * 63))))
            else:
                row.append(-1)
        rows.append(row)
        times.append(swp[end - 1][0])
    return rows, times


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Astro UXDS theme (dark) - values from @astrouxds/tokens 1.14 system tokens
# ---------------------------------------------------------------------------
A = {
    "base":          "#101923",   # color-background-base-default
    "base_header":   "#172635",   # color-background-base-header / GSB
    "base_hover":    "#142435",
    "surface":       "#1b2d3e",   # color-background-surface-default
    "surface_hover": "#1c3851",
    "selected":      "#1c3f5e",
    "input":         "#080c11",   # text-inverse, used as well/input fill
    "text":          "#ffffff",   # color-text-primary
    "text2":         "#d4d8dd",   # color-text-secondary
    "placeholder":   "#a4abb6",
    "inverse":       "#080c11",
    "interactive":   "#4dacff",   # color-*-interactive-default
    "hover":         "#92cbff",
    "muted":         "#2b659b",   # interactive-muted
    "critical":      "#ff3838",
    "serious":       "#ffb302",
    "caution":       "#fce83a",
    "normal":        "#56f000",
    "standby":       "#2dccff",
    "off":           "#a4abb6",
}
STATUS_RANK = ["off", "standby", "normal", "caution", "serious", "critical"]


def draw_status(c, x, y, status, s=12):
    """Astro status symbol (shapes from rux-status SVGs), centred at x,y."""
    k = s / 12.0
    col = A[status]
    ox, oy = x - 6 * k, y - 6 * k
    P = lambda px, py: (ox + px * k, oy + py * k)
    if status == "critical":          # downward triangle
        c.create_polygon(*P(6, 10.96), *P(0.84, 1.5), *P(11.16, 1.5),
                         fill=col, outline=col)
    elif status == "serious":         # diamond
        c.create_polygon(*P(6, 0.84), *P(11.16, 6), *P(6, 11.16), *P(0.84, 6),
                         fill=col, outline=col)
    elif status == "caution":         # square
        c.create_rectangle(*P(2, 2), *P(10, 10), fill=col, outline=col)
    elif status == "normal":          # circle r4
        c.create_oval(*P(2, 2), *P(10, 10), fill=col, outline=col)
    elif status == "standby":         # ring
        c.create_oval(*P(1.5, 1.5), *P(10.5, 10.5), outline=col, width=max(1, 3 * k))
    else:                             # off: small circle r3
        c.create_oval(*P(3, 3), *P(9, 9), fill=col, outline=col)


# ---------------------------------------------------------------------------
# Glossary: (key, term, short tooltip, full definition)
# ---------------------------------------------------------------------------
GLOSSARY = [
    ("imd", "IMD (intermodulation)",
     "Unwanted signals created when transmitters mix: 2xF1-F2 and 2xF2-F1.",
     "Intermodulation distortion. When two or more transmitters run close together, "
     "their signals mix in the electronics and create new signals that nobody is "
     "transmitting on purpose.\n\n"
     "With two IEMs the strongest products land at 2 x F1 - F2 and 2 x F2 - F1. "
     "Example: 587.325 and 590.025 MHz make products at 584.625 and 592.725 MHz - "
     "the same 2.7 MHz spacing, one below the pair and one above. With three or "
     "more transmitters there are also A + B - C products, so the count grows fast: "
     "2 products for two IEMs, up to 24 for four, well over 100 for eight.\n\n"
     "If a product lands on another wireless system it interferes with that system; "
     "if it lands on one of your own channels, your IEMs interfere with each other. "
     "Galaxy designs each group so that no channel in it lands on another channel's "
     "products, which is why the app keeps all your IEMs in one group.\n\n"
     "On the chart: yellow dashed lines are your IMD products; orange ones land on "
     "busy spectrum. Keep other wireless off these lines."),
    ("group", "Group and Channel",
     "Preset channel sets: AS-1200 15x14, PSM300 9x15, PSM200 8 channels.",
     "The AS-1200 can only tune to preset frequencies, organized as 15 groups of 14 "
     "channels in each band (D, N, P4). Every channel in a group is chosen to be "
     "intermod-compatible with the others in that group.\n\n"
     "The app picks one group and a channel for each IEM - for example G5-C2 means "
     "Group 5, Channel 2. Set every transmitter to the same group, and each one to "
     "its own channel. The same frequency can appear in more than one group; the "
     "Group-Ch column lists every setting that reaches it.\n\n"
     "The Shure PSM200 (H2 band, 518-554 MHz) has no groups: its P2T TransMixer "
     "offers 8 fixed channels, all compatible with each other, and Shure rates up "
     "to four systems at once. The app shows these as Ch 1 - Ch 8; set each P2T "
     "and its P2R receiver to the same channel.\n\n"
     "The Shure PSM300 (G20 488-512, J13 566-590 MHz) has 9 groups of 15 "
     "channels, named 1-9 and A-F on the unit, so G3-CA means Group 3, Channel A. "
     "In groups 1-4, channels 1-7 sit inside one TV channel (5-8: two), so a "
     "small rig can stay in one clear TV channel; channels 8-F spread out. Group 9 uses "
     "the whole band with wider spacing (Shure calls it robust); the plan shows "
     "which.\n\n"
     "Other tunable systems (Shure PSM300 H20, PSM900, PSM1000, Sennheiser ew IEM "
     "G4 and XSW IEM, Audio-Technica 3000 IEM, Phenyx Pro PTM-33, Galaxy AS-1400 "
     "M) are listed by "
     "their US band. Their factory group charts aren't built in yet, so the app "
     "picks any clean frequencies in the band and you enter them by hand on each "
     "transmitter (they all tune in 25 kHz steps). For most of those the listen "
     "meter shows deviation in kHz without a pass/fail colour, because the maker "
     "publishes no maximum; rated peaks are used where published: AS-1400 "
     "±68 kHz, ew IEM G4 ±48 kHz, XSW IEM ±24 kHz."),
    ("identify", "Identify Signals",
     "Say which steady carriers are yours, so the plan keeps your IEMs in use.",
     "After each scan the app looks for obvious steady carriers - narrow, strong "
     "signals like an IEM or a wireless mic, not TV stations - and asks what they "
     "are. Mark one as 'My IEM - in use now' and the plan keeps that channel and "
     "fits the other IEMs around it, so you don't have to retune a pack that's "
     "already working. 'My other wireless' adds it to Other Wireless (avoided and "
     "checked for intermod), 'Not mine' labels it on the chart in red, and "
     "'Ignore' stops the app asking about it. It only asks about new ones; Tools > "
     "Identify Signals reopens the list to change or clear a label.\n\n"
     "With a chart (AS-1200, PSM300 ...) every channel marked in use has to be in "
     "the same group. If they aren't, the app says so and treats them as other "
     "wireless instead."),
    ("floor", "Noise floor",
     "The level of empty spectrum; the dashed grey line. Signals are measured above it.",
     "The background level of the receiver and the room when nothing is "
     "transmitting. The app takes it as the 10th percentile of the average levels in "
     "your band, and draws it as the dashed grey line.\n\n"
     "Most numbers in the app are relative to it: '+Flr' is how far a channel's peak "
     "rose above the floor during the scan."),
    ("peak", "Peak hold",
     "The highest level seen at each frequency during the scan (blue trace).",
     "For each frequency, the highest level seen in any sweep (blue trace). Peak "
     "hold catches signals that only appear now and then, which is why the app ranks "
     "channels mainly on their peak, not their average."),
    ("average", "Average",
     "The mean level at each frequency over time (lavender trace).",
     "The mean level at each frequency (lavender trace): across all sweeps on the "
     "full-band chart, and over about the last second in Real-time Zoom. A signal "
     "with a high peak but a low average was intermittent; one with both high was "
     "there most of the time."),
    ("live", "Live trace",
     "The most recent measurement (white trace), shown in Live View, scans and Zoom.",
     "The latest measurement at each frequency (white trace). In Live View and "
     "tuner-cursor scans it updates as the tuner passes; in Real-time Zoom it updates "
     "about 16-20 times a second."),
    ("waterfall", "Waterfall",
     "Signal level over time: newest at the top. Steady signals make solid stripes.",
     "A time-by-frequency picture: each row is one moment, newest at the top, and "
     "the colour shows strength (dark = quiet, blue, then yellow and red = strong).\n\n"
     "A steady signal draws a solid vertical stripe; an intermittent one draws dashes. "
     "A sudden change across many lines at once usually means something near the "
     "antenna changed - for example a power supply switching modes."),
    ("sweep", "Sweep",
     "One complete pass across the band.",
     "One complete pass of the tuner across the scan range. A 10-minute scan "
     "collects around 120 rtl_power sweeps (or about 300 with the tuner-cursor "
     "engine). More sweeps catch more intermittent signals; the app warns when a scan "
     "has fewer than 10."),
    ("cursor", "Tuner cursor and hops",
     "The highlighted band shows exactly where the tuner is right now.",
     "The V4 can only look at about 2.4 MHz at once, so to cover the band it steps "
     "('hops') across it, measuring 1.8 MHz at each step. The highlighted band with "
     "the cyan edge is the tuner's actual position, and the faded bands behind it are "
     "the last few hops. The Waterfall header shows the tuner frequency, hop number "
     "and sweep time."),
    ("zoom", "Real-time Zoom",
     "A 1.7 MHz window updated ~20 times a second, for watching one channel.",
     "Streams raw samples from the dongle and analyses them in the app, like SDR#. "
     "It shows a 1.7 MHz window with about 1.2 kHz resolution, updated 16-20 times a "
     "second, so short bursts that full-band sweeps miss become visible.\n\n"
     "Use the preset buttons or keys 1-9 to jump between IEMs, click the chart to "
     "retune, or use the arrow keys to step 100 kHz."),
    ("slot", "Slot width",
     "How much bandwidth around each channel is checked; 200 kHz fits the AS-1200 in stereo.",
     "The width of spectrum the app checks around each candidate channel. An "
     "AS-1200 transmitter occupies roughly 150-200 kHz in stereo and 60-80 kHz in "
     "mono, so 200 kHz (stereo) or 100 kHz (mono) is right."),
    ("spacing", "Min spacing",
     "The closest any two of your IEMs may be, in MHz.",
     "The minimum distance between any two of your IEM frequencies. 1.0 MHz is a "
     "safe default. With many IEMs the app may relax this to the maker's own chart "
     "spacing and says so in the plan."),
    ("gain", "Gain",
     "How much the dongle amplifies. Too high creates false signals (overload).",
     "How much the dongle amplifies the antenna signal, in dB. Higher gain shows "
     "weaker signals, but if strong signals are nearby the dongle overloads and "
     "creates false signals of its own. 30 dB is a good start; the overload check "
     "can lower it for you."),
    ("overload", "Overload (false signals)",
     "Signals created inside the dongle by strong nearby transmitters; not real.",
     "When the dongle receives very strong signals at high gain, its own circuits "
     "create extra signals that do not exist in the air. They look real on the "
     "chart. A tell-tale sign: they shrink much faster than real signals when you "
     "lower the gain. False signals found by the overload check are marked with a "
     "red triangle."),
    ("ovlcheck", "Overload Check",
     "Two quick sweeps 15 dB apart in gain; signals that collapse are false.",
     "Runs one sweep at your gain and one 15 dB lower (or at 0 dB if your gain is "
     "below 15). A real signal gets weaker by the gain change; a false one gets "
     "weaker about three times as fast. The app works out how tall each signal "
     "should be at the lower gain if it were real - allowing for the noise floor, "
     "which at low gain is the dongle's own noise and barely moves - and flags "
     "only signals at least 10 dB shorter than that. With 'Auto-lower gain' on, the app "
     "lowers the gain 5 dB at a time (up to 4 tries) until the check is clean, then "
     "scans at that gain."),
    ("verify", "Verify Engine",
     "Compares the tuner-cursor engine with rtl_power on your hardware.",
     "Sweeps once with rtl_power (the reference) and once with the tuner-cursor "
     "engine, then overlays them. 'Shape correlation' of 1.00 means identical; 0.8 or "
     "more with the same strong signals found by both means the engine is accurate."),
    ("other", "Other Wireless",
     "Mics and other systems you list; IEMs stay 400 kHz away and IMD is checked.",
     "Frequencies of other wireless in use - handheld mics, lavs, guitar packs, "
     "another IEM system. The app keeps your IEMs at least 400 kHz from them and "
     "checks that no intermod product (yours, or from mixing with them) lands within "
     "100 kHz of any carrier."),
    ("busy", "Busy spectrum",
     "More than 10 dB above the noise floor at some point during the scan.",
     "A frequency whose peak rose more than 10 dB above the noise floor during the "
     "scan. The app avoids putting IEMs or their intermod products on busy "
     "spectrum."),
    ("quietest", "Quietest channels (+Flr)",
     "Channels ranked by how little activity they had; +Flr is peak above floor.",
     "Candidate channels ranked from quietest, mostly by peak level. '+Flr' is how "
     "far the peak rose above the noise floor: under 6 dB is clean (green), 6-10 dB "
     "is caution (yellow), 10 dB or more is busy (orange)."),
    ("tv", "TV channels and stations",
     "6 MHz TV channels; a station on one makes that whole block unusable nearby.",
     "US TV channels are 6 MHz wide; channels 33-36 cover the AS-1200 D band "
     "(584-608 MHz). A strong digital TV station looks like a flat plateau about "
     "5.4 MHz wide. The TV Stations lookup labels each channel with the licensed "
     "transmitters near you from the FCC database."),
    ("db", "dB and dBFS",
     "Relative levels. RTL-SDR readings are uncalibrated - compare, don't measure.",
     "Levels in the app are relative decibels: every 10 dB is ten times the power. "
     "The RTL-SDR is not calibrated, so the numbers are good for comparing quiet and "
     "busy spectrum, not for absolute power. dBFS (Real-time Zoom) is relative to "
     "the dongle's full scale. rtl_power and the tuner-cursor engine use different "
     "scales, so compare dB values only within one scan."),
    ("comb", "Comb of signals",
     "Evenly spaced lines - usually a switching power supply near the antenna.",
     "A row of evenly spaced signals. It is usually not a transmitter but a nearby "
     "switching power supply (laptop charger, LED driver, dimmer, USB hub); the "
     "spacing equals its switching frequency, and it can change when the load "
     "changes. Find the source by unplugging supplies one at a time in Live View."),
    ("status", "Status symbols",
     "Astro status: green normal, blue standby, yellow caution, orange serious, red critical.",
     "The app uses the Astro UX status system: green circle = normal, blue ring = "
     "standby, yellow square = caution, orange diamond = serious, red triangle = "
     "critical, grey dot = off."),
    ("wwb", "Wireless Workbench (WWB)",
     "Shure's free coordination software; Export writes a scan it can import.",
     "Shure Wireless Workbench is free frequency-coordination software for large "
     "multi-brand wireless setups. 'Export to WWB' writes your scan in a format it "
     "can import (Frequency Coordination > Scan Data > Import). Not needed for a "
     "small Galaxy-only rig."),
    ("listen", "Listen (FM demodulation)",
     "Hear a channel through the PC: Real-time Zoom or the Show Monitor, Listen.",
     "Demodulates one channel and plays it on the PC's sound output, so you can "
     "check by ear that a channel carries your mix, is clean and isn't distorting, "
     "or hear what an interferer is (talk radio, data hiss, a hum).\n\n"
     "In Real-time Zoom it plays the channel at the centre of the view - click a "
     "carrier or press 1-9 to move. In the Show Monitor, click an IEM's spectrum or "
     "Listen beside a backup; the tuner then stays on that channel, so channels "
     "outside its window pause until you stop.\n\n"
     "It uses the dongle's existing stream, needs the sounddevice package (the app "
     "offers to install it), and plays without the AS-1200's expander, so it sounds "
     "more compressed and hissier than the bodypack. Use it to check, not to mix."),
    ("deviation", "Deviation",
     "How far FM swings the carrier; the AS-1200's limit is ±15 kHz. Over 100 % distorts.",
     "FM sends audio by swinging the carrier frequency; louder audio swings it "
     "further. The Galaxy AS-1200 is specified for ±15 kHz maximum deviation; Shure "
     "rates the PSM200 at ±35 kHz and the PSM300 at ±34 kHz. The "
     "Dev meter shows the peak swing against the limit of the band you picked: up to about 90 % (green) "
     "is healthy, near 100 % (yellow) is the top of the range, and over 105 % "
     "(red) means the transmitter's input is too hot - it will distort or spill "
     "into neighbouring channels. Turn the input down at the transmitter or mixer."),
    ("pilot", "Stereo pilot",
     "A 19 kHz tone that marks a stereo signal; with it the app decodes left and right.",
     "Stereo FM carries left + right as normal audio and left - right on a 38 kHz "
     "sub-carrier, plus a quiet 19 kHz pilot tone that tells receivers it's "
     "stereo. When the pilot is there the meters say STEREO and L and R are "
     "separate; without it (transmitter set to mono) both ears get the same audio. "
     "The Mono box forces mono, which is quieter on a weak signal."),
    ("deemph", "De-emphasis",
     "Treble cut that undoes the transmitter's treble boost; try 50 or 75 µs.",
     "FM transmitters boost treble before sending (pre-emphasis) and receivers cut "
     "it back (de-emphasis), which lowers hiss. Galaxy doesn't publish its time "
     "constant: if voices sound harsh and splashy, use 75 µs; if they sound dull, "
     "50 µs or Off."),
    ("squelch", "Squelch and quality",
     "Mutes the output when there's no usable carrier. Quality = how clean FM is.",
     "Without a carrier an FM demodulator outputs loud hiss. The app measures the "
     "noise above the audio band (60-100 kHz of the demodulated signal): with a "
     "solid carrier it's almost silent, without one it's huge. Quality is that "
     "noise against the ±15 kHz deviation, in dB - above about 20 dB is solid, "
     "10-20 dB is usable but hissy, below 10 dB the squelch mutes. Offset is how "
     "far the carrier sits from the channel centre (a few kHz is normal for an "
     "RTL-SDR's clock)."),
]
GLOSS = {k: (t, s, d) for k, t, s, d in GLOSSARY}
# widget texts in the UI -> glossary key (for hover help)
UI_HELP = {
    "Gain (dB)": "gain", "Slot width (kHz)": "slot", "Min spacing (MHz)": "spacing",
    "Overload check before each scan": "ovlcheck", "Overload Check": "ovlcheck",
    "Auto-lower gain if overloaded": "ovlcheck",
    "Scan with tuner cursor (rtl_tcp engine)": "cursor", "Verify Engine": "verify",
    "Other Wireless": "other", "TV Stations": "tv", "Export to WWB": "wwb",
    "Real-time Zoom": "zoom", "Live View": "live", "Waterfall": "waterfall",
    "Number of IEMs": "imd", "Tuning band": "group",
    "Peak": "peak", "Average": "average", "IEM": "group", "IMD": "imd",
    "Live": "live", "Other": "other", "False": "overload",
    "Identify Signals": "identify", "▶ Listen": "listen", "De-emphasis": "deemph", "Mono": "pilot",
    "Squelch": "squelch", "Volume": "listen",
}


class Tooltip:
    """Small Astro-styled hover tip for any widget."""

    def __init__(self, widget, text, font):
        self.w, self.text, self.font = widget, text, font
        self.tip = self.job = None
        widget.bind("<Enter>", self._sched, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _sched(self, _e=None):
        self._cancel()
        self.job = self.w.after(450, self._show)

    def _cancel(self):
        if self.job:
            try:
                self.w.after_cancel(self.job)
            except tk.TclError:
                pass
            self.job = None

    def _show(self):
        try:
            x = self.w.winfo_rootx() + 10
            y = self.w.winfo_rooty() + self.w.winfo_height() + 4
            self.tip = tk.Toplevel(self.w)
            self.tip.wm_overrideredirect(True)
            self.tip.wm_geometry(f"+{x}+{y}")
            tk.Label(self.tip, text=self.text, bg=A["base_header"], fg=A["text"],
                     font=self.font, justify="left", wraplength=320, padx=10, pady=6,
                     highlightthickness=1, highlightbackground=A["muted"]).pack()
        except tk.TclError:
            self.tip = None

    def _hide(self, _e=None):
        self._cancel()
        if self.tip:
            try:
                self.tip.destroy()
            except tk.TclError:
                pass
            self.tip = None


class Card(tk.Frame):
    """Astro container: surface body with a header bar."""

    def __init__(self, parent, title, fonts, help_cmd=None):
        super().__init__(parent, bg=A["surface"], highlightthickness=1,
                         highlightbackground=A["base_header"])
        self.head = tk.Frame(self, bg=A["base_header"], height=36)
        self.head.pack(fill="x")
        self.head.pack_propagate(False)
        tk.Label(self.head, text=title, bg=A["base_header"], fg=A["text"],
                 font=fonts["h"]).pack(side="left", padx=(12, 4))
        if help_cmd:
            q = tk.Label(self.head, text="?", bg=A["base_header"], fg=A["interactive"],
                         font=fonts["bold"], cursor="hand2", padx=3)
            q.pack(side="left")
            q.bind("<Button-1>", lambda e: help_cmd())
        self.right = tk.Frame(self.head, bg=A["base_header"])
        self.right.pack(side="right", padx=8)
        self.body = tk.Frame(self, bg=A["surface"])
        self.body.pack(fill="both", expand=True)


class App(tk.Tk):
    # chart palette mapped to Astro meanings
    PEAK = A["interactive"]
    AVG = "#b49cff"          # average: distinct from peak blue and live white
    FLOOR = A["off"]
    GOOD = A["normal"]
    IMD = A["caution"]
    IMD_BUSY = A["serious"]
    OTHER = A["standby"]
    SUSPECT = A["critical"]
    GRID = "#1c3851"

    def __init__(self):
        super().__init__()
        self.title(f"IEM Frequency Scanner {APP_VERSION}")
        self.geometry("1440x880")
        self.minsize(1100, 700)
        self.configure(bg=A["base"])

        self.proc = None
        self.busy_task = False
        self.scanning = False
        self.scan_csv = os.path.join(APP_DIR, "scan.csv")
        self.result: Any = None
        self.sweeps = []
        self.scan_start = 0.0
        self.scan_secs = 0.0
        self.channels = None
        self.groups: dict[int, list[float]] | None = AS1200_D
        self.others = []
        # signals the user identified: {"f": MHz, "role": iem|foreign|ignore, "label"}
        self.sig_labels: list[dict[str, Any]] = []
        self.suspects = []
        self.ovl_checked = False
        self.ovl_cache = {}       # (gain, low, high) -> (time, suspects)
        self.cancel = False
        self.check_proc = None
        self.uiq: queue.Queue[Any] = queue.Queue()  # worker threads -> Tk main thread
        self.job = _KillOnCloseJob()
        self.tv = {}                # RF channel -> [station dicts]
        self.tv_loc, self.tv_km = "", 120.0
        # live full-band view
        self.live_on = False
        self.live_proc = None
        self.live_lock = threading.Lock()
        self.live_bins = {}
        self.live_freqs = None
        self.live_sweeps: collections.deque[Any] = collections.deque(maxlen=1500)
        self.live_seq = 0
        self.live_last = {}
        self.live_keys = []
        self.live_hop = None
        self.live_hopseq = 0
        self.live_hopdrawn = -1
        self.live_period = None
        self.live_ctx: Any = None
        self.live_mode = "live"
        self.live_drawn = -1
        self._lw_cache = {}
        # real-time zoom
        self.zoom_on = False
        self.np: Any = None
        self._gloss_win: Any = None
        self._gloss_select: Any = None
        self.rt: Any = None
        self.monitor: Any = None  # Show Monitor window (show_monitor.py)
        self.zlisten: Any = None  # fm_listen.Listener while listening in zoom
        self.scan_mem: Any = None # (path, bins, sweeps): results survive a discarded file
        self.closing = False
        self._keep_win: Any = None
        self.zaudio: Any = None   # sound output, opened on first listen
        self.listen_bar: Any = None
        self.wf_img = None
        self.proc_log = []

        self._fonts()
        self._style()
        self._build()
        self.attach_help(self)
        self.load_settings()
        if not self.rtl_var.get() or not os.path.isfile(self.rtl_var.get()):
            self.rtl_var.set(find_rtl_power())
        self._apply_mode(initial=True)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._tick()
        self._pump()
        self.after(600, self._check_leftovers)
        scans = sorted((f for f in os.listdir(APP_DIR)
                        if f.startswith("scan_") and f.endswith(".csv")), reverse=True)
        self.status("Application started", "normal")
        if scans:
            self.scan_csv = os.path.join(APP_DIR, scans[0])
            self.reanalyze()
            self.status(f"Loaded last scan {scans[0]}", "standby")
        else:
            self.reanalyze()
        if not os.path.isfile(self.rtl_var.get() or ""):
            self.status("rtl_power not found - set the path in Scan Setup", "caution")
        self.status("Close SDR# before scanning - one program per dongle", "standby")

    # ---- theme ----------------------------------------------------------
    def _fonts(self):
        fams = set(tkfont.families(self))
        sans = "Roboto" if "Roboto" in fams else "Segoe UI"
        mono = "Roboto Mono" if "Roboto Mono" in fams else "Consolas"
        self.F: dict[str, Any] = {
            "body": (sans, 10), "bold": (sans, 10, "bold"),
            "small": (sans, 9), "small_b": (sans, 9, "bold"), "tiny": (sans, 8),
            "h": (sans, 11, "bold"), "app": (sans, 14), "domain": (sans, 14, "bold"),
            "mono": (mono, 10), "mono_b": (mono, 10, "bold"), "mono_l": (mono, 16),
        }
        self.SANS, self.MONO = sans, mono

    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        f = self.F
        st.configure(".", background=A["surface"], foreground=A["text"],
                     font=f["body"], bordercolor=A["muted"], lightcolor=A["surface"],
                     darkcolor=A["surface"], troughcolor=A["base"],
                     focuscolor=A["interactive"], selectbackground=A["selected"],
                     selectforeground=A["text"], insertcolor=A["text"])
        # buttons: primary (solid) / secondary (outline) - radius not
        # available in Tk, so square corners
        st.configure("Primary.TButton", background=A["interactive"],
                     foreground=A["inverse"], bordercolor=A["interactive"],
                     lightcolor=A["interactive"], darkcolor=A["interactive"],
                     font=f["bold"], padding=(16, 6), relief="flat")
        st.map("Primary.TButton",
               background=[("disabled", A["muted"]), ("pressed", A["interactive"]),
                           ("active", A["hover"])],
               foreground=[("disabled", A["base"])],
               bordercolor=[("disabled", A["muted"]), ("active", A["hover"])],
               lightcolor=[("disabled", A["muted"]), ("active", A["hover"])],
               darkcolor=[("disabled", A["muted"]), ("active", A["hover"])])
        st.configure("Preset.TButton", background=A["surface"], foreground=A["text2"],
                     bordercolor=A["muted"], lightcolor=A["surface"], darkcolor=A["surface"],
                     font=f["small"], padding=(8, 3), relief="flat")
        st.map("Preset.TButton", background=[("active", A["surface_hover"])],
               foreground=[("active", A["text"])],
               bordercolor=[("active", A["hover"])])
        st.configure("PresetOn.TButton", background=A["normal"], foreground=A["inverse"],
                     bordercolor=A["normal"], lightcolor=A["normal"], darkcolor=A["normal"],
                     font=(f["small"][0], f["small"][1], "bold"), padding=(8, 3),
                     relief="flat")
        st.map("PresetOn.TButton", background=[("active", A["normal"])])
        st.configure("PresetOther.TButton", background=A["surface"], foreground=A["standby"],
                     bordercolor=A["muted"], lightcolor=A["surface"], darkcolor=A["surface"],
                     font=f["small"], padding=(8, 3), relief="flat")
        st.map("PresetOther.TButton", background=[("active", A["surface_hover"])],
               bordercolor=[("active", A["standby"])])
        st.configure("TButton", background=A["surface"], foreground=A["interactive"],
                     bordercolor=A["interactive"], lightcolor=A["surface"],
                     darkcolor=A["surface"], font=f["body"], padding=(12, 5),
                     relief="flat")
        st.map("TButton",
               background=[("active", A["surface_hover"])],
               foreground=[("disabled", A["muted"]), ("active", A["hover"])],
               bordercolor=[("disabled", A["muted"]), ("active", A["hover"])])
        # inputs
        for w in ("TEntry", "TCombobox", "TSpinbox"):
            st.configure(w, fieldbackground=A["input"], foreground=A["text"],
                         background=A["surface"], bordercolor=A["muted"],
                         lightcolor=A["input"], darkcolor=A["input"],
                         arrowcolor=A["interactive"], padding=(6, 4),
                         insertcolor=A["text"])
            st.map(w, bordercolor=[("focus", A["interactive"]), ("hover", A["hover"])],
                   fieldbackground=[("readonly", A["input"]), ("disabled", A["base"])],
                   foreground=[("disabled", A["placeholder"])],
                   selectbackground=[("readonly", A["input"])],
                   selectforeground=[("readonly", A["text"])])
        self.option_add("*TCombobox*Listbox.background", A["surface"])
        self.option_add("*TCombobox*Listbox.foreground", A["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", A["selected"])
        self.option_add("*TCombobox*Listbox.selectForeground", A["text"])
        self.option_add("*TCombobox*Listbox.font", f["body"])
        st.configure("Horizontal.TProgressbar", background=A["interactive"],
                     troughcolor=A["input"], bordercolor=A["muted"],
                     lightcolor=A["interactive"], darkcolor=A["interactive"],
                     thickness=8)
        st.configure("Vertical.TScrollbar", background=A["muted"],
                     troughcolor=A["surface"], bordercolor=A["surface"],
                     arrowcolor=A["interactive"], lightcolor=A["muted"],
                     darkcolor=A["muted"])
        st.configure("TCheckbutton", background=A["surface"], foreground=A["text2"],
                     font=f["small"], indicatorbackground=A["input"],
                     indicatorforeground=A["inverse"], indicatormargin=(2, 2, 6, 2),
                     focuscolor=A["surface"], bordercolor=A["muted"],
                     upperbordercolor=A["muted"], lowerbordercolor=A["muted"])
        st.map("TCheckbutton",
               background=[("active", A["surface"])],
               foreground=[("disabled", A["muted"]), ("active", A["text"])],
               indicatorbackground=[("disabled", A["base"]),
                                    ("selected", A["interactive"]),
                                    ("active", A["input"])],
               indicatorforeground=[("selected", A["inverse"])])
        st.configure("TLabel", background=A["surface"], foreground=A["text2"],
                     font=f["small"])

    # ---- layout ---------------------------------------------------------
    def _build(self):
        F = self.F

        # global status bar
        gsb = tk.Frame(self, bg=A["base_header"], height=60)
        gsb.pack(fill="x")
        gsb.pack_propagate(False)
        left = tk.Frame(gsb, bg=A["base_header"])
        left.pack(side="left", padx=20)
        tk.Label(left, text="RF", bg=A["base_header"], fg=A["text"],
                 font=F["domain"]).pack(side="left")
        tk.Label(left, text="IEM FREQUENCY SCANNER", bg=A["base_header"], fg=A["text"],
                 font=F["app"]).pack(side="left", padx=(6, 6))
        tk.Label(left, text=APP_VERSION, bg=A["base_header"], fg=A["placeholder"],
                 font=F["small"]).pack(side="left", pady=(6, 0))

        clock = tk.Frame(gsb, bg=A["base_header"])
        clock.pack(side="right", padx=20)
        self.clk = {}
        for key, lab in (("doy", "Date"), ("utc", "Time UTC"), ("loc", "Local")):
            box = tk.Frame(clock, bg=A["base_header"])
            box.pack(side="left", padx=2)
            v = tk.Label(box, text="", bg=A["input"], fg=A["text"], font=F["mono_l"],
                         padx=8, highlightthickness=1,
                         highlightbackground=A["muted"])
            v.pack()
            tk.Label(box, text=lab, bg=A["base_header"], fg=A["text2"],
                     font=F["tiny"]).pack()
            self.clk[key] = v

        mon = tk.Frame(gsb, bg=A["base_header"])
        mon.pack(side="right", padx=30)
        self.mon = {}
        for key, lab in (("sdr", "SDR"), ("data", "SCAN DATA"), ("plan", "FREQ PLAN"),
                         ("ovl", "OVERLOAD"), ("other", "COORD")):
            box = tk.Frame(mon, bg=A["base_header"])
            box.pack(side="left", padx=12)
            cv = tk.Canvas(box, width=18, height=18, bg=A["base_header"],
                           highlightthickness=0)
            cv.pack()
            tk.Label(box, text=lab, bg=A["base_header"], fg=A["text"],
                     font=F["tiny"]).pack()
            sub = tk.Label(box, text="", bg=A["base_header"], fg=A["text2"],
                           font=F["tiny"])
            sub.pack()
            self.mon[key] = (cv, sub)

        # main area
        main = tk.PanedWindow(self, orient="horizontal", bg=A["base"], sashwidth=8,
                              bd=0, sashrelief="flat")
        main.pack(fill="both", expand=True, padx=8, pady=8)

        # -- left: scan setup
        setup = Card(main, "Scan Setup", F)
        main.add(setup, minsize=280, width=300, stretch="never")
        b = setup.body
        b.columnconfigure(1, weight=1)
        row = [0]

        def lbl(text):
            tk.Label(b, text=text, bg=A["surface"], fg=A["text2"],
                     font=F["small"]).grid(row=row[0], column=0, columnspan=2,
                                           sticky="w", padx=14, pady=(10, 2))
            row[0] += 1

        lbl("rtl_power executable")
        self.rtl_var = tk.StringVar()
        fr = tk.Frame(b, bg=A["surface"])
        fr.grid(row=row[0], column=0, columnspan=2, sticky="we", padx=14)
        fr.columnconfigure(0, weight=1)
        ttk.Entry(fr, textvariable=self.rtl_var).grid(row=0, column=0, sticky="we")
        ttk.Button(fr, text="Browse", command=self.browse_rtl).grid(row=0, column=1,
                                                                    padx=(6, 0))
        row[0] += 1

        lbl("Tuning band")
        self.mode_var = tk.StringVar(value=list(BANDS)[0])
        mode = ttk.Combobox(b, textvariable=self.mode_var, state="readonly",
                            values=list(BANDS) + [MODE_ANY, MODE_CUSTOM])
        mode.grid(row=row[0], column=0, columnspan=2, sticky="we", padx=14)
        mode.bind("<<ComboboxSelected>>", lambda e: self._apply_mode())
        row[0] += 1
        self.chan_label = tk.Label(b, text="", bg=A["surface"], fg=A["placeholder"],
                                   font=F["tiny"])
        self.chan_label.grid(row=row[0], column=0, columnspan=2, sticky="w", padx=14)
        row[0] += 1

        def pair(l1, d1, l2, d2):
            tk.Label(b, text=l1, bg=A["surface"], fg=A["text2"], font=F["small"]).grid(
                row=row[0], column=0, sticky="w", padx=14, pady=(8, 2))
            tk.Label(b, text=l2, bg=A["surface"], fg=A["text2"], font=F["small"]).grid(
                row=row[0], column=1, sticky="w", padx=14, pady=(8, 2))
            row[0] += 1
            a, c = tk.StringVar(value=d1), tk.StringVar(value=d2)
            for col, var in ((0, a), (1, c)):
                e = ttk.Entry(b, textvariable=var, width=10)
                e.grid(row=row[0], column=col, sticky="we", padx=14)
                e.bind("<Return>", lambda ev: self.reanalyze())
            row[0] += 1
            return a, c

        self.low_var, self.high_var = pair("Low (MHz)", "584",
                                           "High (MHz)", "607")
        self.gain_var, self.dur_var = pair("Gain (dB)", "30",
                                           "Duration (min)", "10")
        self.slot_var, self.space_var = pair("Slot width (kHz)", "200",
                                             "Min spacing (MHz)", "1.0")

        tk.Label(b, text="Number of IEMs", bg=A["surface"], fg=A["text2"],
                 font=F["small"]).grid(row=row[0], column=0, sticky="w", padx=14,
                                       pady=(8, 2))
        row[0] += 1
        self.n_var = tk.StringVar(value="2")
        spin = ttk.Spinbox(b, from_=1, to=15, width=6, textvariable=self.n_var,
                           command=self.reanalyze)
        spin.grid(row=row[0], column=0, sticky="we", padx=14)
        spin.bind("<Return>", lambda e: self.reanalyze())
        spin.bind("<FocusOut>", lambda e: self.reanalyze())
        row[0] += 1

        self.auto_ovl = tk.BooleanVar(value=True)
        self.auto_gain = tk.BooleanVar(value=True)
        ttk.Checkbutton(b, text="Overload check before each scan",
                        variable=self.auto_ovl, command=self._auto_changed).grid(
            row=row[0], column=0, columnspan=2, sticky="w", padx=12, pady=(12, 0))
        row[0] += 1
        self.auto_gain_cb = ttk.Checkbutton(b, text="Auto-lower gain if overloaded",
                                            variable=self.auto_gain,
                                            command=self._auto_changed)
        self.auto_gain_cb.grid(row=row[0], column=0, columnspan=2, sticky="w",
                               padx=(32, 12), pady=(4, 0))
        row[0] += 1
        self.hop_engine = tk.BooleanVar(value=True)
        ttk.Checkbutton(b, text="Scan with tuner cursor (rtl_tcp engine)",
                        variable=self.hop_engine, command=self.save_settings).grid(
            row=row[0], column=0, columnspan=2, sticky="w", padx=12, pady=(4, 0))
        row[0] += 1
        tk.Frame(b, bg=A["muted"], height=1).grid(row=row[0], column=0, columnspan=2,
                                                 sticky="we", padx=14, pady=14)
        row[0] += 1
        self.scan_btn = ttk.Button(b, text="Start Scan", style="Primary.TButton",
                                   command=self.start_scan)
        self.scan_btn.grid(row=row[0], column=0, sticky="we", padx=(14, 4))
        self.stop_btn = ttk.Button(b, text="Stop", command=self.stop_scan,
                                   state="disabled")
        self.stop_btn.grid(row=row[0], column=1, sticky="we", padx=(4, 14))
        row[0] += 1
        self.live_btn = ttk.Button(b, text="Live View", command=self.toggle_live)
        self.live_btn.grid(row=row[0], column=0, sticky="we", padx=(14, 4), pady=(8, 0))
        self.zoom_btn = ttk.Button(b, text="Real-time Zoom", command=self.toggle_zoom)
        self.zoom_btn.grid(row=row[0], column=1, sticky="we", padx=(4, 14), pady=(8, 0))
        row[0] += 1
        self.progress = ttk.Progressbar(b, mode="determinate")
        self.progress.grid(row=row[0], column=0, columnspan=2, sticky="we", padx=14,
                           pady=(10, 2))
        row[0] += 1
        self.prog_lbl = tk.Label(b, text="Idle", bg=A["surface"], fg=A["placeholder"],
                                 font=F["tiny"])
        self.prog_lbl.grid(row=row[0], column=0, columnspan=2, sticky="w", padx=14)
        row[0] += 1
        tools: tuple[tuple[str, Callable[[], Any]], ...] = (
            ("Overload Check", self.overload_check),
            ("Verify Engine", self.verify_engine),
            ("Other Wireless", self.edit_others),
            ("TV Stations", self.edit_tv),
            ("Preset Channels", self.load_channels),
            ("Load Scan CSV", self.load_csv),
            ("Export to WWB", self.export_wwb),
            ("Show Monitor", self.open_monitor),
            ("Identify Signals", partial(self.identify_signals, False)),
            ("Glossary", self.open_glossary))
        for k, (text, cmd) in enumerate(tools):
            btn = ttk.Button(b, text=text, command=cmd)
            col = k % 2
            btn.grid(row=row[0], column=col, sticky="we",
                     padx=(14, 4) if col == 0 else (4, 14), pady=(8, 0))
            if text == "Overload Check":
                self.ovl_btn = btn
            if text == "Verify Engine":
                self.ver_btn = btn
            if text == "Show Monitor":
                self.mon_btn = btn
            if col == 1:
                row[0] += 1

        # -- centre: spectrum + waterfall
        center = tk.PanedWindow(main, orient="vertical", bg=A["base"], sashwidth=8,
                                bd=0, sashrelief="flat")
        main.add(center, minsize=500, stretch="always")
        spec = Card(center, "Spectrum", F, help_cmd=lambda: self.open_glossary("peak"))
        center.add(spec, minsize=250, stretch="always")
        self.legend = tk.Frame(spec.right, bg=A["base_header"])
        self.legend.pack(side="right")
        self.mode_tag = tk.Label(spec.head, text="", bg=A["base_header"],
                                 fg=A["normal"], font=F["small"])
        self.mode_tag.pack(side="left", padx=4)
        self.preset_bar = tk.Frame(spec, bg=A["surface"])
        self._spec_card = spec
        self.canvas = tk.Canvas(spec.body, bg=A["base"], highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=1, pady=1)
        self.canvas.bind("<Configure>", lambda e: self.draw())
        self.canvas.bind("<Motion>", self.on_hover)
        self.canvas.bind("<Double-Button-1>", self.on_dclick)
        self.canvas.bind("<Button-1>", self.on_click)
        self.bind("<Left>", lambda e: self.zoom_step(-0.1))
        self.bind("<Right>", lambda e: self.zoom_step(0.1))
        for d in range(1, 10):
            self.bind(str(d), partial(self._digit_key, d))
        self.canvas.bind("<Leave>", lambda e: self._hide_hover())

        wfc = Card(center, "Waterfall", F,
                   help_cmd=lambda: self.open_glossary("waterfall"))
        center.add(wfc, minsize=150, height=260)
        self.wf_info = tk.Label(wfc.right, text="newest at top · max-hold per row",
                                bg=A["base_header"], fg=A["placeholder"], font=F["tiny"])
        self.wf_info.pack()
        self.wf = tk.Canvas(wfc.body, bg=A["base"], highlightthickness=0)
        self.wf.pack(fill="both", expand=True, padx=1, pady=1)
        self.wf.bind("<Configure>", lambda e: self.draw_waterfall())
        self.wf.bind("<Motion>", self.on_wf_hover)
        self.wf.bind("<Leave>", lambda e: self.wf.delete("hover"))

        # -- right: plan + log
        right = tk.PanedWindow(main, orient="vertical", bg=A["base"], sashwidth=8,
                               bd=0, sashrelief="flat")
        main.add(right, minsize=240, width=340, stretch="never")
        self.main_pane, self.right_pane = main, right
        self._plan_w = 340
        plan = Card(right, "Frequency Plan", F,
                    help_cmd=lambda: self.open_glossary("group"))
        right.add(plan, minsize=300, stretch="always")
        self.out = tk.Text(plan.body, width=1, bg=A["surface"], fg=A["text2"],
                           relief="flat",
                           font=F["mono"], wrap="word", padx=14, pady=10,
                           insertbackground=A["text"], highlightthickness=0,
                           selectbackground=A["selected"], cursor="arrow")
        psb = ttk.Scrollbar(plan.body, orient="vertical", command=self.out.yview)
        self.out.configure(yscrollcommand=psb.set)
        psb.pack(side="right", fill="y")
        self.out.pack(fill="both", expand=True)
        self._text_tags(self.out)

        log = Card(right, "Event Log", F)
        right.add(log, minsize=120, height=220)
        self.log = tk.Text(log.body, bg=A["surface"], fg=A["text2"], relief="flat",
                           font=F["small"], wrap="word", padx=10, pady=6,
                           highlightthickness=0, cursor="arrow", height=8)
        sb = ttk.Scrollbar(log.body, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log.pack(fill="both", expand=True)
        self._text_tags(self.log)
        self.log.tag_configure("time", foreground=A["placeholder"], font=F["mono"])

    def _text_tags(self, t):
        F = self.F
        t.tag_configure("h", foreground=A["text"], font=(self.SANS, 10, "bold"),
                        spacing1=6, spacing3=4)
        t.tag_configure("dim", foreground=A["placeholder"])
        t.tag_configure("val", foreground=A["text"], font=F["mono_b"])
        t.tag_configure("big", foreground=A["text"], font=(self.SANS, 13, "bold"))
        for s in STATUS_RANK:
            t.tag_configure(s, foreground=A[s])

    def _report_error(self, where, e):
        import traceback
        tb = traceback.format_exc()
        print(tb, file=sys.stderr)
        key = (where, type(e).__name__, str(e))
        if getattr(self, "_last_err", None) == key:
            return                      # don't flood the log with repeats
        self._last_err = key
        try:
            self.status(f"Error in {where}: {type(e).__name__}: {e}", "critical")
        except Exception:                # noqa: BLE001
            pass
        try:
            with open(os.path.join(APP_DIR, "iem_scanner_errors.log"), "a",
                      encoding="utf-8") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {where}\n{tb}\n")
        except OSError:
            pass

    def report_callback_exception(self, exc, val, tb):
        """Tk calls this for exceptions in callbacks; log them visibly."""
        try:
            raise val
        except Exception as e:      # noqa: BLE001
            self._report_error("callback", e)

    def _check_leftovers(self):
        def work():
            names = leftover_sdr_processes()
            if names:
                self._ui(ask, names)

        def ask(names):
            counts = collections.Counter(names)
            desc = ", ".join(f"{n} ×{c}" if c > 1 else n for n, c in counts.items())
            self.status(f"Leftover SDR program(s) running: {desc}", "caution")
            if messagebox.askyesno(
                    "Leftover SDR programs",
                    f"These are still running from an earlier session:\n\n{desc}\n\n"
                    "They can hold the V4 or its connection and make scans, Live View "
                    "or Real-time Zoom fail.\n\nEnd them now?"):
                for n in counts:
                    subprocess.run(["taskkill", "/F", "/IM", n], capture_output=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                left = leftover_sdr_processes()
                if left:
                    self.status("Could not end: " + ", ".join(sorted(set(left))) +
                                " - unplug/replug the V4 or reboot", "serious")
                else:
                    self.status("Leftover SDR programs ended", "normal")

        threading.Thread(target=work, daemon=True).start()

    def _ui(self, fn, *args):
        """Thread-safe: run fn(*args) on the Tk main thread."""
        self.uiq.put((fn, args))

    def _pump(self):
        try:
            while True:
                fn, args = self.uiq.get_nowait()
                try:
                    fn(*args)
                except Exception as e:      # noqa: BLE001 - keep the pump alive
                    self._report_error(getattr(fn, "__name__", "update"), e)
        except queue.Empty:
            pass
        self.after(100, self._pump)

    def _sym(self, t, status, index="end", size=12):
        """Embed an Astro status symbol (drawn, not a font glyph) in a Text."""
        cv = tk.Canvas(t, width=size + 4, height=size + 2, bg=t.cget("bg"),
                       highlightthickness=0, bd=0)
        draw_status(cv, (size + 4) / 2, (size + 2) / 2, status, size)
        t.window_create(index, window=cv, align="center", padx=2)
        return cv

    # ---- clock / status --------------------------------------------------
    def _tick(self):
        now = time.gmtime()
        self.clk["doy"].config(text=f"{now.tm_yday:03d}")
        self.clk["utc"].config(text=time.strftime("%H:%M:%S", now))
        self.clk["loc"].config(text=time.strftime("%H:%M:%S"))
        self.after(1000 - int(time.time() * 1000) % 1000 + 5, self._tick)

    def status(self, msg, level="standby"):
        t = time.strftime("%H:%M:%S", time.gmtime())
        self.log.configure(state="normal")
        self.log.insert("1.0", "\n")
        self.log.insert("1.0", "  " + msg)
        self._sym(self.log, level, "1.0")
        self.log.insert("1.0", t + "  ", "time")
        if int(self.log.index("end-1c").split(".")[0]) > 400:   # keep it bounded
            self.log.delete("300.0", "end")
        self.log.configure(state="disabled")

    def set_mon(self, key, status, sub=""):
        cv, lab = self.mon[key]
        cv.delete("all")
        draw_status(cv, 9, 9, status, 14)
        lab.config(text=sub, fg=A[status] if status in ("critical", "serious",
                                                        "caution") else A["text2"])

    def update_monitors(self):
        exe = self.rtl_var.get().strip() if hasattr(self, "rtl_var") else ""
        if self.monitor is not None:
            self.set_mon("sdr", "normal", "Show monitor")
        elif self.live_on:
            self.set_mon("sdr", "normal", "Scanning" if self.live_mode == "scan"
                         else "Live")
        elif self.zoom_on:
            self.set_mon("sdr", "normal", "Real-time")
        elif self.scanning or self.busy_task:
            self.set_mon("sdr", "normal", "Active")
        elif exe and os.path.isfile(exe):
            self.set_mon("sdr", "standby", "Ready")
        else:
            self.set_mon("sdr", "off", "Not found")
        r = self.result
        if not r:
            self.set_mon("data", "off", "None")
        elif r["sweeps"] < 10:
            self.set_mon("data", "caution", f"{r['sweeps']} sweeps")
        else:
            self.set_mon("data", "normal", f"{r['sweeps']} sweeps")
        st, sub = self.plan_status()
        self.set_mon("plan", st, sub)
        if not self.ovl_checked:
            self.set_mon("ovl", "off", "Not run")
        elif self.suspects:
            self.set_mon("ovl", "caution", f"{len(self.suspects)} false")
        else:
            self.set_mon("ovl", "normal", "Clean")
        if not self.others:
            self.set_mon("other", "off", "None listed")
        elif r and r["plan"] and r["plan"]["other_hits"]:
            self.set_mon("other", "serious", "Conflict")
        else:
            self.set_mon("other", "normal", f"{len(self.others)} clear")

    def plan_status(self):
        r = self.result
        if not r:
            return "off", "No data"
        p = r["plan"]
        if not p:
            return "critical", "No fit"
        pins = p.get("pinned", [])                # their own carrier, not a problem
        busy_ch = [f for f in p["freqs"] if r["level"].get(f, (-999,))[0] > r["floor"] + 10
                   and not any(abs(f - q) < 0.002 for q in pins)]
        if busy_ch:
            return "serious", f"{len(busy_ch)} IEM on busy ch"
        if p["short"] or (self.others and p["other_hits"]):
            return "serious", "Conflict" if p["other_hits"] else "Short"
        if p["imd_busy"]:
            return "caution", f"{len(p['imd_busy'])} IMD busy"
        return "normal", "Clear"

    # ---- settings -------------------------------------------------------
    def load_settings(self):
        """Read saved settings. Each item is checked on its own: a damaged or
        hand-edited value falls back to its default instead of stopping the
        app from starting (it would then fail on every launch)."""
        try:
            with open(SETTINGS, encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(s, dict):
            return

        def num(x):
            v = float(x)
            if not math.isfinite(v):
                raise ValueError(x)
            return v

        for key, var in (("rtl", self.rtl_var), ("mode", self.mode_var),
                         ("low", self.low_var), ("high", self.high_var),
                         ("gain", self.gain_var), ("dur", self.dur_var),
                         ("slot", self.slot_var), ("spacing", self.space_var),
                         ("n", self.n_var)):
            v = s.get(key)
            if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                if key in ("rtl", "mode") or self._is_num(v):
                    var.set(str(v))
        others = []
        for o in s.get("others") or [] if isinstance(s.get("others"), list) else []:
            try:
                others.append((round(num(o[0]), 4), str(o[1]) if len(o) > 1 else ""))
            except (TypeError, ValueError, IndexError, KeyError):
                continue
        self.others = others
        labels = []
        for d in s.get("sig_labels") or [] if isinstance(s.get("sig_labels"), list) else []:
            try:
                if isinstance(d, dict) and d.get("role") in self.ROLES:
                    labels.append(dict(d, f=round(num(d["f"]), 4),
                                       label=str(d.get("label", ""))))
            except (TypeError, ValueError, KeyError):
                continue
        self.sig_labels = labels
        ch = s.get("channels")
        chans = []
        if isinstance(ch, list):
            for x in ch:
                try:
                    chans.append(round(num(x), 4))
                except (TypeError, ValueError):
                    continue
        self.channels = sorted(set(chans)) or None
        tl = s.get("tv_loc", "")
        self.tv_loc = tl if isinstance(tl, str) else ""
        try:
            self.tv_km = num(s.get("tv_km", 120))
        except (TypeError, ValueError):
            self.tv_km = 120.0
        tv = {}
        if isinstance(s.get("tv"), dict):
            for k, v in s["tv"].items():
                try:
                    if isinstance(v, list):
                        tv[int(k)] = v
                except (TypeError, ValueError):
                    continue
        self.tv = tv
        self.auto_ovl.set(bool(s.get("auto_ovl", True)))
        self.hop_engine.set(bool(s.get("hop_engine", True)))
        self.auto_gain.set(bool(s.get("auto_gain", True)))
        self.auto_gain_cb.config(state="normal" if self.auto_ovl.get() else "disabled")
        if self.mode_var.get() not in list(BANDS) + [MODE_ANY, MODE_CUSTOM]:
            self.mode_var.set(list(BANDS)[0])

    @staticmethod
    def _is_num(v):
        try:
            return math.isfinite(float(v))
        except (TypeError, ValueError):
            return False

    def save_settings(self):
        s = {"rtl": self.rtl_var.get(), "mode": self.mode_var.get(),
             "low": self.low_var.get(), "high": self.high_var.get(),
             "gain": self.gain_var.get(), "dur": self.dur_var.get(),
             "slot": self.slot_var.get(), "spacing": self.space_var.get(),
             "n": self.n_var.get(), "others": self.others,
             "sig_labels": self.sig_labels,
             "channels": self.channels, "auto_ovl": self.auto_ovl.get(),
             "auto_gain": self.auto_gain.get(), "tv_loc": self.tv_loc,
             "hop_engine": self.hop_engine.get(),
             "tv_km": self.tv_km, "tv": {str(k): v for k, v in self.tv.items()}}
        tmp = SETTINGS + ".tmp"
        try:                            # write then rename: a crash or full
            with open(tmp, "w", encoding="utf-8") as f:     # disk mid-write
                json.dump(s, f, indent=1)                   # can't leave a
            os.replace(tmp, SETTINGS)                       # half file
        except OSError:
            pass

    def on_close(self):
        self.closing = True
        self.cancel = True                  # workers check this between steps

        def kill(pr):
            if pr is not None and pr.poll() is None:
                pr.terminate()
        for step in (self.save_settings,
                     lambda: kill(self.check_proc),     # overload/verify sweep
                     lambda: kill(getattr(self, "verify_tproc", None)),
                     lambda: self.monitor is not None and self.monitor.close(),
                     self._zoom_listen_stop,
                     lambda: self.zaudio is not None and self.zaudio.close(),
                     lambda: self.live_on and self.stop_live(quiet=True),
                     lambda: self.zoom_on and self.stop_zoom(quiet=True),
                     lambda: (self.proc and self.proc.poll() is None
                              and self.proc.terminate())):
            try:
                step()
            except Exception:
                pass
        # Cancel every pending after() timer (clock tick, UI pump, zoom
        # frames, layout fits).  Without this, Thonny's shell keeps the Tcl
        # interpreter alive after the window closes and prints
        # "invalid command name ..._tick" for each orphaned timer.
        try:
            for aid in self.tk.splitlist(self.tk.call("after", "info")):
                self.after_cancel(aid)
        except tk.TclError:
            pass
        self.destroy()

    # ---- params ---------------------------------------------------------
    def n_iem(self):
        try:
            return max(1, min(15, int(self.n_var.get())))
        except ValueError:
            return 2

    def params(self, quiet=False):
        try:
            p = dict(low=float(self.low_var.get()),
                     high=float(self.high_var.get()),
                     gain=float(self.gain_var.get()),
                     dur=float(self.dur_var.get()),
                     slot=float(self.slot_var.get()) / 1000,
                     spacing=float(self.space_var.get()))
            if not all(math.isfinite(v) for v in p.values()):
                raise ValueError("nan/inf")       # float() accepts 'nan', 'inf'
            if p["high"] <= p["low"] or p["slot"] <= 0 or p["dur"] <= 0 or p["spacing"] < 0:
                raise ValueError("range")
            return p
        except ValueError:
            if not quiet:
                messagebox.showerror("Input", "Check the number fields.")
            return None

    def _apply_mode(self, initial=False):
        mode = self.mode_var.get()
        if mode in BANDS:
            lo, hi, table = BANDS[mode]
            self.low_var.set(f"{lo:g}")
            self.high_var.set(f"{hi:g}")
            self.groups = table
            sysi = system_for(mode)
            if table:
                ng, nc = len(table), max(len(c) for c in table.values())
                txt = f"{ng} groups × {nc} channels" if ng > 1 else f"{nc} channels"
            else:          # tunable system without a verified chart: any frequency in band
                txt = f"Any frequency {lo:g}-{hi:g} MHz (25 kHz steps)"
            self.chan_label.config(
                text=txt + (f" · up to {sysi['max_tx']} at once" if sysi["max_tx"] else ""))
        else:
            self.groups = None
            self.chan_label.config(
                text=f"{len(self.channels or [])} preset frequencies"
                if mode == MODE_CUSTOM else "Any frequency within Low/High")
        if self.listen_bar is not None:
            self.listen_bar.set_system(*dev_scale(system_for(mode)))
        if not initial:
            self.status(f"Tuning set to {mode}", "standby")
            self.reanalyze()

    def _auto_changed(self):
        self.auto_gain_cb.config(state="normal" if self.auto_ovl.get() else "disabled")
        self.save_settings()

    # ---- help / glossary ---------------------------------------------------
    def _heading(self, o, text, key):
        """Plan-panel heading with a clickable '?' that opens the glossary."""
        tag = f"help-{key}"
        o.insert("end", "\n")
        o.insert("end", text, "h")
        o.insert("end", "  ?", ("h", "helplink", tag))
        o.insert("end", "\n", "h")
        o.tag_configure("helplink", foreground=A["interactive"])
        o.tag_bind(tag, "<Button-1>", lambda e, k=key: self.open_glossary(k))
        o.tag_bind(tag, "<Enter>", lambda e: o.config(cursor="hand2"))
        o.tag_bind(tag, "<Leave>", lambda e: o.config(cursor="arrow"))

    def attach_help(self, w):
        """Hover tips on setup labels, checkboxes and buttons named in UI_HELP."""
        for ch in w.winfo_children():
            try:
                text = ch.cget("text")
            except tk.TclError:
                text = None
            if isinstance(text, str) and text in UI_HELP:
                Tooltip(ch, GLOSS[UI_HELP[text]][1], self.F["small"])
            self.attach_help(ch)

    def open_glossary(self, key=None):
        win = getattr(self, "_gloss_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            self._gloss_select(key)
            return
        win = self._dialog("Glossary")
        self._gloss_win = win
        F = self.F
        body = tk.Frame(win, bg=A["surface"])
        body.pack(fill="both", expand=True, padx=14, pady=(10, 0))
        left = tk.Frame(body, bg=A["surface"])
        left.pack(side="left", fill="y")
        q = tk.StringVar()
        ttk.Entry(left, textvariable=q, width=26).pack(fill="x")
        lb = tk.Listbox(left, width=28, height=20, bg=A["input"], fg=A["text"],
                        selectbackground=A["selected"], selectforeground=A["text"],
                        highlightthickness=1, highlightbackground=A["muted"],
                        relief="flat", font=F["body"], activestyle="none",
                        exportselection=False)
        lb.pack(fill="y", expand=True, pady=(6, 0))
        txt = tk.Text(body, width=64, height=24, bg=A["surface"], fg=A["text2"],
                      font=F["body"], wrap="word", relief="flat", padx=14, pady=4,
                      highlightthickness=0, cursor="arrow", spacing2=2)
        tsb = ttk.Scrollbar(body, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=tsb.set)
        tsb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        self._text_tags(txt)
        shown: list[Any] = []

        def fill(*_):
            needle = q.get().strip().lower()
            shown[:] = [k for k, t, sh, d in GLOSSARY
                        if not needle or needle in (t + " " + sh + " " + d).lower()]
            lb.delete(0, "end")
            for k in shown:
                lb.insert("end", GLOSS[k][0])
            if shown:
                pick(shown[0])

        def pick(k):
            if k not in shown:
                return
            i = shown.index(k)
            lb.selection_clear(0, "end")
            lb.selection_set(i)
            lb.see(i)
            t, sh, d = GLOSS[k]
            txt.configure(state="normal")
            txt.delete("1.0", "end")
            txt.insert("end", t + "\n", "big")
            txt.insert("end", sh + "\n\n", "val")
            txt.insert("end", d + "\n")
            txt.configure(state="disabled")

        def on_sel(_e):
            sel = lb.curselection()
            if sel:
                pick(shown[sel[0]])

        lb.bind("<<ListboxSelect>>", on_sel)
        q.trace_add("write", fill)
        def select(k):
            q.set("")
            fill()
            if k:
                pick(k)
        self._gloss_select = select
        fill()
        if key:
            pick(key)
        bar = tk.Frame(win, bg=A["surface"])
        bar.pack(fill="x", padx=14, pady=12, before=body)
        bar.pack_configure(side="bottom")
        ttk.Button(bar, text="Close", style="Primary.TButton",
                   command=win.destroy).pack(side="right")
        win.geometry("940x600")
        win.minsize(700, 420)

    # ---- dialogs --------------------------------------------------------
    # ---- identify signals (current channels, own gear, interferers) --------
    ROLES = {"": "Not sure", "iem": "My IEM - in use now", "other": "My other wireless",
             "foreign": "Not mine", "ignore": "Ignore"}

    def pinned(self):
        """Frequencies the user said are IEMs in use now (kept in the plan) -
        only those inside the band being planned; a label made on another
        band stays saved but doesn't count here."""
        p = self.params(quiet=True)
        lo, hi = (p["low"], p["high"]) if p else (-1e9, 1e9)
        return [float(d["f"]) for d in self.sig_labels
                if d.get("role") == "iem" and lo <= float(d["f"]) <= hi]

    def _known(self, mhz, tol=0.1):
        return (any(abs(float(d["f"]) - mhz) < tol for d in self.sig_labels)
                or any(abs(f - mhz) < tol for f, _ in self.others))

    def _snap(self, mhz):
        """Nearest chart channel within 100 kHz (a carrier's strongest bin can
        sit a few bins off its centre), else the 25 kHz grid."""
        if self.groups:
            best = min((f for ch in self.groups.values() for f in ch),
                       key=lambda f: abs(f - mhz), default=None)
            if best is not None and abs(best - mhz) <= 0.1:
                return best
        return round(round(mhz * 40) / 40, 3)

    def _post_scan(self, path):
        """After a scan: ask about new obvious carriers, then keep/discard."""
        if self.closing:
            return
        self.identify_signals(True, on_done=partial(self.offer_keep, path))

    def identify_signals(self, auto=True, on_done=None):
        """List obvious carriers (and, opened by hand, the ones already
        labelled) and let the user say what each one is. 'My IEM - in use now'
        keeps that channel in the plan; 'My other wireless' adds it to Other
        Wireless (avoided, intermod-checked); 'Not mine' labels it on the chart."""
        r = self.result
        p = self.params(quiet=True)
        rows: list[dict[str, Any]] = []
        if r and p:
            susp = self.suspects
            for mhz, h, kind in detect_carriers(r, p["low"], p["high"]):
                if any(abs(mhz - x) < 0.05 for x in susp):
                    continue                       # overload products aren't real
                f = self._snap(mhz)
                if auto and self._known(f):
                    continue
                if not any(abs(f - q["f"]) < 0.05 for q in rows):
                    rows.append({"f": f, "h": h, "kind": kind, "role": "", "label": ""})
        if not auto:
            for d in self.sig_labels:
                if not any(abs(float(d["f"]) - q["f"]) < 0.05 for q in rows):
                    rows.append({"f": float(d["f"]), "h": None, "kind": "", "role": d["role"],
                                 "label": d.get("label", "")})
            for f, lab in self.others:            # Other Wireless in this band
                if (p and p["low"] <= f <= p["high"]
                        and not any(abs(f - q["f"]) < 0.05 for q in rows)):
                    rows.append({"f": f, "h": None, "kind": "", "role": "other",
                                 "label": lab})
            for q in rows:
                hit = [d for d in self.sig_labels if abs(float(d["f"]) - q["f"]) < 0.05]
                if hit:
                    q["role"], q["label"] = hit[0]["role"], hit[0].get("label", "")
        for q in rows:                            # marked as my other wireless
            oth = [lab for f, lab in self.others if abs(f - q["f"]) < 0.05]
            if oth and not q["role"]:
                q["role"], q["label"] = "other", oth[0]
        rows.sort(key=lambda q: q["f"])
        if not rows:
            if not auto:
                messagebox.showinfo("Identify signals", "No obvious carriers in this scan "
                                    "and nothing labelled yet.", parent=self)
            if on_done:
                on_done()
            return
        win = self._dialog("Identify signals")
        F = self.F
        body = tk.Frame(win, bg=A["surface"])
        body.pack(fill="both", expand=True, padx=18, pady=14)
        tk.Label(body, text="These look like steady wireless carriers. Are any of "
                 "them yours? Marking a channel as your IEM in use keeps it in the "
                 "plan, and the app picks the rest around it.", bg=A["surface"],
                 fg=A["text2"], font=F["small"], wraplength=520,
                 justify="left").pack(anchor="w", pady=(0, 10))
        grid = tk.Frame(body, bg=A["surface"])
        grid.pack(anchor="w")
        for col, txt in enumerate(("MHz", "Chart", "Level", "Seen", "What is it?",
                                   "Label")):
            tk.Label(grid, text=txt, bg=A["surface"], fg=A["placeholder"],
                     font=F["tiny"]).grid(row=0, column=col, sticky="w", padx=(0, 10))
        widgets = []
        names = list(self.ROLES.values())
        for i, q in enumerate(rows, 1):
            tk.Label(grid, text=f"{q['f']:.3f}", bg=A["surface"], fg=A["text"],
                     font=F["mono"]).grid(row=i, column=0, sticky="w", padx=(0, 10))
            gc = gc_labels(q["f"], self.groups) if self.groups else ""
            tk.Label(grid, text=(gc.split(",")[0] + (" …" if "," in gc else "")) or "-",
                     bg=A["surface"], fg=A["text2"], font=F["small"]).grid(
                row=i, column=1, sticky="w", padx=(0, 10))
            tk.Label(grid, text=f"+{q['h']:.0f} dB" if q["h"] is not None else "",
                     bg=A["surface"], fg=A["text2"], font=F["small"]).grid(
                row=i, column=2, sticky="w", padx=(0, 10))
            seen = {"comb": "evenly spaced - power supply?",
                    "intermittent": "on and off"}.get(q["kind"], q["kind"])
            tk.Label(grid, text=seen, bg=A["surface"],
                     fg=A["caution"] if q["kind"] == "comb" else A["text2"],
                     font=F["small"]).grid(row=i, column=3, sticky="w", padx=(0, 10))
            rv = tk.StringVar(value=self.ROLES.get(q["role"], names[0]))
            ttk.Combobox(grid, textvariable=rv, values=names, state="readonly",
                         width=20).grid(row=i, column=4, sticky="w", padx=(0, 10), pady=2)
            lv = tk.StringVar(value=q["label"])
            ttk.Entry(grid, textvariable=lv, width=16).grid(row=i, column=5, sticky="w")
            widgets.append((q, rv, lv))
        btns = tk.Frame(body, bg=A["surface"])
        btns.pack(anchor="e", pady=(12, 0))
        back = {v: k for k, v in self.ROLES.items()}

        def finish(save):
            win.destroy()
            if save:
                changed = 0
                for q, rv, lv in widgets:
                    role, lab, f = back.get(rv.get(), ""), lv.get().strip(), q["f"]
                    self.sig_labels = [d for d in self.sig_labels
                                       if abs(float(d["f"]) - f) >= 0.05]
                    if role == "other":
                        keep = [(x, n) for x, n in self.others if abs(x - f) >= 0.05]
                        old = [n for x, n in self.others if abs(x - f) < 0.05]
                        self.others = sorted(keep + [(f, lab or (old[0] if old else "Mine"))])
                        changed += 1
                        continue
                    if q["role"] == "other":      # no longer my other wireless
                        self.others = [(x, n) for x, n in self.others
                                       if abs(x - f) >= 0.05]
                    if role:
                        self.sig_labels.append({"f": f, "role": role, "label": lab or
                                                {"iem": "In use", "foreign": "Not mine",
                                                 "ignore": ""}[role]})
                    changed += bool(role) or q["role"] != ""
                self.sig_labels.sort(key=lambda d: float(d["f"]))
                self.save_settings()
                if changed:
                    n_in = len(self.pinned())
                    if n_in > self.n_iem():
                        self.n_var.set(str(n_in))
                    self.status(f"Signals labelled - {n_in} IEM channel(s) marked in use",
                                "normal")
                    self.reanalyze()
            if on_done:
                on_done()

        ttk.Button(btns, text="Not now", command=partial(finish, False)).pack(
            side="left", padx=(0, 8))
        ttk.Button(btns, text="Save", style="Primary.TButton",
                   command=partial(finish, True)).pack(side="left")
        win.protocol("WM_DELETE_WINDOW", partial(finish, False))
        win.bind("<Escape>", lambda e: finish(False))
        win.resizable(False, False)
        win.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - win.winfo_reqheight()) // 3
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
        win.lift()

    # ---- keep or discard a finished scan ----------------------------------
    def offer_keep(self, path):
        """Ask whether to keep a scan file the app just wrote (Keep is the
        default - Enter, Esc or closing the box keep it). Discarding deletes
        the CSV; the results on screen stay until another scan is loaded."""
        if self.closing or not path or not os.path.exists(path):
            return
        name = os.path.basename(path)
        if not name.startswith("scan_"):
            return                                  # only files this app made
        size = os.path.getsize(path)
        n = (self.result["sweeps"] if path == self.scan_csv and self.result
             else None)
        if size == 0 or (path == self.scan_csv and not self.result and not n):
            try:                                    # nothing in it - just tidy up
                os.remove(path)
                self.status(f"{name} had no sweeps - removed", "standby")
            except OSError:
                pass
            return
        if self._keep_win is not None:
            try:
                self._keep_win.destroy()
            except tk.TclError:
                pass
        win = self._dialog("Keep this scan?")
        self._keep_win = win
        F = self.F
        body = tk.Frame(win, bg=A["surface"])
        body.pack(fill="both", expand=True, padx=18, pady=14)
        sz = f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{size / 1e3:.0f} kB"
        info = f"{name}\n{sz}" + (f"  ·  {n} sweeps" if n else "")
        tk.Label(body, text=info, bg=A["surface"], fg=A["text"], font=F["mono"],
                 justify="left").pack(anchor="w")
        tk.Label(body, text="Keep it to reload, compare or export later. If you discard "
                 "it, the file is deleted; the results stay on screen until you run "
                 "or load another scan.", bg=A["surface"], fg=A["text2"], font=F["small"],
                 wraplength=380, justify="left").pack(anchor="w", pady=(8, 12))
        row = tk.Frame(body, bg=A["surface"])
        row.pack(anchor="e")

        def done(keep):
            self._keep_win = None
            win.destroy()
            if keep:
                self.status(f"Kept {name}", "normal")
                return
            try:
                os.remove(path)
                self.status(f"Discarded {name}", "standby")
            except OSError as e:
                self.status(f"Could not delete {name}: {e}", "caution")
            self.show_results()

        ttk.Button(row, text="Discard", command=lambda: done(False)).pack(side="left",
                                                                         padx=(0, 8))
        keep = ttk.Button(row, text="Keep", style="Primary.TButton",
                          command=lambda: done(True))
        keep.pack(side="left")
        win.bind("<Return>", lambda e: done(True))
        win.bind("<Escape>", lambda e: done(True))
        win.protocol("WM_DELETE_WINDOW", lambda: done(True))
        win.resizable(False, False)
        win.update_idletasks()                      # centre it over the app
        x = self.winfo_rootx() + (self.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - win.winfo_reqheight()) // 3
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
        win.lift()
        keep.focus_force()

    def _dialog(self, title):
        win = tk.Toplevel(self, bg=A["surface"])
        win.title(title)
        win.transient(self)
        head = tk.Frame(win, bg=A["base_header"], height=36)
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(head, text=title, bg=A["base_header"], fg=A["text"],
                 font=self.F["h"]).pack(side="left", padx=12)
        return win

    def browse_rtl(self):
        p = filedialog.askopenfilename(title="Find rtl_power.exe",
                                       filetypes=[("rtl_power", "rtl_power*"),
                                                  ("All", "*.*")])
        if p:
            self.rtl_var.set(p)
            self.save_settings()
            self.status(f"rtl_power set: {p}", "normal")
            self.update_monitors()

    def load_channels(self):
        p = filedialog.askopenfilename(title="Preset channel list (one MHz per line)",
                                       filetypes=[("Text", "*.txt *.csv"), ("All", "*.*")])
        if not p:
            return
        chans = []
        with open(p, encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                tok = line.replace(",", " ").split()
                if tok and not line.startswith("#"):
                    try:
                        v = float(tok[0])
                        if math.isfinite(v) and v > 0:
                            chans.append(round(v, 4))
                    except ValueError:
                        pass
        self.channels = chans or None
        self.mode_var.set(MODE_CUSTOM)
        self._apply_mode()
        self.save_settings()

    def load_csv(self):
        p = filedialog.askopenfilename(title="rtl_power CSV", initialdir=APP_DIR,
                                       filetypes=[("CSV", "*.csv"), ("All", "*.*")])
        if p:
            self.scan_csv = p
            self.suspects = []
            self.ovl_checked = False
            self.reanalyze()
            self.status(f"Loaded {os.path.basename(p)}", "standby")

    def edit_others(self):
        win = self._dialog("Other Wireless")
        F = self.F
        tk.Label(win, bg=A["surface"], fg=A["text2"], font=F["small"], justify="left",
                 text=("Frequencies of other wireless in use (mics, packs, other "
                       "IEMs).\nOne per line: MHz, then an optional label.\n"
                       "    596.400  Pastor lav\n    601.125  Handheld 1\n"
                       f"IEMs stay ≥{OTHER_GUARD*1000:.0f} kHz away; intermod is "
                       "checked against all of them.")).pack(anchor="w", padx=14,
                                                             pady=10)
        txt = tk.Text(win, width=46, height=14, font=F["mono"], bg=A["input"],
                      fg=A["text"], insertbackground=A["text"], relief="flat",
                      highlightthickness=1, highlightbackground=A["muted"],
                      highlightcolor=A["interactive"])
        txt.pack(padx=14, fill="both", expand=True)
        txt.insert("1.0", "\n".join(f"{f:.3f}  {l}".rstrip() for f, l in self.others))

        def save():
            out = []
            for line in txt.get("1.0", "end").splitlines():
                tok = line.replace(",", " ").split(None, 1)
                if not tok or line.lstrip().startswith("#"):
                    continue
                try:
                    v = float(tok[0])
                    if not math.isfinite(v) or v <= 0:
                        raise ValueError(tok[0])
                    out.append((round(v, 4), tok[1].strip() if len(tok) > 1 else ""))
                except ValueError:
                    messagebox.showerror("Other Wireless", f"Not a frequency: {line}",
                                         parent=win)
                    return
            self.others = sorted(out)
            self.save_settings()
            win.destroy()
            self.status(f"Other wireless updated: {len(out)} carrier(s)", "standby")
            self.reanalyze()

        bar = tk.Frame(win, bg=A["surface"])
        bar.pack(fill="x", padx=14, pady=12)
        ttk.Button(bar, text="Save", style="Primary.TButton", command=save).pack(
            side="right")
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side="right", padx=8)

    def edit_tv(self):
        win = self._dialog("TV Stations by Location")
        F = self.F
        tk.Label(win, bg=A["surface"], fg=A["text2"], font=F["small"], justify="left",
                 text=("Look up licensed TV transmitters near you (FCC TV Query) and "
                       "label\nthe TV channels on the chart with their call signs.\n"
                       "Enter a ZIP code, 'City, ST', or 'lat, lon'.")).pack(
            anchor="w", padx=14, pady=(10, 6))
        frm = tk.Frame(win, bg=A["surface"])
        frm.pack(fill="x", padx=14)
        frm.columnconfigure(0, weight=1)
        tk.Label(frm, text="Location", bg=A["surface"], fg=A["text2"],
                 font=F["small"]).grid(row=0, column=0, sticky="w")
        tk.Label(frm, text="Radius (mi)", bg=A["surface"], fg=A["text2"],
                 font=F["small"]).grid(row=0, column=1, sticky="w", padx=(10, 0))
        loc = tk.StringVar(value=self.tv_loc)
        rad = tk.StringVar(value=f"{self.tv_km * 0.621371:.0f}")
        e = ttk.Entry(frm, textvariable=loc, width=34)
        e.grid(row=1, column=0, sticky="we")
        ttk.Entry(frm, textvariable=rad, width=8).grid(row=1, column=1, padx=(10, 0))
        out = tk.Text(win, width=70, height=14, bg=A["input"], fg=A["text2"],
                      font=F["mono"], relief="flat", highlightthickness=1,
                      highlightbackground=A["muted"], padx=8, pady=6)
        out.pack(padx=14, pady=10, fill="both", expand=True)
        self._text_tags(out)
        bar = tk.Frame(win, bg=A["surface"])
        bar.pack(fill="x", padx=14, pady=(0, 12))
        btn = ttk.Button(bar, text="Look Up", style="Primary.TButton")
        btn.pack(side="right")
        clear_btn = ttk.Button(bar, text="Clear Labels")
        clear_btn.pack(side="left")
        page_btn = ttk.Button(bar, text="Open FCC Page")
        page_btn.pack(side="left", padx=(8, 0))
        paste_btn = ttk.Button(bar, text="Paste Results")
        paste_btn.pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="Close", command=win.destroy).pack(side="right", padx=8)

        def show(res, label):
            out.delete("1.0", "end")
            out.insert("end", f"{label}\n", "h")
            try:
                lo_, hi_ = float(self.low_var.get()), float(self.high_var.get())
            except ValueError:
                lo_, hi_ = 470, 608
            for ch, (a, b) in TV_CHANNELS.items():
                if not (b > lo_ - 6 and a < hi_ + 6):
                    continue
                inband = b > lo_ and a < hi_
                sts = res.get(ch) or []
                out.insert("end", f"\nTV {ch}  {a}-{b} MHz" + ("  ← your band" if inband
                                                               else "") + "\n",
                           "val" if inband else "dim")
                if not sts:
                    out.insert("end", "   none listed\n", "dim")
                for st in sts[:6]:
                    lv = "caution" if st["full"] and st["km"] < 160 else "standby"
                    out.insert("end", "   ")
                    out.insert("end", f"{st['call']:<10}", lv)
                    out.insert("end", f"{st['svc']:<4} {st['status']:<4} "
                                      f"{st['city'][:18]:<18} {st['km']*0.621371:4.0f} mi  "
                                      f"{st['erp']:g} kW\n")

        def radius_km():
            try:
                return max(10.0, float(rad.get()) / 0.621371)
            except ValueError:
                return 120.0

        def open_page():
            q = loc.get().strip()
            if not q:
                return
            out.delete("1.0", "end")
            out.insert("end", "Finding location…\n", "dim")

            def work():
                try:
                    lat, lon, label = geocode(q)
                    self._ui(opened, fcc_query_url(lat, lon, 14, 36, radius_km()), label)
                except Exception as ex:      # noqa: BLE001
                    self._ui(failed, ex)
            threading.Thread(target=work, daemon=True).start()

        def opened(url, label):
            webbrowser.open(url)
            out.delete("1.0", "end")
            out.insert("end", f"Opened the FCC query for {label} in your browser.\n\n",
                       "val")
            out.insert("end", "In the browser: Ctrl+A, Ctrl+C\nThen click Paste Results "
                              "here.\n", "dim")

        def paste():
            try:
                text = self.clipboard_get()
            except tk.TclError:
                text = ""
            res = parse_tvq(text)
            if not res:
                out.delete("1.0", "end")
                out.insert("end", "No FCC station lines found on the clipboard.\n"
                                  "Copy the whole FCC results page (Ctrl+A, Ctrl+C) "
                                  "and try again.\n", "critical")
                return
            done(loc.get().strip() or "pasted", radius_km(), 0.0, 0.0,
                 "Pasted FCC results", res, None)

        def failed(ex):
            try:
                out.delete("1.0", "end")
                out.insert("end", f"{ex}\n", "critical")
            except tk.TclError:
                pass

        def clear():
            self.tv = {}
            self.save_settings()
            self.draw()
            self.show_results()
            out.delete("1.0", "end")
            self.status("TV station labels cleared", "standby")

        def lookup():
            q = loc.get().strip()
            if not q:
                return
            try:
                km = max(10.0, float(rad.get()) / 0.621371)
            except ValueError:
                km = 120.0
            btn.config(state="disabled")
            out.delete("1.0", "end")
            out.insert("end", "Looking up…\n", "dim")

            def work():
                try:
                    lat, lon, label = geocode(q)
                    res = fcc_tv_stations(lat, lon, 14, 36, km)
                    self._ui(done, q, km, lat, lon, label, res, None)
                except Exception as ex:      # noqa: BLE001 - show any failure
                    self._ui(done, q, km, 0, 0, "", None, ex)

            threading.Thread(target=work, daemon=True).start()

        def done(q, km, lat, lon, label, res, err):
            try:
                btn.config(state="normal")
            except tk.TclError:
                pass
            if err is not None:
                try:
                    out.delete("1.0", "end")
                    out.insert("end", f"Lookup failed: {err}\n", "critical")
                except tk.TclError:
                    pass
                self.status(f"TV station lookup failed: {str(err).splitlines()[0]}",
                            "critical")
                return
            self.tv_loc, self.tv_km, self.tv = q, km, res
            self.save_settings()
            n = sum(len(v) for v in res.values())
            self.status(f"TV stations loaded for {q}: {n} transmitter(s) on ch 14-36 "
                        f"within {km * 0.621371:.0f} mi", "normal")
            try:
                show(res, f"{label}  ({lat:.3f}, {lon:.3f})" if lat or lon else label)
            except tk.TclError:
                pass
            self.draw()
            self.show_results()

        btn.config(command=lookup)
        clear_btn.config(command=clear)
        page_btn.config(command=open_page)
        paste_btn.config(command=paste)
        e.bind("<Return>", lambda ev: lookup())
        if self.tv:
            show(self.tv, f"{self.tv_loc} (saved)")
        e.focus_set()

    # ---- rtl_power ------------------------------------------------------
    def _rtl_cmd(self, p, out_csv, single=False, gain=None):
        exe = self.rtl_var.get().strip()
        lo, hi = p["low"] - 2, p["high"] + 2
        cmd = [exe, "-f", f"{lo}M:{hi}M:12.5k",
               "-g", str(p["gain"] if gain is None else gain)]
        cmd += ["-i", "2", "-1"] if single else \
               ["-i", "5", "-e", f"{int(p['dur'] * 60)}"]
        return cmd + [out_csv]

    def _check_ready(self):
        exe = self.rtl_var.get().strip()
        if not exe or not os.path.isfile(exe):
            messagebox.showerror("rtl_power not found",
                                 "Point the rtl_power box at rtl_power.exe "
                                 "(x64 folder of the RTL-SDR Blog release).")
            return None
        if self.busy_task:
            return None
        return self.params()

    def _spawn(self, cmd):
        # CREATE_NEW_PROCESS_GROUP makes Windows ignore Ctrl+C for the child:
        # Thonny (or any console host) sending Ctrl+C would otherwise make
        # rtl_tcp print "Signal caught, exiting!" and stop streaming samples.
        flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                 if os.name == "nt" else 0)
        proc = subprocess.Popen(cmd, cwd=os.path.dirname(cmd[0]),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=flags, text=True)
        self.job.add(proc)
        return proc

    def _run_once(self, cmd, timeout=180):
        """Run an rtl_* command to completion from a worker thread. Stop can
        cancel it, and it is killed (not left holding the dongle) on timeout."""
        proc = self._spawn(cmd)
        self.check_proc = proc
        try:
            out, _ = proc.communicate(timeout=timeout)
            return proc.returncode, out
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
            return -1, (out or "") + f"\n(timed out after {timeout} s)"
        finally:
            self.check_proc = None

    def _set_busy(self, busy):
        self.busy_task = busy
        self._refresh_buttons()
        self.update_monitors()

    def _refresh_buttons(self):
        streaming = self.live_on or self.zoom_on
        mon = self.monitor is not None
        st = "disabled" if (self.busy_task or streaming or mon) else "normal"
        self.scan_btn.config(state=st)
        self.ovl_btn.config(state=st)
        if hasattr(self, "ver_btn"):
            self.ver_btn.config(state=st)
        scan_mode = self.live_on and getattr(self, "live_mode", "live") == "scan"
        self.live_btn.config(text="Stop Live" if self.live_on and not scan_mode
                             else "Live View",
                             state="disabled" if self.busy_task else "normal")
        self.zoom_btn.config(text="Exit Zoom" if self.zoom_on else "Real-time Zoom",
                             state="disabled" if self.busy_task else "normal")
        if mon:     # the monitor owns the dongle until its window closes
            self.live_btn.config(state="disabled")
            self.zoom_btn.config(state="disabled")
        if hasattr(self, "mon_btn"):
            self.mon_btn.config(state="disabled" if self.busy_task else "normal")
        self.stop_btn.config(state="normal" if (self.busy_task or streaming)
                             else "disabled")

    # ---- scan (with automatic pre-scan overload check) -----------------
    OVL_CACHE_SECS = 30 * 60

    def _ovl_key(self, p, gain=None):
        return (round(p["gain"] if gain is None else gain, 1), p["low"], p["high"])

    def _cache_ovl(self, p, gain, suspects):
        self.ovl_cache[self._ovl_key(p, gain)] = (time.time(), list(suspects))

    def start_scan(self):
        self.user_stopped = False
        p = self._check_ready()
        if not p:
            return
        self.save_settings()
        self.cancel = False
        if self.auto_ovl.get():
            hit: Any = self.ovl_cache.get(self._ovl_key(p))
            fresh = hit and time.time() - hit[0] < self.OVL_CACHE_SECS
            if fresh and not (hit[1] and self.auto_gain.get()):
                self.suspects, self.ovl_checked = list(hit[1]), True
                self.status(f"Overload result reused for {p['gain']:g} dB "
                            f"({len(hit[1])} false) - same gain and band", "standby")
                self._launch_scan(p)
            else:
                self._preflight(p)
            return
        self.suspects, self.ovl_checked = [], False
        self._launch_scan(p)

    def _preflight(self, p):
        self._set_busy(True)
        self.stop_btn.config(state="normal")
        self.progress["value"] = 0
        auto = self.auto_gain.get()
        self.status("Pre-scan overload check started"
                    + (" (auto gain on)" if auto else ""), "normal")

        def work():
            g, tries = p["gain"], 0
            max_tries = 4 if auto else 1
            while True:
                res, _, results = self._run_check(
                    p, g, f"Pre-scan check  {g:g} dB", tries, max_tries)
                if self.cancel:
                    self._ui(self._task_cancelled, "Pre-scan check")
                    return
                if not res:
                    self._ui(self._check_failed, g, results)
                    return
                susp = [m for m, _, _, s in res[2] if s]
                self._ui(self._cache_ovl, p, g, susp)
                tries += 1
                if not susp or not auto or tries >= max_tries or g <= 5:
                    break
                ng = max(0.0, g - 5)
                self._ui(self.status, f"{len(susp)} false signal(s) at {g:g} dB - "
                                           f"retrying at {ng:g} dB", "caution")
                g = ng
            self._ui(self._preflight_done, p, g, susp)

        threading.Thread(target=work, daemon=True).start()

    def _preflight_done(self, p, g, susp):
        if self.cancel or self.closing:     # Stop landed after the last check
            self._task_cancelled("Pre-scan check")
            return
        self.ovl_checked, self.suspects = True, susp
        if g != p["gain"]:
            self.status(f"Gain lowered from {p['gain']:g} to {g:g} dB to stop overload",
                        "caution")
            self.gain_var.set(f"{g:g}")
            p = dict(p, gain=g)
            self.save_settings()
        if susp:
            self.status(f"{len(susp)} false signal(s) remain at {g:g} dB - marked on the "
                        "chart; treat them as not real", "caution")
        else:
            self.status(f"Pre-scan check clean at {g:g} dB", "normal")
        self._launch_scan(p)

    def _task_cancelled(self, what):
        self._set_busy(False)
        self.stop_btn.config(state="disabled")
        self.prog_lbl.config(text="Idle", fg=A["placeholder"])
        self.progress["value"] = 0
        self.status(f"{what} cancelled", "caution")

    def _check_failed(self, g, results):
        self._set_busy(False)
        self.stop_btn.config(state="disabled")
        self.prog_lbl.config(text="Idle", fg=A["placeholder"])
        code, out = results.get(g, (0, ""))
        self.proc_log = (out or "").splitlines()
        messagebox.showerror("Overload check", self._diagnose(code))
        self.status("Overload check failed - no data from rtl_power", "critical")

    def _launch_scan(self, p):
        # preferred: our own hop engine (real tuner cursor); fall back to rtl_power
        self.busy_task = False
        if self.hop_engine.get():
            if self.start_live(scan_p=p):
                return
            self.status("rtl_tcp/numpy unavailable - scanning with rtl_power "
                        "(no live tuner cursor)", "caution")
        else:
            self.status("Scanning with rtl_power (tuner-cursor engine off)", "standby")
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.scan_csv = unique_path(os.path.join(APP_DIR, f"scan_{stamp}.csv"))
        try:
            self.proc = self._spawn(self._rtl_cmd(p, self.scan_csv))
        except OSError as e:
            self._set_busy(False)
            messagebox.showerror("Could not start rtl_power", str(e))
            self.status(f"rtl_power failed to start: {e}", "critical")
            return
        self.proc_log = []
        threading.Thread(target=self._read_log, args=(self.proc,), daemon=True).start()
        self.scan_start = time.time()
        self.scan_secs = p["dur"] * 60
        self.scanning = True
        self.progress["value"] = 0
        self._set_busy(True)
        self.stop_btn.config(state="normal")
        self.status(f"Scan started: {p['low']:g}-{p['high']:g} MHz, gain {p['gain']:g} dB, "
                    f"{p['dur']:g} min", "normal")
        self.after(2000, self._poll)

    def _read_log(self, proc):
        for line in proc.stdout:
            self.proc_log.append(line.strip())

    def _poll(self):
        if not self.proc:
            return
        elapsed = time.time() - self.scan_start
        self.progress["value"] = min(100, 100 * elapsed / max(self.scan_secs, 1))
        try:
            self.reanalyze()
        except Exception as e:      # noqa: BLE001 - a bad redraw must not wedge
            self._report_error("scan update", e)  # the scan (busy forever)
        if self.proc.poll() is None:
            sweeps = self.result["sweeps"] if self.result else 0
            self.prog_lbl.config(text=f"Scanning  {int(elapsed)} / {int(self.scan_secs)} s"
                                      f"  ·  {sweeps} sweeps", fg=A["normal"])
            self.after(3000, self._poll)
        else:
            self._finish()

    def _diagnose(self, code):
        log = "\n".join(self.proc_log[-8:])
        hint = ""
        if "usb_claim_interface" in log:
            hint = "\n\nThe dongle is busy - close SDR# and try again."
        elif "No supported devices" in log:
            hint = "\n\nDongle not found - check USB and the Zadig driver."
        return f"rtl_power produced no data (exit {code}).{hint}\n\n{log}"

    def _finish(self):
        code = self.proc.returncode if self.proc else 0
        self.proc = None
        self.scanning = False
        self._set_busy(False)
        self.stop_btn.config(state="disabled")
        self.progress["value"] = 100
        self.prog_lbl.config(text="Complete", fg=A["placeholder"])
        self.reanalyze()
        if not self.result and getattr(self, "user_stopped", False):
            self.status("Scan stopped before any sweep completed", "caution")
        elif not self.result:
            messagebox.showerror("No data", self._diagnose(code))
            self.status("Scan failed - no data from rtl_power", "critical")
        else:
            self.status(f"Scan complete: {os.path.basename(self.scan_csv)} "
                        f"({self.result['sweeps']} sweeps)", "normal")
        self.after(300, partial(self._post_scan, self.scan_csv))

    def stop_scan(self):
        self.user_stopped = True
        if self.live_on:
            self.stop_live()
            return
        if self.zoom_on:
            self.stop_zoom()
        self.cancel = True
        cp = self.check_proc
        if cp and cp.poll() is None:
            cp.terminate()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.status("Scan stopped by user", "caution")

    # ---- overload check -------------------------------------------------
    def _run_check(self, p, g_hi, tag, step_i=0, steps=1):
        """Blocking (runs in a worker thread): one sweep at g_hi and one 15 dB
        lower, then compare. Returns (result, g_lo, raw_results)."""
        g_lo = max(0.0, g_hi - 15)
        stamp = f"{time.strftime('%Y%m%d_%H%M%S')}_{step_i}"
        files = [(g_hi, os.path.join(APP_DIR, f"ovl_{stamp}_hi{g_hi:g}.csv")),
                 (g_lo, os.path.join(APP_DIR, f"ovl_{stamp}_lo{g_lo:g}.csv"))]
        results: dict[Any, Any] = {}
        for i, (g, f) in enumerate(files):
            if self.cancel:
                return None, g_lo, results
            self._ui(self.prog_lbl.config,
                       {"text": f"{tag}  ·  sweep {i+1}/2 at {g:g} dB", "fg": A["normal"]})
            try:
                results[g] = self._run_once(self._rtl_cmd(p, f, single=True, gain=g))
            except Exception as e:      # noqa: BLE001 - report anything
                results[g] = (-1, str(e))
            frac = (step_i + (i + 1) / 2) / steps
            self._ui(self.progress.configure, {"value": 100 * frac})
        if self.cancel:
            return None, g_lo, results
        res = overload_compare(files[0][1], files[1][1], p["low"], p["high"],
                               gain_drop=g_hi - g_lo)
        for _, f in files:              # temporary sweep files
            try:
                os.remove(f)
            except OSError:
                pass
        return res, g_lo, results

    def verify_engine(self):
        """Sweep once with rtl_power (reference) and once with the hop engine,
        then overlay them so the user can see whether they agree."""
        p = self._check_ready()
        if not p or not self._need_numpy():
            return
        tcp = self._rtl_tcp_path()
        if not tcp:
            messagebox.showerror("rtl_tcp not found",
                                 "rtl_tcp.exe should be next to rtl_power.exe.")
            return
        self.cancel = False
        self._set_busy(True)
        self.progress["value"] = 0
        self.status(f"Engine verification started (gain {p['gain']:g} dB)", "normal")

        def lbl(t):
            self._ui(self.prog_lbl.config, {"text": t, "fg": A["normal"]})

        def work():
            res: dict[str, Any] = {"err": None}
            stamp = time.strftime("%Y%m%d_%H%M%S")
            ref_csv = os.path.join(APP_DIR, f"verify_{stamp}_rtlpower.csv")
            try:
                lbl("Verify  ·  reference sweep (rtl_power)")
                _, out = self._run_once(self._rtl_cmd(p, ref_csv, single=True))
                if self.cancel:
                    raise OSError("cancelled")
                bins, _ = load_rtl_power(ref_csv)
                if not bins:
                    raise OSError("rtl_power gave no data:\n" + (out or "")[-400:])
                ref = {f: max(v) for f, v in bins.items()}
                self._ui(self.progress.configure, {"value": 40})
                if self.cancel:
                    raise OSError("cancelled")
                lbl("Verify  ·  tuner-cursor sweep (rtl_tcp)")
                lo, hi = p["low"] - 1, p["high"] + 1
                vport = free_port()
                tproc = self._spawn([tcp, "-a", "127.0.0.1", "-p", str(vport),
                                     "-s", str(HopSweeper.RATE),
                                     "-f", str(int(round((lo + 1) * 1e6))),
                                     "-g", f"{p['gain']:g}"])
                self.verify_tproc = tproc
                if self.closing or self.cancel:
                    tproc.terminate()
                    raise OSError("cancelled")
                threading.Thread(target=self._read_log, args=(tproc,), daemon=True).start()
                sw = HopSweeper(self.np, vport, p["gain"])
                test: dict[Any, Any] = {}
                try:
                    sw.connect(tproc)
                    for k in range(2):              # both hop grids
                        for c in sw.centres(lo, hi, k):
                            if self.cancel:
                                raise OSError("cancelled")
                            fr, vl = sw.hop(c)
                            for f, v in zip(fr, vl):
                                if f not in test or v > test[f]:
                                    test[f] = v
                        self._ui(self.progress.configure, {"value": 70 + 15 * k})
                finally:
                    sw.close()
                    if tproc.poll() is None:
                        tproc.terminate()
                res["cmp"] = compare_spectra(ref, test, p["low"], p["high"])
                if not res["cmp"]:
                    raise OSError("not enough overlapping data to compare")
            except Exception as e:      # noqa: BLE001
                res["err"] = str(e)
            try:
                os.remove(ref_csv)
            except OSError:
                pass
            self._ui(self._verify_done, res, p)

        threading.Thread(target=work, daemon=True).start()

    def _verify_done(self, res, _p):
        self._set_busy(False)
        self.progress["value"] = 100
        self.prog_lbl.config(text="Idle", fg=A["placeholder"])
        if res["err"]:
            if res["err"] != "cancelled":
                messagebox.showerror("Verify engine", res["err"])
            self.status(f"Engine verification failed: {res['err'].splitlines()[0]}",
                        "critical" if res["err"] != "cancelled" else "caution")
            return
        c = res["cmp"]
        corr = c["corr"]
        if corr >= 0.8 and not c["only_test"] and len(c["only_ref"]) <= 1:
            lv, verdict = "normal", "Engines agree - the tuner-cursor engine is accurate."
        elif corr >= 0.6:
            lv, verdict = "caution", ("Partial agreement - check the differences below. "
                                      "Intermittent signals can appear in only one sweep.")
        else:
            lv, verdict = "critical", ("Engines disagree - untick 'Scan with tuner cursor' "
                                       "to scan with rtl_power until this is resolved.")
        self.status(f"Engine verification: correlation {corr:.2f}, "
                    f"{len(c['both'])} peaks matched, {len(c['only_ref'])} only rtl_power, "
                    f"{len(c['only_test'])} only tuner engine", lv)
        win = self._dialog("Verify Engine")
        F = self.F
        cv = tk.Canvas(win, width=820, height=300, bg=A["base"], highlightthickness=0)
        cv.pack(padx=14, pady=(10, 4))
        L, T, R, B = 50, 14, 806, 270
        ser = c["series"]
        lo_m, hi_m = ser[0][0], ser[-1][0]
        top = max(10.0, max(max(x, y) for _, x, y in ser) + 3)
        X = lambda m: L + (m - lo_m) / max(1e-6, hi_m - lo_m) * (R - L)
        Y = lambda d: B - (max(-5.0, min(top, d)) + 5) / (top + 5) * (B - T)
        for d in range(0, int(top) + 1, 10):
            cv.create_line(L, Y(d), R, Y(d), fill=self.GRID)
            cv.create_text(L - 6, Y(d), text=f"+{d}", anchor="e", fill=A["placeholder"],
                           font=F["tiny"])
        m = math.ceil(lo_m / 2) * 2
        while m <= hi_m:
            cv.create_text(X(m), B + 12, text=f"{m:g}", fill=A["placeholder"],
                           font=F["tiny"])
            m += 2
        cv.create_text(14, (T + B) / 2, text="dB over floor", angle=90,
                       fill=A["placeholder"], font=F["tiny"])
        cv.create_line(*[v for mm, x, _ in ser for v in (X(mm), Y(x))],
                       fill=A["interactive"], width=2)
        cv.create_line(*[v for mm, _, y in ser for v in (X(mm), Y(y))],
                       fill=A["text"], width=1)
        for q in c["only_ref"]:
            draw_status(cv, X(q), T + 6, "caution", 10)
        for q in c["only_test"]:
            draw_status(cv, X(q), T + 6, "serious", 10)
        cv.create_rectangle(L, T, R, B, outline=A["muted"])
        cv.create_line(R - 230, T + 10, R - 212, T + 10, fill=A["interactive"], width=2)
        cv.create_text(R - 206, T + 10, text="rtl_power (reference)", anchor="w",
                       fill=A["text2"], font=F["tiny"])
        cv.create_line(R - 230, T + 24, R - 212, T + 24, fill=A["text"])
        cv.create_text(R - 206, T + 24, text="tuner-cursor engine", anchor="w",
                       fill=A["text2"], font=F["tiny"])
        t = tk.Text(win, width=100, height=8, bg=A["surface"], fg=A["text2"],
                    font=F["mono"], relief="flat", padx=14, pady=6, highlightthickness=0)
        self._text_tags(t)
        t.pack(fill="x")
        self._sym(t, lv)
        t.insert("end", f" {verdict}\n", lv)
        t.insert("end", f"   Shape correlation {corr:.2f}   (1.00 = identical; levels are "
                        "compared relative to each sweep's own noise floor)\n", "dim")
        t.insert("end", f"   Signals >10 dB found by both: {len(c['both'])}"
                        f"   only rtl_power: {len(c['only_ref'])}"
                        f"   only tuner engine: {len(c['only_test'])}\n")
        if c["only_ref"]:
            t.insert("end", "   only rtl_power: " +
                     ", ".join(f"{q:.2f}" for q in c["only_ref"][:10]) + " MHz\n", "caution")
        if c["only_test"]:
            t.insert("end", "   only tuner engine: " +
                     ", ".join(f"{q:.2f}" for q in c["only_test"][:10]) + " MHz\n", "serious")
        t.configure(state="disabled")
        bar = tk.Frame(win, bg=A["surface"])
        bar.pack(fill="x", padx=14, pady=12)
        ttk.Button(bar, text="Close", style="Primary.TButton",
                   command=win.destroy).pack(side="right")

    def overload_check(self):
        p = self._check_ready()
        if not p:
            return
        self.cancel = False
        g_hi = p["gain"]
        self._set_busy(True)
        self.stop_btn.config(state="normal")
        self.progress["value"] = 0
        self.status(f"Overload check started ({g_hi:g} vs {max(0.0, g_hi - 15):g} dB)",
                    "normal")

        def work():
            res, g_lo, results = self._run_check(p, g_hi, "Overload check")
            if self.cancel:
                self._ui(self._task_cancelled, "Overload check")
                return
            self._ui(self._overload_done, res, g_hi, g_lo, results, p)

        threading.Thread(target=work, daemon=True).start()

    def _overload_done(self, res, g_hi, g_lo, results, p=None):
        self._set_busy(False)
        self.stop_btn.config(state="disabled")
        self.prog_lbl.config(text="Idle", fg=A["placeholder"])
        if not res:
            code, out = results.get(g_hi, (0, ""))
            self.proc_log = (out or "").splitlines()
            messagebox.showerror("Overload check", self._diagnose(code))
            self.status("Overload check failed", "critical")
            return
        fh, fl, sigs = res
        self.ovl_checked = True
        self.suspects = [m for m, _, _, s in sigs if s]
        if p:
            self._cache_ovl(p, g_hi, self.suspects)
        self.draw()
        self.update_monitors()
        lvl = "caution" if self.suspects else "normal"
        self.status(f"Overload check: {len(sigs)} strong signal(s), "
                    f"{len(self.suspects)} false", lvl)

        win = self._dialog("Overload Check")
        t = tk.Text(win, width=62, height=min(30, len(sigs) + 12), bg=A["surface"],
                    fg=A["text2"], font=self.F["mono"], relief="flat", padx=14, pady=10,
                    highlightthickness=0)
        self._text_tags(t)
        t.pack(fill="both", expand=True)
        t.insert("end", f"Gain {g_hi:g} dB vs {g_lo:g} dB   floor {fh:.1f} / {fl:.1f} dB\n",
                 "dim")
        if not sigs:
            t.insert("end", "\n"); self._sym(t, "normal"); t.insert("end", " ")
            t.insert("end", f"No strong signals in range. Gain {g_hi:g} dB is fine.\n")
        else:
            t.insert("end", "\n")
            t.insert("end", f"   {'MHz':>9} {'SNR hi':>7} {'SNR lo':>7}  Verdict\n", "dim")
            for mhz, sh, sl, s in sigs[:20]:
                st = "critical" if s else "normal"
                self._sym(t, st); t.insert("end", " ")
                t.insert("end", f"{mhz:9.3f} {sh:7.1f} {sl:7.1f}  ")
                t.insert("end", "False (overload)\n" if s else "Real\n", st)
            if len(sigs) > 20:
                t.insert("end", f"   … {len(sigs) - 20} more\n", "dim")
            t.insert("end", "\n")
            if self.suspects:
                self._sym(t, "caution"); t.insert("end", " ")
                t.insert("end", f"Lower Gain to about {g_lo + 5:g} dB and rescan. "
                                "False signals are marked with a red triangle on the spectrum.\n")
            else:
                self._sym(t, "normal"); t.insert("end", " ")
                t.insert("end", f"All signals are real. Gain {g_hi:g} dB is OK.\n")
        t.configure(state="disabled")
        bar = tk.Frame(win, bg=A["surface"])
        bar.pack(fill="x", padx=14, pady=12)
        ttk.Button(bar, text="Close", style="Primary.TButton",
                   command=win.destroy).pack(side="right")

    # ---- analysis -------------------------------------------------------
    def reanalyze(self):
        p = self.params(quiet=True)
        if not p:
            return
        if self.live_on:
            with self.live_lock:
                bins = dict(self.live_bins)
                self.sweeps = []
        elif os.path.exists(self.scan_csv):
            bins, self.sweeps = load_rtl_power(self.scan_csv)
            self.scan_mem = (self.scan_csv, bins, self.sweeps)
        elif self.scan_mem and self.scan_mem[0] == self.scan_csv:
            _, bins, self.sweeps = self.scan_mem      # file was discarded
        else:
            bins, self.sweeps = {}, []
        mode = self.mode_var.get()
        chans = (self.channels or []) if mode == MODE_CUSTOM else None
        self.result = analyze(bins, p["low"], p["high"], p["slot"], 0.025,
                              p["spacing"], chans, groups=self.groups,
                              n_iem=self.n_iem(),
                              others=[f for f, _ in self.others],
                              pinned=self.pinned()) if bins else None
        if self.zoom_on:            # the zoom view owns the charts; refresh the
            self.show_results()     # plan and its 1-9 presets (band changed)
            self.show_preset_bar()
            return
        self.draw()
        self.draw_waterfall()
        self.show_results()
        self.update_monitors()

    def export_wwb(self):
        if not self.result:
            messagebox.showinfo("Export", "Run or load a scan first.")
            return
        p = filedialog.asksaveasfilename(defaultextension=".csv",
                                         initialfile="scan_wwb.csv",
                                         filetypes=[("CSV", "*.csv")])
        if not p:
            return
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for fr, pk in zip(self.result["freqs"], self.result["peak"]):
                w.writerow([f"{fr/1e6:.4f}", f"{pk:.1f}"])
        self.status(f"Exported Wireless Workbench scan: {os.path.basename(p)}", "normal")

    # ---- results panel --------------------------------------------------
    def show_results(self):
        o = self.out
        o.configure(state="normal")
        o.delete("1.0", "end")
        r = self.result
        if not r:
            o.insert("end", "No scan data\n", "h")
            o.insert("end", "1  Close SDR#\n2  Check the rtl_power path\n"
                            "3  Choose the tuning band\n4  Start Scan\n\n"
                            "Or load an existing scan CSV.", "dim")
            o.configure(state="disabled")
            return
        st, sub = self.plan_status()
        plan = r["plan"]
        n = self.n_iem()
        self._sym(o, st); o.insert("end", " ")
        o.insert("end", f"{sub}\n", st)
        sysi = system_for(self.mode_var.get())
        one_group = self.groups is not None and len(self.groups) == 1
        if plan and plan["group"] and not one_group:
            o.insert("end", "GROUP ", "dim")
            o.insert("end", f"{plan['group']}", "big")
            note = sysi.get("group_notes", {}).get(plan["group"])
            o.insert("end", f"   {note}\n" if note else "\n", "dim")
            o.insert("end", "Set every transmitter to this group\n", "dim")
        elif plan and plan["group"]:
            o.insert("end", f"{sysi['name']}: set each {sysi['unit']} and its "
                            "receiver to the channel below\n", "dim")
        elif plan and self.mode_var.get() in BANDS and self.groups is None:
            o.insert("end", f"{sysi['name']}: enter these frequencies by hand on each "
                            f"{sysi['unit']} (25 kHz steps); its factory groups aren't "
                            "built in yet\n", "dim")
        if sysi["max_tx"] and n > sysi["max_tx"]:
            self._sym(o, "caution")
            o.insert("end", f" {sysi['name']}: Shure rates up to {sysi['max_tx']} "
                            f"systems at once - {n} is more than that\n", "caution")
        self._heading(o, "Assignments", "group")
        if plan:
            o.insert("end", f"   {'IEM':<4} {'Channel' if one_group else 'Group-Ch':<9} "
                            f"{'MHz':>8}  {'Peak':>6}\n", "dim")
            for i, (f, ch) in enumerate(zip(plan["freqs"], plan["chans"]), 1):
                pk = r["level"].get(f, (float("nan"),))[0]
                inuse = any(abs(f - q) < 0.002 for q in plan.get("pinned", []))
                lv = ("normal" if inuse else "serious" if pk > r["floor"] + 10 else
                      "caution" if f in plan["other_hits"] or pk > r["floor"] + 6
                      else "normal")
                self._sym(o, lv); o.insert("end", " ")
                gc = gc_fmt(self.groups, plan["group"], ch) if plan["group"] else "-"
                o.insert("end", f"{i:<4} {gc:<9} ", "val")
                o.insert("end", f"{f:8.3f}  {pk:6.1f}")
                o.insert("end", "  in use\n" if inuse else "\n", "dim")
            if plan["relaxed"]:
                o.insert("end", "Closer than your spacing setting, but on the maker's "
                                "chart (built to work together)\n", "dim")
            if plan.get("pin_miss"):
                self._sym(o, "caution")
                o.insert("end", " The channels you marked in use aren't all in one group "
                                "of this chart, so they're treated as other wireless "
                                "(avoided) and the plan covers the rest\n", "caution")
            elif plan.get("pinned"):
                o.insert("end", f"{len(plan['pinned'])} kept as marked in use; the rest "
                                "fit around them (Identify Signals to change)\n", "dim")
            if plan.get("busy"):
                self._sym(o, "serious")
                o.insert("end", f" {len(plan['busy'])} of these sit on busy spectrum: this "
                                f"chart has no clean channel left for {n} IEMs here. "
                                "Use fewer, or another band/system\n", "serious")
            if plan["short"]:
                self._sym(o, "serious")
                o.insert("end", f" Only {len(plan['freqs'])} of {n} fit - lower the "
                                "spacing, remove other wireless or widen the range\n",
                         "serious")
        else:
            self._sym(o, "critical")
            most = max((len(c) for c in self.groups.values()), default=0) \
                if self.groups else 0
            if most and n > most:
                o.insert("end", f" This chart has {most} channels per group - "
                                f"{n} IEMs won't fit in one group\n", "critical")
            elif self.mode_var.get() == MODE_CUSTOM and not self.channels:
                o.insert("end", " Your custom preset list is empty - add frequencies "
                                "with Preset Channels, or pick a tuning band\n",
                         "critical")
            else:
                o.insert("end", f" No set of {n} channels fits - lower the spacing\n",
                         "critical")

        if plan and plan["imd"]:
            self._heading(o, "Intermodulation", "imd")
            busy = len(plan["imd_busy"])
            lv = "caution" if busy else "normal"
            self._sym(o, lv); o.insert("end", " ")
            o.insert("end", f"{len(plan['imd'])} products, {busy} on busy spectrum\n")
            if len(plan["imd"]) <= 6:
                o.insert("end", "   " + "  ".join(f"{p:.3f}" for p in plan["imd"]) + "\n",
                         "dim")
        if self.tv:
            try:
                lo_, hi_ = float(self.low_var.get()), float(self.high_var.get())
            except ValueError:
                lo_, hi_ = 0, 0
            chs = [ch for ch, (a, b) in TV_CHANNELS.items() if b > lo_ and a < hi_]
            self._heading(o, "TV Stations", "tv")
            o.insert("end", f"   {self.tv_loc[:34]} · {self.tv_km * 0.621371:.0f} mi\n", "dim")
            for ch in chs:
                sts = self.tv.get(ch) or []
                if not sts:
                    self._sym(o, "normal")
                    o.insert("end", f" {ch:>2}  ", "val")
                    o.insert("end", "no station listed\n", "dim")
                    continue
                for j, st in enumerate(sts[:3]):
                    lv = ("caution" if st["full"] and st["km"] < 160 else "standby")
                    if j == 0:
                        self._sym(o, lv)
                        o.insert("end", f" {ch:>2}  ", "val")
                    else:
                        o.insert("end", "       ")
                    o.insert("end", f"{st['call']:<9}", lv if j == 0 else "")
                    o.insert("end", f" {st['km'] * 0.621371:3.0f} mi "
                                    f"{st['erp']:g} kW {st['svc']}\n", "dim")
        if self.others:
            self._heading(o, "Other Wireless", "other")
            hits = plan["other_hits"] if plan else []
            for f, l in self.others:
                bad = any(abs(f - h) < IMD_GUARD for h in hits)
                lv = "serious" if bad else "standby"
                self._sym(o, lv); o.insert("end", " ")
                o.insert("end", f"{f:8.3f}  ", "val")
                o.insert("end", f"{l}\n")
            if hits:
                self._sym(o, "serious")
                o.insert("end", " Intermod on a carrier: " +
                         ", ".join(f"{p:.3f}" for p in hits[:6]) + "\n", "serious")

        self._heading(o, "Quietest " + ("Channels" if self.groups else "Slots"), "quietest")
        o.insert("end", f"   {'MHz':>8} {'Peak':>6} {'+Flr':>5}  "
                        f"{('Channel' if len(self.groups) == 1 else 'Group-Ch') if self.groups else ''}\n",
                 "dim")
        for _, c, pk, _av in r["slots"]:
            d = pk - r["floor"]
            lv = "normal" if d < 6 else "caution" if d < 10 else "serious"
            self._sym(o, lv); o.insert("end", " ")
            o.insert("end", f"{c:8.3f} {pk:6.1f} {d:+5.1f}  ")
            o.insert("end", f"{gc_labels(c, self.groups)}\n", "dim")
        o.insert("end", f"\nNoise floor {r['floor']:.1f} dB  ·  {r['sweeps']} sweeps\n"
                        f"{os.path.basename(self.scan_csv)}"
                        f"{'' if self.live_on or os.path.exists(self.scan_csv) else '  (discarded)'}\n",
                 "dim")
        if r["sweeps"] < 10:
            self._sym(o, "caution")
            o.insert("end", " Few sweeps - longer scans catch intermittent signals\n",
                     "caution")
        o.configure(state="disabled")
        self.after_idle(self._fit_plan_width)

    def _fit_plan_width(self):
        """Size the Frequency Plan column to its widest line (+ padding)."""
        try:
            fnt = tkfont.Font(font=self.out.cget("font"))
            hfnt = tkfont.Font(font=(self.SANS, 10, "bold"))
            big = tkfont.Font(font=(self.SANS, 13, "bold"))
        except tk.TclError:
            return
        widest = 0
        last = int(self.out.index("end-1c").split(".")[0])
        for ln in range(1, last + 1):
            text = self.out.get(f"{ln}.0", f"{ln}.end")
            tags = self.out.tag_names(f"{ln}.0") + self.out.tag_names(f"{ln}.end-1c")
            f = big if "big" in tags else hfnt if "h" in tags else fnt
            n_sym = len(self.out.dump(f"{ln}.0", f"{ln}.end", window=True))
            widest = max(widest, f.measure(text) + n_sym * 20)
        want = int(widest + 2 * 14 + 24)          # text padding + scrollbar/border slack
        want = max(260, min(560, want))
        try:
            actual = self.right_pane.winfo_width()
        except tk.TclError:
            actual = self._plan_w
        if abs(want - actual) > 6:
            self._plan_w = want
            try:
                self.main_pane.paneconfigure(self.right_pane, width=want)
            except tk.TclError:
                pass

    # ---- spectrum -------------------------------------------------------
    def _layout(self):
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        return w, h, 52, 14, w - 14, h - 28

    def _legend(self):
        for wdg in self.legend.winfo_children():
            wdg.destroy()
        items = [(self.PEAK, "Peak"), (self.AVG, "Average"), (self.GOOD, "IEM"),
                 (self.IMD, "IMD")]
        if self.live_on or self.zoom_on:
            items.insert(0, (A["text"], "Live"))
        if self.others:
            items.append((self.OTHER, "Other"))
        if self.suspects:
            items.append((self.SUSPECT, "False"))
        for col, name in items:
            tk.Frame(self.legend, bg=col, width=14, height=3).pack(side="left",
                                                                   padx=(10, 4))
            lab = tk.Label(self.legend, text=name, bg=A["base_header"], fg=A["text2"],
                           font=self.F["tiny"])
            lab.pack(side="left")
            key = UI_HELP.get(name)
            if key:
                Tooltip(lab, GLOSS[key][1], self.F["small"])

    def draw(self):
        if self.zoom_on:
            self.zoom_static()
            return
        c = self.canvas
        c.delete("all")
        self._legend()
        w, h, L, T, R, B = self._layout()
        if w < 100 or h < 100:
            return
        try:
            low = float(self.low_var.get()) - 1
            high = float(self.high_var.get()) + 1
        except ValueError:
            return
        r = self.result
        pts = [(f / 1e6, pk, av) for f, pk, av in
               zip(r["freqs"], r["peak"], r["avg"]) if low <= f / 1e6 <= high] if r else []
        ymin = min([p[2] for p in pts], default=-60) - 3
        ymax = max([p[1] for p in pts], default=-20) + 3
        if ymax - ymin < 20:
            ymax = ymin + 20
        self._scale = (low, high, ymin, ymax)
        X = lambda mhz: L + (mhz - low) / (high - low) * (R - L)
        Y = lambda db: B - (db - ymin) / (ymax - ymin) * (B - T)
        F = self.F

        for ch, (a, b) in TV_CHANNELS.items():
            if b > low and a < high:
                x0, x1 = X(max(a, low)), X(min(b, high))
                c.create_rectangle(x0, T, x1, B, outline="", tags="bg",
                                   fill=A["base_hover"] if ch % 2 else A["base"])
                sts = self.tv.get(ch) or []
                if sts:
                    top = sts[0]
                    more = f" +{len(sts) - 1}" if len(sts) > 1 else ""
                    c.create_text((x0 + x1) / 2, B - 20, text=f"TV {ch}",
                                  fill=A["muted"], font=F["tiny"])
                    c.create_text((x0 + x1) / 2, B - 9, text=f"{top['call']}{more}",
                                  fill=A["caution"] if top["full"] and top["km"] < 160
                                  else A["placeholder"], font=F["tiny"])
                else:
                    c.create_text((x0 + x1) / 2, B - 9, text=f"TV {ch}",
                                  fill=A["muted"], font=F["tiny"])
        for v in (self.low_var.get(), self.high_var.get()):
            try:
                c.create_line(X(float(v)), T, X(float(v)), B, fill=A["muted"], dash=(2, 4))
            except ValueError:
                pass
        span = ymax - ymin
        stp = 5 if span <= 40 else 10
        db = int(ymin // stp + 1) * stp
        while db < ymax:
            c.create_line(L, Y(db), R, Y(db), fill=self.GRID)
            c.create_text(L - 8, Y(db), text=f"{db}", anchor="e",
                          fill=A["placeholder"], font=F["tiny"])
            db += stp
        c.create_text(14, (T + B) / 2, text="dB", fill=A["placeholder"], font=F["tiny"],
                      angle=90)
        m = int(low // 2 + 1) * 2
        while m < high:
            c.create_line(X(m), B, X(m), B + 4, fill=A["placeholder"])
            c.create_text(X(m), B + 14, text=f"{m}", fill=A["placeholder"],
                          font=F["tiny"])
            m += 2
        c.create_text(R, B + 14, text="MHz", anchor="e", fill=A["placeholder"],
                      font=F["tiny"])
        c.create_rectangle(L, T, R, B, outline=A["muted"])

        if not pts:
            c.create_text((L + R) / 2, (T + B) / 2, text="No scan data",
                          fill=A["placeholder"], font=F["h"])
            return

        stride = max(1, len(pts) // int(R - L))
        sp = pts[::stride]
        if len(sp) > 1:
            c.create_line(*[v for p in sp for v in (X(p[0]), Y(p[2]))],
                          fill=self.AVG, width=1)
            c.create_line(*[v for p in sp for v in (X(p[0]), Y(p[1]))],
                          fill=self.PEAK, width=1)
        if self.live_on:
            self.draw_live_trace()
        c.create_line(L, Y(r["floor"]), R, Y(r["floor"]), fill=self.FLOOR, dash=(4, 4))
        c.create_text(R - 4, Y(r["floor"]) - 7, text=f"floor {r['floor']:.1f}",
                      anchor="e", fill=self.FLOOR, font=F["tiny"])

        if self.groups:
            for chans in self.groups.values():
                for f in chans:
                    if low <= f <= high:
                        c.create_line(X(f), B, X(f), B - 3, fill=A["muted"])
        for f, lab in self.others:
            if low <= f <= high:
                c.create_line(X(f), T, X(f), B, fill=self.OTHER, width=2)
                c.create_text(X(f) - 4, T + 4, text=lab or f"{f:.3f}", anchor="ne",
                              fill=self.OTHER, font=F["tiny"])
        for d in self.sig_labels:            # signals the user said aren't theirs
            f = float(d["f"])
            if d.get("role") == "foreign" and low <= f <= high:
                c.create_line(X(f), T + 20, X(f), B, fill=self.SUSPECT, dash=(2, 3))
                c.create_text(X(f) + 4, T + 20, text=d.get("label") or "Not mine",
                              anchor="nw", fill=self.SUSPECT, font=F["tiny"])
        for f in self.suspects:
            if low <= f <= high:
                draw_status(c, X(f), T + 52, "critical", 12)

        plan = r["plan"]
        if plan:
            if len(plan["imd"]) <= 12:
                for f in plan["imd"]:
                    if low <= f <= high:
                        col = self.IMD_BUSY if f in plan["imd_busy"] else self.IMD
                        c.create_line(X(f), T + 40, X(f), B, fill=col, dash=(3, 3))
            for f in plan["other_hits"]:
                if low <= f <= high:
                    draw_status(c, X(f), T + 36, "serious", 12)
            for i, f in enumerate(plan["freqs"], 1):
                c.create_line(X(f), T, X(f), B, fill=self.GOOD, width=2)
                lab = f"{i}" + (f" · {gc_fmt(self.groups, plan['group'], plan['chans'][i-1])}"
                                if plan["group"] else "")
                if any(abs(f - q) < 0.002 for q in plan.get("pinned", [])):
                    lab += " · in use"
                y = T + 4 + (i - 1) % 3 * 14
                tid = c.create_text(X(f) + 4, y, text=lab, anchor="nw",
                                    fill=A["inverse"], font=F["tiny"])
                x0, y0, x1, y1 = c.bbox(tid)
                c.create_rectangle(x0 - 3, y0 - 1, x1 + 3, y1 + 1, fill=self.GOOD,
                                   outline=self.GOOD)
                c.tag_raise(tid)

    def draw_waterfall(self):
        if self.zoom_on:
            return
        if self.live_on:
            self.draw_live_waterfall()
            return
        c = self.wf
        c.delete("all")
        W0, H0 = c.winfo_width(), c.winfo_height()
        if W0 < 100 or H0 < 40 or not hasattr(self, "_scale"):
            return
        _, _, L, _, R, _ = self._layout()
        low, high, _, _ = self._scale
        top, bot = 8, H0 - 8
        c.create_rectangle(L, top, R, bot, outline=A["muted"], fill=A["input"])
        self.wf_rows = []
        if not self.sweeps or not self.result:
            c.create_text((L + R) / 2, (top + bot) / 2, text="No sweep data",
                          fill=A["placeholder"], font=self.F["small"])
            return
        Wd, Hd = int(R - L) - 1, int(bot - top) - 1
        if Wd < 10 or Hd < 10:
            return
        key = (len(self.sweeps), self.scan_csv, Wd, Hd, low, high,
               round(self.result["floor"], 1))
        if getattr(self, "_wf_key", None) != key:
            self._wf_key = key
            span = max(15.0, min(40.0, max(self.result["peak"]) - self.result["floor"]))
            self._wf = waterfall_matrix(self.sweeps, low, high, Wd, Hd,
                                        self.result["floor"], span)
        rows, self.wf_rows = self._wf
        if not rows:
            return
        lines = ["{" + " ".join(HEAT[v] if v >= 0 else A["input"] for v in row) + "}"
                 for row in rows]
        # stretch rows to fill the panel height
        lines = [lines[min(len(lines) - 1, y * len(lines) // Hd)] for y in range(Hd)]
        img = tk.PhotoImage(width=Wd, height=Hd)
        img.put(" ".join(lines), to=(0, 0))
        self.wf_img = img
        c.create_image(L + 1, top + 1, image=img, anchor="nw")
        self.wf_geom = (top, top + img.height())
        # same IEM / other markers as the spectrum, as short ticks
        r = self.result
        X = lambda mhz: L + (mhz - low) / (high - low) * (R - L)
        if r["plan"]:
            for f in r["plan"]["freqs"]:
                c.create_line(X(f), top, X(f), top + 6, fill=self.GOOD, width=2)
                c.create_line(X(f), bot - 6, X(f), bot, fill=self.GOOD, width=2)
        for f, _ in self.others:
            c.create_line(X(f), top, X(f), top + 6, fill=self.OTHER, width=2)
        for f in self.suspects:
            if low <= f <= high:
                draw_status(c, X(f), top + 8, "critical", 12)
        c.create_text(L - 8, top + 4, text="new", anchor="ne", fill=A["placeholder"],
                      font=self.F["tiny"])
        c.create_text(L - 8, bot - 4, text="old", anchor="se", fill=A["placeholder"],
                      font=self.F["tiny"])

    # ---- live full-band view (rtl_power, ~1 sweep/s) ---------------------
    def toggle_live(self):
        if self.live_on:
            self.stop_live()
        else:
            self.start_live()


    def start_live(self, scan_p=None):
        """Full-band sweep driven by our own hop sequence over rtl_tcp, so the
        sweep cursor shows the tuner's actual frequency. With scan_p it runs as
        a timed scan (Start Scan); otherwise as open-ended Live View."""
        if self.zoom_on:
            self.stop_zoom(quiet=True)
        if scan_p is None:
            p = self._check_ready()
            if not p:
                return False
        else:
            p = scan_p
        if not self._need_numpy():
            return False
        tcp = self._rtl_tcp_path()
        if not tcp:
            if scan_p is None:
                messagebox.showerror("rtl_tcp not found",
                                     "rtl_tcp.exe should be in the same folder as "
                                     "rtl_power.exe (RTL-SDR Blog release, x64 folder).")
            return False
        self.live_mode = "scan" if scan_p is not None else "live"
        self.save_settings()
        lo0, hi0 = p["low"] - 1.0, p["high"] + 1.0
        lport = free_port()
        try:
            proc = self._spawn([tcp, "-a", "127.0.0.1", "-p", str(lport),
                                "-s", str(self.RT_RATE), "-f", str(int(round((lo0 + 1) * 1e6))),
                                "-g", f"{p['gain']:g}"])
        except OSError as e:
            messagebox.showerror("Could not start rtl_tcp", str(e))
            return False
        stamp = time.strftime("%Y%m%d_%H%M%S")
        path = unique_path(os.path.join(APP_DIR, f"scan_{stamp}" +
                           ("_live.csv" if self.live_mode == "live" else ".csv")))
        # one fixed 12.5 kHz grid for the whole session, wide enough for both
        # (alternating) hop grids, so every stored sweep lines up
        g0 = int(round((lo0 - 2 * HopSweeper.HALF) * 1e6 / 12500))
        g1 = int(round((hi0 + 2 * HopSweeper.HALF) * 1e6 / 12500))
        with self.live_lock:
            self.live_bins = {}
            self.live_freqs = [k * 12500 for k in range(g0, g1 + 1)]
            self.live_sweeps.clear()
            self.live_seq = 0
            self.live_last = {}
        self.live_keys = []
        self.live_hop = None          # (centre MHz, sweep no, hop i, n hops, t)
        self.live_hopseq = 0
        self.live_period = None
        self._lw_cache = {}
        self.live_drawn = -1
        self.live_hopdrawn = -1
        self.live_proc = proc
        self.live_ctx = {"alive": True, "sock": None, "err": None, "proc": proc,
                         "port": lport,
                         "lo": lo0, "hi": hi0, "gain": p["gain"], "path": path}
        self.live_on = True
        self.prev_scan = self.scan_csv if self.result else None
        self.scan_csv = path
        self.proc_log = []
        threading.Thread(target=self._read_log, args=(proc,), daemon=True).start()
        threading.Thread(target=self._live_engine, args=(self.live_ctx,),
                         daemon=True).start()
        self._refresh_buttons()
        self.mode_tag.config(text="● LIVE", fg=A["normal"])
        self.wf_info.config(text="connecting to tuner…", fg=A["standby"])
        if self.live_mode == "scan":
            self.scanning = True
            self.busy_task = True
            self.scan_start = time.time()
            self.scan_secs = p["dur"] * 60
            self.progress["value"] = 0
            self._refresh_buttons()
            self.mode_tag.config(text="● SCANNING")
        self.status(f"{'Scan' if self.live_mode == 'scan' else 'Live view'} started: "
                    f"{p['low']:g}-{p['high']:g} MHz, gain {p['gain']:g} "
                    f"dB (recording to {os.path.basename(path)})", "normal")
        self.update_monitors()
        self._live_tick_n = 0
        self.after(100, self._live_tick)
        return True

    def _live_engine(self, ctx):
        """Worker thread: sweep the band hop by hop through rtl_tcp."""
        sw = HopSweeper(self.np, ctx["port"], ctx["gain"])
        ctx["sweeper"] = sw
        fout = None
        try:
            sw.connect(ctx["proc"])
            try:
                fout = open(ctx["path"], "w", encoding="utf-8")  # pylint: disable=consider-using-with
            except OSError:
                fout = None
            sweep = 0
            lo, hi = ctx["lo"], ctx["hi"]
            while ctx["alive"]:
                centres = sw.centres(lo, hi, sweep)
                t_sweep = time.time()
                cur = {}
                tstr = time.strftime("%H:%M:%S")
                for i, c in enumerate(centres):
                    if not ctx["alive"]:
                        break
                    self.live_hop = (c, sweep, i, len(centres), time.time())
                    freqs, vl = sw.hop(c)
                    with self.live_lock:
                        for fr, v in zip(freqs, vl):
                            st = self.live_bins.get(fr)
                            if st is None:
                                st = self.live_bins[fr] = RunStats()
                            st.add(v)
                            cur[fr] = v
                            self.live_last[fr] = v
                        self.live_hopseq += 1
                    if fout:
                        fout.write(f"{time.strftime('%Y-%m-%d')}, {tstr}, {freqs[0]}, "
                                   f"{freqs[-1] + 12500}, 12500, {sw.cap // 2}, "
                                   + ", ".join(f"{v:.2f}" for v in vl) + "\n")
                if not ctx["alive"]:
                    break
                with self.live_lock:
                    self._live_commit(tstr, cur)
                self.live_period = time.time() - t_sweep
                if fout:
                    fout.flush()
                sweep += 1
        except OSError as e:
            if ctx["alive"]:
                ctx["err"] = str(e)
        finally:
            sw.close()
            if fout:
                fout.close()
        if ctx["alive"]:
            self._ui(self._live_ended, ctx)

    def _live_commit(self, tstr, cur):
        """Called with live_lock held: store one finished sweep compactly."""
        if self.live_freqs is None:
            self.live_freqs = sorted(cur)
        last = self.live_last
        arr = array("f", (cur.get(f, last.get(f, -999.0)) for f in self.live_freqs))
        self.live_sweeps.append((tstr, arr))
        self.live_seq += 1

    def _live_ended(self, ctx: dict[str, Any]):
        if getattr(self, "live_ctx", None) is not ctx or not self.live_on:
            return
        err = ctx.get("err") or "stream ended"
        what = "Scan" if getattr(self, "live_mode", "live") == "scan" else "Live view"
        self.stop_live(quiet=True)
        log = "\n".join(self.proc_log[-6:])
        msg = f"{what} stopped: {err}"
        if "usb_claim_interface" in log:
            msg += "\n\nThe dongle is busy - close SDR# and try again."
        messagebox.showerror(what, msg + ("\n\n" + log if log else ""))
        self.status(f"{what} failed: {err}", "critical")

    def stop_live(self, quiet=False, completed=False):
        ctx = getattr(self, "live_ctx", None)
        was_scan = self.live_on and getattr(self, "live_mode", "live") == "scan"
        self.live_on = False
        self.live_proc = None
        if ctx:
            ctx["alive"] = False
            if ctx.get("sweeper"):
                ctx["sweeper"].close()
            if ctx["proc"].poll() is None:
                ctx["proc"].terminate()
        self.mode_tag.config(text="")
        self.wf_info.config(text="newest at top · max-hold per row", fg=A["placeholder"])
        self.canvas.delete("live")
        self.wf.delete("live")
        if was_scan:
            self.scanning = False
            self.busy_task = False
            self.progress["value"] = 100 if completed else self.progress["value"]
            self.prog_lbl.config(text="Complete" if completed else "Stopped",
                                 fg=A["placeholder"])
        self._refresh_buttons()
        self.update_monitors()
        n = self.live_seq
        if was_scan:
            if completed:
                self.status(f"Scan complete: {os.path.basename(self.scan_csv)} "
                            f"({n} sweeps)", "normal")
            elif not quiet:
                self.status(f"Scan stopped by user ({n} sweeps kept)", "caution")
        elif not quiet:
            self.status(f"Live view stopped ({n} sweeps recorded to "
                        f"{os.path.basename(self.scan_csv)})", "standby")
        prev = getattr(self, "prev_scan", None)
        if n == 0 and prev and os.path.exists(prev) and not self.closing:
            # nothing recorded (it never connected): keep showing the last scan
            try:
                if os.path.exists(self.scan_csv) and os.path.getsize(self.scan_csv) == 0:
                    os.remove(self.scan_csv)
            except OSError:
                pass
            self.scan_csv = prev
            self.after(400, self.reanalyze)
            return
        self.after(400, self.reanalyze)
        if not self.closing:
            self.after(700, partial(self._post_scan, self.scan_csv))

    def _live_tick(self):
        if not self.live_on:
            return
        try:
            self._live_tick_body()
        except Exception as e:      # noqa: BLE001 - never let the loop die
            self._report_error("live display", e)
        self.after(50, self._live_tick)

    def _live_tick_body(self):
        if self.live_mode == "scan":
            el = time.time() - self.scan_start
            self.progress["value"] = min(100, 100 * el / max(1, self.scan_secs))
            self.prog_lbl.config(text=f"Scanning  {int(el)} / {int(self.scan_secs)} s  ·  "
                                      f"{self.live_seq} sweeps", fg=A["normal"])
            if el >= self.scan_secs:
                self.stop_live(completed=True)
                return
        seq = self.live_seq
        if seq != self.live_drawn:                  # a sweep finished
            self.live_drawn = seq
            self._live_tick_n += 1
            if self._live_tick_n % 3 == 1 or not self.result:
                self.reanalyze()                    # full redraw incl. trace
            else:
                self.draw_live_waterfall()
        elif self.live_hopseq != self.live_hopdrawn and self.result:
            self.draw_live_trace()                  # a hop finished
        elif not self.result and self.live_bins:
            self.reanalyze()
        hop = self.live_hop
        if hop:
            per = f"{self.live_period:.1f} s" if self.live_period else "…"
            self.mode_tag.config(text="● SCANNING" if self.live_mode == "scan"
                                 else "● LIVE")
            self.wf_info.config(text=f"tuner {hop[0]:.3f} MHz  ·  hop {hop[2] + 1}/{hop[3]}"
                                     f"  ·  sweep {hop[1] + 1}  ·  {per}/sweep",
                                fg=A["standby"])

    def draw_live_trace(self):
        """Latest value of every bin (this sweep behind the tuner, last sweep
        ahead of it) plus the tuner's actual position."""
        c = self.canvas
        c.delete("live")
        self.wf.delete("live")
        if not self.live_on or not hasattr(self, "_scale"):
            return
        self.live_hopdrawn = self.live_hopseq
        with self.live_lock:
            if len(self.live_keys) != len(self.live_last):
                self.live_keys = sorted(self.live_last)
            keys = self.live_keys
            vals = [self.live_last[k] for k in keys]
        hop = self.live_hop
        _, _, L, T, R, B = self._layout()
        low, high, ymin, ymax = self._scale
        X = lambda mhz: L + (mhz - low) / (high - low) * (R - L)
        Y = lambda db: B - (max(ymin, min(ymax, db)) - ymin) / (ymax - ymin) * (B - T)
        # tuner position: current hop window + fading trail of the last hops
        if hop:
            cmhz, _, _, n, _ = hop
            hw = HopSweeper.HALF
            step = 2 * hw
            for j, shade in ((3, "#13222f"), (2, "#152a3b"), (1, "#173349")):
                pc = cmhz - j * step
                if pc + hw > low:
                    c.create_rectangle(max(L, X(pc - hw)), T + 1, min(R, X(pc + hw)), B - 1,
                                       fill=shade, outline="", tags=("live", "liveshade"))
            x0, x1 = max(L, X(cmhz - hw)), min(R, X(cmhz + hw))
            c.create_rectangle(x0, T + 1, x1, B - 1, fill="#1a4560", outline="",
                               tags=("live", "liveshade"))
            cur = ("live", "livecur")
            c.create_line(x1, T, x1, B, fill=A["standby"], width=2, tags=cur)
            c.create_line(x0, T, x0, B, fill="#1f6f8f", width=1, tags=cur)
            c.create_polygon(x1 - 5, T, x1 + 5, T, x1, T + 7, fill=A["standby"],
                             outline=A["standby"], tags=cur)
            c.create_text(min(x1 + 4, R - 4), B - 20, text=f"tuner {cmhz:.3f}",
                          anchor="w" if x1 + 70 < R else "e", fill=A["standby"],
                          font=self.F["tiny"], tags=cur)
            c.tag_lower("liveshade")
            c.tag_lower("bg")
            # waterfall: show where the tuner is on the top edge
            self.wf.create_rectangle(x0, 2, x1, 7, fill=A["standby"], outline="",
                                     tags="live")
        if len(keys) < 2:
            return
        lo_hz, hi_hz = low * 1e6, high * 1e6
        i0 = bisect.bisect_left(keys, lo_hz)
        i1 = bisect.bisect_right(keys, hi_hz)
        n = i1 - i0
        if n < 2:
            return
        per = max(1, n // max(1, int(R - L)))
        pts = []
        for k in range(i0, i1, per):
            pts += [X(keys[k] / 1e6), Y(max(vals[k:min(i1, k + per)]))]
        c.create_line(*pts, fill=A["text"], width=1, tags=("live", "livetrace"))
        c.tag_raise("livecur")
        c.tag_raise("livetrace")
        for tag in ("hover", "hl"):
            c.tag_raise(tag)

    def draw_live_waterfall(self):
        """Scrolling waterfall, one row per live sweep, newest on top."""
        c = self.wf
        c.delete("all")
        W0, H0 = c.winfo_width(), c.winfo_height()
        if W0 < 100 or H0 < 40 or not hasattr(self, "_scale") or not self.result:
            return
        _, _, L, _, R, _ = self._layout()
        low, high, _, _ = self._scale
        top, bot = 8, H0 - 8
        c.create_rectangle(L, top, R, bot, outline=A["muted"], fill=A["input"])
        Wd, Hd = int(R - L) - 1, int(bot - top) - 1
        with self.live_lock:
            sw = list(self.live_sweeps)[-(Hd // 2):]
            freqs = self.live_freqs
            seq = self.live_seq
        if not sw or not freqs or Wd < 10 or Hd < 10:
            return
        floor = self.result["floor"]
        span = max(15.0, min(40.0, max(self.result["peak"]) - floor))
        geo = (Wd, low, high, round(floor), round(span))
        if self._lw_cache.get("geo") != geo:
            edges = [(low + (high - low) * x / Wd) * 1e6 for x in range(Wd + 1)]
            cols = [(bisect.bisect_left(freqs, edges[x]), bisect.bisect_left(freqs, edges[x + 1]))
                    for x in range(Wd)]
            self._lw_cache = {"geo": geo, "cols": cols, "rows": {}}
        cols, rows = self._lw_cache["cols"], self._lw_cache["rows"]
        first = seq - len(sw)
        out, times = [], []
        for k, (tstr, arr) in enumerate(sw):
            key = first + k
            line = rows.get(key)
            if line is None:
                vals = []
                for i, j in cols:
                    seg = arr[i:j]
                    v = max(seg) if len(seg) else -999.0
                    vals.append(HEAT[int(max(0, min(63, (v - floor) / span * 63)))]
                                if v > -900 else A["input"])
                line = rows[key] = "{" + " ".join(vals) + "}"
            out.append(line)
            times.append(tstr)
        for old in [k for k in rows if k < first]:
            del rows[old]
        out.reverse()
        times.reverse()
        out = [ln for ln in out for _ in (0, 1)]          # 2 px per sweep
        times = [t for t in times for _ in (0, 1)]
        img = tk.PhotoImage(width=Wd, height=Hd)
        img.put(" ".join(out), to=(0, 0))
        self.wf_img = img
        c.create_image(L + 1, top + 1, image=img, anchor="nw")
        self.wf_rows = times
        self.wf_geom = (top, top + len(out))
        X = lambda mhz: L + (mhz - low) / (high - low) * (R - L)
        plan = self.result.get("plan")
        if plan:
            for f in plan["freqs"]:
                c.create_line(X(f), top, X(f), top + 6, fill=self.GOOD, width=2)
        for f, _ in self.others:
            c.create_line(X(f), top, X(f), top + 6, fill=self.OTHER, width=2)
        c.create_text(L - 8, top + 4, text="now", anchor="ne", fill=A["placeholder"],
                      font=self.F["tiny"])
        if len(out) > 30:
            c.create_text(L - 8, top + len(out), text=f"-{len(out) // 2} sw", anchor="se",
                          fill=A["placeholder"], font=self.F["tiny"])

    # ---- real-time zoom (rtl_tcp + numpy FFT, ~25 fps) -------------------
    RT_RATE = 2_400_000
    RT_SPAN = 1.7e6          # displayed span (edges of the 2.4 MHz roll off)
    RT_OFF = 0.3             # MHz: tune off-centre so the DC spike misses the view
    RT_NFFT = 2048

    # ---- show monitor (show_monitor.py) ----------------------------------
    def open_monitor(self):
        """Show-day watch on the planned IEM channels and their backups."""
        if self.monitor is not None:
            self.monitor.deiconify()
            self.monitor.lift()
            return
        if self.busy_task:
            return
        plan = self.result.get("plan") if self.result else None
        if not plan:
            messagebox.showinfo("Show Monitor", "Run or load a scan first - the monitor "
                                "watches the IEM channels in the Frequency Plan.")
            return
        if not self._need_numpy():
            return
        if not self._rtl_tcp_path():
            messagebox.showerror("rtl_tcp not found",
                                 "rtl_tcp.exe should be in the same folder as "
                                 "rtl_power.exe (RTL-SDR Blog release, x64 folder).")
            return
        p = self.params()
        if not p:
            return
        try:
            import show_monitor
        except ImportError as e:
            messagebox.showerror("Show Monitor", "show_monitor.py must be in the same "
                                 f"folder as this app.\n\n{e}")
            return
        if self.live_on:
            self.stop_live(quiet=True)
        if self.zoom_on:
            self.stop_zoom(quiet=True)
        deps = type("Deps", (), dict(A=A, draw_status=draw_status, Card=Card,
                                     HopSweeper=HopSweeper, APP_DIR=APP_DIR,
                                     system_for=staticmethod(system_for)))
        targets = show_monitor.build_targets(plan, self.groups, self.result, fmt=gc_fmt)
        self.monitor = show_monitor.ShowMonitor(self, targets, p["gain"], deps)
        self._refresh_buttons()
        self.update_monitors()

    def monitor_spawn(self, gain, center_mhz):
        """Start an rtl_tcp for the monitor; returns (proc, port)."""
        port = free_port()
        proc = self._spawn([self._rtl_tcp_path(), "-a", "127.0.0.1", "-p", str(port),
                            "-s", str(self.RT_RATE),
                            "-f", str(int(round(center_mhz * 1e6))), "-g", f"{gain:g}"])
        self.proc_log = []
        threading.Thread(target=self._read_log, args=(proc,), daemon=True).start()
        return proc, port

    def monitor_closed(self):
        self.monitor = None
        self._refresh_buttons()
        self.update_monitors()
        self.status("Show monitor closed", "standby")

    # ---- listening in Real-time Zoom (fm_listen.py) -------------------------
    def _listen_bar(self):
        if self.listen_bar is None:
            try:
                import fm_listen
            except ImportError:
                return None
            self.listen_bar = fm_listen.ListenPanel(
                self._spec_card, A, self.F, self.toggle_zoom_listen,
                lambda o: self.zlisten and self.zlisten.set_options(o),
                hint="Hear the channel at the centre of the view\n"
                     "(click a carrier or press 1-9 to move)", stacked=True)
            self.attach_help(self.listen_bar)
            self.listen_bar.set_system(*dev_scale(system_for(self.mode_var.get())))
        return self.listen_bar

    def toggle_zoom_listen(self):
        if self.zlisten:
            self._zoom_listen_stop()
            self.status("Stopped listening", "standby")
            return
        rt = self.rt
        sw = rt.get("sw") if rt else None
        if not rt or not sw or not sw.sock or "valid_from" not in rt:
            self.status("Wait for the zoom view to connect, then press Listen", "caution")
            return
        import fm_listen
        self.listen_bar.set_system(*dev_scale(system_for(self.mode_var.get())))
        if self.zaudio is None:
            self.zaudio = fm_listen.open_audio(self)
            if not self.zaudio.ok:
                self.status(f"No sound output ({self.zaudio.why}) - meters only",
                            "caution")
        c = rt["center"]
        self.zlisten = fm_listen.Listener(self.np, sw, (c + self.RT_OFF) * 1e6, c * 1e6,
                                          rt["valid_from"], self.zaudio,
                                          self.listen_bar.options())
        self.listen_bar.set_listening(True, f"{c:.3f} MHz (view centre)")
        self.status(f"Listening to {c:.3f} MHz - click another carrier or press 1-9 "
                    "to move", "normal")
        self.zoom_static()

    def _zoom_listen_stop(self):
        lis, self.zlisten = self.zlisten, None
        if lis:
            lis.stop()
            if self.listen_bar is not None:
                self.listen_bar.set_listening(
                    False, "Hear the channel at the centre of the view\n"
                           "(click a carrier or press 1-9 to move)")
            if self.rt:
                self.zoom_static()

    def _need_numpy(self):
        if self.np is not None:
            return True
        try:
            import numpy
            self.np = numpy
            return True
        except ImportError:
            pass
        if not messagebox.askyesno(
                "numpy needed",
                "Real-time zoom needs the numpy package.\n\nInstall it now with "
                f"pip?\n\n{sys.executable} -m pip install numpy"):
            return False
        self.status("Installing numpy…", "standby")
        self.update_idletasks()
        try:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "numpy"],
                               capture_output=True, text=True, timeout=600,
                               creationflags=subprocess.CREATE_NO_WINDOW
                               if os.name == "nt" else 0)
        except Exception as e:      # noqa: BLE001
            messagebox.showerror("numpy", str(e))
            return False
        if r.returncode != 0:
            messagebox.showerror("numpy", "pip install failed:\n\n" + r.stdout[-1500:]
                                 + r.stderr[-1500:])
            self.status("numpy install failed", "critical")
            return False
        try:
            import numpy
            self.np = numpy
            self.status("numpy installed", "normal")
            return True
        except ImportError:
            messagebox.showinfo("numpy", "numpy installed - restart the app.")
            return False

    def _rtl_tcp_path(self):
        exe = self.rtl_var.get().strip()
        d = os.path.dirname(exe)
        for name in ("rtl_tcp.exe", "rtl_tcp"):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
        return shutil.which("rtl_tcp") or ""

    def toggle_zoom(self):
        if self.zoom_on:
            self.stop_zoom()
            return
        r = self.result
        if r and r.get("plan"):
            center = r["plan"]["freqs"][0]
        else:
            try:
                center = (float(self.low_var.get()) + float(self.high_var.get())) / 2
            except ValueError:
                center = 595.0
        self.start_zoom(center)

    def on_dclick(self, e):
        if self.zoom_on or not hasattr(self, "_scale"):
            return
        _, _, L, T, R, B = self._layout()
        if not (L <= e.x <= R and T <= e.y <= B):
            return
        low, high, _, _ = self._scale
        self.start_zoom(low + (e.x - L) / (R - L) * (high - low))

    def on_click(self, e):
        if not self.zoom_on or not self.rt:
            return
        _, _, L, T, R, B = self._layout()
        if not (L <= e.x <= R and T <= e.y <= B):
            return
        lo = self.rt["center"] - self.RT_SPAN / 2e6
        self.zoom_retune(lo + (e.x - L) / (R - L) * self.RT_SPAN / 1e6)

    def _typing(self):
        return isinstance(self.focus_get(), (ttk.Entry, ttk.Spinbox, ttk.Combobox,
                                             tk.Entry, tk.Text))

    def zoom_step(self, d):
        if self.zoom_on and self.rt and not self._typing():
            self.zoom_retune(self.rt["center"] + d)

    def start_zoom(self, center, _retry=False):
        if self.busy_task:
            return
        if not self._need_numpy():
            return
        tcp = self._rtl_tcp_path()
        if not tcp:
            messagebox.showerror("rtl_tcp not found",
                                 "rtl_tcp.exe should be in the same folder as "
                                 "rtl_power.exe (RTL-SDR Blog release, x64 folder).")
            return
        if self.live_on:
            self.stop_live(quiet=True)
            self.reanalyze()
        p = self.params()
        if not p:
            return
        center = round(center, 3)
        zport = free_port()
        try:
            proc = self._spawn([tcp, "-a", "127.0.0.1", "-p", str(zport),
                                "-s", str(self.RT_RATE),
                                "-f", str(int(round((center + self.RT_OFF) * 1e6))),
                                "-g", f"{p['gain']:g}"])
        except OSError as e:
            messagebox.showerror("Could not start rtl_tcp", str(e))
            return
        np = self.np
        self.rt = {"proc": proc, "sock": None, "center": center, "gain": p["gain"],
                   "port": zport, "retried": _retry,
                   "lock": threading.Lock(),
                   "avg": None, "peak": None, "frames": 0, "t0": time.time(),
                   "fps": 0.0, "ylo": None, "yhi": None, "img": None, "img2": None,
                   "win": np.hanning(self.RT_NFFT).astype(np.float32), "alive": True,
                   "err": None}
        self.proc_log = []
        threading.Thread(target=self._read_log, args=(proc,), daemon=True).start()
        threading.Thread(target=self._rt_reader, args=(self.rt,), daemon=True).start()
        self.zoom_on = True
        self._refresh_buttons()
        self.mode_tag.config(text=f"● REAL-TIME {center:.3f} ±0.85 MHz", fg=A["normal"])
        self.status(f"Real-time zoom at {center:.3f} MHz (presets above the chart, keys "
                    "1-9 = IEM 1-9, click to retune, ←/→ step 100 kHz)", "normal")
        self.update_monitors()
        self.show_preset_bar()
        self.zoom_static()
        self.after(40, self._rt_frame)

    def _rt_reader(self, rt):
        """Connect through the same HopSweeper code Live View uses."""
        sw = HopSweeper(self.np, rt["port"], rt["gain"])
        rt["sw"] = sw
        try:
            sw.connect(rt["proc"])
            rt["valid_from"] = sw.tune(rt["center"] + self.RT_OFF)
            rt["t_conn"] = time.time()
        except OSError as e:
            if rt["alive"]:
                rt["err"] = str(e)
                self._ui(self._rt_failed, rt)

    def _rt_failed(self, rt):
        if self.rt is not rt or not self.zoom_on:
            return
        err = rt.get("err") or "stream ended"
        if not rt.get("retried") and ("0 bytes" in err or "no samples" in err):
            center = rt["center"]
            self.status(f"Real-time zoom got no samples ({err}) - restarting rtl_tcp once",
                        "caution")
            self.stop_zoom(quiet=True)
            self.after(800, lambda: self.start_zoom(center, _retry=True))
            return
        self.stop_zoom(quiet=True)
        msg = f"Real-time zoom stopped: {err}"
        log = "\n".join(self.proc_log[-6:])
        if "usb_claim_interface" in log:
            msg += "\n\nThe dongle is busy - close SDR# and try again."
        elif any(k in err for k in ("timed out", "no data", "no samples", "no header",
                                    "stopped sending")):
            msg += ("\n\nrtl_tcp opened the dongle but sent no samples. Usually another "
                    "copy of rtl_tcp / rtl_power is still holding it - restart the app "
                    "and let it end leftovers, or unplug and replug the V4.")
        messagebox.showerror("Real-time zoom", msg + ("\n\n" + log if log else ""))
        self.status(f"Real-time zoom failed: {err}", "critical")

    # ---- real-time presets ------------------------------------------------
    def _zoom_presets(self):
        """[(label, MHz, kind)] for the preset bar: planned IEMs, then others."""
        out = []
        plan = self.result.get("plan") if self.result else None
        if plan:
            for i, f in enumerate(plan["freqs"], 1):
                gc = (gc_fmt(self.groups, plan["group"], plan["chans"][i - 1]) + "  "
                      if plan["group"] else "")
                out.append((f"IEM {i}  {gc}{f:.3f}", f, "iem"))
        for f, lab in self.others:
            out.append((f"{lab or 'Other'}  {f:.3f}", f, "other"))
        return out

    def show_preset_bar(self):
        bar = self.preset_bar
        for w in bar.winfo_children():
            w.destroy()
        if not self.zoom_on:
            bar.pack_forget()
            if self.listen_bar is not None:
                self.listen_bar.pack_forget()
            return
        if not bar.winfo_ismapped():
            bar.pack(fill="x", before=self._spec_card.body)
        lb = self._listen_bar()
        if lb is not None and not lb.winfo_ismapped():
            lb.pack(fill="x", before=self._spec_card.body)
        cen = self.rt["center"] if self.rt else None
        F = self.F
        left = tk.Frame(bar, bg=A["surface"])
        left.pack(side="left", fill="x", expand=True, padx=(12, 8), pady=3)
        presets = self._zoom_presets()
        tk.Label(left, text="Jump to\n(keys 1-9)", bg=A["surface"], fg=A["placeholder"],
                 font=F["tiny"], justify="left").grid(row=0, column=0, rowspan=4,
                                                      sticky="nw", padx=(0, 8), pady=3)
        width = max(400, self.canvas.winfo_width())
        per_row = max(2, (width - 110) // 150)
        items: list[tk.Widget] = []
        n_iem = 0
        for lab, f, kind in presets:
            on = cen is not None and abs(cen - f) < 0.0063
            style = ("PresetOn.TButton" if on else
                     "PresetOther.TButton" if kind == "other" else "Preset.TButton")
            if kind == "iem":
                n_iem += 1
                plan = self.result["plan"]
                gc = (gc_fmt(self.groups, plan["group"], plan["chans"][n_iem - 1]) + "  "
                      if plan["group"] else "")
                text = f"{n_iem} · {gc}{f:.3f}"
            else:
                text = lab if len(lab) <= 22 else lab[:21] + "…"
            items.append(ttk.Button(left, text=text, style=style,
                                    command=partial(self.zoom_retune, f)))
        if not presets:
            items.append(tk.Label(left, text="no IEM plan yet - run or load a scan",
                                  bg=A["surface"], fg=A["placeholder"], font=F["tiny"]))
        if self.groups:                         # any Group-Channel on the band
            vals = [f"{gc_fmt(self.groups, g, c)}  {f:.3f}"
                    for g, chans in sorted(self.groups.items())
                    for c, f in enumerate(chans, 1)]
            # show the channel we're tuned to (keep the user's own pick if it
            # matches; several Group-Ch entries can share one frequency)
            cur = "Any channel…" if len(self.groups) == 1 else "Any Group-Ch…"
            if cen is not None:
                prev = getattr(self, "_gc_sel", None)
                if prev and abs(float(prev.split()[-1]) - cen) < 0.0063:
                    cur = prev
                else:
                    match = [v for v in vals if abs(float(v.split()[-1]) - cen) < 0.0063]
                    if match:
                        cur = match[0]
            self._gc_var = tk.StringVar(value=cur)
            cb = ttk.Combobox(left, textvariable=self._gc_var, values=vals, width=17,
                              state="readonly")

            def picked(_e):
                self._gc_sel = self._gc_var.get()
                self.zoom_retune(float(self._gc_sel.split()[-1]))
            cb.bind("<<ComboboxSelected>>", picked)
            items.append(cb)
        for k, w in enumerate(items):
            w.grid(row=k // per_row, column=1 + k % per_row, sticky="we", padx=2, pady=2)

    def _digit_key(self, d, _e=None):
        self.zoom_preset_key(d)

    def zoom_preset_key(self, d):
        if not self.zoom_on or self._typing():
            return
        iems = [p for p in self._zoom_presets() if p[2] == "iem"]
        if d <= len(iems):
            self.zoom_retune(iems[d - 1][1])

    def zoom_retune(self, center):
        rt = self.rt
        if not rt:
            return
        try:
            lo, hi = float(self.low_var.get()) - 3, float(self.high_var.get()) + 3
            center = max(lo, min(hi, center))
        except ValueError:
            pass
        center = round(center / 0.0125) * 0.0125
        rt["center"] = center
        rt["peak"] = None
        rt["avg_lin"] = None
        rt["avg"] = None
        rt.pop("db", None)        # old centre's levels - the next frame refills these
        rt.pop("f", None)
        sw = rt.get("sw")
        if sw and sw.sock:
            try:
                rt["valid_from"] = sw.tune(center + self.RT_OFF)
            except OSError:
                pass
            if self.zlisten:
                self.zlisten.retune((center + self.RT_OFF) * 1e6, center * 1e6,
                                    rt["valid_from"])
                self.listen_bar.set_listening(True, f"{center:.3f} MHz (view centre)")
        self.mode_tag.config(text=f"● REAL-TIME {center:.3f} ±0.85 MHz")
        self.zoom_static()
        self.show_preset_bar()

    def stop_zoom(self, quiet=False):
        self._zoom_listen_stop()
        rt = self.rt
        self.zoom_on = False
        self.rt = None
        if rt:
            rt["alive"] = False
            if rt.get("sw"):
                rt["sw"].close()
            if rt["proc"].poll() is None:
                rt["proc"].terminate()
        self.mode_tag.config(text="")
        self.show_preset_bar()
        self._refresh_buttons()
        if not quiet:
            self.status("Real-time zoom closed", "standby")
        self.canvas.delete("all")
        self.reanalyze()

    def _rt_spectrum(self, rt):
        """FFT the newest IQ -> (freqs MHz, dB) cropped to the display span."""
        np = self.np
        sw = rt.get("sw")
        if not sw or "valid_from" not in rt:
            return None
        try:
            raw = sw.latest(self.RT_NFFT * 2 * 8, rt["valid_from"])
        except OSError as e:
            if rt["alive"] and not rt.get("err"):
                rt["err"] = str(e)
                self._ui(self._rt_failed, rt)
            return None
        if raw is None or raw == rt.get("last_raw"):
            # watchdog: only complain if the byte count itself stops growing
            now = time.time()
            if sw.total != rt.get("wd_total"):
                rt["wd_total"], rt["wd_t"] = sw.total, now
            elif now - rt.get("wd_t", now) > 5 and not rt.get("err"):
                rt["err"] = (f"rtl_tcp stopped sending samples "
                             f"({sw.total} bytes received so far)")
                self._ui(self._rt_failed, rt)
            return None
        rt["last_raw"] = raw
        iq = np.frombuffer(raw, dtype=np.uint8).astype(np.float32)
        iq = (iq - 127.4) / 128.0
        c = (iq[0::2] + 1j * iq[1::2]).reshape(-1, self.RT_NFFT)
        spec = np.fft.fftshift(np.fft.fft(c * rt["win"], axis=1), axes=1)
        pw = (np.abs(spec) ** 2).mean(axis=0)
        db = 10 * np.log10(pw / (self.RT_NFFT ** 2) + 1e-12)
        mid = self.RT_NFFT // 2                     # DC spike: interpolate it out
        db[mid - 2:mid + 3] = (db[mid - 4] + db[mid + 4]) / 2
        bw = self.RT_RATE / self.RT_NFFT
        f = rt["center"] + self.RT_OFF + (np.arange(self.RT_NFFT) - mid) * bw / 1e6
        keep = np.abs(f - rt["center"]) <= self.RT_SPAN / 2e6
        return f[keep], db[keep]

    def _rt_frame(self):
        rt = self.rt
        if not self.zoom_on or not rt:
            return
        res = self._rt_spectrum(rt)
        if res is not None:
            np = self.np
            f, db = res
            lin = 10 ** (db / 10)
            al = rt.get("avg_lin")
            # exponential average of power (~1 s at 20 fps), shown in dB
            rt["avg_lin"] = lin if al is None or len(al) != len(lin) else al * 0.95 + lin * 0.05
            rt["avg"] = 10 * np.log10(rt["avg_lin"])
            rt["peak"] = db.copy() if rt["peak"] is None or len(rt["peak"]) != len(db) \
                else np.maximum(rt["peak"] - 0.02, db)       # slow decay
            lo_, hi_ = float(np.percentile(rt["avg"], 10)), float(db.max())
            rt["ylo"] = lo_ if rt["ylo"] is None else rt["ylo"] * 0.97 + lo_ * 0.03
            rt["yhi"] = hi_ if rt["yhi"] is None else max(hi_, rt["yhi"] * 0.99 + hi_ * 0.01)
            rt["f"], rt["db"] = f, db
            rt["frames"] += 1
            if self.zlisten and rt["frames"] % 3 == 0:
                if self.zlisten.err:
                    self._zoom_listen_stop()
                else:
                    self.listen_bar.show(self.zlisten.meters)
            now = time.time()
            if now - rt["t0"] >= 1:
                rt["fps"] = rt["frames"] / (now - rt["t0"])
                rt["frames"], rt["t0"] = 0, now
            self._rt_draw(rt)
        self.after(40, self._rt_frame)

    def _zoom_geom(self):
        _, _, L, T, R, B = self._layout()
        rt = self.rt
        lo = rt["center"] - self.RT_SPAN / 2e6
        hi = rt["center"] + self.RT_SPAN / 2e6
        ylo = (rt["ylo"] if rt["ylo"] is not None else -90) - 6
        yhi = (rt["yhi"] if rt["yhi"] is not None else -30) + 6
        if yhi - ylo < 30:
            yhi = ylo + 30
        return L, T, R, B, lo, hi, ylo, yhi

    def zoom_static(self):
        """Grid, labels and overlays for the zoom view (redrawn on retune/resize)."""
        c = self.canvas
        c.delete("all")
        self._legend()
        rt = self.rt
        if not rt:
            return
        w, h, *_ = self._layout()
        if w < 100 or h < 100:
            return
        L, T, R, B, lo, hi, ylo, yhi = self._zoom_geom()
        rt["yscale"] = (ylo, yhi)
        F = self.F
        X = lambda mhz: L + (mhz - lo) / (hi - lo) * (R - L)
        Y = lambda d: B - (d - ylo) / (yhi - ylo) * (B - T)
        # 200 kHz slot shading around each planned IEM and other carrier
        plan = self.result.get("plan") if self.result else None
        half = 0.1
        for f in (plan["freqs"] if plan else []):
            if lo - half <= f <= hi + half:
                c.create_rectangle(X(f - half), T, X(f + half), B, fill="#163a1c",
                                   outline="")
        for f, _ in self.others:
            if lo - half <= f <= hi + half:
                c.create_rectangle(X(f - half), T, X(f + half), B, fill="#123445",
                                   outline="")
        stp = 10 if yhi - ylo > 40 else 5
        d = int(ylo // stp + 1) * stp
        while d < yhi:
            c.create_line(L, Y(d), R, Y(d), fill=self.GRID)
            c.create_text(L - 8, Y(d), text=f"{d}", anchor="e", fill=A["placeholder"],
                          font=F["tiny"])
            d += stp
        c.create_text(14, (T + B) / 2, text="dBFS", fill=A["placeholder"],
                      font=F["tiny"], angle=90)
        m = math.ceil(lo / 0.25) * 0.25
        while m < hi:
            c.create_line(X(m), B, X(m), B + 4, fill=A["placeholder"])
            c.create_line(X(m), T, X(m), B, fill=self.GRID)
            if X(m) < R - 34:
                c.create_text(X(m), B + 14, text=f"{m:.2f}", fill=A["placeholder"],
                              font=F["tiny"])
            m += 0.25
        c.create_text(R, B + 14, text="MHz", anchor="e", fill=A["placeholder"],
                      font=F["tiny"])
        c.create_line(X(rt["center"]), T, X(rt["center"]), B, fill=A["muted"],
                      dash=(2, 4))
        if self.zlisten:              # what the demodulator's channel filter passes
            import fm_listen
            hw = fm_listen.CHAN_HALF_HZ / 1e6
            for e in (rt["center"] - hw, rt["center"] + hw):
                c.create_line(X(e), T, X(e), B, fill=self.GOOD, dash=(4, 3))
            c.create_text(X(rt["center"]), B - 4, anchor="s", text="LISTENING",
                          fill=self.GOOD, font=F["tiny"])
        if self.groups:
            for chans in self.groups.values():
                for f in chans:
                    if lo <= f <= hi:
                        c.create_line(X(f), B, X(f), B - 5, fill=A["muted"])
        if plan:
            for f in plan["imd"]:
                if lo <= f <= hi:
                    c.create_line(X(f), T + 40, X(f), B, fill=self.IMD, dash=(3, 3))
            for i, f in enumerate(plan["freqs"], 1):
                if lo <= f <= hi:
                    c.create_line(X(f), T, X(f), B, fill=self.GOOD, width=1)
                    lab = f"{i}" + (f" · {gc_fmt(self.groups, plan['group'], plan['chans'][i-1])}"
                                    if plan["group"] else "") + f"  {f:.3f}"
                    tid = c.create_text(X(f) + 4, T + 4, text=lab, anchor="nw",
                                        fill=A["inverse"], font=F["tiny"])
                    x0, y0, x1, y1 = c.bbox(tid)
                    c.create_rectangle(x0 - 3, y0 - 1, x1 + 3, y1 + 1, fill=self.GOOD,
                                       outline=self.GOOD)
                    c.tag_raise(tid)
        for f, lab in self.others:
            if lo <= f <= hi:
                c.create_line(X(f), T, X(f), B, fill=self.OTHER)
                c.create_text(X(f) - 4, T + 4, text=lab or f"{f:.3f}", anchor="ne",
                              fill=self.OTHER, font=F["tiny"])
        for f in self.suspects:
            if lo <= f <= hi:
                draw_status(c, X(f), T + 52, "critical", 12)
        c.create_rectangle(L, T, R, B, outline=A["muted"])
        rt["ids"] = {
            "cur": c.create_line(L, B, R, B, fill=A["text"], width=1),
            "peak": c.create_line(L, B, R, B, fill=self.PEAK, width=1),
            "avg": c.create_line(L, B, R, B, fill=self.AVG, width=2),
            "info": c.create_text(L + 6, B - 6, text="", anchor="sw",
                                  fill=A["placeholder"], font=F["tiny"]),
        }
        rt["geom"] = (L, T, R, B, lo, hi, ylo, yhi)
        # waterfall canvas for zoom
        wc = self.wf
        wc.delete("all")
        H0 = wc.winfo_height()
        top, bot = 8, max(20, H0 - 8)
        wc.create_rectangle(L, top, R, bot, outline=A["muted"], fill=A["input"])
        Wd, Hd = max(10, int(R - L) - 1), max(10, int(bot - top) - 1)
        # keep the existing waterfall unless the size or tuned frequency changed
        # (a dB rescale or overlay redraw must not wipe its history)
        wf_key = (Wd, Hd, rt["center"])
        if rt.get("wf_key") != wf_key or rt.get("img") is None:
            rt["img"] = tk.PhotoImage(width=Wd, height=Hd)
            rt["img2"] = tk.PhotoImage(width=Wd, height=Hd)
            rt["wf_key"] = wf_key
        rt["img_id"] = wc.create_image(L + 1, top + 1, image=rt["img"], anchor="nw")
        rt["wf_dim"] = (Wd, Hd)
        for f in (plan["freqs"] if plan else []):
            if lo <= f <= hi:
                wc.create_line(X(f), top, X(f), top + 6, fill=self.GOOD, width=2)
        wc.create_text(L - 8, top + 4, text="now", anchor="ne", fill=A["placeholder"],
                       font=F["tiny"])

    def _rt_draw(self, rt):
        np = self.np
        if "ids" not in rt or rt.get("geom") is None:
            return
        L, T, R, B, lo, hi, ylo, yhi = rt["geom"]
        # rescale when the auto range drifts far from the drawn grid
        if abs(rt["ylo"] - 6 - ylo) > 6 or rt["yhi"] + 6 > yhi + 3 or \
                rt["yhi"] + 6 < yhi - 15:
            self.zoom_static()
            L, T, R, B, lo, hi, ylo, yhi = rt["geom"]
        f = rt["f"]
        px = max(2, int(R - L))
        xs = L + (f - lo) / (hi - lo) * (R - L)
        idx = np.clip(((xs - L) / (R - L) * px).astype(int), 0, px - 1)
        starts = np.flatnonzero(np.r_[True, idx[1:] != idx[:-1]])
        xcol = L + idx[starts] * (R - L) / px

        def line(arr):
            v = np.maximum.reduceat(arr, starts)
            ys = B - (np.clip(v, ylo, yhi) - ylo) / (yhi - ylo) * (B - T)
            return np.column_stack([xcol, ys]).ravel().tolist()

        c = self.canvas
        c.coords(rt["ids"]["avg"], *line(rt["avg"]))
        c.coords(rt["ids"]["peak"], *line(rt["peak"]))
        c.coords(rt["ids"]["cur"], *line(rt["db"]))
        c.itemconfig(rt["ids"]["info"],
                     text=f"{rt['fps']:.0f} fps · {self.RT_RATE/1e6:.1f} Msps · "
                          f"{self.RT_RATE/self.RT_NFFT/1e3:.1f} kHz bins · gain {rt['gain']:g} dB")
        # waterfall: shift down 1 row, draw newest on top
        Wd, Hd = rt["wf_dim"]
        cols = np.clip((np.arange(Wd) / Wd * len(f)).astype(int), 0, len(f) - 1)
        if rt.get("wf_ref") is None or rt.get("wf_ref_key") != rt.get("wf_key"):
            rt["wf_ref"] = (ylo + 6, max(20.0, yhi - ylo - 12))
            rt["wf_ref_key"] = rt.get("wf_key")
        ref, span = rt["wf_ref"]
        vals = np.clip((rt["db"][cols] - ref) / span * 63, 0, 63).astype(int)
        row = "{" + " ".join(HEAT[v] for v in vals) + "}"
        src, dst = rt["img"], rt["img2"]
        dst.tk.call(dst, "copy", src, "-from", 0, 0, Wd, Hd - 1, "-to", 0, 1)
        dst.put(row, to=(0, 0))
        rt["img"], rt["img2"] = dst, src
        self.wf.itemconfig(rt["img_id"], image=dst)
        for tag in ("hover", "hl"):
            c.tag_raise(tag)

    def zoom_hover(self, e):
        rt = self.rt
        if not rt or rt.get("geom") is None or "db" not in rt:
            return
        L, T, R, B, lo, hi, _, _ = rt["geom"]
        if not (L <= e.x <= R and T <= e.y <= B):
            self._hide_hover()
            return
        mhz = lo + (e.x - L) / (R - L) * (hi - lo)
        # one snapshot of the arrays: the frame loop replaces them (and a retune
        # clears peak/average) between our reads
        f, db, peak = rt.get("f"), rt.get("db"), rt.get("peak")
        if f is None or db is None or len(f) != len(db):
            return
        i = int(self.np.argmin(self.np.abs(f - mhz)))
        lvl = f"Now {db[i]:.1f}"
        if peak is not None and len(peak) == len(db):
            lvl += f" · Peak {peak[i]:.1f}"
        txt = f"{mhz:.4f} MHz\n{lvl} dBFS\nClick to retune here"
        gc = gc_labels(round(mhz / 0.025) * 0.025, self.groups) if self.groups else ""
        if gc:
            txt += f"\n{gc}"
        self.canvas.delete("hl")
        self.canvas.create_line(e.x, T, e.x, B, fill=A["hover"], dash=(1, 3), tags="hl")
        self._tooltip(self.canvas, e.x, e.y, txt, R)

    # ---- hover ----------------------------------------------------------
    def _tooltip(self, c, x, y, text, R):
        c.delete("hover")
        tid = c.create_text(0, 0, text=text, anchor="nw", fill=A["text"],
                            font=self.F["small"], tags="hover")
        x0, y0, x1, y1 = c.bbox(tid)
        tw = x1 - x0
        px = x + 14 if x + 14 + tw < R else x - 14 - tw
        py = max(4, y - 28)
        c.coords(tid, px, py)
        x0, y0, x1, y1 = c.bbox(tid)
        c.create_rectangle(x0 - 8, y0 - 5, x1 + 8, y1 + 5, fill=A["base_header"],
                           outline=A["muted"], tags="hover")
        c.tag_raise(tid)

    def _hide_hover(self):
        self.canvas.delete("hover")
        self.canvas.delete("hl")

    def on_hover(self, e):
        if self.zoom_on:
            self.zoom_hover(e)
            return
        if not self.result or not hasattr(self, "_scale"):
            return
        _, _, L, T, R, B = self._layout()
        if not (L <= e.x <= R and T <= e.y <= B):
            self._hide_hover()
            return
        low, high, _, _ = self._scale
        mhz = low + (e.x - L) / (R - L) * (high - low)
        fr = self.result["freqs"]
        i = max(0, min(len(fr) - 1, bisect.bisect_left(fr, mhz * 1e6)))
        txt = (f"{fr[i]/1e6:.3f} MHz\nPeak {self.result['peak'][i]:.1f} dB · "
               f"Avg {self.result['avg'][i]:.1f} dB")
        gc = gc_labels(round(mhz / 0.025) * 0.025, self.groups) if self.groups else ""
        if gc:
            txt += f"\n{gc}"
        txt += self._tv_hover(mhz)
        self.canvas.delete("hl")
        self.canvas.create_line(e.x, T, e.x, B, fill=A["hover"], dash=(1, 3), tags="hl")
        self._tooltip(self.canvas, e.x, e.y, txt, R)

    def _tv_hover(self, mhz):
        for ch, (a, b) in TV_CHANNELS.items():
            if a <= mhz < b and self.tv.get(ch):
                return f"\nTV {ch} ({a}-{b} MHz):\n" + "\n".join(
                    "  " + tv_station_text(st) for st in self.tv[ch][:4])
        return ""

    def on_wf_hover(self, e):
        if self.zoom_on:
            return
        if not getattr(self, "wf_rows", None) or not hasattr(self, "wf_geom"):
            return
        _, _, L, _, R, _ = self._layout()
        y0, y1 = self.wf_geom
        if not (L <= e.x <= R and y0 <= e.y <= y1):
            self.wf.delete("hover")
            return
        low, high, _, _ = self._scale
        mhz = low + (e.x - L) / (R - L) * (high - low)
        k = int((e.y - y0) / max(1, (y1 - y0)) * len(self.wf_rows))
        k = max(0, min(len(self.wf_rows) - 1, k))
        txt = f"{mhz:.3f} MHz\n{self.wf_rows[k]}"
        gc = gc_labels(round(mhz / 0.025) * 0.025, self.groups) if self.groups else ""
        if gc:
            txt += f"\n{gc}"
        self._tooltip(self.wf, e.x, e.y, txt, R)


if __name__ == "__main__":
    App().mainloop()
