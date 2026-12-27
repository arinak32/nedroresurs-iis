from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware

from .api import auth, catalog, clients, contracts, dashboard, documents, forecast, fleet, orders, production, trips
from .config import settings

app = FastAPI(
    title="ИИС «Недроресурс»",
    description="Интеллектуальная информационная система управления предприятием: добыча, продажа и доставка песка.",
    version="0.8.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)
# при разработке интерфейс запускается на другом порту (Vite, 5173)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])

for r in (auth.router, catalog.router, clients.router, orders.router, production.router, trips.router, fleet.router, contracts.router, documents.router, dashboard.router, forecast.router):
    app.include_router(r)


@app.get("/api/health", tags=["Служебное"])
def health():
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def root():
    """Адрес сервера (localhost:8000) открывает саму систему, а не пустой ответ."""
    return RedirectResponse(settings.frontend_url)
