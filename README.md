# Quantum-Bridge API 🌉

[Quantum-Bridge](https://github.com/sumeyyenuresin/quantum-bridge) kütüphanesini HTTP üzerinden sunan bir **FastAPI** servisi.
OpenQASM ile bir devre gönderirsin; servis devrenin PennyLane karşılığını ve bu çevirinin birebir doğru olduğunun sayısal kanıtını,
parametrelere göre gradyanlı beklenen değerleri ya da gürültülü bir simülasyonda **sıfır-gürültü ekstrapolasyonu (ZNE)** sonucunu döndürür.
Her istek ve sonucu **PostgreSQL**'e kaydedilir, daha sonra tekrar sorgulanabilir.

*A FastAPI service for Quantum-Bridge: exact Qiskit → PennyLane translation, gradients and zero-noise extrapolation over HTTP, with job history in PostgreSQL. Dockerized, tested on SQLite and PostgreSQL in CI.*

[![CI](https://github.com/sumeyyenuresin/quantum-bridge-api/actions/workflows/ci.yml/badge.svg)](https://github.com/sumeyyenuresin/quantum-bridge-api/actions/workflows/ci.yml)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

## Uç noktalar

| Metot | Yol | Ne yapar |
|---|---|---|
| `POST` | `/v1/translate` | Devreyi PennyLane'e çevirir, kapı listesini ve eşdeğerlik doğrulamasını döndürür |
| `POST` | `/v1/expectation` | Bir Pauli gözleminin beklenen değeri ve her parametreye göre gradyanı |
| `POST` | `/v1/zne` | Depolarizasyon gürültüsüyle simülasyon + ZNE; ideal değerle karşılaştırma |
| `GET` | `/v1/jobs` | Son istekler (`?kind=zne&limit=10`) |
| `GET` | `/v1/jobs/{id}` | Tek bir isteğin girdisi ve sonucu |
| `GET` | `/health` | Servis durumu |

Etkileşimli dokümantasyon: servis çalışırken `http://localhost:8000/docs`.

## Çalıştırma

**Docker ile (API + PostgreSQL):**

```bash
git clone https://github.com/sumeyyenuresin/quantum-bridge-api.git
cd quantum-bridge-api
docker compose up --build
```

**Docker olmadan (SQLite ile):**

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## Örnekler

**Çeviri ve doğrulama.** Resmî PennyLane-Qiskit eklentisinin kontrol ve hedef kübitleri ters çevirdiği `cu3` kapısı ([pennylane-qiskit#730](https://github.com/PennyLaneAI/pennylane-qiskit/issues/730)) burada birebir doğru çevrilir:

```bash
curl -X POST localhost:8000/v1/translate -H 'content-type: application/json' -d '{
  "qasm": "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[2];\ncu3(0.3,0.7,1.1) q[1],q[0];\n"
}'
```

```json
{
  "num_qubits": 2,
  "parameters": [],
  "conversion": {"controlled": 1},
  "by_gate": {"cu3": "controlled"},
  "operations": [{"name": "C(U3)", "wires": [1, 0], "params": [0.3, 0.7, 1.1]}],
  "verification": {"equivalent": true, "max_abs_error": 0.0, "method": "unitary"}
}
```

**Gradyan.** OpenQASM 3 ile parametreli bir devre:

```bash
curl -X POST localhost:8000/v1/expectation -H 'content-type: application/json' -d '{
  "qasm": "OPENQASM 3.0;\ninclude \"stdgates.inc\";\ninput float theta;\nqubit[2] q;\nry(theta) q[0];\ncx q[0], q[1];\n",
  "observable": "ZI",
  "parameters": {"theta": 0.7}
}'
# {"value": 0.7648, "gradient": {"theta": -0.6442}}
```

**Sıfır-gürültü ekstrapolasyonu:**

```bash
curl -X POST localhost:8000/v1/zne -H 'content-type: application/json' -d '{
  "qasm": "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\ncx q[0],q[1];\ncx q[0],q[1];\n",
  "observable": "ZZ",
  "noise": {"p1": 0.005, "p2": 0.03}
}'
```

```json
{
  "mitigated": 0.9696,
  "unmitigated": 0.8154,
  "ideal": 1.0,
  "scale_factors": [1.0, 3.0, 5.0],
  "noisy_values": [0.8154, 0.5647, 0.3911],
  "method": "richardson",
  "error_reduction": 6.08
}
```

Bu örnekte ZNE, gürültünün yol açtığı hatayı yaklaşık **6 kat** azaltıyor.

## Tasarım

- **Katmanlar:** `schemas.py` (Pydantic doğrulama), `service.py` (kuantum işlemleri, HTTP'den bağımsız), `main.py` (uç noktalar), `models.py` + `db.py` (SQLAlchemy 2.0)
- **Engellemeyen istekler:** Hesaplamalar `run_in_threadpool` ile olay döngüsünün dışında çalışır, uzun bir ZNE isteği diğerlerini bekletmez
- **Sınırlar:** Kübit sayısı, QASM uzunluğu ve atış sayısı `QBAPI_` önekli ortam değişkenleriyle sınırlanır (varsayılan: 12 kübit)
- **Hatalar:** Hatalı istekler `400` (geçersiz QASM, eksik parametre), çevrilemeyen işlemler `422` döner; başarısız istekler de `job_id` ile kaydedilir

| Ortam değişkeni | Varsayılan |
|---|---|
| `QBAPI_DATABASE_URL` | `sqlite:///./qbridge_api.db` |
| `QBAPI_MAX_QUBITS` | `12` |
| `QBAPI_MAX_QASM_CHARS` | `20000` |
| `QBAPI_MAX_SHOTS` | `100000` |

## Testler

```bash
pip install -r requirements-dev.txt
pytest -v
```

GitHub Actions; ruff ile lint ve format kontrolü yapar, 14 testi hem SQLite hem PostgreSQL üzerinde çalıştırır,
ayrıca Docker imajını derleyip `docker compose` ile ayağa kaldırarak uç noktaları dener.

## Lisans

MIT
