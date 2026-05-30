# Scalable Code Execution Platform

A production-grade, scalable, secure, asynchronous code execution engine supporting Python, Java, C++, and JavaScript.

## Architecture

```
┌──────────┐     ┌──────────────┐     ┌─────┐     ┌─────┐
│  Client   │────▶│  FastAPI API  │────▶│  S3  │     │Redis│
│ (Browser) │◀───│              │────▶│     │     │     │
└──────────┘     └──────┬───────┘     └─────┘     └──┬──┘
                        │                             │
                   ┌────▼────┐                        │
                   │   SQS   │                        │
                   │  Queue  │                        │
                   └────┬────┘                        │
                        │                             │
                   ┌────▼──────────────────────┐      │
                   │       Worker(s)           │──────┘
                   │  ┌─────────────────────┐  │
                   │  │  Docker Sandbox      │  │
                   │  │  (Isolated Container)│  │
                   │  └─────────────────────┘  │
                   └───────────┬───────────────┘
                               │
                        ┌──────▼──────┐
                        │ PostgreSQL  │
                        └─────────────┘
```

## Execution Flow

```
1. Client POST /api/v1/submissions {language, source_code}
2. API validates → uploads source to S3 → creates DB record (PENDING)
3. Publishes execution message to SQS → status becomes QUEUED
4. Worker polls SQS → picks up message → status becomes PROCESSING
5. Worker downloads source from S3
6. Worker executes in isolated Docker container (network disabled, CPU/mem limits)
7. Captures stdout, stderr, exit code, execution time, memory usage
8. Stores result in DB + Redis cache
9. Client polls GET /api/v1/submissions/{id} for result
```

## Sequence Diagram

```
Client              API                S3          SQS         Worker          Docker         DB/Redis
  │                  │                  │            │            │               │              │
  │─POST /submit────▶│                  │            │            │               │              │
  │                  │──upload code────▶│            │            │               │              │
  │                  │◀─────s3_key──────│            │            │               │              │
  │                  │──────────────────────────────────────────────────────────────▶INSERT───────│
  │                  │──publish msg─────────────────▶│            │               │              │
  │◀──{id, QUEUED}───│                  │            │            │               │              │
  │                  │                  │            │            │               │              │
  │                  │                  │            │◀─poll──────│               │              │
  │                  │                  │            │──message──▶│               │              │
  │                  │                  │◀───download─────────────│               │              │
  │                  │                  │───code────▶│            │               │              │
  │                  │                  │            │            │──run in───────▶│              │
  │                  │                  │            │            │◀──result───────│              │
  │                  │                  │            │            │───────────────────▶UPDATE─────│
  │                  │                  │            │            │               │              │
  │─GET /submit/{id}▶│                  │            │            │               │              │
  │                  │◀──────────────────────────────────────────────────────────────read────────│
  │◀──{COMPLETED}────│                  │            │            │               │              │
```

## Design Patterns

| Pattern | Where Used | Why |
|---------|-----------|-----|
| **Strategy** | `BaseExecutor` + language executors | Each language has different compile/run commands; swap at runtime |
| **Factory** | `ExecutorFactory` | Centralizes executor creation; adding a language = 1 class + 1 registration |
| **Repository** | `SubmissionRepository`, etc. | Decouples business logic from SQLAlchemy queries |
| **Dependency Injection** | FastAPI `Depends()` | Testable, loosely coupled service layer |
| **Unit of Work** | DB session management | Transaction boundary per request |

## Database Schema

```
┌─────────────┐     ┌──────────────────┐     ┌───────────────────┐
│  languages   │     │   submissions    │     │ execution_results │
├─────────────┤     ├──────────────────┤     ├───────────────────┤
│ id (PK)     │◀────│ language_id (FK) │     │ id (PK)           │
│ name        │     │ id (PK)          │────▶│ submission_id(FK) │
│ display_name│     │ language_name    │     │ stdout            │
│ extension   │     │ status           │     │ stderr            │
│ docker_image│     │ s3_source_key    │     │ exit_code         │
│ compile_cmd │     │ source_code_size │     │ execution_time_ms │
│ run_command │     │ retry_count      │     │ memory_used_mb    │
│ is_active   │     │ max_retries      │     │ error_message     │
│ created_at  │     │ created_at       │     │ created_at        │
└─────────────┘     │ updated_at       │     └───────────────────┘
                    └───────┬──────────┘
                            │
              ┌─────────────▼───────────┐     ┌────────────────────┐
              │  submission_events      │     │ dead_letter_events │
              ├─────────────────────────┤     ├────────────────────┤
              │ id (PK)                 │     │ id (PK)            │
              │ submission_id (FK)      │     │ submission_id      │
              │ from_status             │     │ queue_message_id   │
              │ to_status               │     │ message_body       │
              │ message                 │     │ error_reason       │
              │ created_at              │     │ retry_count        │
              └─────────────────────────┘     │ created_at         │
                                              │ processed          │
                                              └────────────────────┘
```

## Failure Handling

| Scenario | Handling |
|----------|----------|
| Worker crash | SQS visibility timeout expires → message re-delivered to another worker |
| Docker failure | Caught in sandbox → submission marked FAILED → retry via SQS |
| S3 download failure | Caught → FAILED status → retry via SQS redelivery |
| Compilation failure | Exit code 2 detected → COMPILATION_ERROR status |
| Runtime exception | Non-zero exit code → RUNTIME_ERROR status |
| Timeout | Docker container killed → TIMEOUT status |
| Max retries exceeded | Message moves to DLQ → recorded in dead_letter_events |

## Quick Start

### Prerequisites
- Docker & Docker Compose
- Python 3.13+

### Setup

```bash
# 1. Copy environment file
cp .env.example .env

# 2. Build executor images
chmod +x scripts/build-images.sh
./scripts/build-images.sh

# 3. Start all services
docker compose up -d

# 4. Run migrations (done automatically by docker compose)
# Or manually: alembic upgrade head

# 5. Open browser
open http://localhost:8000
```

### Local Development (without Docker Compose)

```bash
# Start infrastructure
docker compose up -d postgres redis floci

# Install dependencies
pip install -r requirements.txt

# Run migrations
alembic upgrade head

# Start API server
uvicorn app.main:app --reload --port 8000

# Start worker (separate terminal)
python -m app.workers.worker
```

### API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/submissions` | Submit code for execution |
| GET | `/api/v1/submissions/{id}` | Get submission details + result |
| GET | `/api/v1/submissions` | List submissions (paginated) |
| GET | `/api/v1/health` | Health check (all services) |
| GET | `/api/v1/workers/stats` | Queue and worker statistics |

## Redis Cache Strategy

| Key Pattern | TTL | Purpose |
|------------|-----|---------|
| `submission:status:{id}` | 5 min | Cache submission status for fast polling |
| `submission:result:{id}` | 1 hour | Cache execution results |
| `worker:lock:{id}` | 2 min | Prevent duplicate processing across workers |

## Adding a New Language

1. Create executor class in `app/executors/languages.py`:
```python
class RustExecutor(BaseExecutor):
    def get_docker_image(self) -> str:
        return "codeexec-rust:latest"
    def get_file_extension(self) -> str:
        return ".rs"
    def get_compile_command(self, filename: str) -> str | None:
        return f"rustc -o /code/solution {filename}"
    def get_run_command(self, filename: str) -> str:
        return "/code/solution"
```

2. Register in `app/executors/factory.py`:
```python
_executors = {
    ...
    "rust": RustExecutor,
}
```

3. Add Docker image in `docker/rust/Dockerfile` and seed the language in `app/main.py`.
