import os
import time
import threading
from contextlib import asynccontextmanager

import requests                                   # NEW
from fastapi import FastAPI, Request, BackgroundTasks   # CHANGED (added BackgroundTasks)
from fastapi.middleware.cors import CORSMiddleware
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from schemas import LoanRequest
from predictor import loanPredict
from risk_buckets import risk_bucket
from shap_utils import get_shap_explainer

from auth_router import router as auth_router
from customers_router import router as customers_router
from loans_router import router as loans_router
from dashboard_router import router as dashboard_router
from excel_router import router as excel_router
from monitoring_service import monitor_due_loans


# =========================================================
# PAN SIMULATOR WAKE-UP                                 # NEW
# =========================================================

PAN_URL = os.getenv("PAN_API_URL")   # e.g. https://pan-sim.onrender.com
_last_pan_ping = 0.0


def ping_pan():
    """Wake the PAN simulator. Throttled to once per 5 minutes."""
    global _last_pan_ping

    if not PAN_URL:
        return

    if time.time() - _last_pan_ping < 300:
        return

    _last_pan_ping = time.time()

    try:
        requests.get(f"{PAN_URL}/health", timeout=70)
        print("PAN simulator is awake.")
    except Exception as e:
        print(f"PAN wake-up ping failed (it may still be booting): {e}")


# =========================================================
# SCHEDULER
# =========================================================

scheduler = AsyncIOScheduler()


async def run_monitoring():

    print("Starting loan risk monitoring...")

    results = await monitor_due_loans()

    print("Loan risk monitoring completed.")

    for result in results:
        print(result)


@asynccontextmanager
async def lifespan(app: FastAPI):

    # NEW: as soon as this backend finishes booting, start waking PAN
    threading.Thread(target=ping_pan, daemon=True).start()

    # Check once every day for loans
    # whose 30-day assessment is due.
    scheduler.add_job(
        run_monitoring,
        trigger="interval",
        days=1,
        id="loan_risk_monitoring",
        replace_existing=True,
        max_instances=1,
        coalesce=True
    )

    scheduler.start()

    print("Loan risk monitoring scheduler started.")

    yield

    scheduler.shutdown(wait=False)

    print("Loan risk monitoring scheduler stopped.")


# =========================================================
# FASTAPI APP
# =========================================================

app = FastAPI(
    title="AI-Powered Loan Underwriting System",
    description="Loan Default Prediction and Risk Monitoring Platform",
    version="1.0.0",
    lifespan=lifespan
)


# =========================================================
# ROUTERS
# =========================================================

app.include_router(auth_router)
app.include_router(customers_router)
app.include_router(loans_router)
app.include_router(dashboard_router)
app.include_router(excel_router)

# =========================================================
# CORS
# =========================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


@app.middleware("http")
async def add_process_time(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Process-Time-ms"] = f"{elapsed_ms:.1f}"
    return response


# =========================================================
# HEALTH + HOME
# =========================================================

# CHANGED: every frontend wake-up call also wakes the PAN simulator
@app.get("/health")
def health(background_tasks: BackgroundTasks):
    background_tasks.add_task(ping_pan)
    return {"status": "ok"}


@app.get("/")
def home():

    return {
        "message": "Loan Default Prediction System"
    }


# =========================================================
# PREDICTION
# =========================================================

@app.post("/predict")
def predict(request: LoanRequest):

    loan_data = request.model_dump()

    prediction_res = loanPredict(loan_data)

    prob = prediction_res["probability"]

    risk = risk_bucket(
        probablity=prob
    )

    explanations = get_shap_explainer(
        loan_data
    )

    return {
        "prediction": prediction_res["prediction"],
        "default_probability": prob,
        "risk_bucket": risk,
        "explanations": explanations
    }