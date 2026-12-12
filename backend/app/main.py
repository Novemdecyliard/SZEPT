
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.core.origin import OriginCheckMiddleware
from app.models import User
from app.routers.auth import (
    require_admin,
    router as auth_router,
)
from app.routers.contacts import router as contacts_router
from app.routers.conversations import router as conversations_router
from app.routers.messages import router as messages_router
from app.routers.users import router as users_router
from app.routers.websocket import router as websocket_router
from app.routers.conversations_ws import router as conversations_ws_router


BASE_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    description="Backend komunikatora Szept — wersja developerska.",
    # Dokumentacja API nie jest wystawiana w produkcji.
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

app.add_middleware(OriginCheckMiddleware)

app.include_router(auth_router)
app.include_router(messages_router)
app.include_router(websocket_router)
app.include_router(contacts_router)
app.include_router(users_router)
app.include_router(conversations_router)
app.include_router(conversations_ws_router)


@app.get("/api/health", tags=["system"])
def health_check():
    return {"status": "ok", "app": settings.app_name}


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(FRONTEND_DIR / "index.html")


# Serwujemy wyłącznie zasoby publiczne (css, js). Strony HTML wystawiają
# jawne trasy poniżej, dzięki czemu strona administracyjna nie jest
# dostępna pod /static/... z pominięciem kontroli uprawnień.
app.mount(
    "/static/css",
    StaticFiles(directory=FRONTEND_DIR / "css"),
    name="static-css",
)
app.mount(
    "/static/js",
    StaticFiles(directory=FRONTEND_DIR / "js"),
    name="static-js",
)


@app.get("/test-chat", include_in_schema=False)
def test_chat():
    return FileResponse(FRONTEND_DIR / "test-chat.html")


@app.get("/test-private", include_in_schema=False)
def test_private():
    return FileResponse(FRONTEND_DIR / "test-private.html")


@app.get("/test-contacts", include_in_schema=False)
def test_contacts():
    return FileResponse(FRONTEND_DIR / "test-contacts.html")


@app.get("/test-profile", include_in_schema=False)
def test_profile():
    return FileResponse(FRONTEND_DIR / "test-profile.html")


@app.get("/debug", include_in_schema=False)
@app.get("/test-profiles", include_in_schema=False)
def debug_page(
    current_user: User = Depends(require_admin),
):
    return FileResponse(FRONTEND_DIR / "test-profiles.html")
