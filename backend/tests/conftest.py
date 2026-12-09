import os
import tempfile

# Must run BEFORE main/auth/database are imported: they read env vars at import time.
os.environ["SECRET_KEY"] = "test-secret-key-that-is-at-least-32-characters"
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")

import pytest
from fastapi.testclient import TestClient

import main
from auth import hash_password
from database import get_connection

GOOD_APP = {
    "Applicant_Name": "Test Applicant",
    "Gender": "Male", "Married": "Yes", "Dependents": "0", "Education": "Graduate",
    "Self_Employed": "No", "ApplicantIncome": 5000, "CoapplicantIncome": 0,
    "LoanAmount": 100, "Loan_Amount_Term": 360, "Credit_History": 1, "Property_Area": "Urban",
}


@pytest.fixture(scope="session")
def client():
    conn = get_connection()
    conn.execute(
        "INSERT OR IGNORE INTO officers (username, hashed_password) VALUES (?, ?)",
        ("tester", hash_password("correct-password")),
    )
    conn.commit()
    conn.close()
    return TestClient(main.app)


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    main._failed_logins.clear()  # each test starts with a clean limiter
    yield


@pytest.fixture
def auth_headers(client):
    r = client.post("/login", data={"username": "tester", "password": "correct-password"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
