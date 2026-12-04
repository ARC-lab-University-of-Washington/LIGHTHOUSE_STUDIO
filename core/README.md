# core (Layer 0)

Pure byte-level primitives, standard library only.

- `ubx_frame.py`: UBX Fletcher checksum and reading one frame at a sync pair.
- `nmea_checksum.py`: NMEA 0183 XOR checksum and sentence validity.
- `lhs_frame.py`: reading one LAB-SPEC-002 USB frame at a preamble.
