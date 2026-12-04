<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo/lighthouse_studio_logo_dark.svg">
    <img src="logo/lighthouse_studio_logo_light.svg" width="420" alt="LIGHTHOUSE Studio">
  </picture>
</p>

# LIGHTHOUSE Studio User Guide

For version 0.1.0 (alpha). Everything you need to connect a LIGHTHOUSE board, check that it is working, see
where it is, and get your recordings out.

In a hurry? The [Quick Start](quick_start.md) gets you to your first track in five steps.

## Contents

**Get started**
- [What you need](#what-you-need)
- [Install LIGHTHOUSE Studio](#install-lighthouse-studio)
- [Get to know the window](#get-to-know-the-window)
- [Try it without a board](#try-it-without-a-board)

**Use your LIGHTHOUSE**
- [Connect your LIGHTHOUSE](#connect-your-lighthouse)
- [See your position on the map](#see-your-position-on-the-map)
- [Check that every sensor is working](#check-that-every-sensor-is-working)
- [Record on your computer](#record-on-your-computer)

**Work with recordings**
- [Get recordings from the SD card](#get-recordings-from-the-sd-card)
- [Replay a recording on the map](#replay-a-recording-on-the-map)
- [Export a track for other tools](#export-a-track-for-other-tools)

**In the field**
- [Use the map without internet](#use-the-map-without-internet)
- [Before you leave shore](#before-you-leave-shore)

**Reference**
- [If something isn't working](#if-something-isnt-working)
- [Where your files are kept](#where-your-files-are-kept)
- [What the words mean](#what-the-words-mean)
- [What this version does not do yet](#what-this-version-does-not-do-yet)

---

## What you need

- A Mac with Apple silicon (M1 or later) for the packaged app. On Windows, Linux or an Intel Mac, run the app
  from source ([README, Getting the app](../README.md#getting-the-app)).
- About 600 MB of free disk space.
- A LIGHTHOUSE board and its USB cable, if you want live data. You can explore the app without one.
- An internet connection the first time you look at an area of the map. After that, the area is available
  offline.

## Install LIGHTHOUSE Studio

You need an evaluation agreement with the University of Washington to download or use LIGHTHOUSE Studio.
To request one, contact UW CoMotion (see the [README](../README.md#licence)).

1. Download `LIGHTHOUSE-Studio-…-macOS-arm64.zip` from the project's Releases page.
2. Double-click the zip to unpack it, then drag **LIGHTHOUSE Studio** into your Applications folder.
3. The first time only: Control-click (or right-click) the app, choose **Open**, then click **Open** again.

> **Why the extra step?** This alpha is not yet signed with an Apple Developer ID, so macOS asks you to
> confirm before it opens an app it does not recognize. If macOS still refuses, open System Settings, go to
> Privacy & Security, and click **Open Anyway**.

## Get to know the window

<p align="center">
  <img src="design/screenshot_first_launch.png" width="760" alt="The LIGHTHOUSE Studio window when first opened: toolbar across the top, sidebar on the left, and the map showing the island of Oahu with test-site markers">
</p>

**The toolbar** runs across the top.

| Control | What it does |
|---|---|
| Port menu | Chooses which USB port to connect to. Your LIGHTHOUSE is the one with `usbmodem` in its name. |
| Refresh Ports | Looks again for ports. Use it after you plug the board in. |
| Connect / Disconnect | Starts or stops the connection to the board. |
| Open Log | Plays back a recording file as if the board were sending it. |
| Record | Starts or stops saving what the board sends to this computer. |
| Status pills | At the right: the fix type, how many of the five receivers are reporting, and whether you are recording. |

**The sidebar** on the left switches between four pages.

| Page | Use it to |
|---|---|
| Map | See where the board is and where it has been. |
| Sensor Health | Check that each receiver, each IMU and the board itself is working. |
| Tracks | Browse every recording on the SD card or in a folder, and export the ones you choose. |
| Export | Save the current track in formats other tools can open. |

The bottom of the sidebar shows what you are connected to.

## Try it without a board

You can see everything the app does using a recording that comes with the source code.

1. Click **Open Log** in the toolbar.
2. Choose `data/samples/postcard_nmea_2026-07-22_excerpt.txt` from the project folder.
3. Watch the **Map** page: a track is drawn as the recording plays.

The recording was made in Seattle, so the map moves there.

---

## Connect your LIGHTHOUSE

1. Plug the board into your computer with the USB cable.
2. Turn the sensors on with **button 1** on the board.
3. In the toolbar, open the port menu and choose the port with `usbmodem` in its name. If you do not see it,
   click **Refresh Ports**.
4. Click **Connect**.

The button changes to **Disconnect** and the sidebar shows the port you are connected to.

> **With today's board firmware,** the board sends status text over USB but not positions. After you connect
> you will see the receivers' message counts on **Sensor Health**, and the map stays empty. Positions appear
> live once the board firmware sends the USB output described in
> [LAB-SPEC-002](specs/LAB-SPEC-002-lighthouse-usb-output.md). Until then, see positions by
> [replaying a recording](#replay-a-recording-on-the-map).

To disconnect, click **Disconnect**. Unplugging the cable also ends the connection; the app tells you the
connection was lost.

## See your position on the map

<p align="center">
  <img src="design/screenshot_map_view.png" width="760" alt="The Map page following a track over the water near Makai Research Pier, with the fix panel at the top left and the fused NMEA output at the bottom right">
</p>

*The picture shows simulated data.*

**The panel at the top left** tells you how good the position is.

| Reading | Meaning |
|---|---|
| Fix | The kind of position solution. See the colors below. |
| Est. accuracy (1 sigma) | The app's estimate of horizontal accuracy, combining all reporting receivers. Smaller is better. |
| Satellites | The most satellites any one receiver is using. |
| Receivers | How many of the five receivers contributed to this position. |

**The track's color** shows the fix type at each moment.

| Color | Fix | Typical accuracy |
|---|---|---|
| Green | RTK fixed | Centimeters |
| Orange | RTK float | Decimeters |
| Blue | DGNSS | Around a meter |
| Gray | GNSS | Several meters |

The dot is the latest position. The shaded circle around it is the estimated accuracy, drawn to scale; at
centimeter accuracy it is too small to see.

**To change the background,** click **Satellite** or **Map** at the top right.

**To look around,** drag the map and use **+** and **−** at the bottom left. Dragging stops the map from
following the board. Click **Follow Position** to follow it again.

**To jump to a test site,** open **Go to test site…** and choose one. The sites are approximate; confirm exact
locations with your test plan.

**The Fused NMEA output panel** at the bottom right shows the position sentences the app is producing. These
are the same lines that [Export](#export-a-track-for-other-tools) saves.

## Check that every sensor is working

<p align="center">
  <img src="design/screenshot_sensor_health.png" width="760" alt="The Sensor Health page listing GPS1 to GPS5, IMU0, IMU1 and the board, each with a green dot and a line of detail">
</p>

*The picture shows simulated data.*

Click **Sensor Health** in the sidebar. The line at the top gives the short answer, such as "5 of 5 receivers
reporting".

Each row has a dot: **green** means that sensor has sent data since you connected; **gray** means nothing has
arrived from it.

| Row | What the detail line shows |
|---|---|
| GPS1 to GPS5 | Satellites in use, signal strength when the board sends it, and how many messages were decoded or rejected. |
| IMU0, IMU1 | The latest accelerometer, gyroscope and magnetometer readings (raw counts) and how many samples have arrived. |
| Board | Firmware version, serial number, session name, button states, free space on the SD card, and link errors. |

**Rejected** messages and **link gaps** should stay at 0. If they climb, see
[If something isn't working](#if-something-isnt-working).

The **Board Console** at the bottom shows the text the board prints, which helps when you are describing a
problem to the lab.

> IMU rows and the Board row fill in only when the board firmware sends the LAB-SPEC-002 USB output.

## Record on your computer

Recording saves everything the board sends over USB to this computer. It is separate from the board's own
recording to its SD card (**button 2** on the board).

1. [Connect your LIGHTHOUSE](#connect-your-lighthouse).
2. Click **Record** in the toolbar. The button changes to **Stop** with a running timer, and the status pill
   reads **Recording**.
3. Click **Stop** when you are done.

Each recording gets its own folder, named with the date and time it started, in
`~/LIGHTHOUSE Studio/Sessions/`. See [Where your files are kept](#where-your-files-are-kept).

---

## Get recordings from the SD card

The board's SD card keeps every session it has ever recorded. You choose which ones to copy.

<p align="center">
  <img src="design/screenshot_track.png" width="760" alt="The Tracks page listing twelve sessions with their start time, duration, size and file count, three of them selected, and the Export Selected button highlighted">
</p>

*The picture shows example sessions.*

1. Make the SD card available to your computer: remove the card from the board and put it in a card reader.
2. Click **Tracks** in the sidebar.
3. Click **Choose SD Card or Folder…** and select the card.
4. Select the sessions you want:
   - Click one session to select it.
   - Hold **Command** and click to add or remove sessions one at a time.
   - Hold **Shift** and click to select a range.
   - Click **Select All** to take everything.
5. Click **Export Selected…** and choose where to put the copies.

Each session is copied whole, as its own folder. Nothing on the card is changed or deleted.

**Reading the list.** *Started* and *Duration* come from the satellite time inside each recording, so they are
correct even though the board has no clock of its own. They are shown in UTC. A session shows **Unknown** when
its receivers never got a position.

> A copy of a card on your computer or a shared drive works the same way: choose that folder instead of the
> card. A very large or cloud-stored folder can take a while to list; the pointer shows a wait cursor until it
> is done.

## Replay a recording on the map

**A session from the list:** on the **Tracks** page, select one session and click **Show on Map**. The app
plays the largest receiver file in that session.

**Any recording file:** click **Open Log** in the toolbar and choose a `.ubx`, `.txt`, `.nmea` or `.bin` file.

Playback runs faster than real time. To stop, click **Disconnect**.

## Export a track for other tools

The track on the map can be saved as one clean position stream, as if it came from a single receiver.

1. Click **Export** in the sidebar.
2. Under **Fused NMEA**, click **Export…** and choose a folder.

Three files are written:

| File | Opens in |
|---|---|
| `track.nmea` | Most GIS, survey and navigation software. This is the one to hand to someone else. |
| `track.gpx` | Mapping apps such as Google Earth. |
| `track.csv` | Excel, MATLAB or Python. Columns: latitude, longitude, height, accuracy, fix quality, satellites. |

For the raw receiver and IMU files, use [Tracks](#get-recordings-from-the-sd-card) instead.

---

## Use the map without internet

The app keeps every piece of map it has shown you. Anywhere you have already looked is available later with
no connection.

**To prepare an area:**

1. While you have internet, open the **Map** page.
2. Go to the area, using **Go to test site…** or by dragging.
3. Zoom in and out through the levels of detail you will want, and pan across the whole area at each level.
4. Do this once for **Satellite** and once for **Map** if you want both.

Areas you never viewed appear blank when you are offline. The track, the fix panel and everything else in the
app work normally without internet.

## Before you leave shore

- [ ] The app opens on the laptop you are taking.
- [ ] You have viewed your work area on the map, at every zoom level you need.
- [ ] You opened a sample recording and saw a track ([Try it without a board](#try-it-without-a-board)).
- [ ] The board is charged and its SD card has free space.
- [ ] The laptop is charged; the app uses more power while the **Map** page is in view.
- [ ] You have the USB cable and a card reader.

---

## If something isn't working

**The app will not open on a Mac.**
Control-click the app and choose **Open**. If that does not work, go to System Settings, Privacy & Security,
and click **Open Anyway**.

**My board is not in the port menu.**
Check the cable is a data cable, not charge-only. Turn the sensors on with button 1. Click **Refresh Ports**.
Try another USB port.

**"Could not connect" appears.**
Another program is using the port. Quit any serial monitor, such as the Arduino IDE's, and try again.

**The toolbar says "No data" after I connect.**
The port you chose sends nothing. Choose the port of the board (`usbmodem` on a Mac, `COM` on Windows,
`ttyACM` on Linux) and click **Connect** again. When you plug the board in, the app picks its port for you.

**I am connected but the map is empty.**
With today's firmware this is expected; see the note in [Connect your LIGHTHOUSE](#connect-your-lighthouse).
If your firmware does send positions, check **Sensor Health**: the receivers need a view of the sky to get a
fix.

**Sensor Health shows a gray dot.**
That sensor has sent nothing since you connected. Disconnect and connect again. If it stays gray, note which
one it is and what the Board Console shows, and tell the lab.

**Rejected messages or link gaps keep rising.**
Data is being lost between the board and the computer. Try a shorter or better cable and a different port.

**The map is blank or gray.**
You are offline and have not viewed this area before. See [Use the map without internet](#use-the-map-without-internet).

**A session shows "Unknown" for its start time.**
The receivers never got a position during that session, usually because it was recorded indoors.

**"Nothing to export" appears.**
There is no track yet. Connect or replay a recording until a position appears on the map, then export.

**"Connection lost" appears.**
The cable was unplugged or the board lost power. Reconnect the cable and click **Connect**.

## Where your files are kept

| What | Where |
|---|---|
| Recordings made with **Record** | `~/LIGHTHOUSE Studio/Sessions/<date_time>/` |
| Saved map pieces for offline use | `~/LIGHTHOUSE Studio/MapCache/` |

`~` is your home folder. In Finder, choose Go > Home to find it.

Inside each recording folder:

| File | Contents |
|---|---|
| `raw_stream.bin` | Every byte the board sent, unchanged. |
| `fused.nmea` | The combined position stream, written as it happened. |
| `track.nmea`, `track.gpx`, `track.csv` | The track, written when you stop recording. |

You can delete the MapCache folder at any time to free space; the app downloads map pieces again as needed.

## What the words mean

| Word | Meaning |
|---|---|
| Fix | A position solution from the satellites. |
| RTK fixed | The most accurate kind of fix, good to centimeters. It needs correction data. |
| RTK float | A fix still converging toward RTK fixed, good to decimeters. |
| DGNSS | A fix improved by correction data, good to about a meter. |
| GNSS | A plain satellite fix with no corrections, good to several meters. |
| Fused position | One position worked out from all five receivers, weighting the more accurate ones more heavily. |
| NMEA | A standard text format for positions that almost all navigation and mapping software reads. |
| UBX | The receivers' own detailed format, used for lab processing. |
| IMU | A motion sensor: accelerometer, gyroscope and magnetometer. |
| Session | One continuous recording, kept in its own folder. |
| UTC | The world's reference time. Hawaii is 10 hours behind UTC. |

## What this version does not do yet

- Show live positions from the board. This needs new board firmware.
- Read the SD card through the board's USB cable. Use a card reader.
- Download a whole region of the map for offline use in one step.
- Upload recordings to Google Drive or GitHub.
- Run as a packaged app on Windows or Linux. Those builds are being set up and have not been tested.
- Check its own accuracy. The accuracy figure is an estimate reported by the receivers, not a measurement
  against a known point.

Found a problem or something unclear in this guide? Tell the ARC lab.
