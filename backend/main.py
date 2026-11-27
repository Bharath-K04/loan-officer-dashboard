import json
import os
import time
from collections import defaultdict, deque
import numpy as np
import pandas as pd
import joblib
import shap
from datetime import datetime, timezone
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

from auth import create_access_token, verify_password, get_current_officer
from database import init_db, get_connection, log_audit
from rules import RULES, FRIENDLY_NAMES, check_rules

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    # Only the frontend may call the API from a browser. Comma-separated list.
    allow_origins=[o.strip() for o in os.environ.get(
        "ALLOWED_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500").split(",")],
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)

init_db()

model = joblib.load("../model/saved/loan_model.pkl")
encoders = joblib.load("../model/saved/encoders.pkl")
feature_columns = joblib.load("../model/saved/feature_columns.pkl")
explainer = shap.TreeExplainer(model)


class LoanApplication(BaseModel):
    Gender: str
    Married: str
    Dependents: str
    Education: str
    Self_Employed: str
    ApplicantIncome: float = Field(ge=0)
    CoapplicantIncome: float = Field(ge=0)
    LoanAmount: float = Field(gt=0)
    Loan_Amount_Term: float = Field(gt=0)
    Credit_History: float = Field(ge=0, le=1)
    Property_Area: str


class ReviewDecision(BaseModel):
    officer_decision: str
    reason: str | None = Field(default=None, max_length=500)


# --- Login rate limiting (in-memory sliding window) ---
# Good enough for one process. With several workers/servers you'd use Redis instead.
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 300
_failed_logins: dict[str, deque] = defaultdict(deque)


def _too_many_attempts(key: str) -> bool:
    now = time.monotonic()
    attempts = _failed_logins[key]
    while attempts and now - attempts[0] > LOGIN_WINDOW_SECONDS:
        attempts.popleft()
    return len(attempts) >= MAX_LOGIN_ATTEMPTS


def approval_contributions(data):
    # SHAP output shape differs between library versions, so handle each one
    values = explainer.shap_values(data)
    if isinstance(values, list):
        return np.array(values[1][0])
    values = np.array(values)
    if values.ndim == 3:
        return values[0, :, 1]
    return values[0]

def build_summary(recommendation, rule_failures, confidence, ranked):
    score = f"{confidence * 100:.0f}%"
    helped = [FRIENDLY_NAMES.get(n, n) for n, v in ranked if v > 0]
    hurt = [FRIENDLY_NAMES.get(n, n) for n, v in ranked if v <= 0]

    if rule_failures:
        line1 = "Recommended for rejection because policy rules failed: " + " ".join(rule_failures)
        line2 = f"The model's approval score was {score}, but policy rules take priority over the model."
    else:
        if recommendation == "Approve":
            line1 = f"Recommended for approval: all policy rules passed and the model's approval score was {score}."
        else:
            line1 = f"Recommended for rejection: policy rules passed, but the model's approval score was only {score}, below the 50% needed."
        parts = []
        if helped:
            parts.append("helped: " + ", ".join(helped))
        if hurt:
            parts.append("held it back: " + ", ".join(hurt))
        line2 = "Biggest model factors, " + "; ".join(parts) + "."

    line3 = "The final decision rests with the approving officer."
    return "\n".join([line1, line2, line3])

@app.post("/login")
def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends()):
    key = f"{request.client.host}:{form_data.username}"
    if _too_many_attempts(key):
        raise HTTPException(status_code=429, detail="Too many failed logins. Try again in a few minutes.")

    conn = get_connection()
    officer = conn.execute(
        "SELECT * FROM officers WHERE username = ?", (form_data.username,)
    ).fetchone()

    if not officer or not verify_password(form_data.password, officer["hashed_password"]):
        _failed_logins[key].append(time.monotonic())
        log_audit(conn, form_data.username, "login_failed", details={"ip": request.client.host})
        conn.commit()
        conn.close()
        # Same message for "no such user" and "wrong password": don't leak which usernames exist.
        raise HTTPException(status_code=401, detail="Incorrect username or password")

    _failed_logins.pop(key, None)
    log_audit(conn, officer["username"], "login_success", details={"ip": request.client.host})
    conn.commit()
    conn.close()
    token = create_access_token(officer["username"])
    return {"access_token": token, "token_type": "bearer"}


@app.get("/rules")
def get_rules():
    return RULES

