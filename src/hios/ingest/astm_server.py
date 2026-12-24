"""ASTM E1381 TCP listener: frames in -> land+stage -> ACK/NAK out.

Composes the ingest pieces:
    astm.py       E1381 framing + the declared E1394 subset
    normalise.py  shared contract and normalisers
    repository.py idempotent land -> stage (never commits)

Transaction discipline mirrors the MLLP listener exactly: one commit per inbound
message, parsing OUTSIDE the transaction so a parse failure still lands the raw
row marked parse_failed. A bad message never kills the listener.

Two rejection levels, deliberately distinct:
* A frame whose CHECKSUM fails is a transport defect: reply NAK and land nothing.
  E1381 expects the sender to retransmit; corrupted bytes must not be banked.
* A frame that checksums but whose RECORDS do not parse is an application defect:
  land the raw row as parse_failed and reply ACK, exactly like the HL7 path.

All data is SYNTHETIC.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from sqlalchemy.orm import Session, sessionmaker

from hios.config import Settings
from hios.db.repository import land_message, set_ingest_status, stage_result
from hios.db.session import build_engine, build_session_factory, session_scope
from hios.ingest.astm import (
    ACK,
    CR,
    ENQ,
    EOT,
    LF,
    NAK,
    AstmFramingError,
    parse_header,
    parse_lis2a2,
    unwrap_frame,
)

log = logging.getLogger(__name__)

TERMINATOR = CR + LF  # only sequence that ends an E1381 frame


def _process_frame(frame: bytes, factory: sessionmaker[Session], peer: str) -> bytes:
    """Verify, land and stage one frame in a single transaction; return ACK or NAK."""
    try:
        text = unwrap_frame(frame)
    except AstmFramingError:
        log.warning("bad E1381 frame from %s; NAK, nothing landed", peer)
        return NAK

    try:
        header = parse_header(text)
    except AstmFramingError:
        log.warning("unparseable ASTM header from %s; NAK", peer)
        return NAK

    try:
        records = parse_lis2a2(text)
    except ValueError:
        records = None  # parse failure: land raw, mark parse_failed, still ACK

    try:
        with session_scope(factory) as session:
            landing = land_message(
                session,
                channel="lis2a2",
                source_system=header.sender,
                external_control_id=header.control_id,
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
        log.exception("failed to process control_id=%s from %s", header.control_id, peer)
        return NAK

    if records is None:
        log.warning("parse_failed control_id=%s from %s", header.control_id, peer)
    else:
        log.info(
            "landed control_id=%s result_count=%d from %s",
            header.control_id,
            len(records),
            peer,
        )
    return ACK


async def _handle_client(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    factory: sessionmaker[Session],
) -> None:
    peer = str(writer.get_extra_info("peername"))
    try:
        while True:
            try:
                control = await reader.readexactly(1)
            except asyncio.IncompleteReadError:
                break  # client closed cleanly

            if control == EOT:
                continue  # transmission ended; wait for the next ENQ
            if control != ENQ:
                log.warning("unexpected control byte %r from %s; NAK", control, peer)
                writer.write(NAK)
                await writer.drain()
                continue

            writer.write(ACK)  # accept the enquiry, then await the frame
            await writer.drain()

            try:
                frame = await reader.readuntil(TERMINATOR)
            except asyncio.IncompleteReadError:
                break
            except asyncio.LimitOverrunError:
                log.warning("oversized ASTM frame from %s; NAK and closing", peer)
                writer.write(NAK)
                await writer.drain()
                break

            writer.write(_process_frame(frame, factory, peer))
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
    """Start the ASTM listener. port=0 lets the OS choose (tests rely on this)."""
    return await asyncio.start_server(
        lambda reader, writer: _handle_client(reader, writer, factory),
        host,
        port,
    )


async def _main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = Settings()
    factory = build_session_factory(build_engine(settings))
    server = await serve(factory, host=settings.astm_host, port=settings.astm_port)
    async with server:
        await server.serve_forever()


def main() -> None:
    """Entry point for `python -m hios.ingest.astm_server`."""
    asyncio.run(_main())


if __name__ == "__main__":
    main()
