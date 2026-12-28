import pytest

from ailene.engine import rank_m311_decisions
from ailene.m311_population import MAX_LANES, M311Lane, rank_m311_population


def population(count=4, assignments=None, vectors=None):
    assignments = assignments or {}
    vectors = vectors or [(1.0, 0.0)] * count
    return [
        M311Lane(i, assignments.get(i, {}), tuple(vectors[i]))
        for i in range(count)
    ]


def test_small_population_is_valid_and_boolean_verified():
    cnf = ((1, 2), (-1, 2), (1, -2))
    ranked = rank_m311_decisions(cnf, population(2, {0: {1: True}, 1: {1: False}}),
                                 ((1.0, 0.0), (0.0, 1.0)))
    assert len(ranked) == 2
    assert ranked[0].lane_id == 0
    assert ranked[0].solved
    assert ranked[0].remaining_clauses == 0
    assert ranked[-1].contradiction


def test_eigenspace_participation_changes_rank_after_equal_pruning():
    cnf = ((1, 2), (-1, 2))
    vectors = [(0.0, 1.0)] * 4
    vectors[0] = (1.0, 0.0)
    ranked = rank_m311_population(cnf, population(4, vectors=vectors), ((1.0, 0.0),))
    assert ranked[0].lane_id == 0
    assert ranked[0].eigenspace_participation == 1.0


def test_population_does_not_require_1000_lanes():
    assert len(rank_m311_population(((1,),), population(1), ((1.0, 0.0),))) == 1


def test_population_rejects_empty_and_over_capacity():
    with pytest.raises(ValueError, match="between 1 and"):
        rank_m311_population(((1,),), [], ())
    with pytest.raises(ValueError, match="between 1 and"):
        rank_m311_population(((1,),), population(MAX_LANES + 1), ())


def test_non_orthonormal_eigenspace_basis_is_rejected():
    with pytest.raises(ValueError, match="orthonormal"):
        rank_m311_population(((1,),), population(2), ((1.0, 0.0), (1.0, 0.0)))


def test_m311_rank_api_accepts_demand_sized_population():
    from fastapi.testclient import TestClient
    from ailene.api import app

    client = TestClient(app)
    body = {
        "clauses": [[1, 2], [-1, 2], [1, -2]],
        "lanes": [
            {"lane_id": 0, "assignments": {1: True}, "eigenvector": [1.0, 0.0]},
            {"lane_id": 1, "assignments": {}, "eigenvector": [0.0, 1.0]},
        ],
        "eigenspace_basis": [[1.0, 0.0], [0.0, 1.0]],
    }
    response = client.post("/api/m311/rank", json=body)
    assert response.status_code == 200
    payload = response.json()
    assert payload["lane_count"] == 2
    assert payload["ranked"][0]["solved"] is True