@app.post("/applications")
def submit_application(application: LoanApplication, officer: str = Depends(get_current_officer)):
    raw = application.model_dump()
    rule_failures = check_rules(raw)

    data = pd.DataFrame([raw])
    for col, encoder in encoders.items():
        if col in data.columns:
            data[col] = encoder.transform(data[col])
    data = data[feature_columns]

    prediction = int(model.predict(data)[0])
    confidence = round(float(model.predict_proba(data)[0][1]), 4)
    model_decision = "Approved" if prediction == 1 else "Not Approved"

    contributions = approval_contributions(data)
    ranked = sorted(
        zip(feature_columns, contributions), key=lambda pair: abs(pair[1]), reverse=True
    )[:3]
    model_factors = [
        f"{FRIENDLY_NAMES.get(name, name)} pushed towards {'approval' if value > 0 else 'rejection'}"
        for name, value in ranked
    ]

    if rule_failures:
        recommendation = "Reject"
    else:
        recommendation = "Approve" if prediction == 1 else "Reject"

    summary = build_summary(recommendation, rule_failures, confidence, ranked)
    reasons = {"rule_failures": rule_failures, "model_factors": model_factors}

    conn = get_connection()
    cursor = conn.execute(
        """
        INSERT INTO applications (
            gender, married, dependents, education, self_employed,
            applicant_income, coapplicant_income, loan_amount,
            loan_amount_term, credit_history, property_area,
            decision, confidence, status, recommendation, reasons, summary, submitted_by
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            application.Gender, application.Married, application.Dependents,
            application.Education, application.Self_Employed,
            application.ApplicantIncome, application.CoapplicantIncome,
            application.LoanAmount, application.Loan_Amount_Term,
            application.Credit_History, application.Property_Area,
            model_decision, confidence, "Pending Approval", recommendation,
            json.dumps(reasons), summary, officer,
        ),
    )
    new_id = cursor.lastrowid
    log_audit(conn, officer, "application_submitted", new_id,
              {"recommendation": recommendation, "confidence": confidence})
    conn.commit()
    conn.close()

    return {"id": new_id, "status": "Pending Approval", "recommendation": recommendation}


@app.get("/applications")
def list_applications(officer: str = Depends(get_current_officer)):
    conn = get_connection()
    rows = conn.execute("SELECT * FROM applications ORDER BY id DESC").fetchall()
    conn.close()

    result = []
    for row in rows:
        item = dict(row)
        item["reasons"] = json.loads(item["reasons"]) if item.get("reasons") else None
        result.append(item)
    return result


@app.patch("/applications/{application_id}/review")
def review_application(
    application_id: int,
    review: ReviewDecision,
    officer: str = Depends(get_current_officer),
):
    if review.officer_decision not in ("Approved", "Rejected"):
        raise HTTPException(status_code=400, detail="Decision must be Approved or Rejected")

    conn = get_connection()
    row = conn.execute(
        "SELECT recommendation, decision, status FROM applications WHERE id = ?", (application_id,)
    ).fetchone()
    if row is None:
        conn.close()
        raise HTTPException(status_code=404, detail="Application not found")
    if row["status"] != "Pending Approval":
        conn.close()
        raise HTTPException(status_code=409, detail="Application has already been reviewed")

    # An override = officer disagrees with the system's recommendation. That needs a written reason.
    # Older rows have no recommendation, so fall back to the raw model decision.
    rec = row["recommendation"] or ("Approve" if row["decision"] == "Approved" else "Reject")
    recommended = "Approved" if rec == "Approve" else "Rejected"
    is_override = review.officer_decision != recommended
    reason = (review.reason or "").strip()
    if is_override and len(reason) < 10:
        conn.close()
        raise HTTPException(
            status_code=422,
            detail="Overriding the recommendation requires a reason (at least 10 characters).",
        )

    conn.execute(
        """
        UPDATE applications
        SET status = ?, officer_decision = ?, reviewed_by = ?, reviewed_at = ?, override_reason = ?
        WHERE id = ?
        """,
        (
            review.officer_decision, review.officer_decision, officer,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            reason or None, application_id,
        ),
    )
    log_audit(conn, officer, "override" if is_override else "review", application_id,
              {"decision": review.officer_decision, "recommended": recommended, "reason": reason or None})
    conn.commit()
    conn.close()
    return {"status": "updated"}


@app.get("/audit-log")
def get_audit_log(limit: int = 100, officer: str = Depends(get_current_officer)):
    limit = max(1, min(limit, 500))
    conn = get_connection()
    rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]
