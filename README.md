<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/lighthouse_studio_logo_dark.svg">
    <img src="docs/logo/lighthouse_studio_logo_light.svg" width="520" alt="LIGHTHOUSE Studio">
  </picture>
</p>

<p align="center"><b>The desktop app for the LIGHTHOUSE positioning board</b><br>
Connect, check that it works, see the track on a map, and export the data</p>

<p align="center">
  <img src="docs/logo/uw_arc_affiliation.png" width="300" alt="University of Washington, and the ARC lab: Autonomy, Robotics, and Connectivity">
</p>

<p align="center">
  <img src="docs/design/screenshot_map_view.png" width="760" alt="LIGHTHOUSE Studio map page: a track on satellite imagery, with fix type, estimated accuracy, satellites and receivers in a panel, and the fused NMEA output">
</p>

LIGHTHOUSE is a board with five GNSS receivers and two IMUs that records to an SD card. LIGHTHOUSE Studio
is the app a person uses with it on a computer. It answers four questions: is the board connected, is every
sensor working, where is it and how well does it know, and how do I get the data out.

The app combines the five receivers into one position and writes it as standard NMEA, as if it came from one
receiver, so it opens in any mapping or GIS tool. The raw receiver and IMU logs stay available for processing
in the lab.

**New here? Start with the [Quick Start](docs/quick_start.md)**, five steps from the box to your first
track. The [User Guide](docs/user_guide.md) covers everything else, with pictures.

