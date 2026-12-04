# tests (Layer 3)

- `verify_lab_standard.py`: LAB-CODE-001 static verifier, copied from the standard, Section 13.
- `frame_builders.py`: byte builders the tests share (UBX, LAB-SPEC-002 and GGA) and the error-message check.
- `test_<module>.py`: one file per production module in `core/`, `models/` and `runtime/`, with a test for
  each public function and each documented error.
