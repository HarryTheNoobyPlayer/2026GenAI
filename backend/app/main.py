import os
import logging
from dotenv import load_dotenv

logging.basicConfig(level=logging.INFO)

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.db.database import init_db
from app.routes.interpret import router as interpret_router
from app.routes.cards import router as cards_router
from app.routes.swipe import router as swipe_router
from app.routes.itinerary import router as itinerary_router
from app.routes.admin import router as admin_router

app = FastAPI(title="Swipe to Discover API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(interpret_router)
app.include_router(cards_router)
app.include_router(swipe_router)
app.include_router(itinerary_router)
app.include_router(admin_router)


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
