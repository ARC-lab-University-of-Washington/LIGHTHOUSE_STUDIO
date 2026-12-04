# GN-2026-11-14: LIGHTHOUSE Studio constants

- High-precision GGA lines in LIGHTHOUSE 07212026 Postcard/SFE_Postcard_260722_014323.txt are 90 characters,
  above the NMEA 0183 limit of 82; MAX_SENTENCE_LEN_CHARS is 120.
- The same log holds about 2 KB per 0.5 s epoch (GGA, RMC, GLL, VTG, GSA, GSV); REPLAY_CHUNK_BYTES is 2048.
- LIGHTHOUSE_GNSSReciever 2026-04-27 gps0.ubx holds only UBX-RXM-RAWX and UBX-RXM-SFRBX, no NAV-PVT.
- A laptop lists fewer than 256 serial ports; MAX_PORTS_ND is 256.
