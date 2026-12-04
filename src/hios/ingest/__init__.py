"""Ingest edge: MLLP framing, HL7 v2 ER7 parsing, and (later) the listener.

Pure string/byte logic lives here; database writes live in hios.db.repository.
Vocabulary normalisation (OBX-11 -> curated result_status) happens once, at parse.
"""