This is version 0.1.0, a beta. [What works today](#what-works-today) lists what has been checked and what has
not.

## Contents

- [Quick Start](docs/quick_start.md)
- [User Guide](docs/user_guide.md)
- [What the app does](#what-the-app-does)
- [What works today](#what-works-today)
- [Getting the app](#getting-the-app)
- [Using the app](#using-the-app)
- [The board side](#the-board-side)
- [Repository layout](#repository-layout)
- [Checking the code](#checking-the-code)
- [Use of AI](#use-of-ai)
- [Licence](#licence)

## What the app does

| Page | What it shows |
|---|---|
| Map | The fused position and its track on satellite imagery or a street map. The track is colored by fix type: RTK fixed, RTK float, DGNSS, GNSS. A circle shows the estimated accuracy. Bookmarks jump to test sites. |
| Sensor Health | One row each for GPS1 to GPS5, IMU0, IMU1 and the board: reporting or not, satellites, message counts, firmware version, SD card space, link errors. |
| Tracks | Every session on the SD card or in a folder, with its start time, duration and size. Select any sessions and export them, or show one on the map. |
| Export | The fused track as `.nmea`, `.gpx` and `.csv`. |

<p align="center">
  <img src="docs/design/screenshot_track.png" width="760" alt="LIGHTHOUSE Studio Tracks page listing twelve example sessions with start time, duration and size, three of them selected for export">
</p>

## What works today

| Part | State |
|---|---|
| Replaying a recorded log (`.ubx`, `.txt`, `.nmea`, `.bin`) on the map | Checked on recordings from 2026-04-27 and 2026-07-22 |
| Listing and exporting sessions from an SD card copy | Checked on a card backup with 81 sessions |
| Reading the board's USB output ([LAB-SPEC-002](docs/specs/LAB-SPEC-002-lighthouse-usb-output.md)) | Checked on a simulated stream only. No board firmware sends it yet |
| Live connection to today's firmware | Shows the firmware's text status lines. No position, because that firmware does not send positions over USB |
| Estimated accuracy | Measured by the receivers when they report it (UBX-NAV-PVT). For NMEA-only logs it is an estimate: HDOP times 4.8 m |
| Map imagery offline | Every map tile the app has shown is kept on this computer and shown again without a connection. Areas never viewed stay blank offline. There is no bulk download |
| Upload to Google Drive or GitHub | Not built. Export copies to a folder |
| Windows and Linux | Not tested. Developed on macOS |

The test-site bookmarks on Oahu are approximate points taken from public maps.

## Getting the app

You need an evaluation agreement with the University of Washington before you download or use the app. See
[Licence](#licence).

The app needs Python 3.11 or later. From a terminal:

```bash
git clone https://github.com/ARC-lab-University-of-Washington/LIGHTHOUSE_STUDIO.git
cd LIGHTHOUSE_STUDIO
python3 -m venv .venv
.venv/bin/pip install -e ".[test]"
```

Then start it from the top of the repository:

```bash
.venv/bin/python -m app.lighthouse_studio
```

A double-click macOS app can be built with PyInstaller (about 510 MB). It is not yet published as a download.

## Using the app

The short version is below. The [User Guide](docs/user_guide.md) covers every page step by step.

**Try it without a board.** Press Open Log and choose
`data/samples/postcard_nmea_2026-07-22_excerpt.txt`. The app replays the recording as if the board were sending
it. The track appears on the Map page and the receiver on Sensor Health.

**With a board.** Plug in the USB cable and power the sensors (button 1). Choose the board's port in the
toolbar; it is the one named `usbmodem`. Press Connect. Record starts and stops a capture on this computer,
kept in `~/LIGHTHOUSE Studio/Sessions/`.

**Get recordings off the SD card.** Open Tracks, press Choose SD Card or Folder, and pick the card. Select the
sessions you want and press Export Selected. The card is never changed.

**Give a track to someone else.** Open Export and press Export under Fused NMEA. The `.nmea` file is the one
most tools expect.

## The board side

The app and the board firmware are separate development trees. Two documents connect them:

| Document | What it defines |
|---|---|
| [LAB-SPEC-002](docs/specs/LAB-SPEC-002-lighthouse-usb-output.md) | What the board sends over USB: the frame format, the six frame types, test vectors, how sessions are laid out on the SD card, and an acceptance test. Written for the firmware developer |
| [LAB-SPEC-001](docs/specs/LAB-SPEC-001-lighthouse-stream.md) | How the app reads, fuses, shows, captures and exports that data |

## Repository layout

| Folder | Contents |
|---|---|
| [`app/`](app/README.md) | The window (`lighthouse_studio.py`) and the map page (`map_view.html`). It shows numbers and owns no calculations |
| [`runtime/`](runtime/README.md) | The work behind the window: reading the port or a log, decoding, fusing the receivers, the session library, capture and export |
| [`models/`](models/README.md) | The message layouts: u-blox UBX, NMEA, and the board's own frames |
| [`core/`](core/README.md) | Frame reading and checksums |
| [`tests/`](tests/README.md) | The unit tests and `verify_lab_standard.py`, the lab coding-standard checker |
| [`data/`](data/README.md) | Two short recordings the tests and the app's first run use |
| [`docs/`](docs/README.md) | The specifications, the architecture note, the logo, and screenshots |

The order `core`, `models`, `runtime`, `app` is also the order of dependence: each folder uses only the ones
before it. [`docs/architecture.md`](docs/architecture.md) has the diagram and names the source of each
calculation.

## Checking the code

```bash
.venv/bin/python -m pytest tests
python3 -I tests/verify_lab_standard.py .
```

The first runs the unit tests. The second checks every file against the lab coding standard, LAB-CODE-001.

## Use of AI

A generative AI assistant (Anthropic Claude) was used to build this release. It generated the code, the tests,
the specifications, the logo and this README, under the direction of the lab member responsible for the app.
The requirements, the interface design and the decisions on what the board sends are the lab's. The code has
not yet had the file-by-file human review that LAB-CODE-001 requires before a merge.

## Licence

All rights to LIGHTHOUSE Studio are held by its developers and the University of Washington.

**This repository is public for viewing only.** Downloading, installing, copying or using the software, or
the apps on the Releases page, is permitted only to holders of an evaluation agreement with the University of
Washington. To request one, or for any other licensing question including commercial use, contact the UW
CoMotion office at license@uw.edu or 206-543-3970 and ask about the FusionFlight and LIGHTHOUSE projects.

Holders of an evaluation agreement use the software under the terms in [`LICENSE`](LICENSE). Third-party map imagery
keeps the terms of its sources (Esri World Imagery, OpenStreetMap), and Leaflet keeps its own licence
(`app/leaflet/LICENSE`).
