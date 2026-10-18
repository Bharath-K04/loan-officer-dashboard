import shap
from datetime import datetime
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from auth import create_access_token, verify_password, get_current_officer
from database import get_connection as get_db_connection
from fastapi import FastAPI
from pydantic import BaseModel
import pandas as pd
import joblib

from database import init_db, get_connection

app = FastAPI()

@app.post("/login")
def login(form_data: OAuth2PasswordRequestForm = Depends()):
    conn = get_connection()
    officer = conn.execute(
        "SELECT * FROM officers WHERE username = ?", (form_data.username,)
    ).fetchone()
    conn.close()

    if not officer or not verify_password(form_data.password, officer["hashed_password"]):
        raise HTTPException(status_code=401, detail="Incorrect username or password")

    token = create_access_token(officer["username"])
    return {"access_token": token, "token_type": "bearer"}
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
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
    ApplicantIncome: float
    CoapplicantIncome: float
    LoanAmount: float
    Loan_Amount_Term: float
    Credit_History: float
    Property_Area: str

class ReviewDecision(BaseModel):
    officer_decision: str

@app.patch("/applications/{application_id}/review")
def review_application(
    application_id: int,
    review: ReviewDecision,
    officer: str = Depends(get_current_officer),
):
    conn = get_connection()
    conn.execute(
        """
        UPDATE applications
        SET officer_decision = ?, reviewed_by = ?, reviewed_at = ?
        WHERE id = ?
        """,
        (review.officer_decision, officer, datetime.utcnow().isoformat(), application_id),
    )
    conn.commit()
    conn.close()
    return {"status": "updated"}
@app.post("/predict")
def predict(application: LoanApplication, officer: str = Depends(get_current_officer)):
    data = pd.DataFrame([application.dict()])

    for col, encoder in encoders.items():
        if col in data.columns:
            data[col] = encoder.transform(data[col])

    data = data[feature_columns]

    prediction = model.predict(data)[0]
    confidence = round(float(model.predict_proba(data)[0][1]), 4)
    decision = "Approved" if prediction == 1 else "Not Approved"

    shap_values = explainer.shap_values(data)
    contrib = shap_values[1][0] if isinstance(shap_values, list) else shap_values[0]

    factor_scores = dict(zip(feature_columns, contrib))
    top_factors = sorted(factor_scores.items(), key=lambda x: abs(x[1]), reverse=True)[:3]

    reasons = [
        {"feature": f, "impact": "increased" if v > 0 else "decreased", "amount": round(float(v), 3)}
        for f, v in top_factors
    ]

    conn = get_connection()
    conn.execute(
        """
        INSERT INTO applications (
            gender, married, dependents, education, self_employed,
            applicant_income, coapplicant_income, loan_amount,
            loan_amount_term, credit_history, property_area,
            decision, confidence
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            application.Gender, application.Married, application.Dependents,
            application.Education, application.Self_Employed,
            application.ApplicantIncome, application.CoapplicantIncome,
            application.LoanAmount, application.Loan_Amount_Term,
            application.Credit_History, application.Property_Area,
            decision, confidence,
        ),
    )
    conn.commit()
    conn.close()

    return {"decision": decision, "confidence": confidence, "top_factors": reasons}


@app.get("/applications")
def list_applications(officer: str = Depends(get_current_officer)):
    conn = get_connection()
    rows = conn.execute("SELECT * FROM applications ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(row) for row in rows]