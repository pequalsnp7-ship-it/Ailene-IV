import pytest

from ailene.engine import rank_m311_decisions
from ailene.m311_population import LANE_COUNT, M311Lane, rank_m311_population


def population(assignments=None, vectors=None):
    assignments = assignments or {}
    vectors = vectors or [(1.0, 0.0)] * LANE_COUNT
    return [
        M311Lane(i, assignments.get(i, {}), tuple(vectors[i]))
        for i in range(LANE_COUNT)
    ]


def test_deep_pruning_drives_the_top_population_decision():
    cnf = ((1, 2), (-1, 2), (1, -2))
    lanes = population({0: {1: True}, 1: {1: False}})
    ranked = rank_m311_decisions(cnf, lanes, ((1.0, 0.0), (0.0, 1.0)))

    assert len(ranked) == LANE_COUNT
    assert ranked[0].lane_id == 0
    assert ranked[0].solved
    assert ranked[0].remaining_clauses == 0
    assert ranked[-1].contradiction


def test_eigenspace_participation_changes_rank_after_equal_pruning():
    cnf = ((1, 2), (-1, 2))
    vectors = [(0.0, 1.0)] * LANE_COUNT
    vectors[0] = (1.0, 0.0)
    vectors[1] = (0.0, 1.0)
    ranked = rank_m311_population(cnf, population(vectors=vectors), ((1.0, 0.0),))
    assert ranked[0].lane_id == 0
    assert ranked[0].eigenspace_participation == 1.0
    assert ranked[1].eigenspace_participation == 0.0


def test_population_requires_all_1000_lanes():
    with pytest.raises(ValueError, match="exactly 1000"):
        rank_m311_population(((1,),), population()[:999], ((1.0,),))


def test_non_orthonormal_eigenspace_basis_is_rejected():
    lanes = population()
    with pytest.raises(ValueError, match="orthonormal"):
        rank_m311_population(((1,),), lanes, ((1.0, 0.0), (1.0, 0.0)))


def test_m311_rank_api_routes_all_1000_lanes_through_engine():
    from fastapi.testclient import TestClient
    from ailene.api import app

    client = TestClient(app)
    body = {
        "clauses": [[1, 2], [-1, 2], [1, -2]],
        "lanes": [
            {"lane_id": i, "assignments": {1: True} if i == 0 else {},
             "eigenvector": [1.0, 0.0]}
            for i in range(LANE_COUNT)
        ],
        "eigenspace_basis": [[1.0, 0.0], [0.0, 1.0]],
    }
    response = client.post("/api/m311/rank", json=body)
    assert response.status_code == 200
    payload = response.json()
    assert payload["lane_count"] == LANE_COUNT
    assert payload["ranked"][0]["lane_id"] == 0
    assert payload["ranked"][0]["solved"] is True
