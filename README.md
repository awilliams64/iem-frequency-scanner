# IEM Frequency Scanner

A desktop app for finding clean in-ear-monitor frequencies with an RTL-SDR dongle, built around the **Galaxy Audio AS-1200** IEM system, with charts for the **Shure PSM300** and **PSM200** too. It scans the band, shows the spectrum and a waterfall, and recommends a Group and Channel for each IEM, with the transmitters' intermodulation products kept off busy spectrum.

The interface follows the [Astro UX Design System](https://www.astrouxds.com/) dark theme.

## Features

- **Scans** with `rtl_power`, or with a built-in hop engine over `rtl_tcp` that shows the tuner's real position as a sweep cursor
- **Frequency plan** for 1-15 IEMs: one group with a channel per IEM, checked for intermodulation against what the scan found
- **AS-1200 D, N and P4 band charts** built in (15 groups x 14 channels each)
- **Shure PSM300 G20 (488-512) and J13 (566-590)** charts (9 groups x 15 channels, channels 1-9 and A-F as the unit shows them, with each group's TV-channel span), and **Shure PSM200 H2 (518-554)** (8 fixed channels, up to four systems at once)
- **Band-only options** for other tunable IEMs, by US band: Shure PSM300 H20, PSM900 G6/G7, PSM1000 G10/J8A, Sennheiser ew IEM G4 A1/A/G and XSW IEM A/B, Audio-Technica 3000 IEM DF2, Phenyx Pro PTM-33, Galaxy AS-1400 M (516-558). The app plans any clean frequencies in the band (enter them by hand); factory group charts get added as they're verified
- Any-frequency and custom preset lists for everything else
- **Live View** (full band, about one sweep every 2 s) and **Real-time Zoom** (1.7 MHz wide, about 16-20 updates per second) with IEM channel presets and keys 1-9
- **Overload check** before each scan, with automatic gain reduction, to flag false signals made inside the dongle
- **Show Monitor** for show day: watches just the planned IEM channels and their backups (about one cycle a second), alerts on a lost or weak carrier or new signals beside an IEM, ranks the best backup channel right now, restarts the SDR stream on its own if it drops, and logs every alert to `monitor_*.csv`
- **Listen** to any channel through the PC's sound output (FM stereo/mono demodulation) from Real-time Zoom or the Show Monitor, with L/R levels, a deviation meter against the system's rated deviation (AS-1200 ±15 kHz, PSM300 ±34 kHz, PSM200 ±35 kHz), stereo pilot, carrier quality, squelch and de-emphasis
- **Identify Signals**: after each scan the app lists obvious narrow carriers (steady, on-and-off, or an evenly spaced power-supply comb) and asks what each one is. Mark your IEMs that are already in use and the plan keeps them and fits the rest around them; mark your other wireless to avoid it; label interferers on the chart
- **Keep or discard** each scan: after a scan or Live View the app asks whether to keep the recording
- **Verify Engine**: compares the hop engine against `rtl_power` on your hardware
- **Other wireless coordination**: keeps IEMs at least 400 kHz from listed mics and checks intermodulation against them
- **TV station labels** from the FCC TV Query for a ZIP code, city or coordinates
- **Shure Wireless Workbench** scan export
- Built-in **glossary** of RF terms (IMD, noise floor, overload and more), with hover tips
- Event log with UTC timestamps; errors also go to `iem_scanner_errors.log`

## Requirements

- Windows (tested), Python 3.11-3.14 with tkinter (included in python.org installers)
- An RTL-SDR dongle (tested with the **RTL-SDR Blog V4**)
- The RTL-SDR Blog driver release: download `Release.zip` from <https://github.com/rtlsdrblog/rtl-sdr-blog/releases> and extract it. The app uses `rtl_power.exe` and `rtl_tcp.exe` from the `x64` folder.
- `numpy` for the live and real-time features (`pip install numpy`; the app offers to install it)
- `sounddevice` to hear channels when listening (`pip install sounddevice`; the app offers to install it). Without it, listening still shows the meters.

## Usage

```
python iem_scanner_gui.py
```

Keep `show_monitor.py` and `fm_listen.py` in the same folder.

1. Close SDR# or any other program using the dongle.
2. Point **rtl_power executable** at `x64\rtl_power.exe` (the app searches Documents, Downloads and Desktop).
3. Pick the tuning band and the number of IEMs, then press **Start Scan**.
4. Set every transmitter to the recommended **Group**, and each IEM to its channel.
5. When the scan ends, choose **Keep** to save the recording (`scan_*.csv`) or **Discard** to delete it. The results stay on screen either way until you run or load another scan.

### Listening

In **Real-time Zoom**, press **▶ Listen** to hear the channel at the centre of the view; click a carrier or press 1-9 to move to another. In the **Show Monitor**, click an IEM's spectrum (or **Listen** beside a backup). The tuner then stays on that channel, so channels more than 0.6 MHz away show *paused* until you press **■ Stop**.

The meters show what a bodypack can't: the **Dev** bar is the transmitter's peak deviation against the rated deviation for the band you picked (AS-1200 ±15 kHz, PSM300 ±34 kHz, PSM200 ±35 kHz) (red means its input is too hot), **STEREO** appears when the 19 kHz pilot is present, **quality** is how clean the FM is (above about 20 dB is solid), and **offset** is how far the carrier sits from the channel. The audio plays without the system's expander, so it sounds more compressed and hissier than the bodypack: use it to check a channel, not to judge the mix.

### Show day

Press **Show Monitor** once you have a plan. With every IEM transmitting normally, let it learn its baseline (about 8 seconds), then leave it running. Click **TX ON** on any pack you're not using so it's watched as a spare. If a channel turns orange or red, the **Backup Channels** list shows which Group-Channel is clean right now. The monitor uses the dongle, so Live View and Real-time Zoom are off while it's open.

The monitor can't see an interferer sitting right on top of a live IEM carrier; it sees what appears beside the carrier and when a carrier drops. Listening to the channel is the way to catch one on top: you'll hear it under or over your mix.

Scan from where the receivers will be, at the time you'll use the system, with all other gear running and your own IEM transmitters off.

## Glossary

The same definitions are in the app: the **Glossary** button, the **?** next to panel and section headings, and hover tips on settings and legend items.

- **IMD (intermodulation)**: Intermodulation distortion. When two or more transmitters run close together, their signals mix in the electronics and create new signals that nobody is transmitting on purpose.

  With two IEMs the strongest products land at 2 x F1 - F2 and 2 x F2 - F1. Example: 587.325 and 590.025 MHz make products at 584.625 and 592.725 MHz - the same 2.7 MHz spacing, one below the pair and one above. With three or more transmitters there are also A + B - C products, so the count grows fast: 2 products for two IEMs, up to 24 for four, well over 100 for eight.

  If a product lands on another wireless system it interferes with that system; if it lands on one of your own channels, your IEMs interfere with each other. Galaxy designs each group so that no channel in it lands on another channel's products, which is why the app keeps all your IEMs in one group.

  On the chart: yellow dashed lines are your IMD products; orange ones land on busy spectrum. Keep other wireless off these lines.
- **Group and Channel**: The AS-1200 can only tune to preset frequencies, organized as 15 groups of 14 channels in each band (D, N, P4). Every channel in a group is chosen to be intermod-compatible with the others in that group.

  The app picks one group and a channel for each IEM - for example G5-C2 means Group 5, Channel 2. Set every transmitter to the same group, and each one to its own channel. The same frequency can appear in more than one group; the Group-Ch column lists every setting that reaches it.

  The Shure PSM200 (H2 band, 518-554 MHz) has no groups: its P2T TransMixer offers 8 fixed channels, all compatible with each other, and Shure rates up to four systems at once. The app shows these as Ch 1 - Ch 8; set each P2T and its P2R receiver to the same channel.

  The Shure PSM300 (G20 488-512, J13 566-590 MHz) has 9 groups of 15 channels, named 1-9 and A-F on the unit, so G3-CA means Group 3, Channel A. Groups 1-4 each stay inside one TV channel, 5-8 span two, and group 9 uses the whole band with wider spacing (Shure calls it robust); the plan shows which.

  Other tunable systems (Shure PSM300 H20, PSM900, PSM1000, Sennheiser ew IEM G4 and XSW IEM, Audio-Technica 3000 IEM, Phenyx Pro PTM-33, Galaxy AS-1400 M) are listed by their US band. Their factory group charts aren't built in yet, so the app picks any clean frequencies in the band and you enter them by hand on each transmitter (they all tune in 25 kHz steps). For most of those the listen meter shows deviation in kHz without a pass/fail colour, because the maker publishes no maximum; rated peaks are used where published: AS-1400 ±68 kHz, ew IEM G4 ±48 kHz, XSW IEM ±24 kHz.
- **Identify Signals**: After each scan the app looks for obvious steady carriers - narrow, strong signals like an IEM or a wireless mic, not TV stations - and asks what they are. Mark one as 'My IEM - in use now' and the plan keeps that channel and fits the other IEMs around it, so you don't have to retune a pack that's already working. 'My other wireless' adds it to Other Wireless (avoided and checked for intermod), 'Not mine' labels it on the chart in red, and 'Ignore' stops the app asking about it. It only asks about new ones; Tools > Identify Signals reopens the list to change or clear a label.

  With a chart (AS-1200, PSM300 ...) every channel marked in use has to be in the same group. If they aren't, the app says so and treats them as other wireless instead.
- **Noise floor**: The background level of the receiver and the room when nothing is transmitting. The app takes it as the 10th percentile of the average levels in your band, and draws it as the dashed grey line.

  Most numbers in the app are relative to it: '+Flr' is how far a channel's peak rose above the floor during the scan.
- **Peak hold**: For each frequency, the highest level seen in any sweep (blue trace). Peak hold catches signals that only appear now and then, which is why the app ranks channels mainly on their peak, not their average.
- **Average**: The mean level at each frequency (lavender trace): across all sweeps on the full-band chart, and over about the last second in Real-time Zoom. A signal with a high peak but a low average was intermittent; one with both high was there most of the time.
- **Live trace**: The latest measurement at each frequency (white trace). In Live View and tuner-cursor scans it updates as the tuner passes; in Real-time Zoom it updates about 16-20 times a second.
- **Waterfall**: A time-by-frequency picture: each row is one moment, newest at the top, and the colour shows strength (dark = quiet, blue, then yellow and red = strong).

  A steady signal draws a solid vertical stripe; an intermittent one draws dashes. A sudden change across many lines at once usually means something near the antenna changed - for example a power supply switching modes.
- **Sweep**: One complete pass of the tuner across the scan range. A 10-minute scan collects around 120 rtl_power sweeps (or about 300 with the tuner-cursor engine). More sweeps catch more intermittent signals; the app warns when a scan has fewer than 10.
- **Tuner cursor and hops**: The V4 can only look at about 2.4 MHz at once, so to cover the band it steps ('hops') across it, measuring 1.8 MHz at each step. The highlighted band with the cyan edge is the tuner's actual position, and the faded bands behind it are the last few hops. The Waterfall header shows the tuner frequency, hop number and sweep time.
- **Real-time Zoom**: Streams raw samples from the dongle and analyses them in the app, like SDR#. It shows a 1.7 MHz window with about 1.2 kHz resolution, updated 16-20 times a second, so short bursts that full-band sweeps miss become visible.

  Use the preset buttons or keys 1-9 to jump between IEMs, click the chart to retune, or use the arrow keys to step 100 kHz.
- **Slot width**: The width of spectrum the app checks around each candidate channel. An AS-1200 transmitter occupies roughly 150-200 kHz in stereo and 60-80 kHz in mono, so 200 kHz (stereo) or 100 kHz (mono) is right.
- **Min spacing**: The minimum distance between any two of your IEM frequencies. 1.0 MHz is a safe default. With many IEMs the app may relax this to the maker's own chart spacing and says so in the plan.
- **Gain**: How much the dongle amplifies the antenna signal, in dB. Higher gain shows weaker signals, but if strong signals are nearby the dongle overloads and creates false signals of its own. 30 dB is a good start; the overload check can lower it for you.
- **Overload (false signals)**: When the dongle receives very strong signals at high gain, its own circuits create extra signals that do not exist in the air. They look real on the chart. A tell-tale sign: they shrink much faster than real signals when you lower the gain. False signals found by the overload check are marked with a red triangle.
- **Overload Check**: Runs one sweep at your gain and one 15 dB lower (or at 0 dB if your gain is below 15). A real signal gets weaker by the gain change; a false one gets weaker about three times as fast. The app works out how tall each signal should be at the lower gain if it were real - allowing for the noise floor, which at low gain is the dongle's own noise and barely moves - and flags only signals at least 10 dB shorter than that. With 'Auto-lower gain' on, the app lowers the gain 5 dB at a time (up to 4 tries) until the check is clean, then scans at that gain.
- **Verify Engine**: Sweeps once with rtl_power (the reference) and once with the tuner-cursor engine, then overlays them. 'Shape correlation' of 1.00 means identical; 0.8 or more with the same strong signals found by both means the engine is accurate.
- **Other Wireless**: Frequencies of other wireless in use - handheld mics, lavs, guitar packs, another IEM system. The app keeps your IEMs at least 400 kHz from them and checks that no intermod product (yours, or from mixing with them) lands within 100 kHz of any carrier.
- **Busy spectrum**: A frequency whose peak rose more than 10 dB above the noise floor during the scan. The app avoids putting IEMs or their intermod products on busy spectrum.
- **Quietest channels (+Flr)**: Candidate channels ranked from quietest, mostly by peak level. '+Flr' is how far the peak rose above the noise floor: under 6 dB is clean (green), 6-10 dB is caution (yellow), 10 dB or more is busy (orange).
- **TV channels and stations**: US TV channels are 6 MHz wide; channels 33-36 cover the AS-1200 D band (584-608 MHz). A strong digital TV station looks like a flat plateau about 5.4 MHz wide. The TV Stations lookup labels each channel with the licensed transmitters near you from the FCC database.
- **dB and dBFS**: Levels in the app are relative decibels: every 10 dB is ten times the power. The RTL-SDR is not calibrated, so the numbers are good for comparing quiet and busy spectrum, not for absolute power. dBFS (Real-time Zoom) is relative to the dongle's full scale. rtl_power and the tuner-cursor engine use different scales, so compare dB values only within one scan.
- **Comb of signals**: A row of evenly spaced signals. It is usually not a transmitter but a nearby switching power supply (laptop charger, LED driver, dimmer, USB hub); the spacing equals its switching frequency, and it can change when the load changes. Find the source by unplugging supplies one at a time in Live View.
- **Status symbols**: The app uses the Astro UX status system: green circle = normal, blue ring = standby, yellow square = caution, orange diamond = serious, red triangle = critical, grey dot = off.
- **Wireless Workbench (WWB)**: Shure Wireless Workbench is free frequency-coordination software for large multi-brand wireless setups. 'Export to WWB' writes your scan in a format it can import (Frequency Coordination > Scan Data > Import). Not needed for a small Galaxy-only rig.
- **Listen (FM demodulation)**: Demodulates one channel and plays it on the PC's sound output, so you can check by ear that a channel carries your mix, is clean and isn't distorting, or hear what an interferer is (talk radio, data hiss, a hum).

  In Real-time Zoom it plays the channel at the centre of the view - click a carrier or press 1-9 to move. In the Show Monitor, click an IEM's spectrum or Listen beside a backup; the tuner then stays on that channel, so channels outside its window pause until you stop.

  It uses the dongle's existing stream, needs the sounddevice package (the app offers to install it), and plays without the AS-1200's expander, so it sounds more compressed and hissier than the bodypack. Use it to check, not to mix.
- **Deviation**: FM sends audio by swinging the carrier frequency; louder audio swings it further. The Galaxy AS-1200 is specified for ±15 kHz maximum deviation; Shure rates the PSM200 at ±35 kHz and the PSM300 at ±34 kHz. The Dev meter shows the peak swing against the limit of the band you picked: up to about 90 % (green) is healthy, near 100 % (yellow) is the top of the range, and over 105 % (red) means the transmitter's input is too hot - it will distort or spill into neighbouring channels. Turn the input down at the transmitter or mixer.
- **Stereo pilot**: Stereo FM carries left + right as normal audio and left - right on a 38 kHz sub-carrier, plus a quiet 19 kHz pilot tone that tells receivers it's stereo. When the pilot is there the meters say STEREO and L and R are separate; without it (transmitter set to mono) both ears get the same audio. The Mono box forces mono, which is quieter on a weak signal.
- **De-emphasis**: FM transmitters boost treble before sending (pre-emphasis) and receivers cut it back (de-emphasis), which lowers hiss. Galaxy doesn't publish its time constant: if voices sound harsh and splashy, use 75 µs; if they sound dull, 50 µs or Off.
- **Squelch and quality**: Without a carrier an FM demodulator outputs loud hiss. The app measures the noise above the audio band (60-100 kHz of the demodulated signal): with a solid carrier it's almost silent, without one it's huge. Quality is that noise against the ±15 kHz deviation, in dB - above about 20 dB is solid, 10-20 dB is usable but hissy, below 10 dB the squelch mutes. Offset is how far the carrier sits from the channel centre (a few kHz is normal for an RTL-SDR's clock).

## Notes

- RTL-SDR levels are uncalibrated (relative dB). They're fine for comparing quiet and busy spectrum, not for absolute power.
- Evenly spaced combs of signals are often switching power supplies near the antenna, not over-the-air transmitters. Live View is a quick way to find the source by unplugging supplies one at a time.
- Settings and the scan recordings you keep are saved next to the script and are excluded from the repository by `.gitignore`.
