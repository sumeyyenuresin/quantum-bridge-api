from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n'


class CircuitRequest(BaseModel):
    qasm: str = Field(..., description="Circuit in OpenQASM 2 or 3", examples=[BELL])
    parameters: dict[str, float] = Field(
        default_factory=dict, description="Values for the circuit's free parameters, by name"
    )


class TranslateRequest(CircuitRequest):
    verify: bool = Field(True, description="Numerically check that the translation is exact")


class Operation(BaseModel):
    name: str
    wires: list[int]
    params: list[float]


class Verification(BaseModel):
    equivalent: bool
    max_abs_error: float
    method: str


class TranslateResult(BaseModel):
    num_qubits: int
    parameters: list[str]
    conversion: dict[str, int] = Field(description="How many gates were mapped in each way")
    by_gate: dict[str, str]
    operations: list[Operation]
    verification: Verification | None


class ExpectationRequest(CircuitRequest):
    observable: str = Field(..., description="Pauli string, qubit 0 on the right", examples=["ZZ"])
    shots: int | None = Field(None, ge=1, description="Omit for the exact value")

    @field_validator("observable")
    @classmethod
    def pauli_only(cls, v: str) -> str:
        if not v or set(v.upper()) - set("IXYZ"):
            raise ValueError("observable must be a Pauli string made of I, X, Y and Z")
        return v.upper()


class ExpectationResult(BaseModel):
    value: float
    gradient: dict[str, float] = Field(description="d<O>/d(parameter), exact value only")


class Noise(BaseModel):
    p1: float = Field(1e-3, ge=0, le=1, description="Depolarizing probability after 1-qubit gates")
    p2: float = Field(1e-2, ge=0, le=1, description="Depolarizing probability after 2-qubit gates")
    readout: float = Field(0.0, ge=0, le=1)


class ZNERequest(ExpectationRequest):
    noise: Noise = Field(default_factory=Noise)
    scale_factors: list[float] = Field([1, 3, 5], min_length=2, max_length=8)
    method: Literal["richardson", "linear", "exponential"] = "richardson"


class ZNEResultOut(BaseModel):
    mitigated: float
    unmitigated: float
    ideal: float
    scale_factors: list[float]
    noisy_values: list[float]
    method: str
    error_reduction: float | None = Field(
        description="|unmitigated - ideal| / |mitigated - ideal|; above 1 means ZNE helped"
    )


class JobOut(BaseModel):
    id: str
    kind: str
    status: str
    request: dict
    result: dict | None
    error: str | None
    duration_ms: float
    created_at: datetime

    model_config = {"from_attributes": True}
