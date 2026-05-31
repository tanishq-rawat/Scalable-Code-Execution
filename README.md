# Scalable Code Execution Platform

A production-grade, scalable, secure, asynchronous code execution engine supporting Python, Java, C++, and JavaScript — with user authentication (email/password + Google OAuth), JWT-based session management, a problem bank with judge mode (test case validation), and user profiles with submission analytics.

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

### Plain Execution (no problem)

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

### Judge Mode (problem submission)

```
1. Client POST /api/v1/submissions {language, source_code, problem_id, mode}
2. API validates → uploads source to S3 → creates DB record with problem_id & mode
3. Publishes execution message (with mode) to SQS → status becomes QUEUED
4. Worker polls SQS → picks up message → status becomes PROCESSING
5. Worker downloads source from S3 + fetches test cases from DB
   - mode="run"  → sample (public) test cases only
   - mode="submit" → all non-sample (private) test cases
6. For each test case:
   a. Execute code in Docker with stdin = test_case.input_data
   b. Compare actual_output vs expected_output (whitespace-trimmed)
   c. Store TestCaseResult (passed, actual_output, execution_time_ms)
7. Final status:
   - All passed → ACCEPTED
   - Any failed → WRONG_ANSWER
   - Compile error → COMPILATION_ERROR
   - Timeout → TIMEOUT
8. Client polls GET /api/v1/submissions/{id} for result + per-test-case results
   - Run mode: full input/expected/actual visible
   - Submit mode: test case details hidden (only pass/fail)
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
| **Repository** | `SubmissionRepository`, `UserRepository`, `ProblemRepository` | Decouples business logic from SQLAlchemy queries |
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
│ is_admin    │     │ source_code_size │     │ memory_used_mb    │
│ is_active   │     │ problem_id (FK)  │     │ error_message     │
│ created_at  │     │ mode             │     │ created_at        │
│ updated_at  │     │ retry_count      │     └───────────────────┘
└─────────────┘     │ max_retries      │
                    │ created_at       │     ┌───────────────────┐
                    │ updated_at       │     │ test_case_results │
┌─────────────┐     └──┬───────────────┘     ├───────────────────┤
│  languages  │◀───────┘ (language_id FK)    │ id (PK)           │
├─────────────┤                              │ submission_id(FK) │
│ id (PK)     │     ┌──────────────────┐     │ test_case_id (FK) │
│ name        │     │    problems      │     │ passed            │
│ display_name│     ├──────────────────┤     │ actual_output     │
│ extension   │     │ id (PK)          │     │ expected_output   │
│ docker_image│     │ title            │     │ execution_time_ms │
│ compile_cmd │     │ slug (unique)    │     │ stderr            │
│ run_command │     │ description_md   │     │ order             │
│ is_active   │     │ constraints      │     └───────────────────┘
│ created_at  │     │ difficulty       │
└─────────────┘     │ image_url        │     ┌──────────────────┐
                    │ is_active        │     │   test_cases     │
                    │ created_by (FK)  │     ├──────────────────┤
                    │ created_at       │     │ id (PK)          │
                    │ updated_at       │     │ problem_id (FK)  │
                    └──────┬───────────┘     │ input_data       │
                           │                 │ expected_output  │
                    ┌──────▼───────┐         │ is_sample        │
                    │ problem_tags │         │ order            │
                    ├──────────────┤         └──────────────────┘
                    │ problem_id   │
                    │ tag_id       │         ┌──────────────────┐
                    └──────┬───────┘         │      tags        │
                           │                 ├──────────────────┤
                           └────────────────▶│ id (PK)          │
                                             │ name (unique)    │
                                             └──────────────────┘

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
| Test case mismatch | Actual output ≠ expected output → WRONG_ANSWER status |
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
| POST | `/api/v1/submissions` | Submit code for execution (with optional `problem_id` and `mode`) |
| GET | `/api/v1/submissions/{id}` | Get submission details + result + test case results |
| GET | `/api/v1/submissions` | List submissions (paginated) |
| GET | `/api/v1/health` | Health check (all services) |
| GET | `/api/v1/workers/stats` | Queue and worker statistics |

#### Problems (Public)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/problems` | List problems (paginated, filterable by difficulty/tag) |
| GET | `/api/v1/problems/tags` | List all tags (for filter dropdowns) |
| GET | `/api/v1/problems/{slug}` | Get problem detail (sample test cases only) |

