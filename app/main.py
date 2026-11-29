"""Quantum-Bridge API: Qiskit <-> PennyLane translation, gradients and ZNE over HTTP."""

import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Annotated

import qbridge as qb
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import service
from .db import Base, engine, get_session
from .models import Job
from .schemas import (
    ExpectationRequest,
    ExpectationResult,
    JobOut,
    TranslateRequest,
    TranslateResult,
    ZNERequest,
    ZNEResultOut,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(
    title="Quantum-Bridge API",
    version="0.1.0",
    description=(
        "Send a circuit in OpenQASM and get back its exact PennyLane translation, "
        "expectation values with gradients, or a zero-noise-extrapolated estimate. "
        "Powered by [Quantum-Bridge](https://github.com/sumeyyenuresin/quantum-bridge)."
    ),
    lifespan=lifespan,
)

SessionDep = Annotated[Session, Depends(get_session)]


async def _run_job(kind: str, req, fn: Callable, session: Session):
    """Runs `fn(req)` off the event loop and stores the outcome as a Job."""
    start = time.perf_counter()
    try:
        result = await run_in_threadpool(fn, req)
        status, error, code = "succeeded", None, None
    except service.CircuitError as exc:
        result, status, error, code = None, "failed", str(exc), 400
    except qb.QBridgeError as exc:
        result, status, error, code = None, "failed", str(exc), 422

    job = Job(
        kind=kind,
        status=status,
        request=req.model_dump(),
        result=result.model_dump() if result is not None else None,
        error=error,
        duration_ms=(time.perf_counter() - start) * 1000,
    )
    session.add(job)
    session.commit()

    if code is not None:
        raise HTTPException(status_code=code, detail={"error": error, "job_id": job.id})
    return result, job.id


@app.get("/health")
def health():
    return {"status": "ok", "qbridge": qb.__version__}


@app.post("/v1/translate", response_model=TranslateResult, tags=["circuits"])
async def translate(req: TranslateRequest, session: SessionDep):
    """Translate a Qiskit circuit to PennyLane and (optionally) prove the result is exact."""
    result, _ = await _run_job("translate", req, service.translate, session)
    return result


@app.post("/v1/expectation", response_model=ExpectationResult, tags=["circuits"])
async def expectation(req: ExpectationRequest, session: SessionDep):
    """Expectation value of a Pauli observable, with the gradient for each parameter."""
    result, _ = await _run_job("expectation", req, service.expectation, session)
    return result


@app.post("/v1/zne", response_model=ZNEResultOut, tags=["error mitigation"])
async def zne(req: ZNERequest, session: SessionDep):
    """Simulate the circuit with depolarizing noise and apply zero-noise extrapolation."""
    result, _ = await _run_job("zne", req, service.zne, session)
    return result


@app.get("/v1/jobs", response_model=list[JobOut], tags=["history"])
def list_jobs(
    session: SessionDep,
    kind: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Most recent requests first."""
    query = select(Job).order_by(Job.created_at.desc()).limit(limit)
    if kind:
        query = query.where(Job.kind == kind)
    return session.scalars(query).all()


@app.get("/v1/jobs/{job_id}", response_model=JobOut, tags=["history"])
def get_job(job_id: str, session: SessionDep):
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job
