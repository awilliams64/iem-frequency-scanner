# IEM Frequency Scanner

A desktop app for finding clean in-ear-monitor frequencies with an RTL-SDR dongle, built around the **Galaxy Audio AS-1200** IEM system. It scans the band, shows the spectrum and a waterfall, and recommends a Group and Channel for each IEM, with the transmitters' intermodulation products kept off busy spectrum.

The interface follows the [Astro UX Design System](https://www.astrouxds.com/) dark theme.

## Features

- **Scans** with `rtl_power`, or with a built-in hop engine over `rtl_tcp` that shows the tuner's real position as a sweep cursor
- **Frequency plan** for 1-14 IEMs: one Galaxy group with a channel per IEM, checked for intermodulation against what the scan found
- **AS-1200 D, N and P4 band charts** built in (15 groups x 14 channels each), plus any-frequency and custom preset lists
- **Live View** (full band, about one sweep every 2 s) and **Real-time Zoom** (1.7 MHz wide, about 16-20 updates per second) with IEM channel presets and keys 1-9
- **Overload check** before each scan, with automatic gain reduction, to flag false signals made inside the dongle
- **Verify Engine**: compares the hop engine against `rtl_power` on your hardware
- **Other wireless coordination**: keeps IEMs at least 400 kHz from listed mics and checks intermodulation against them
- **TV station labels** from the FCC TV Query for a ZIP code, city or coordinates
- **Shure Wireless Workbench** scan export
- Event log with UTC timestamps; errors also go to `iem_scanner_errors.log`

## Requirements

- Windows (tested), Python 3.11-3.14 with tkinter (included in python.org installers)
- An RTL-SDR dongle (tested with the **RTL-SDR Blog V4**)
- The RTL-SDR Blog driver release: download `Release.zip` from <https://github.com/rtlsdrblog/rtl-sdr-blog/releases> and extract it. The app uses `rtl_power.exe` and `rtl_tcp.exe` from the `x64` folder.
- `numpy` for the live and real-time features (`pip install numpy`; the app offers to install it)

## Usage

```
python iem_scanner_gui.py
```

1. Close SDR# or any other program using the dongle.
2. Point **rtl_power executable** at `x64\rtl_power.exe` (the app searches Documents, Downloads and Desktop).
3. Pick the tuning band and the number of IEMs, then press **Start Scan**.
4. Set every transmitter to the recommended **Group**, and each IEM to its channel.

Scan from where the receivers will be, at the time you'll use the system, with all other gear running and your own IEM transmitters off.

## Notes

- RTL-SDR levels are uncalibrated (relative dB). They're fine for comparing quiet and busy spectrum, not for absolute power.
- Evenly spaced combs of signals are often switching power supplies near the antenna, not over-the-air transmitters. Live View is a quick way to find the source by unplugging supplies one at a time.
- Settings and scan recordings are saved next to the script and are excluded from the repository by `.gitignore`.
