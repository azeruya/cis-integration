# Clinical Information System (CIS) Integration

[![CIS Continuous Integration](https://github.com/azeruya/cis-integration/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/azeruya/cis-integration/actions/workflows/ci.yml)

A backend integration system designed to facilitate data exchange between Mindray medical devices and a Hospital Information System (HIS) through HL7 messaging and REST APIs.

## Features

- HL7 v2 ADT and ORU message processing
- TCP-based HL7 communication using MLLP
- Patient, admission, and location matching
- Clinical observation storage and retrieval
- Idempotent message processing and duplicate prevention
- Transactional outbox, retry, and reconciliation mechanisms
- Authenticated REST APIs
- Automated unit, integration, and regression testing
- Containerized development environment
- Continuous integration with GitHub Actions

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, FastAPI, Asyncio |
| Database | PostgreSQL, asyncpg |
| Integration | HL7 v2, MLLP, REST APIs |
| Testing | Pytest |
| Containerization | Docker, Docker Compose |
| Continuous Integration | GitHub Actions |

## System Architecture

```mermaid
flowchart LR
    A[Mindray eGateway] -->|HL7 ORU| B[HL7 Listener]
    C[Hospital Information System] -->|ADT via REST API| D[FastAPI]
    B --> E[(PostgreSQL)]
    D --> E
    C -->|Observation retrieval| D
    E --> F[Outbound ADT Worker]
    F -->|HL7 ADT| G[Mindray M-Connect]
```

## Running with Docker

### Prerequisites

- Docker
- Docker Compose
- Git
- Python 3 for running the optional local smoke-test script

### 1. Clone the repository

```bash
git clone https://github.com/azeruya/cis-integration.git
cd cis-integration
```

### 2. Configure the development environment

Generate separate local Docker credentials:

```bash
(
  umask 077
  printf 'CIS_DOCKER_DB_PASSWORD=%s\n' "$(openssl rand -hex 24)"
  printf 'CIS_DOCKER_SIMRS_API_KEY=%s\n' "$(openssl rand -hex 24)"
) > .env.docker
```

Skip this step if `.env.docker` already exists.

Do not commit actual environment credentials to Git.

### 3. Start application services

```bash
docker compose --env-file .env.docker up -d --build --wait
```

Docker Compose manages three services:

| Service | Responsibility | Host port |
|---|---|---|
| api | FastAPI REST service | 18000 |
| listener | HL7 TCP listener | 12575 |
| db | PostgreSQL database | Internal only |

The Docker environment uses a separate database named
`cis_db_docker`.

The initial schema and numbered database migrations are
automatically applied when a fresh database volume is created.

### 4. Verify service availability

Check container status:

```bash
docker compose --env-file .env.docker ps
```

API health:

```bash
curl http://127.0.0.1:18000/api/v1/health
```

Database readiness:

```bash
curl http://127.0.0.1:18000/api/v1/health/ready
```

Swagger documentation:

http://localhost:18000/docs

### 5. Run the HL7 smoke test

```bash
python3 scripts/docker_smoke_test.py
```

The script sends a synthetic ORU message and verifies the
successful HL7 acknowledgment.

Because the synthetic patient is not registered, the observation
may correctly be recorded as unmatched.

### 6. View service logs

```bash
docker compose --env-file .env.docker logs -f
```

### 7. Stop the application

```bash
docker compose --env-file .env.docker down
```

The PostgreSQL named volume preserves database contents.

Warning: using `down -v` removes the associated Docker volumes
and their stored data.

## Continuous Integration

The GitHub Actions workflow automatically runs on pushes and
pull requests.

The workflow performs:

1. Repository checkout
2. Docker image building
3. Automated application testing with Pytest
4. Temporary PostgreSQL database initialization
5. Database schema and migration verification
6. API readiness verification
7. Synthetic HL7 ingestion testing
8. Database persistence verification
9. Temporary container and volume cleanup

A failed check causes the workflow to report a failure.

Database-specific regression suites remain separately configurable
because some require dedicated database names and explicit opt-in.

The CI pipeline uses isolated test environments and does not
deploy to or connect to hospital infrastructure.

## Development Status

This project is under ongoing development and integration testing.

Docker Compose currently provides a local development and
verification environment. The outbound ADT worker can be run
separately and is not included in this Compose configuration.

Hospital deployment requires environment-specific configuration,
network authorization, database backup procedures, security
review, and integration acceptance testing.

Only synthetic or appropriately de-identified data should be
used in development and automated testing environments.