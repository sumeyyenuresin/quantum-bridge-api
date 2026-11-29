import math

import pytest

BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n'
PARAM_QASM3 = """OPENQASM 3.0;
include "stdgates.inc";
input float theta;
qubit[2] q;
ry(theta) q[0];
cx q[0], q[1];
"""
CU3 = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncu3(0.3,0.7,1.1) q[1],q[0];\n'


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_translate_bell(client):
    r = client.post("/v1/translate", json={"qasm": BELL})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["num_qubits"] == 2
    assert [op["name"] for op in body["operations"]][:2] == ["Hadamard", "CNOT"]
    assert body["operations"][1]["wires"] == [0, 1]
    assert body["verification"]["equivalent"] is True


def test_translate_keeps_control_and_target(client):
    """The case the official plugin gets wrong (PennyLaneAI/pennylane-qiskit#730)."""
    r = client.post("/v1/translate", json={"qasm": CU3})
    assert r.status_code == 200, r.text
    assert r.json()["verification"]["equivalent"] is True


def test_translate_parametric_qasm3(client):
    r = client.post("/v1/translate", json={"qasm": PARAM_QASM3, "parameters": {"theta": 0.5}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["parameters"] == ["theta"]
    ry = body["operations"][0]
    assert ry["name"] == "RY" and ry["params"] == [pytest.approx(0.5)]


def test_expectation_and_gradient(client):
    theta = 0.7
    r = client.post(
        "/v1/expectation",
        json={"qasm": PARAM_QASM3, "observable": "ZI", "parameters": {"theta": theta}},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # <Z> on qubit 1 after RY(theta) and CX is cos(theta)
    assert body["value"] == pytest.approx(math.cos(theta))
    assert body["gradient"]["theta"] == pytest.approx(-math.sin(theta))


def test_expectation_with_shots_has_no_gradient(client):
    r = client.post("/v1/expectation", json={"qasm": BELL, "observable": "ZZ", "shots": 200})
    assert r.status_code == 200, r.text
    assert r.json()["value"] == pytest.approx(1.0)
    assert r.json()["gradient"] == {}


def test_zne_reduces_error(client):
    qasm = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\n' + "cx q[0],q[1];\n" * 6
    r = client.post(
        "/v1/zne",
        json={"qasm": qasm, "observable": "ZZ", "noise": {"p1": 0.0, "p2": 0.02}},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ideal"] == pytest.approx(1.0)
    assert body["unmitigated"] < 1.0
    assert abs(body["mitigated"] - 1.0) < abs(body["unmitigated"] - 1.0)
    assert body["error_reduction"] > 1


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"qasm": "this is not qasm"}, "Could not parse"),
        ({"qasm": BELL, "parameters": {"phi": 1.0}}, "Unknown parameters"),
        (
            {"qasm": 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[20];\nh q[0];\n'},
            "at most",
        ),
    ],
)
def test_bad_requests_are_rejected_and_recorded(client, payload, message):
    r = client.post("/v1/translate", json=payload)
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert message in detail["error"]
    job = client.get(f"/v1/jobs/{detail['job_id']}").json()
    assert job["status"] == "failed"


def test_observable_validation(client):
    r = client.post("/v1/expectation", json={"qasm": BELL, "observable": "ZQ"})
    assert r.status_code == 422
    r = client.post("/v1/expectation", json={"qasm": BELL, "observable": "ZZZ"})
    assert r.status_code == 400


def test_missing_parameter_for_expectation(client):
    r = client.post("/v1/expectation", json={"qasm": PARAM_QASM3, "observable": "ZZ"})
    assert r.status_code == 400
    assert "Missing values" in r.json()["detail"]["error"]


def test_job_history(client):
    client.post("/v1/translate", json={"qasm": BELL})
    client.post("/v1/expectation", json={"qasm": BELL, "observable": "ZZ"})
    jobs = client.get("/v1/jobs").json()
    assert [j["kind"] for j in jobs] == ["expectation", "translate"]
    assert all(j["status"] == "succeeded" for j in jobs)

    only = client.get("/v1/jobs", params={"kind": "translate"}).json()
    assert len(only) == 1
    fetched = client.get(f"/v1/jobs/{only[0]['id']}").json()
    assert fetched["result"]["num_qubits"] == 2


def test_unknown_job_is_404(client):
    assert client.get("/v1/jobs/does-not-exist").status_code == 404
