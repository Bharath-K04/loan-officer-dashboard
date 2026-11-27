from conftest import GOOD_APP


def submit(client, headers):
    return client.post("/applications", json=GOOD_APP, headers=headers).json()


def opposite(rec):
    return "Rejected" if rec == "Approve" else "Approved"


# ---------- auth ----------
def test_login_success(client):
    r = client.post("/login", data={"username": "tester", "password": "correct-password"})
    assert r.status_code == 200
    assert "access_token" in r.json()


def test_wrong_password_and_unknown_user_look_the_same(client):
    a = client.post("/login", data={"username": "tester", "password": "nope"})
    b = client.post("/login", data={"username": "ghost", "password": "nope"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_rate_limit_after_5_failures(client):
    for _ in range(5):
        assert client.post("/login", data={"username": "tester", "password": "x"}).status_code == 401
    assert client.post("/login", data={"username": "tester", "password": "x"}).status_code == 429


def test_protected_route_needs_valid_token(client):
    assert client.get("/applications").status_code == 401
    assert client.get("/applications", headers={"Authorization": "Bearer junk"}).status_code == 401


# ---------- CORS ----------
def test_cors_blocks_unknown_origin(client):
    r = client.options("/rules", headers={"Origin": "http://evil.com", "Access-Control-Request-Method": "GET"})
    assert r.status_code == 400


def test_cors_allows_frontend(client):
    r = client.options("/rules", headers={"Origin": "http://localhost:5500", "Access-Control-Request-Method": "GET"})
    assert r.status_code == 200


# ---------- review & overrides ----------
def test_override_without_reason_is_rejected(client, auth_headers):
    app = submit(client, auth_headers)
    r = client.patch(f"/applications/{app['id']}/review",
                     json={"officer_decision": opposite(app["recommendation"])}, headers=auth_headers)
    assert r.status_code == 422


def test_override_with_reason_then_double_review_blocked(client, auth_headers):
    app = submit(client, auth_headers)
    url = f"/applications/{app['id']}/review"
    body = {"officer_decision": opposite(app["recommendation"]), "reason": "Verified extra collateral"}
    assert client.patch(url, json=body, headers=auth_headers).status_code == 200
    assert client.patch(url, json=body, headers=auth_headers).status_code == 409


def test_agreeing_with_recommendation_needs_no_reason(client, auth_headers):
    app = submit(client, auth_headers)
    same = "Approved" if app["recommendation"] == "Approve" else "Rejected"
    r = client.patch(f"/applications/{app['id']}/review", json={"officer_decision": same}, headers=auth_headers)
    assert r.status_code == 200


def test_review_missing_application_is_404(client, auth_headers):
    r = client.patch("/applications/999999/review", json={"officer_decision": "Approved"}, headers=auth_headers)
    assert r.status_code == 404


# ---------- audit ----------
def test_audit_log_records_actions(client, auth_headers):
    app = submit(client, auth_headers)
    actions = [(row["action"], row["application_id"]) for row in client.get("/audit-log", headers=auth_headers).json()]
    assert ("application_submitted", app["id"]) in actions
    assert any(a == "login_success" for a, _ in actions)