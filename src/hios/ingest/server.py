"""MLLP TCP listener: frames in -> land+stage -> ACK out.

Composes the ingest pieces:
    mllp.py       framing (SB/EB/CR)
    hl7.py        ORU^R01 -> StagedResultInput
    repository.py idempotent land -> stage (never commits)

The server owns the transaction boundary: exactly one commit per inbound
message. Parsing happens OUTSIDE the transaction so a parse failure still lands
the raw row (marked parse_failed) instead of rolling it away. A malformed or
failed message is answered with ACK AE and the connection stays open, because a
reject must never kill the listener.

All data is SYNTHETIC.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from sqlalchemy.orm import Session, sessionmaker

from hios.db.repository import land_message, set_ingest_status, stage_result
from hios.db.session import session_scope
from hios.ingest.hl7 import parse_oru_r01
from hios.ingest.mllp import (
    CR,
    EB,
    MllpFramingError,
    MshFields,
    build_ack,
    parse_msh_fields,
    unwrap_frame,
)

log = logging.getLogger(__name__)

TERMINATOR = EB + CR  # 0x1C 0x0D: only sequence that can end an MLLP frame

# Fallback header so we can still emit a well-formed AE when MSH is unreadable.
_FALLBACK_MSH = MshFields(
    field_sep="|",
    encoding_chars="|^&",
    sending_app="",
    sending_facility="",
    receiving_app="",
    receiving_facility="",
    datetime="",
    security="",
    message_type="ACK",
    control_id="",
    processing_id="P",
    version="2.5.1",
)


def _process_payload(payload: bytes, factory: sessionmaker[Session], peer: str) -> bytes:
    """Land + stage one message in a single transaction; return the ACK frame."""
    try:
        msh = parse_msh_fields(payload)
    except MllpFramingError:
        log.warning("unparseable MSH from %s", peer)
        return build_ack(_FALLBACK_MSH, "AE")

    text = payload.decode("ascii", errors="replace")
    try:
        records = parse_oru_r01(text)
    except ValueError:
        records = None  # parse failure: land raw, mark parse_failed, ACK AE

    try:
        with session_scope(factory) as session:
            landing = land_message(
                session,
                channel="hl7_mllp",
                source_system=msh.sending_app,
                external_control_id=msh.control_id,
                payload=text,
                transport_meta={"peer": peer},
            )
            if records is None:
                set_ingest_status(session, landing.message.id, "parse_failed")
            else:
                for record in records:
                    stage_result(session, landing.message.id, record)
                set_ingest_status(session, landing.message.id, "parsed")
    except Exception:  # noqa: BLE001 - listener must survive any bad message
        log.exception("failed to process control_id=%s from %s", msh.control_id, peer)
        return build_ack(msh, "AE")

    if records is None:
        log.warning("parse_failed control_id=%s from %s", msh.control_id, peer)
        return build_ack(msh, "AE")
    log.info("landed control_id=%s obx_count=%d from %s", msh.control_id, len(records), peer)
    return build_ack(msh, "AA")


async def _handle_client(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    factory: sessionmaker[Session],
) -> None:
    peer = str(writer.get_extra_info("peername"))
    try:
        while True:
            try:
                frame = await reader.readuntil(TERMINATOR)
            except asyncio.IncompleteReadError:
                break  # client closed cleanly
            except asyncio.LimitOverrunError:
                log.warning("oversized frame from %s; sending AE and closing", peer)
                writer.write(build_ack(_FALLBACK_MSH, "AE"))
                await writer.drain()
                break

            try:
                payload = unwrap_frame(frame)
            except MllpFramingError:
                log.warning("bad MLLP envelope from %s", peer)
                writer.write(build_ack(_FALLBACK_MSH, "AE"))
                await writer.drain()
                continue

            ack = _process_payload(payload, factory, peer)
            writer.write(ack)
            await writer.drain()
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()


async def serve(
    factory: sessionmaker[Session],
    host: str = "127.0.0.1",
    port: int = 0,
) -> asyncio.Server:
    """Start the MLLP listener. port=0 lets the OS choose (tests rely on this)."""
    return await asyncio.start_server(
        lambda reader, writer: _handle_client(reader, writer, factory),
        host,
        port,
    )
