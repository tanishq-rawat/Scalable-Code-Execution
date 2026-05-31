# Scalable Code Execution Platform

A production-grade, scalable, secure, asynchronous code execution engine supporting Python, Java, C++, and JavaScript — with user authentication (email/password + Google OAuth) and JWT-based session management.

## Architecture

```
┌──────────┐     ┌──────────────┐     ┌─────┐     ┌─────┐
│  Client  │────▶│  FastAPI API │────▶│  S3 │     │Redis│
│ (Browser)│◀─── │              │────▶│     │     │     │
└──────────┘     └──────┬───────┘     └─────┘     └──┬──┘
                        │                            │
                   ┌────▼────┐                       │
                   │   SQS   │                       │
                   │  Queue  │                       │
                   └────┬────┘                       │
                        │                            │
                   ┌────▼──────────────────────┐     │
                   │       Worker(s)           │─────┘
                   │  ┌─────────────────────┐  │
                   │  │  Docker Sandbox     │  │
                   │  │ (Isolated Container)│  │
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
  │                  │──────────────────────────────────────────────────────────────▶INSERT──────│
  │                  │──publish msg─────────────────▶│            │               │              │
  │◀──{id, QUEUED}───│                  │            │            │               │              │
  │                  │                  │            │            │               │              │
  │                  │                  │            │◀─poll──────│               │              │
  │                  │                  │            │──message──▶│               │              │
  │                  │                  │◀───download─────────────│               │              │
  │                  │                  │───code────▶│            │               │              │
  │                  │                  │            │            │──run in───────▶│             │
  │                  │                  │            │            │◀──result───────│             │
  │                  │                  │            │            │───────────────────▶UPDATE────│
  │                  │                  │            │            │               │              │
  │─GET /submit/{id}▶│                  │            │            │               │              │
  │                  │◀──────────────────────────────────────────────────────────────read────────│
  │◀──{COMPLETED}────│                  │            │            │               │              │
```

## Authentication Flow

```
┌──────────┐                    ┌──────────────┐                  ┌────────────────┐
│  Client  │──POST /auth/signup─▶│  FastAPI API│──hash password──▶│  PostgreSQL    │
│          │◀──{user, tokens}───│              │◀─create user─────│  (users table) │
└──────────┘                    └──────────────┘                  └────────────────┘

┌──────────┐                     ┌──────────────┐                  ┌────────────────┐
│  Client  │──POST /auth/google─▶│  FastAPI API │──verify token──▶ │  Google OAuth  │
│          │◀──{user, tokens}────│              │◀─user info────── │  (tokeninfo)   │
└──────────┘                     └──────────────┘                  └────────────────┘

┌──────────┐                    ┌──────────────┐
│  Client  │──Authorization:    │  FastAPI API │
│          │  Bearer <JWT>─────▶│  (protected) │
└──────────┘                    └──────────────┘
```

**Token Strategy:**
- Access token: short-lived (30 min default), sent as `Bearer` header
- Refresh token: long-lived (7 days default), used to get new access tokens
- Stateless JWT — no server-side session store needed
- Google OAuth: ID token verified via Google's `tokeninfo` endpoint, then mapped to local user

## Design Patterns

| Pattern | Where Used | Why |
|---------|-----------|-----|
| **Strategy** | `BaseExecutor` + language executors | Each language has different compile/run commands; swap at runtime |
| **Factory** | `ExecutorFactory` | Centralizes executor creation; adding a language = 1 class + 1 registration |
| **Repository** | `SubmissionRepository`, `UserRepository` | Decouples business logic from SQLAlchemy queries |
| **Dependency Injection** | FastAPI `Depends()` | Testable, loosely coupled service layer |
| **Unit of Work** | DB session management | Transaction boundary per request |

## Database Schema

