import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routes.health import router as health_router
from routes.conversation import router as conversation_router
from routes.voice import router as voice_router
from services.voice_worker_client import voice_worker
from services.session_service import session_service
from services.privacy_headers import NoStoreMiddleware

# Development-only values such as the loopback transcription URL stay in the
# ignored backend/.env file rather than source control.
load_dotenv()

PROFILE_CLEANUP_INTERVAL_SECONDS = 10.0


async def _session_cleanup_loop() -> None:
    while True:
        await asyncio.sleep(PROFILE_CLEANUP_INTERVAL_SECONDS)
        try:
            session_service.cleanup_expired_sessions()
        except Exception:
            # Avoid exception details that could contain sensitive session data.
            logging.getLogger(__name__).error('Session cleanup failed; it will be retried.')


@asynccontextmanager
async def lifespan(application: FastAPI):
    """One reaper per running app; release session profiles at shutdown."""
    existing = getattr(application.state, 'session_cleanup_task', None)
    if existing is not None and not existing.done():
        raise RuntimeError('Session cleanup is already running for this app.')
    task = asyncio.create_task(_session_cleanup_loop(), name='together-session-cleanup')
    application.state.session_cleanup_task = task
    try:
        yield
    finally:
        task.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await task
        finally:
            try:
                await voice_worker.shutdown()
            finally:
                session_service.shutdown()
                application.state.session_cleanup_task = None


app = FastAPI(
    title="Together Backend",
    description="Backend foundation for the Together family health conversation prototype.",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(NoStoreMiddleware, paths=('/api/',))

# Allows the Vite development server to call this backend during local development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-Session-ID", "X-Voice-Session-Token"],
    expose_headers=["X-Voice-Session-Token", "X-Together-Retry-State"],
)

app.include_router(health_router)
app.include_router(conversation_router)
app.include_router(voice_router)
