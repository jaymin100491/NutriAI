from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
import logging
import threading
import time

from app.api.v1.router import api_router
from app.core.config import settings
from app.db.database import init_db

logging.basicConfig(level=logging.INFO if not settings.DEBUG else logging.DEBUG)
logger = logging.getLogger("nutriai")

APP_VERSION = "2.0.1"

app = FastAPI(
    title="NutriAI API",
    description="AI-Powered Personalized Dietitian — lab-result nutrition coaching",
    version=APP_VERSION,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
)

# Always allow local + Firebase Hosting demo origins (credentials require explicit origins, not "*")
_cors_origins = list(settings.ALLOWED_ORIGINS or [])
for _o in (
    "http://localhost:8080",
    "http://127.0.0.1:8080",
    "https://nutriai-pitch-demo.web.app",
    "https://nutriai-pitch-demo.firebaseapp.com",
):
    if _o not in _cors_origins:
        _cors_origins.append(_o)

logger.info("CORS origins: %s (debug=%s)", _cors_origins, settings.DEBUG)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    # When DEBUG, also accept any localhost / *.web.app / *.firebaseapp.com origin
    allow_origin_regex=(
        r"https://[\w-]+\.web\.app|https://[\w-]+\.firebaseapp\.com|http://(localhost|127\.0\.0\.1)(:\d+)?"
        if settings.DEBUG
        else None
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    response.headers["X-Process-Time"] = str(round(time.time() - start_time, 3))
    return response


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected error occurred",
                "details": str(exc) if settings.DEBUG else None,
            },
        },
    )


app.include_router(api_router, prefix=settings.API_V1_PREFIX)


def _run_background_seed() -> None:
    """
    Heavy demo/cohort seeding must not block Render's health check.
    Free-tier deploys fail when startup exceeds the deploy health window.
    """
    from app.db.database import SessionLocal
    from app.db import repository as repo
    from app.core.security import get_password_hash

    db = SessionLocal()
    try:
        if settings.DEMO_MODE:
            try:
                from app.db.seed_demo import seed_demo_workspace, seed_pitch_demo_user

                seed_demo_workspace(db)
                logger.info("Demo workspace seeded (jaymin@nutriai.app)")
                seed_pitch_demo_user(db)
                logger.info("Pitch demo user ready (jayminp@nutriai.app)")
            except Exception:
                logger.exception("Demo seed failed (non-fatal)")

        if settings.DEMO_MODE and settings.SEED_DEMO_COHORT:
            try:
                from app.db.seed_cohort import seed_demo_cohort

                result = seed_demo_cohort(db, force=False)
                logger.info(
                    "Demo cohort: seeded=%s users=%s retest=%s",
                    result.get("seeded"),
                    result.get("users"),
                    result.get("retest_ready"),
                )
            except Exception:
                logger.exception("Cohort seed failed (non-fatal)")

        try:
            admin = repo.get_user_by_email(db, "admin@nutriai.app")
            if not admin:
                admin = repo.create_password_user(
                    db,
                    email="admin@nutriai.app",
                    password_hash=get_password_hash("admin123"),
                    first_name="NutriAI",
                    last_name="Admin",
                )
            admin.role = "admin"
            admin.is_active = True
            db.commit()
            logger.info("Admin ready (admin@nutriai.app)")
        except Exception:
            logger.exception("Admin bootstrap failed (non-fatal)")
    finally:
        db.close()


@app.on_event("startup")
async def startup():
    # Fast path — tables + catalog only so /health passes Render deploy checks
    init_db()
    try:
        from app.services.recipe_catalog import reset_recipe_catalog

        reset_recipe_catalog()
    except Exception:
        logger.exception("Recipe catalog reset failed (non-fatal)")

    threading.Thread(target=_run_background_seed, name="nutriai-seed", daemon=True).start()
    logger.info(
        "NutriAI started v%s — env=%s mock_labs=%s demo_mode=%s cohort=%s (seed=background)",
        APP_VERSION,
        settings.ENVIRONMENT,
        settings.LABCORP_USE_MOCK,
        settings.DEMO_MODE,
        settings.SEED_DEMO_COHORT,
    )


@app.get("/")
async def root():
    return {
        "message": "NutriAI API",
        "version": APP_VERSION,
        "docs": "/api/docs",
        "environment": settings.ENVIRONMENT,
        "labcorp_mock": settings.LABCORP_USE_MOCK,
    }


@app.get("/health")
async def health_check():
    from app.db.database import engine

    db_ok = True
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
    except Exception:
        db_ok = False

    return {
        "status": "healthy" if db_ok else "degraded",
        "database": "connected" if db_ok else "error",
        "environment": settings.ENVIRONMENT,
        "version": APP_VERSION,
    }


if __name__ == "__main__":
    import os
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("app.main:app", host="0.0.0.0", port=port, reload=settings.DEBUG)
