"""Chunked Boolean encoding for the AILENE IV M-311 trade space.

This module encodes admissibility facts, not prices or executable quotes.  The
same canonical factor order is used by the independent verifier.  Chunks are
lossless slices of one global Boolean state; chunk boundaries never reset or
reinterpret variable identity.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import Sequence

CHUNK_BITS = 256
FACTOR_NAMES = (
    "chain_supported",
    "asset_pair_supported",
    "venue_supported",
    "direction_supported",
    "liquidity_sufficient",
    "fees_known",
    "gas_cost_known",
    "sponsorship_available",
    "execution_enabled",
    "route_policy_allowed",
)


@dataclass(frozen=True)
class TradeSpaceCandidate:
    candidate_id: str
    chain_supported: bool
    asset_pair_supported: bool
    venue_supported: bool
    direction_supported: bool
    liquidity_sufficient: bool
    fees_known: bool
    gas_cost_known: bool
    sponsorship_available: bool
    execution_enabled: bool
    route_policy_allowed: bool


@dataclass(frozen=True)
class BooleanChunk:
    chunk_index: int
    start_bit: int
    stop_bit: int
    bits: str


@dataclass(frozen=True)
class EncodedTradeSpace:
    candidate_ids: tuple[str, ...]
    factor_names: tuple[str, ...]
    bit_count: int
    chunks: tuple[BooleanChunk, ...]
    state_sha256: str


def _candidate_bits(candidate: TradeSpaceCandidate) -> tuple[bool, ...]:
    values = tuple(getattr(candidate, name) for name in FACTOR_NAMES)
    if any(type(value) is not bool for value in values):
        raise ValueError("every trade-space factor must be a Boolean")
    return values


def encode_trade_space(
    candidates: Sequence[TradeSpaceCandidate],
    *,
    chunk_bits: int = CHUNK_BITS,
) -> EncodedTradeSpace:
    """Encode candidates into contiguous, lossless Boolean chunks.

    Complexity is O(F) time and O(F) bits, where F is candidate_count * 10.
    The chunk size affects storage/transport only, never the logical state.
    """
    if type(chunk_bits) is not int or chunk_bits <= 0:
        raise ValueError("chunk_bits must be a positive integer")
    ids = tuple(candidate.candidate_id for candidate in candidates)
    if any(not isinstance(value, str) or not value for value in ids):
        raise ValueError("candidate_id values must be non-empty strings")
    if len(set(ids)) != len(ids):
        raise ValueError("candidate_id values must be unique")

    state = tuple(
        bit
        for candidate in candidates
        for bit in _candidate_bits(candidate)
    )
    bit_string = "".join("1" if bit else "0" for bit in state)
    chunks = tuple(
        BooleanChunk(
            chunk_index=index,
            start_bit=start,
            stop_bit=min(start + chunk_bits, len(bit_string)),
            bits=bit_string[start : start + chunk_bits],
        )
        for index, start in enumerate(range(0, len(bit_string), chunk_bits))
    )
    return EncodedTradeSpace(
        candidate_ids=ids,
        factor_names=FACTOR_NAMES,
        bit_count=len(state),
        chunks=chunks,
        state_sha256=sha256(bit_string.encode("ascii")).hexdigest(),
    )


def verify_trade_space_encoding(
    candidates: Sequence[TradeSpaceCandidate],
    encoded: EncodedTradeSpace,
) -> bool:
    """Independently reconstruct and verify the canonical Boolean state."""
    if encoded.factor_names != FACTOR_NAMES:
        return False
    if encoded.candidate_ids != tuple(candidate.candidate_id for candidate in candidates):
        return False
    try:
        expected = encode_trade_space(candidates, chunk_bits=max(
            (chunk.stop_bit - chunk.start_bit for chunk in encoded.chunks),
            default=CHUNK_BITS,
        ))
    except (TypeError, ValueError):
        return False
    if encoded.bit_count != expected.bit_count:
        return False
    if encoded.chunks != expected.chunks:
        return False
    return encoded.state_sha256 == expected.state_sha256
