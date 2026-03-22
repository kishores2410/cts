"""Connect Test Studio — Backend API"""

import logging
import time
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from app.routes import connect, tests, local
from app.services.db_service import init_db

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("teststudio")

app = FastAPI(
    title="P3fusion Connect Test Studio",
    description="AI-powered testing & simulation for Amazon Connect contact flows",
    version="2.0.0",
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Request logging middleware
@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    duration = round((time.time() - start) * 1000)
    if request.url.path != "/api/local/test-runs/" and not request.url.path.startswith("/api/local/test-runs/"):
        # Don't log polling requests (too noisy)
        logger.info(f"{request.method} {request.url.path} → {response.status_code} ({duration}ms)")
    return response

# Initialize SQLite database
init_db()
logger.info("Database initialized")

# Register routes
app.include_router(connect.router, prefix="/api")
app.include_router(tests.router, prefix="/api")
app.include_router(local.router, prefix="/api")
logger.info("Routes registered: /api/connect, /api/tests, /api/local")


@app.get("/")
def root():
    return {"name": "P3fusion Connect Test Studio", "version": "2.0.0"}
