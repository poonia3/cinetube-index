"""FastAPI application entrypoint for the Legal YouTube Movie Indexer."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.config import get_settings
from backend.db import get_connection, init_db
from backend.routers import admin, channels, movies
from backend.services.registry import sync_channels_from_json


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    conn = get_connection(settings.database_path)
    try:
        init_db(conn)
        sync_channels_from_json(conn, settings.channels_json_path)
    finally:
        conn.close()
    yield


app = FastAPI(
    title="CineTube Legal Index",
    description="Quota-safe catalog of legally uploaded full-length movies from verified studio YouTube channels.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(movies.router)
app.include_router(channels.router)
app.include_router(admin.router)


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}
