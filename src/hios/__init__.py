"""Health data interoperability and ETL simulator (hios).

A synthetic-data-only laboratory pipeline: HL7 v2 messages are landed raw,
normalised, quality-gated and projected into a curated PostgreSQL store with
a FHIR R4B read facade and an authenticated web console.
"""

__version__ = "0.1.0"
