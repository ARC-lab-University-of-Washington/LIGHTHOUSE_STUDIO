# LAB-SPEC-002: What the LIGHTHOUSE board sends over USB (protocol version 1)

Audience: the firmware developer. The desktop app (LIGHTHOUSE Studio) is a separate development tree and already
reads this protocol (`core/lhs_frame.py`, `models/lhs_messages.py`, `runtime/stream_decoder.py`). Words in
capitals (MUST, SHOULD, MAY) follow RFC 2119.

## 1. Purpose
Today the board writes receiver data to the SD card and prints only text status over USB, so a connected
computer cannot show position, signal quality or IMU data live. This document defines one USB output stream
that carries all of it, tagged by source, so the app can show five receivers and two IMUs at once.

## 2. Link
- USB CDC serial device (the port that appears as `/dev/cu.usbmodem*`). Baud rate is ignored by USB CDC; the
  app opens it at 921600.
- Direction in version 1: board to computer only. The board MUST ignore bytes it receives.
- SD card logging is unchanged and has priority. Sending to USB MUST NOT block or slow SD logging. If the
  computer is not reading, the board drops USB frames and counts them (Section 5.4, `usb_dropped`).
- The board starts sending when its sensors are powered (button 1). Nothing has to be requested.

## 3. Frame
Every message is one frame. All multi-byte integers are little-endian.

| Offset | Size | Field | Value |
| :--- | :--- | :--- | :--- |
| 0 | 4 | preamble | `AE 54 48 52` |
| 4 | 1 | type | Section 4 |
| 5 | 1 | source | receiver 0 to 4, IMU 0 to 1, otherwise 0 |
| 6 | 1 | sequence | one counter for all frames, +1 per frame sent, wraps 255 to 0 |
| 7 | 2 | length | payload length N in bytes, 0 to 2056 |
| 9 | N | payload | Section 5 |
| 9+N | 2 | checksum | CK_A, CK_B |

Checksum: the 8-bit Fletcher algorithm of the u-blox UBX protocol (UBX-22008968, Sec. 3.4), computed over
bytes 4 to 8+N (type through the last payload byte):

```c
uint8_t ck_a = 0, ck_b = 0;
for (i = 4; i < 9 + N; i++) { ck_a += frame[i]; ck_b += ck_a; }
```

A dropped frame (Section 2) MUST still consume a sequence number, so the app can count the gap.
Receiver numbering: source 0 to 3 are the UART receivers GPS1 to GPS4, source 4 is the I2C/SPI receiver GPS5.

## 4. Frame types

| Type | Name | Source | Rate | Required |
| :--- | :--- | :--- | :--- | :--- |
| `0x01` | GNSS_UBX | receiver | as received | MUST for UBX-NAV-PVT; MAY for others |
| `0x02` | GNSS_NMEA | receiver | as received | MAY |
| `0x03` | IMU | IMU | 10 Hz per IMU | SHOULD |
| `0x04` | STATUS | 0 | 1 Hz | MUST |
| `0x05` | INFO | 0 | at start, then every 10 s | MUST |
| `0x06` | LOG | 0 | on event | MAY |
| `0x80` to `0xFF` | reserved for computer-to-board commands | | | not in version 1 |

The app ignores a type it does not know, so new types can be added without breaking older apps.

## 5. Payloads

### 5.1 GNSS_UBX (`0x01`)
One complete UBX frame exactly as the receiver sent it, from `B5 62` through its own two checksum bytes.
- Each receiver MUST be configured to output UBX-NAV-PVT at 1 Hz or faster (5 Hz preferred), and the board
  MUST forward every NAV-PVT. This is what puts a position on the map.
- UBX-RXM-RAWX SHOULD be forwarded at 1 Hz per receiver (decimate if the receiver outputs faster) so the app
  can show signal strength. UBX-RXM-SFRBX need not be forwarded. The SD card still gets everything.
- A frame MUST reach USB within 100 ms of its last byte arriving from the receiver.

### 5.2 GNSS_NMEA (`0x02`)
One NMEA sentence in ASCII from `$` through the two checksum digits, without CR or LF. Only needed for a
receiver that cannot output UBX-NAV-PVT; then GGA at 1 Hz or faster is the minimum.

### 5.3 IMU (`0x03`), 22 bytes
| Offset | Type | Field | Unit |
| :--- | :--- | :--- | :--- |
| 0 | u32 | timestamp_ms | ms since boot, same clock as STATUS |
| 4 | i16 x 3 | accel x, y, z | raw counts |
| 10 | i16 x 3 | gyro x, y, z | raw counts |
| 16 | i16 x 3 | mag x, y, z | raw counts |

These are the same fields as `ImuSample` in `RECON_DAQ.ino` without the magic and id. The SD card keeps the
full 100 Hz; USB carries every tenth sample. Full-scale ranges go in INFO (Section 5.5).