```
┌─────────────┐     ┌──────────────────┐     ┌───────────────────┐
│   users     │     │   submissions    │     │ execution_results │
├─────────────┤     ├──────────────────┤     ├───────────────────┤
│ id (PK)     │◀──┐ │ id (PK)          │────▶│ id (PK)           │
│ email       │   └─│ user_id (FK,null)│     │ submission_id(FK) │
│ display_name│     │ language_id (FK) │     │ stdout            │
│ picture_url │     │ language_name    │     │ stderr            │
│ google_id   │     │ status           │     │ exit_code         │
│ hashed_pwd  │     │ s3_source_key    │     │ execution_time_ms │
│ is_active   │     │ source_code_size │     │ memory_used_mb    │
│ created_at  │     │ retry_count      │     │ error_message     │
│ updated_at  │     │ max_retries      │     │ created_at        │
└─────────────┘     │ created_at       │     └───────────────────┘
                    │ updated_at       │
┌─────────────┐     └───────┬──────────┘
│  languages  │◀────────────┘ (language_id FK)
├─────────────┤
│ id (PK)     │
│ name        │
│ display_name│
│ extension   │
│ docker_image│
│ compile_cmd │
│ run_command │
│ is_active   │
│ created_at  │
└─────────────┘
              ┌─────────────────────────┐     ┌────────────────────┐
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

# 2. Configure auth (edit .env)
# Set JWT_SECRET_KEY to a random secret
# For Google OAuth: set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET
# and update data-client_id in frontend/login.html

# 3. Build executor images
chmod +x scripts/build-images.sh
./scripts/build-images.sh

# 4. Start all services
docker compose up -d

# 5. Run migrations (done automatically by docker compose)
# Or manually: alembic upgrade head

# 6. Open browser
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

#### Authentication

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/auth/signup` | Register with email + password |
| POST | `/api/v1/auth/login` | Login with email + password |
| POST | `/api/v1/auth/google` | Login/register with Google OAuth |
| POST | `/api/v1/auth/refresh` | Refresh access token |
| GET | `/api/v1/auth/me` | Get current user profile (protected) |

#### Code Execution

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/submissions` | Submit code for execution (auth optional) |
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

## Google OAuth Setup

1. Go to [Google Cloud Console](https://console.cloud.google.com/apis/credentials)
2. Create an OAuth 2.0 Client ID (Web application)
3. Add `http://localhost:8000` to **Authorized JavaScript origins**
4. Copy Client ID and Client Secret into `.env`:
   ```
   GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=your-client-secret
   ```
5. Update `data-client_id` in `frontend/login.html` with the same Client ID
6. Restart the server

## Project Structure

```
app/
├── api/
│   ├── dependencies.py          # Auth dependencies (get_current_user, get_optional_user)
│   └── v1/endpoints/
│       ├── auth.py              # Auth endpoints (signup, login, google, refresh, me)
│       └── submissions.py       # Code execution endpoints
├── models/models.py             # ORM models (User, Language, Submission, etc.)
├── repositories/
│   ├── repositories.py          # Submission, ExecutionResult, Language, DeadLetter repos
│   └── user_repository.py       # User CRUD operations
├── schemas/
│   ├── schemas.py               # Submission request/response schemas
│   └── auth.py                  # Auth request/response schemas
├── services/
│   ├── auth_service.py          # JWT + Google OAuth + password hashing
│   ├── submission_service.py    # Submission creation + retrieval
│   └── execution_service.py     # Code execution orchestration
├── executors/                   # Strategy pattern language executors
├── workers/worker.py            # SQS polling worker
├── storage/s3.py                # S3 file storage
├── queue/sqs.py                 # SQS message queue
├── cache/redis.py               # Redis caching
└── migrations/                  # Alembic DB migrations
frontend/
├── index.html                   # Main editor page (with user header)
├── login.html                   # Login/Signup page + Google OAuth
├── app.js                       # Editor logic + auth-aware API calls
├── auth.js                      # Auth forms, token management
└── style.css                    # Dark theme styles
```