#### Problems (Admin)

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/admin/problems` | Create problem with test cases (requires `is_admin`) |
| PUT | `/api/v1/admin/problems/{id}` | Update problem metadata & tags |
| GET | `/api/v1/admin/problems/{id}` | Get problem with all test cases (including private) |
| GET | `/api/v1/admin/problems` | List all problems (including inactive) |
| POST | `/api/v1/admin/problems/{id}/testcases` | Add test cases to existing problem |

#### User Profile

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/profile` | Current user's profile + stats |
| GET | `/api/v1/profile/{user_id}` | Public profile for any user |

## Redis Cache Strategy

| Key Pattern | TTL | Purpose |
|------------|-----|---------|
| `submission:status:{id}` | 5 min | Cache submission status for fast polling |
| `submission:result:{id}` | 1 hour | Cache execution results |
| `worker:lock:{id}` | 2 min | Prevent duplicate processing across workers |

## Submission Modes

| Mode | Test Cases Used | Result Visibility | Use Case |
|------|----------------|-------------------|----------|
| `run` | Sample (public) test cases only | Full input, expected output, and actual output shown | Quick testing while solving |
| `submit` | All non-sample (private) test cases | Only pass/fail per test case; inputs/expected hidden | Final submission for grading |

**Submission Statuses:**

| Status | Meaning |
|--------|--------|
| `PENDING` | Submission created, not yet queued |
| `QUEUED` | Message published to SQS |
| `PROCESSING` | Worker picked up the message |
| `COMPLETED` | Plain execution finished (no problem) |
| `ACCEPTED` | All test cases passed (judge mode) |
| `WRONG_ANSWER` | One or more test cases failed (judge mode) |
| `COMPILATION_ERROR` | Code failed to compile |
| `RUNTIME_ERROR` | Non-zero exit code during execution |
| `TIMEOUT` | Execution exceeded time limit |
| `FAILED` | Internal execution failure |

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
│   ├── dependencies.py          # Auth dependencies (get_current_user, get_optional_user, get_admin_user)
│   └── v1/endpoints/
│       ├── auth.py              # Auth endpoints (signup, login, google, refresh, me)
│       ├── submissions.py       # Code execution endpoints
│       ├── problems.py          # Problem CRUD + admin endpoints
│       ├── profile.py           # User profile + stats + heatmap
│       └── health.py            # Health check endpoint
├── models/models.py             # ORM models (User, Language, Submission, Problem, Tag, TestCase, TestCaseResult, etc.)
├── repositories/
│   ├── repositories.py          # Submission, ExecutionResult, Language, DeadLetter repos
│   ├── user_repository.py       # User CRUD operations
│   └── problem_repository.py   # Problem, Tag, TestCase CRUD with slug generation
├── schemas/
│   ├── schemas.py               # Submission request/response schemas
│   ├── auth.py                  # Auth request/response schemas
│   └── problem.py               # Problem, Tag, TestCase request/response schemas
├── services/
│   ├── auth_service.py          # JWT + Google OAuth + password hashing
│   ├── submission_service.py    # Submission creation + retrieval + test case results
│   ├── execution_service.py     # Code execution + test case validation (judge mode)
│   └── problem_service.py       # Problem management + user solve status
├── common/enums.py              # SubmissionMode (run/submit), Difficulty, SubmissionStatus
├── executors/                   # Strategy pattern language executors
├── workers/worker.py            # SQS polling worker (supports judge mode)
├── storage/s3.py                # S3 file storage
├── queue/sqs.py                 # SQS message queue
├── cache/redis.py               # Redis caching
└── migrations/                  # Alembic DB migrations
frontend/
├── index.html                   # Main editor page (with user header)
├── login.html                   # Login/Signup page + Google OAuth
├── problems.html                # Problem listing with filters (difficulty, tags, status badges)
├── solve.html                   # Problem solver (editor + Run/Submit + test case results)
├── admin.html                   # Admin panel (create/edit problems + test cases)
├── profile.html                 # User profile (stats, heatmap, recent submissions)
├── app.js                       # Editor logic + auth-aware API calls
├── auth.js                      # Auth forms, token management
└── style.css                    # Dark theme styles
```
