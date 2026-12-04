# runtime (Layer 2)

Stream handling, fusion and the session the app drives.

- `stream_decoder.py`: splits the USB stream into UBX frames and text lines per receiver.
- `receiver_fusion.py`: inverse-variance mean of the receivers and the fused GGA sentence.
- `byte_sources.py`: board serial port and recorded-log replay.
- `studio_session.py`: connect, poll, capture, map projection and export.
- `session_library.py`: lists, describes and copies recorded sessions from the SD card or a folder.
- `tile_store.py`: map tile addresses and the on-disk tile cache for offline maps.
- `display_text.py`: every label, row and map command the window shows for a snapshot.
