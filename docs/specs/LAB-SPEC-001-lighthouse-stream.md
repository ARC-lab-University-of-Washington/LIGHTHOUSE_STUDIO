# LAB-SPEC-001: LIGHTHOUSE USB stream and LIGHTHOUSE Studio behavior

## 1. Scope
How LIGHTHOUSE Studio reads, decodes, fuses, shows, captures and exports the LIGHTHOUSE board output.

## 2. Sources
The board enumerates as a USB CDC port (`/dev/cu.usbmodem*` on macOS) at 921600 bit/s
(`LIGHTHOUSE_GNSSReciever.ino`, `Serial.begin(921600)`). A recorded log (.ubx, .txt, .nmea, .bin) can be
replayed in its place.

## 3. Stream and polling
The app polls every 200 ms and reads at most 262144 bytes per poll. The stream may mix UBX binary frames
(sync 0xB5 0x62) and text lines ending in line feed. The decoder walks the buffer: a sync pair starts a frame,
any other byte starts a text line that ends at the next line feed or the next sync pair. An incomplete frame or
line is carried to the next poll, at most 2304 bytes (one 2048-byte payload plus header and one text line).

## 4. Text lines
Lines that start with `$` are NMEA sentences, checked by checksum; GGA sentences update the fix of the link.
Lines of the form `GPSn | VALID:a BAD:b | KB/s:c` are firmware status lines and update receiver n. Every
printable line is kept for the console, the last 200 lines.

## 5. Fusion
Each receiver with a 3D NAV-PVT fix contributes its position with sigma = hAcc; otherwise a GGA fix with
quality above 0 contributes with sigma = HDOP x 4.8 m (single-frequency UERE). Sigma has a floor of 0.005 m.
The fused position is the inverse-variance weighted mean; its sigma is sqrt(1 / sum(1 / sigma^2)). The fused
GGA carries the best quality, the largest satellite count, and HDOP = fused sigma / 4.8 m.

## 6. Replay
A replayed log is handed to the decoder 2048 bytes per poll, about one Postcard epoch.

## 7. Display
The map projects the track (last 7200 fused points) with a local equirectangular projection centered on the
track, equal scale on both axes, 24 px margin, smallest extent 10 m. The NMEA panel shows the last 40 fused
sentences. The window refreshes once a second and only the page in view; decoding stays at 200 ms.
Map tiles are requested through the app, which keeps each tile it has shown in
`~/LIGHTHOUSE Studio/MapCache/` and serves it from there when there is no connection.

## 8. Capture and export
Capture writes `raw_stream.bin` (every byte read) and `fused.nmea` into
`~/LIGHTHOUSE Studio/Sessions/<YYYY-MM-DD_HH-MM-SS>/`; stopping writes `track.gpx`, `track.csv` and
`track.nmea` beside them. Export NMEA writes those three files into a chosen folder; export raw copies the
capture folder.

## 9. Firmware gap
`LIGHTHOUSE_GNSSReciever.ino` today sends only status lines over USB and writes UBX to the SD card. Positions
and per-receiver signal data reach the app only from replayed logs until the firmware forwards frames over USB
with a receiver tag. LAB-SPEC-002 defines that output; the app already decodes it.
