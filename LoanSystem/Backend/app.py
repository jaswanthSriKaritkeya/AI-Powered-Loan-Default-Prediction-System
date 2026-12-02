import os
import time
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request 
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
# SCHEDULER
# =========================================================

scheduler = AsyncIOScheduler(timezone="Asia/Kolkata")


async def run_monitoring():

    print("Starting loan risk monitoring...")

    try:
        results = await monitor_due_loans()

        print("Loan risk monitoring completed.")

        for result in results:
            print(result)

    except Exception as e:
        print(f"Loan monitoring failed: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):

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
@app.get("/health", methods=["GET", "HEAD"])
def health():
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