"""Frozen 2.7.71 default SocketNetwork framing, independent of game messages.

The header is two big-endian uint32 values: body byte length, then opaque
message ID. The length excludes the eight-byte header. Local size/deadline
limits are defensive policies, not claims about the official server limits.
No protocol IDs, body serialization, authentication or game state are inferred.
"""

import asyncio
import math
import struct
from dataclasses import dataclass

PROFILE = "cn-android-2.7.71-socket-frame-v1"
HEADER = struct.Struct(">II")
HEADER_SIZE = HEADER.size
MAX_NATIVE_PAYLOAD = 2**31 - 1 - HEADER_SIZE
DEFAULT_MAX_PAYLOAD = 8 * 1024 * 1024
DEFAULT_MAX_FEED = 128 * 1024


class FrameError(ValueError):
    """Invalid or incomplete framing; never includes the message body."""


class FrameTooLarge(FrameError):
    pass


class TruncatedFrame(FrameError):
    pass


class FrameClosed(FrameError):
    pass


def _limit(value):
    if type(value) is not int or not 0 <= value <= MAX_NATIVE_PAYLOAD:
        raise ValueError("Frame body limit must fit the frozen client's signed total length")
    return value


@dataclass(frozen=True)
class Frame:
    message_id: int
    payload: bytes

    def __post_init__(self):
        if type(self.message_id) is not int or not 0 <= self.message_id <= 0xFFFFFFFF:
            raise ValueError("Frame message ID must be a uint32")
        if type(self.payload) is not bytes:
            raise TypeError("Frame payload must be immutable bytes")


def decode_header(header: bytes, *, max_payload=DEFAULT_MAX_PAYLOAD):
    limit = _limit(max_payload)
    if type(header) is not bytes or len(header) != HEADER_SIZE:
        raise ValueError("Frame header must contain exactly eight bytes")
    size, ident = HEADER.unpack(header)
    if size > limit:
        raise FrameTooLarge(f"Frame body length {size} exceeds configured limit {limit}")
    return size, ident


def encode_frame(frame: Frame, *, max_payload=DEFAULT_MAX_PAYLOAD):
    limit = _limit(max_payload)
    if type(frame) is not Frame:
        raise TypeError("A validated Frame is required")
    size = len(frame.payload)
    if size > limit:
        raise FrameTooLarge(f"Frame body length {size} exceeds configured limit {limit}")
    return HEADER.pack(size, frame.message_id) + frame.payload


class FrameDecoder:
    """Per-stream bounded reassembly for fragmented and coalesced TCP reads.

    A framing failure poisons this decoder. Callers must close that connection
    rather than search for a new header in untrusted body bytes. A failed feed
    returns no partial result, including complete frames earlier in that feed.
    """

    def __init__(self, *, max_payload=DEFAULT_MAX_PAYLOAD, max_feed=DEFAULT_MAX_FEED):
        self.max_payload = _limit(max_payload)
        if type(max_feed) is not int or not HEADER_SIZE <= max_feed <= MAX_NATIVE_PAYLOAD:
            raise ValueError("Feed bound must be a positive bounded byte count")
        self.max_feed = max_feed
        self.closed = self.failed = False
        self._header = bytearray()
        self._body = bytearray()
        self._expected = self._ident = None

    @property
    def buffered_bytes(self):
        return len(self._header) + len(self._body)

    @property
    def pending(self):
        return bool(self._header) or self._expected is not None

    def _reset_frame(self):
        self._header.clear()
        self._body.clear()
        self._expected = self._ident = None

    def _poison(self):
        self._reset_frame()
        self.closed = self.failed = True

    def feed(self, data: bytes):
        if self.closed:
            raise FrameClosed("Frame decoder is closed")
        if type(data) is not bytes:
            raise TypeError("TCP chunks must be immutable bytes")
        if len(data) > self.max_feed:
            raise ValueError("Split oversized local read chunks before feeding the decoder")
        frames, position = [], 0
        try:
            while position < len(data):
                if self._expected is None:
                    count = min(HEADER_SIZE - len(self._header), len(data) - position)
                    self._header.extend(data[position:position + count])
                    position += count
                    if len(self._header) != HEADER_SIZE:
                        continue
                    self._expected, self._ident = decode_header(bytes(self._header), max_payload=self.max_payload)
                    self._header.clear()
                    if self._expected == 0:
                        frames.append(Frame(self._ident, b""))
                        self._reset_frame()
                else:
                    count = min(self._expected - len(self._body), len(data) - position)
                    self._body.extend(data[position:position + count])
                    position += count
                    if len(self._body) == self._expected:
                        frames.append(Frame(self._ident, bytes(self._body)))
                        self._reset_frame()
        except FrameError:
            self._poison()
            raise
        return tuple(frames)

    def finish(self):
        if self.failed:
            raise FrameClosed("Frame decoder failed")
        if self.pending:
            self._poison()
            raise TruncatedFrame("Connection ended inside a frame")
        self.closed = True


class FramedStream:
    """Serialized async frame I/O; creates no listener or successful game join."""

    def __init__(self, reader, writer, *, frame_timeout: float, max_payload=DEFAULT_MAX_PAYLOAD):
        if type(frame_timeout) not in (int, float) or not math.isfinite(frame_timeout) or frame_timeout <= 0:
            raise ValueError("Frame timeout must be a finite positive duration")
        self.reader, self.writer = reader, writer
        self.frame_timeout, self.max_payload = float(frame_timeout), _limit(max_payload)
        self.closed = self.failed = False
        self._read_lock, self._write_lock = asyncio.Lock(), asyncio.Lock()

    def _abort(self):
        self.failed = True
        self.close()

    def close(self):
        self.closed = True
        self.writer.close()

    async def wait_closed(self):
        try:
            async with asyncio.timeout(self.frame_timeout):
                await self.writer.wait_closed()
        except (OSError, TimeoutError):
            pass  # The local connection has already been closed.

    async def receive(self):
        async with self._read_lock:
            if self.closed:
                if self.failed:
                    raise FrameClosed("Frame stream failed")
                return None
            try:
                async with asyncio.timeout(self.frame_timeout):
                    try:
                        header = await self.reader.readexactly(HEADER_SIZE)
                    except asyncio.IncompleteReadError as error:
                        if not error.partial:
                            self.close()
                            return None
                        raise TruncatedFrame("Connection ended inside the frame header") from error
                    size, ident = decode_header(header, max_payload=self.max_payload)
                    try:
                        payload = await self.reader.readexactly(size)
                    except asyncio.IncompleteReadError as error:
                        raise TruncatedFrame("Connection ended inside the frame body") from error
                return Frame(ident, payload)
            except (FrameError, TimeoutError, OSError, asyncio.CancelledError):
                self._abort()
                raise

    async def send(self, frame: Frame):
        # Invalid local input writes nothing and does not corrupt a live peer.
        encoded = encode_frame(frame, max_payload=self.max_payload)
        async with self._write_lock:
            if self.closed:
                raise FrameClosed("Frame stream is closed")
            try:
                async with asyncio.timeout(self.frame_timeout):
                    self.writer.write(encoded)
                    await self.writer.drain()
            except (TimeoutError, OSError, asyncio.CancelledError):
                self._abort()
                raise