### 5.4 STATUS (`0x04`), 52 bytes
| Offset | Type | Field | Meaning |
| :--- | :--- | :--- | :--- |
| 0 | u32 | uptime_ms | ms since boot |
| 4 | u8 | state | bit 0 sensors powered (button 1), bit 1 capturing to SD (button 2), bit 2 data transfer mode (button 3), bit 3 SD card mounted, bit 4 SD write error |
| 5 | u8 | reserved | 0 |
| 6 | u32 | sd_free_mb | free space on the SD card, MB |
| 10 | u32 x 5 | rx_frames | UBX frames with a valid checksum since boot, per receiver |
| 30 | u16 x 5 | rx_bad | UBX frames rejected since boot, per receiver; saturates at 65535 |
| 40 | u32 x 2 | imu_samples | IMU samples read since boot, per IMU |
| 48 | u32 | usb_dropped | USB frames dropped because the computer was not reading |

### 5.5 INFO (`0x05`)
UTF-8 text, one `key=value` per line, lines separated by LF. Required keys:

```text
proto=1
fw=<firmware version, e.g. 0.4.0>
hw=<board revision, e.g. LIGHTHOUSEv3>
serial=<unique board id>
session=<name of the SD session folder, empty when not capturing>
accel_fs_g=<accelerometer full scale in g, e.g. 4>
gyro_fs_dps=<gyro full scale in deg/s, e.g. 500>
```

Unknown keys are shown as text by the app, so keys can be added freely.

### 5.6 LOG (`0x06`)
One line of UTF-8 text without a line ending, for the messages the firmware prints today
(`[SD] Mounted at /fs`, `[IMU0] init OK`). The app shows them in its console.

## 6. Plain text
Bytes outside a frame are treated as plain text lines and shown in the console, so `Serial.println` during
bring-up does no harm. Finished firmware SHOULD send text as LOG frames.

## 7. Bandwidth
With NAV-PVT at 5 Hz and RAWX at 1 Hz on five receivers, plus two IMUs at 10 Hz, STATUS and INFO, the
stream is about 15 kB/s. USB full-speed CDC carries far more.

## 8. Test vectors
The app must decode these exactly; the firmware developer can use them to check the checksum code.

STATUS frame, sequence 7 (63 bytes): uptime 123456 ms, state `0x0B`, 30000 MB free, rx_frames
1000/1001/1002/1003/1004, rx_bad 0/1/0/0/2, imu_samples 12340/12341, usb_dropped 3.

```text
AE 54 48 52 04 00 07 34 00 40 E2 01 00 0B 00 30
75 00 00 E8 03 00 00 E9 03 00 00 EA 03 00 00 EB
03 00 00 EC 03 00 00 00 00 01 00 00 00 00 00 02
00 34 30 00 00 35 30 00 00 03 00 00 00 82 B5
```

LOG frame, sequence 8, text `[SD] Mounted at /fs`:

```text
AE 54 48 52 06 00 08 13 00 5B 53 44 5D 20 4D 6F
75 6E 74 65 64 20 61 74 20 2F 66 73 89 94
```

A larger simulated stream, and the Python that builds frames, are in the app repository
(`tests/test_lhs_stream.py`, function `build_lhs_frame`).

## 9. Acceptance
1. Connect the board, power the sensors, open LIGHTHOUSE Studio and press Connect.
2. Sensor Health shows GPS1 to GPS5 and both IMUs green within 5 s, and the device row shows the firmware
   version and SD free space.
3. With sky view, the Map shows a position within 2 s of the receivers reporting a 3D fix.
4. The app's "link gaps" and "rejected" counts stay at 0 for 10 minutes while capturing to SD.
5. SD logs recorded with USB connected and with USB unplugged are the same size per second, within 1 %.

## 10. Recorded sessions on the SD card
The SD card holds every session ever recorded (over 200 hours fit), and the user must be able to pick any of
them in the app, not only the last one. Requirements on the firmware:

1. One folder per session at the root of the card, named `<PREFIX>_<NNNN>` with a number that only goes up
   (today: `LIGHTHOUSE_0001`, `LIGHTHOUSE_0002`). The board never deletes or renames a session by itself.
2. Each session folder holds its files directly (today: `uart0.ubx` to `uart3.ubx`, `spi.ubx`, `imu0.bin`,
   `imu1.bin`, `pps.csv`). File names may change; the app copies the folder whole.
3. Each receiver log MUST contain UBX-NAV-PVT at 1 Hz or faster. The app reads the session start time and
   duration from the first and last NAV-PVT, so the board needs no clock of its own.
4. Files are flushed at least every 10 s and closed when capture stops, so an unplugged board loses at most
   the last 10 s.
5. Data transfer mode (button 3): the board stops capture, closes the files, and presents the SD card to the
   computer as a read-only USB mass-storage drive. The app then lists the sessions straight from that drive
   (Tracks page, "Choose SD Card or Folder"). Leaving the mode returns the card to the firmware.

Reason for mass storage and not a transfer over the serial link: a long session is hundreds of megabytes
(a 14.9 h session in the 2026-05-30 card backup is 446 MB), which a drive copies in seconds on high-speed USB
and which needs no extra protocol. If the board cannot do mass storage, the fallback is to pull the card and
use a reader; the app works the same way. This choice is a recommendation and is open to the firmware
developer's review.

Acceptance: with 80 or more sessions on the card, the app lists them all with start time, duration and size,
and exports any chosen subset without changing the card.

## 11. Not in version 1
- Commands from the computer (start or stop capture, set rates, delete sessions). Type range `0x80` to `0xFF`
  is reserved.
- Fused NMEA generated on the board. In version 1 the app fuses the five receivers and writes the NMEA.
