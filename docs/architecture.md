# Architecture

```text
board USB serial / recorded log
        |
runtime/byte_sources.py        SerialByteSource, ReplayByteSource
        |
runtime/stream_decoder.py      UBX frames and text lines -> ReceiverState x 5
   uses core/ubx_frame.py, core/nmea_checksum.py, models/ubx_messages.py, models/nmea_messages.py
        |
runtime/receiver_fusion.py     inverse-variance mean -> FusedFix + GGA sentence
        |
runtime/studio_session.py      poll, capture, map projection, export -> SessionSnapshot
        |
runtime/display_text.py        SessionSnapshot -> every label, row and map command
        |
app/lighthouse_studio.py       window; shows SessionSnapshot, owns no equations
```

| Equation or algorithm | Module | Source |
| :--- | :--- | :--- |
| UBX 8-bit Fletcher checksum | `core/ubx_frame.py` | u-blox UBX-22008968, Sec. 3.4 |
| NMEA XOR checksum | `core/nmea_checksum.py` | NMEA 0183 v4.11, Sec. 5.2.1 |
| NAV-PVT and RAWX field scaling | `models/ubx_messages.py` | u-blox UBX-22008968, Sec. 3.15.13, 3.17.6 |
| ddmm.mmmm to decimal degrees | `models/nmea_messages.py` | NMEA 0183 v4.11, Sec. 6.3 |
| sigma = HDOP x UERE | `runtime/receiver_fusion.py` | Kaplan & Hegarty, 3rd Ed., Sec. 11.2.1 |
| Inverse-variance (BLUE) mean | `runtime/receiver_fusion.py` | Kay, Vol. I, 1993, Sec. 6.5 |
| Local equirectangular map | `runtime/studio_session.py` | Snyder, USGS PP 1395, 1987, Sec. 12 |

Reading order: see the end of `README.md`.
