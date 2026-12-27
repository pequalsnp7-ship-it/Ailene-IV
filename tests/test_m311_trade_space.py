from dataclasses import replace

from ailene.m311_trade_space import (
    CHUNK_BITS,
    TradeSpaceCandidate,
    encode_trade_space,
    verify_trade_space_encoding,
)


def candidate(index: int) -> TradeSpaceCandidate:
    return TradeSpaceCandidate(
        candidate_id=f"route-{index}",
        chain_supported=True,
        asset_pair_supported=True,
        venue_supported=index % 2 == 0,
        direction_supported=True,
        liquidity_sufficient=True,
        fees_known=True,
        gas_cost_known=True,
        sponsorship_available=True,
        execution_enabled=True,
        route_policy_allowed=True,
    )


def test_boolean_state_is_losslessly_chunked_and_independently_verified():
    candidates = [candidate(i) for i in range(30)]
    encoded = encode_trade_space(candidates)
    assert encoded.bit_count == 300
    assert len(encoded.chunks) == 2
    assert encoded.chunks[0].start_bit == 0
    assert encoded.chunks[0].stop_bit == CHUNK_BITS
    assert encoded.chunks[1].start_bit == CHUNK_BITS
    assert verify_trade_space_encoding(candidates, encoded)


def test_chunk_size_does_not_change_canonical_boolean_state():
    candidates = [candidate(i) for i in range(30)]
    a = encode_trade_space(candidates, chunk_bits=64)
    b = encode_trade_space(candidates, chunk_bits=256)
    assert a.bit_count == b.bit_count
    assert a.state_sha256 == b.state_sha256
    assert "".join(chunk.bits for chunk in a.chunks) == "".join(
        chunk.bits for chunk in b.chunks
    )


def test_verifier_rejects_mutated_chunk():
    candidates = [candidate(i) for i in range(3)]
    encoded = encode_trade_space(candidates)
    altered_first = replace(encoded.chunks[0], bits="0" + encoded.chunks[0].bits[1:])
    altered = replace(encoded, chunks=(altered_first,))
    assert not verify_trade_space_encoding(candidates, altered)
