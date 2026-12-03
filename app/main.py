"""Application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.config import Settings
from app.database import ensure_sqlite_parent, make_engine, make_session_factory
from app.errors import BadRequest, Conflict, NotFound, Unauthorized
from app.models import Base
from app.routers.api import router
from app.services.seed import seed_demo_data, seed_instruments

UI_DIR = Path(__file__).resolve().parent / "static" / "ui"


def create_app(
    database_url: str | None = None,
    seed_demo: bool | None = None,
    pbkdf2_iterations: int | None = None,
) -> FastAPI:
    settings = Settings.from_env()
    if database_url is not None:
        settings.database_url = database_url
    if seed_demo is not None:
        settings.seed_demo = seed_demo
    if pbkdf2_iterations is not None:
        settings.pbkdf2_iterations = pbkdf2_iterations

    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ensure_sqlite_parent(app.state.settings.database_url)
        Base.metadata.create_all(app.state.engine)
        db = app.state.SessionLocal()
        try:
            seed_instruments(db)
            if app.state.settings.seed_demo:
                seed_demo_data(db, app.state.settings.pbkdf2_iterations)
        finally:
            db.close()
        yield

    app = FastAPI(
        title="Investment Portfolio Management Platform",
        version="1.0.0",
        description=(
            "Ledger for deposits, buys, sells, and dividends, with a deterministic "
            "synthetic price model and portfolio analytics. Not investment advice."
        ),
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.SessionLocal = session_factory
    app.include_router(router)

    @app.exception_handler(BadRequest)
    async def _bad_request(_request, exc: BadRequest):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(Unauthorized)
    async def _unauthorized(_request, exc: Unauthorized):
        return JSONResponse(status_code=401, content={"detail": str(exc)})

    @app.exception_handler(NotFound)
    async def _not_found(_request, exc: NotFound):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(Conflict)
    async def _conflict(_request, exc: Conflict):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    assets = UI_DIR / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/", include_in_schema=False)
    def dashboard():
        index = UI_DIR / "index.html"
        if index.is_file():
            return FileResponse(index)
        return HTMLResponse(
            "<h1>Portfolio Desk</h1><p>The React dashboard has not been built. "
            "From <code>frontend/</code>, run <code>npm ci</code> and <code>npm run build</code>.</p>"
            "<p>The API is available at <a href='/docs'>/docs</a>.</p>"
        )

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    return app


app = create_app()
