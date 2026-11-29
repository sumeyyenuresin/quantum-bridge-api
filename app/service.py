"""Quantum work behind the endpoints: parsing, translation, expectation values and ZNE."""

import numpy as np
import pennylane as qml
import qbridge as qb
from pennylane import numpy as pnp
from qiskit import QuantumCircuit, qasm2, qasm3

from .config import get_settings
from .schemas import (
    ExpectationRequest,
    ExpectationResult,
    Operation,
    TranslateRequest,
    TranslateResult,
    Verification,
    ZNERequest,
    ZNEResultOut,
)


class CircuitError(ValueError):
    """The request describes a circuit the service cannot accept (bad QASM, too big...)."""


def parse_qasm(text: str) -> QuantumCircuit:
    settings = get_settings()
    if len(text) > settings.max_qasm_chars:
        raise CircuitError(f"QASM is longer than {settings.max_qasm_chars} characters")
    try:
        if "OPENQASM 3" in text:
            qc = qasm3.loads(text)
        else:
            qc = qasm2.loads(text, custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
    except Exception as exc:  # the two parsers raise different exception types
        raise CircuitError(f"Could not parse QASM: {exc}") from exc
    if qc.num_qubits == 0:
        raise CircuitError("The circuit has no qubits")
    if qc.num_qubits > settings.max_qubits:
        raise CircuitError(
            f"The circuit has {qc.num_qubits} qubits; this service accepts at most "
            f"{settings.max_qubits}"
        )
    return qc


def _check_parameters(qc: QuantumCircuit, values: dict[str, float], required: bool) -> list[str]:
    names = [p.name for p in qc.parameters]
    unknown = sorted(set(values) - set(names))
    if unknown:
        raise CircuitError(f"Unknown parameters {unknown}; the circuit has {names}")
    missing = [n for n in names if n not in values]
    if required and missing:
        raise CircuitError(f"Missing values for parameters {missing}")
    return names


def _bind(qc: QuantumCircuit, values: dict[str, float]) -> QuantumCircuit:
    by_name = {p.name: p for p in qc.parameters}
    return qc.assign_parameters({by_name[k]: v for k, v in values.items()})


def _operations(circuit: qb.PennyLaneCircuit, values: dict[str, float]) -> list[Operation]:
    tape = qml.tape.make_qscript(circuit.apply)(values)
    ops = []
    for op in tape.operations:
        params = [float(p) for p in op.parameters if np.ndim(p) == 0]
        ops.append(Operation(name=op.name, wires=[int(w) for w in op.wires], params=params))
    return ops


def translate(req: TranslateRequest) -> TranslateResult:
    qc = parse_qasm(req.qasm)
    names = _check_parameters(qc, req.parameters, required=False)
    circuit = qb.to_pennylane(qc)

    verification = None
    if req.verify:
        res = qb.verify(qc, values=req.parameters or None)
        verification = Verification(
            equivalent=res.equivalent, max_abs_error=res.max_abs_error, method=res.method
        )

    # Operations can only be listed with concrete numbers; parameters default to 0.
    values = {n: req.parameters.get(n, 0.0) for n in names}
    return TranslateResult(
        num_qubits=qc.num_qubits,
        parameters=names,
        conversion=dict(circuit.report.counts),
        by_gate=dict(circuit.report.by_gate),
        operations=_operations(circuit, values),
        verification=verification,
    )


def _check_observable(qc: QuantumCircuit, observable: str) -> None:
    if len(observable) != qc.num_qubits:
        raise CircuitError(
            f"Observable '{observable}' has {len(observable)} terms but the circuit has "
            f"{qc.num_qubits} qubits"
        )


def expectation(req: ExpectationRequest) -> ExpectationResult:
    settings = get_settings()
    if req.shots is not None and req.shots > settings.max_shots:
        raise CircuitError(f"shots must be at most {settings.max_shots}")
    qc = parse_qasm(req.qasm)
    names = _check_parameters(qc, req.parameters, required=True)
    _check_observable(qc, req.observable)

    node = qb.to_qnode(qc, observable=req.observable, shots=req.shots)
    args = [pnp.array(req.parameters[n], requires_grad=True) for n in names]
    value = float(node(*args))

    gradient: dict[str, float] = {}
    if names and req.shots is None:
        grads = qml.grad(node)(*args)  # differentiates every requires_grad argument
        grads = grads if isinstance(grads, tuple) else (grads,)
        gradient = {n: float(g) for n, g in zip(names, grads, strict=True)}
    return ExpectationResult(value=value, gradient=gradient)


def zne(req: ZNERequest) -> ZNEResultOut:
    qc = parse_qasm(req.qasm)
    _check_parameters(qc, req.parameters, required=True)
    _check_observable(qc, req.observable)
    if min(req.scale_factors) < 1:
        raise CircuitError("scale factors must be >= 1")

    bound = _bind(qc, req.parameters)
    bound.remove_final_measurements()
    executor = qb.depolarizing_executor(
        req.observable,
        p1=req.noise.p1,
        p2=req.noise.p2,
        readout=req.noise.readout,
        shots=req.shots,
    )
    res = qb.zne(bound, executor, req.scale_factors, req.method, return_result=True)
    ideal = qb.ideal_executor(req.observable)(bound)

    mitigated_error = abs(res.value - ideal)
    reduction = abs(res.unmitigated - ideal) / mitigated_error if mitigated_error > 1e-12 else None
    return ZNEResultOut(
        mitigated=res.value,
        unmitigated=res.unmitigated,
        ideal=ideal,
        scale_factors=[float(s) for s in res.scale_factors],
        noisy_values=[float(v) for v in res.noisy_values],
        method=res.method,
        error_reduction=reduction,
    )
