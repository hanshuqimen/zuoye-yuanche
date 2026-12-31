import asyncio
from dataclasses import FrozenInstanceError

import pytest

from terralocal.server.protocol.socket_frames import (
    HEADER_SIZE,
    MAX_NATIVE_PAYLOAD,
    Frame,
    FrameClosed,
    FrameDecoder,
    FramedStream,
    FrameTooLarge,
    TruncatedFrame,
    decode_header,
    encode_frame,
)

# Authored independent big-endian vectors; no official IDs or game payloads.
EMPTY = bytes.fromhex("00000000 12345678")
ABC = bytes.fromhex("00000003 00000002 414243")


def test_explicit_wire_vectors_use_body_length_and_big_endian_uint32():
    assert HEADER_SIZE == 8
    assert decode_header(EMPTY) == (0, 0x12345678)
    assert encode_frame(Frame(0x12345678, b"")) == EMPTY
    assert encode_frame(Frame(2, b"ABC")) == ABC
    assert FrameDecoder().feed(ABC + EMPTY) == (Frame(2, b"ABC"), Frame(0x12345678, b""))


@pytest.mark.parametrize("split", range(len(ABC) + 1))
def test_every_header_and_body_split_is_reassembled_without_early_delivery(split):
    decoder = FrameDecoder()
    first = decoder.feed(ABC[:split])
    assert first == ((Frame(2, b"ABC"),) if split == len(ABC) else ())
    second = decoder.feed(ABC[split:])
    assert first + second == (Frame(2, b"ABC"),)
    assert decoder.buffered_bytes == 0 and not decoder.pending
    decoder.finish()
    assert decoder.closed and not decoder.failed


def test_bytewise_binary_payload_coalescing_and_peer_isolation():
    data = bytes(range(256))
    wire = bytes.fromhex("00000100 ffffffff") + data
    first, other = FrameDecoder(), FrameDecoder()
    received = ()
    for byte in wire:
        received += first.feed(bytes([byte]))
        assert other.feed(b"") == ()
    assert received == (Frame(0xFFFFFFFF, data),)
    assert other.feed(EMPTY + ABC) == (Frame(0x12345678, b""), Frame(2, b"ABC"))
    assert first.feed(EMPTY + ABC[:9]) == (Frame(0x12345678, b""),)
    assert first.pending and first.buffered_bytes == 1
    assert first.feed(ABC[9:]) == (Frame(2, b"ABC"),)


@pytest.mark.parametrize("prefix", range(1, len(ABC)))
def test_EOF_inside_header_or_body_fails_and_cannot_be_resynchronized(prefix):
    decoder = FrameDecoder()
    assert decoder.feed(ABC[:prefix]) == ()
    with pytest.raises(TruncatedFrame):
        decoder.finish()
    assert decoder.closed and decoder.failed and decoder.buffered_bytes == 0
    with pytest.raises(FrameClosed):
        decoder.feed(ABC)


def test_exact_limit_and_oversized_header_rejection_before_body_allocation():
    decoder = FrameDecoder(max_payload=3)
    assert decoder.feed(ABC) == (Frame(2, b"ABC"),)
    with pytest.raises(FrameTooLarge):
        decoder.feed(bytes.fromhex("ffffffff 00000001"))
    assert decoder.failed and decoder.buffered_bytes == 0
    assert FrameDecoder(max_payload=0).feed(EMPTY) == (Frame(0x12345678, b""),)
    with pytest.raises(FrameTooLarge):
        encode_frame(Frame(1, b"abcd"), max_payload=3)


def test_bad_tail_yields_no_partial_return_and_closes_only_that_decoder():
    decoder = FrameDecoder(max_payload=3)
    with pytest.raises(FrameTooLarge):
        decoder.feed(ABC + bytes.fromhex("00000004 00000001"))
    assert decoder.closed and decoder.failed
    assert FrameDecoder().feed(ABC) == (Frame(2, b"ABC"),)


@pytest.mark.parametrize("value", [True, -1, 1.0, MAX_NATIVE_PAYLOAD + 1])
def test_invalid_limits_are_not_coerced_or_allowed_to_overflow_native_total_length(value):
    with pytest.raises(ValueError):
        FrameDecoder(max_payload=value)
    with pytest.raises(ValueError):
        encode_frame(Frame(1, b""), max_payload=value)


@pytest.mark.parametrize("value", [True, -1, 2**32, 1.0])
def test_message_ID_is_strict_uint32(value):
    with pytest.raises(ValueError):
        Frame(value, b"")


def test_frames_are_immutable_and_caller_misuse_does_not_poison_decoder():
    frame = Frame(2, b"ABC")
    with pytest.raises(FrozenInstanceError):
        frame.message_id = 3
    with pytest.raises(TypeError):
        Frame(1, bytearray(b"secret"))
    decoder = FrameDecoder(max_feed=8)
    with pytest.raises(ValueError):
        decoder.feed(ABC)
    with pytest.raises(TypeError):
        decoder.feed("not bytes")
    assert not decoder.pending and not decoder.failed
    assert decoder.feed(ABC[:8]) == ()
    assert decoder.feed(ABC[8:]) == (frame,)


class Writer:
    def __init__(self):
        self.closed = False
        self.data = bytearray()

    def write(self, data):
        self.data.extend(data)

    async def drain(self):
        pass

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass


def test_async_receive_clean_EOF_and_truncated_body_have_distinct_lifecycles():
    async def run():
        reader, writer = asyncio.StreamReader(), Writer()
        peer = FramedStream(reader, writer, frame_timeout=1)
        reader.feed_data(EMPTY + ABC[:9])
        reader.feed_eof()
        assert await peer.receive() == Frame(0x12345678, b"")
        with pytest.raises(TruncatedFrame):
            await peer.receive()
        assert writer.closed and peer.failed
        with pytest.raises(FrameClosed):
            await peer.receive()
        clean_reader, clean_writer = asyncio.StreamReader(), Writer()
        clean = FramedStream(clean_reader, clean_writer, frame_timeout=1)
        clean_reader.feed_eof()
        assert await clean.receive() is None and await clean.receive() is None
        assert clean.closed and not clean.failed

    asyncio.run(run())


def test_absolute_deadline_covers_header_and_body_and_rejects_reuse():
    async def run():
        reader, writer = asyncio.StreamReader(), Writer()
        peer = FramedStream(reader, writer, frame_timeout=.25)
        async def delayed():
            await asyncio.sleep(.15)
            reader.feed_data(ABC[:8])
            await asyncio.sleep(.15)
            reader.feed_data(ABC[8:])

        sender = asyncio.create_task(delayed())
        try:
            with pytest.raises(TimeoutError):
                await peer.receive()
            assert writer.closed and peer.failed
        finally:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)

    asyncio.run(run())


def test_cancelled_partial_receive_closes_the_stream():
    async def run():
        reader, writer = asyncio.StreamReader(), Writer()
        peer = FramedStream(reader, writer, frame_timeout=1)
        reader.feed_data(ABC[:8])
        pending = asyncio.create_task(peer.receive())
        await asyncio.sleep(0)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert peer.failed and writer.closed

    asyncio.run(run())


def test_send_serializes_concurrent_frames_and_local_rejection_writes_nothing():
    async def run():
        writer = Writer()
        peer = FramedStream(asyncio.StreamReader(), writer, frame_timeout=1, max_payload=3)
        with pytest.raises(FrameTooLarge):
            await peer.send(Frame(1, b"long"))
        assert not writer.data and not peer.closed
        await asyncio.gather(peer.send(Frame(2, b"ABC")), peer.send(Frame(0x12345678, b"")))
        assert bytes(writer.data) == ABC + EMPTY
        peer.close()
        await peer.wait_closed()

    asyncio.run(run())


def test_real_loopback_TCP_exchanges_authored_frames_without_a_game_endpoint():
    async def run():
        completed = asyncio.get_running_loop().create_future()
        async def handle(reader, writer):
            peer = FramedStream(reader, writer, frame_timeout=2)
            try:
                assert await peer.receive() == Frame(2, b"ABC")
                assert await peer.receive() == Frame(0x12345678, b"")
                await peer.send(Frame(9, b"reply"))
                completed.set_result(True)
            except BaseException as error:
                completed.set_exception(error)
            finally:
                peer.close()
                await peer.wait_closed()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
            try:
                wire = ABC + EMPTY
                for chunk in (wire[:1], wire[1:7], wire[7:10], wire[10:]):
                    writer.write(chunk)
                    await writer.drain()
                    await asyncio.sleep(0)
                async with asyncio.timeout(3):
                    assert await reader.readexactly(13) == bytes.fromhex("00000005 00000009 7265706c79")
                    assert await completed is True
            finally:
                writer.close()
                await writer.wait_closed()
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(run())


def test_cancelled_send_closes_after_queued_bytes_and_prevents_reuse():
    class BlockedWriter(Writer):
        async def drain(self):
            await asyncio.Event().wait()

    async def run():
        writer = BlockedWriter()
        peer = FramedStream(asyncio.StreamReader(), writer, frame_timeout=1)
        pending = asyncio.create_task(peer.send(Frame(2, b"ABC")))
        await asyncio.sleep(0)
        assert bytes(writer.data) == ABC
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert peer.failed and writer.closed
        with pytest.raises(FrameClosed):
            await peer.send(Frame(1, b""))

    asyncio.run(run())


def test_malformed_client_is_closed_without_body_read_and_other_TCP_client_still_works():
    async def run():
        results = asyncio.Queue()
        async def handle(reader, writer):
            peer = FramedStream(reader, writer, frame_timeout=1, max_payload=3)
            try:
                frame = await peer.receive()
                assert frame == Frame(2, b"ABC")
                await peer.send(Frame(0x12345678, b""))
                await results.put("accepted")
            except FrameTooLarge:
                await results.put("oversized")
            finally:
                peer.close()
                await peer.wait_closed()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        try:
            port = server.sockets[0].getsockname()[1]
            async with asyncio.timeout(3):
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.write(bytes.fromhex("00000004 00000001"))  # Header only: rejected before reading body.
                await writer.drain()
                assert await reader.read() == b""
                assert await results.get() == "oversized"
                writer.close()
                await writer.wait_closed()
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.write(ABC)
                await writer.drain()
                assert await reader.readexactly(8) == EMPTY
                assert await results.get() == "accepted"
                writer.close()
                await writer.wait_closed()
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(run())
