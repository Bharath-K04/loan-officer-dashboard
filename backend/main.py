import csv
import io
import json
import os
import time
from collections import defaultdict, deque
import numpy as np
import pandas as pd
import joblib
import shap
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from fastapi import FastAPI, Depends, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field, StringConstraints

from auth import create_access_token, verify_password, get_current_officer
from database import init_db, get_connection, log_audit
from rules import RULES, FRIENDLY_NAMES, evaluate_rules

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
    Applicant_Name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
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
    rule_results = evaluate_rules(raw)
    rule_failures = [r["detail"] for r in rule_results if r["passed"] is False]

    data = pd.DataFrame([raw])
    for col, encoder in encoders.items():
        if col in data.columns:
            data[col] = encoder.transform(data[col])
    data = data[feature_columns]

    prediction = int(model.predict(data)[0])
    confidence = round(float(model.predict_proba(data)[0][1]), 4)
    model_decision = "Approved" if prediction == 1 else "Not Approved"

    contributions = approval_contributions(data)
    all_ranked = sorted(
        zip(feature_columns, contributions), key=lambda pair: abs(pair[1]), reverse=True
    )
    ranked = all_ranked[:3]
    model_factors = [
        f"{FRIENDLY_NAMES.get(name, name)} pushed towards {'approval' if value > 0 else 'rejection'}"
        for name, value in ranked
    ]

    if rule_failures:
        recommendation = "Reject"
    else:
        recommendation = "Approve" if prediction == 1 else "Reject"

    summary = build_summary(recommendation, rule_failures, confidence, ranked)
    # Stored at submission time, so the detail view shows what the decision was based on
    # even if the model or the rules change later.
    reasons = {
        "rule_failures": rule_failures,
        "model_factors": model_factors,
        "rule_results": rule_results,
        "contributions": [
            {"feature": name, "label": FRIENDLY_NAMES.get(name, name), "value": round(float(value), 4)}
            for name, value in all_ranked
        ],
    }

    conn = get_connection()
    cursor = conn.execute(
        """
        INSERT INTO applications (
            applicant_name, gender, married, dependents, education, self_employed,
            applicant_income, coapplicant_income, loan_amount,
            loan_amount_term, credit_history, property_area,
            decision, confidence, status, recommendation, reasons, summary, submitted_by
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            application.Applicant_Name,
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


class ApplicationFilters(BaseModel):
    status: Literal["Pending Approval", "Approved", "Rejected"] | None = None
    applicant: str | None = Field(default=None, max_length=100)
    date_from: date | None = None  # created_at is stored in UTC; both ends are inclusive
    date_to: date | None = None
    min_score: float | None = Field(default=None, ge=0, le=1)  # model approval score
    max_score: float | None = Field(default=None, ge=0, le=1)


class ApplicationPage(ApplicationFilters):
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


def build_where(filters: ApplicationFilters):
    # Only fixed SQL fragments are joined here; every user value goes in as a parameter.
    clauses, params = [], []
    if filters.status:
        clauses.append("COALESCE(status, 'Pending Approval') = ?")
        params.append(filters.status)
    if filters.applicant and filters.applicant.strip():
        term = filters.applicant.strip()
        # % and _ are LIKE wildcards, so escape them to search for the literal text.
        term = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("applicant_name LIKE ? ESCAPE '\\'")
        params.append(f"%{term}%")
    if filters.date_from:
        clauses.append("date(created_at) >= ?")
        params.append(filters.date_from.isoformat())
    if filters.date_to:
        clauses.append("date(created_at) <= ?")
        params.append(filters.date_to.isoformat())
    if filters.min_score is not None:
        clauses.append("confidence >= ?")
        params.append(filters.min_score)
    if filters.max_score is not None:
        clauses.append("confidence <= ?")
        params.append(filters.max_score)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    return where, params


def to_application(row):
    item = dict(row)
    item["reasons"] = json.loads(item["reasons"]) if item.get("reasons") else None
    return item


@app.get("/applications")
def list_applications(
    query: Annotated[ApplicationPage, Query()],
    officer: str = Depends(get_current_officer),
):
    where, params = build_where(query)
    conn = get_connection()
    total = conn.execute(f"SELECT COUNT(*) FROM applications{where}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT * FROM applications{where} ORDER BY id DESC LIMIT ? OFFSET ?",
        [*params, query.limit, query.offset],
    ).fetchall()
    # Dashboard totals cover all applications, not just the filtered page.
    counts = {"Pending Approval": 0, "Approved": 0, "Rejected": 0}
    for row in conn.execute(
        "SELECT COALESCE(status, 'Pending Approval') AS s, COUNT(*) AS n FROM applications GROUP BY s"
    ):
        counts[row["s"]] = row["n"]
    conn.close()

    return {
        "items": [to_application(r) for r in rows],
        "total": total,
        "limit": query.limit,
        "offset": query.offset,
        "counts": counts,
    }


CSV_COLUMNS = [
    "id", "created_at", "applicant_name", "gender", "married", "dependents", "education",
    "self_employed", "property_area", "applicant_income", "coapplicant_income", "loan_amount",
    "loan_amount_term", "credit_history", "decision", "confidence", "recommendation", "status",
    "submitted_by", "reviewed_by", "reviewed_at", "override_reason", "summary",
]


def csv_safe(value):
    # Spreadsheets run text starting with these characters as a formula ("CSV injection").
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


# Must stay above /applications/{application_id}, or "export.csv" is read as an ID.
@app.get("/applications/export.csv")
def export_applications(
    filters: Annotated[ApplicationFilters, Query()],
    officer: str = Depends(get_current_officer),
):
    where, params = build_where(filters)
    conn = get_connection()
    rows = conn.execute(f"SELECT * FROM applications{where} ORDER BY id DESC", params).fetchall()
    log_audit(conn, officer, "export", details={
        "rows": len(rows), "filters": filters.model_dump(mode="json", exclude_none=True)})
    conn.commit()
    conn.close()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow([csv_safe(row[c]) for c in CSV_COLUMNS])
    return Response(
        # The BOM makes Excel read the file as UTF-8.
        content="﻿" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="applications.csv"'},
    )


@app.get("/applications/{application_id}")
def get_application(application_id: int, officer: str = Depends(get_current_officer)):
    conn = get_connection()
    row = conn.execute("SELECT * FROM applications WHERE id = ?", (application_id,)).fetchone()
    conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return to_application(row)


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


@app.get("/stats")
def get_stats(
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    officer: str = Depends(get_current_officer),
):
    """Overview for managers. Rates are 0-1 (or null when there is nothing to divide by)."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT recommendation, decision, status, reasons, date(created_at) AS day FROM applications"
    ).fetchall()
    conn.close()

    approved = rejected = pending = overrides = 0
    failures: dict[str, dict] = {}
    unrecorded = 0
    per_day: dict[str, int] = defaultdict(int)
    for row in rows:
        status = row["status"] or "Pending Approval"
        if status == "Approved":
            approved += 1
        elif status == "Rejected":
            rejected += 1
        else:
            pending += 1
        if status in ("Approved", "Rejected"):
            # Same override definition as review_application; older rows fall back to the model decision.
            rec = row["recommendation"] or ("Approve" if row["decision"] == "Approved" else "Reject")
            if status != ("Approved" if rec == "Approve" else "Rejected"):
                overrides += 1
        if row["day"]:
            per_day[row["day"]] += 1
        reasons = json.loads(row["reasons"]) if row["reasons"] else None
        if not reasons or "rule_results" not in reasons:
            unrecorded += 1  # submitted before per-rule results were stored
            continue
        for r in reasons["rule_results"]:
            if r["passed"] is False:
                entry = failures.setdefault(r["id"], {"id": r["id"], "title": r["title"], "count": 0})
                entry["count"] += 1

    reviewed = approved + rejected
    today = datetime.now(timezone.utc).date()
    series = []
    for i in range(days - 1, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        series.append({"date": d, "count": per_day.get(d, 0)})

    return {
        "total": len(rows),
        "pending": pending,
        "approved": approved,
        "rejected": rejected,
        "reviewed": reviewed,
        "approval_rate": approved / reviewed if reviewed else None,  # of reviewed applications
        "overrides": overrides,
        "override_rate": overrides / reviewed if reviewed else None,  # of reviewed applications
        "rule_failures": sorted(failures.values(), key=lambda f: (-f["count"], f["id"])),
        "rule_failures_not_recorded": unrecorded,
        "per_day": series,  # UTC days, oldest first, zero-filled
    }


@app.get("/audit-log")
def get_audit_log(limit: int = 100, officer: str = Depends(get_current_officer)):
    limit = max(1, min(limit, 500))
    conn = get_connection()
    rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]
