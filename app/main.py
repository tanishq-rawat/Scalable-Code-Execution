from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import os

from app.core.config import get_settings
from app.core.logging import setup_logging, get_logger
from app.api.v1.router import router as api_router
from app.api.v1.endpoints.submissions import init_dependencies
from app.middleware.exception_handlers import app_exception_handler, generic_exception_handler
from app.middleware.logging_middleware import RequestLoggingMiddleware
from app.common.exceptions import AppException
from app.storage.s3 import S3Storage
from app.queue.sqs import SQSQueue
from app.cache.redis import RedisCache
from app.database.session import engine

settings = get_settings()
setup_logging()
logger = get_logger(__name__)

# Shared infrastructure instances
s3 = S3Storage()
queue = SQSQueue()
cache = RedisCache()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown lifecycle."""
    logger.info("application_starting", version=settings.APP_VERSION)

    # Connect Redis
    await cache.connect()

    # Ensure S3 bucket exists
    await s3.ensure_bucket_exists()

    # Ensure SQS queues exist
    await queue.ensure_queues_exist()

    # Seed language data
    await _seed_languages()

    # Initialize endpoint dependencies
    init_dependencies(s3=s3, queue=queue, cache=cache)

    logger.info("application_started")
    yield

    # Shutdown
    logger.info("application_shutting_down")
    await cache.disconnect()
    await engine.dispose()
    logger.info("application_stopped")


async def _seed_languages():
    """Seed supported languages into the database."""
    from app.database.session import async_session_factory
    from app.repositories.repositories import LanguageRepository

    async with async_session_factory() as session:
        repo = LanguageRepository(session)

        languages = [
            {
                "name": "python",
                "display_name": "Python 3",
                "extension": ".py",
                "docker_image": "codeexec-python:latest",
                "run_command": "python3 solution.py",
                "compile_command": None,
            },
            {
                "name": "java",
                "display_name": "Java 21",
                "extension": ".java",
                "docker_image": "codeexec-java:latest",
                "run_command": "java solution",
                "compile_command": "javac solution.java",
            },
            {
                "name": "cpp",
                "display_name": "C++ 17",
                "extension": ".cpp",
                "docker_image": "codeexec-cpp:latest",
                "run_command": "/code/solution",
                "compile_command": "g++ -o /code/solution solution.cpp -std=c++17",
            },
            {
                "name": "javascript",
                "display_name": "Node.js 20",
                "extension": ".js",
                "docker_image": "codeexec-node:latest",
                "run_command": "node solution.js",
                "compile_command": None,
            },
        ]

        for lang in languages:
            await repo.upsert(**lang)

        await session.commit()
        logger.info("languages_seeded", count=len(languages))


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Request logging
app.add_middleware(RequestLoggingMiddleware)

# Exception handlers
app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)

# API routes
app.include_router(api_router, prefix=settings.API_V1_PREFIX)

# Serve static frontend files
static_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
if os.path.exists(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")
