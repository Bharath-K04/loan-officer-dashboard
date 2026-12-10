import csv
import io

import pytest

from conftest import GOOD_APP
from database import get_connection
from rules import evaluate_rules


def submit(client, headers, name, **changes):
    body = {**GOOD_APP, "Applicant_Name": name, **changes}
    r = client.post("/applications", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def search(client, headers, **params):
    r = client.get("/applications", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def ids(page):
    return [a["id"] for a in page["items"]]


# ---------- applicant name ----------
@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_bad_applicant_name_is_rejected(client, auth_headers, name):
    r = client.post("/applications", json={**GOOD_APP, "Applicant_Name": name}, headers=auth_headers)
    assert r.status_code == 422


def test_search_by_partial_name_ignores_case(client, auth_headers):
    app = submit(client, auth_headers, "  Zelda Quill  ")
    page = search(client, auth_headers, applicant="elda qu")
    assert ids(page) == [app["id"]]
    assert page["items"][0]["applicant_name"] == "Zelda Quill"


def test_like_wildcards_are_searched_literally(client, auth_headers):
    app = submit(client, auth_headers, "Percy 100% Real")
    submit(client, auth_headers, "Percy 1000 Real")
    assert ids(search(client, auth_headers, applicant="100%")) == [app["id"]]
    assert search(client, auth_headers, applicant="Percy_100")["total"] == 0


# ---------- filters ----------
def test_status_filter(client, auth_headers):
    first = submit(client, auth_headers, "Status Person")
    second = submit(client, auth_headers, "Status Person")
    same = "Approved" if first["recommendation"] == "Approve" else "Rejected"
    client.patch(f"/applications/{first['id']}/review", json={"officer_decision": same}, headers=auth_headers)
    assert ids(search(client, auth_headers, applicant="Status Person", status=same)) == [first["id"]]
    assert ids(search(client, auth_headers, applicant="Status Person", status="Pending Approval")) == [second["id"]]


def test_date_filter_is_inclusive(client, auth_headers):
    app = submit(client, auth_headers, "Dated Person")
    conn = get_connection()
    conn.execute("UPDATE applications SET created_at = '2020-03-15 23:59:59' WHERE id = ?", (app["id"],))
    conn.commit()
    conn.close()
    assert ids(search(client, auth_headers, date_from="2020-03-15", date_to="2020-03-15")) == [app["id"]]
    assert search(client, auth_headers, date_to="2020-03-14")["total"] == 0
    assert app["id"] not in ids(search(client, auth_headers, date_from="2020-03-16"))


def test_score_filter(client, auth_headers):
    submit(client, auth_headers, "Scored Person")
    found = search(client, auth_headers, applicant="Scored Person")
    score = found["items"][0]["confidence"]
    exact = search(client, auth_headers, applicant="Scored Person", min_score=score, max_score=score)
    assert exact["total"] == 1
    if score < 1:
        assert search(client, auth_headers, applicant="Scored Person", min_score=min(score + 0.00001, 1))["total"] == 0
    if score > 0:
        assert search(client, auth_headers, applicant="Scored Person", max_score=max(score - 0.00001, 0))["total"] == 0


@pytest.mark.parametrize("params", [
    {"status": "Maybe"}, {"date_from": "yesterday"}, {"min_score": 2},
    {"limit": 0}, {"limit": 101}, {"offset": -1},
])
def test_invalid_query_is_422(client, auth_headers, params):
    assert client.get("/applications", params=params, headers=auth_headers).status_code == 422


# ---------- pagination ----------
def test_pagination(client, auth_headers):
    made = [submit(client, auth_headers, "Paged Person")["id"] for _ in range(5)]
    pages = [search(client, auth_headers, applicant="Paged Person", limit=2, offset=o) for o in (0, 2, 4)]
    assert [i for p in pages for i in ids(p)] == made[::-1]
    assert all(p["total"] == 5 for p in pages)
    assert sum(pages[0]["counts"].values()) >= 5


# ---------- detail ----------
def test_detail_has_rules_and_shap_values(client, auth_headers):
    app = submit(client, auth_headers, "Detail Person", Credit_History=0)
    detail = client.get(f"/applications/{app['id']}", headers=auth_headers).json()
    results = {r["id"]: r["passed"] for r in detail["reasons"]["rule_results"]}
    assert results == {"R1": False, "R2": True, "R3": True, "R4": True}
    assert len(detail["reasons"]["contributions"]) == 11


def test_rule_that_cannot_be_checked():
    results = {r["id"]: r["passed"] for r in evaluate_rules({**GOOD_APP, "Loan_Amount_Term": 6})}
    assert results["R4"] is False and results["R2"] is None


def test_detail_auth_and_missing(client, auth_headers):
    assert client.get("/applications/1").status_code == 401
    assert client.get("/applications/999999", headers=auth_headers).status_code == 404


# ---------- export ----------
def test_export_uses_filters_neutralises_formulas_and_is_audited(client, auth_headers):
    app = submit(client, auth_headers, "=HYPERLINK(1)")
    r = client.get("/applications/export.csv", params={"applicant": "=HYPERLINK"}, headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert [row["id"] for row in rows] == [str(app["id"])]
    assert rows[0]["applicant_name"] == "'=HYPERLINK(1)"
    log = client.get("/audit-log", headers=auth_headers).json()
    assert log[0]["action"] == "export"


def test_export_needs_login(client):
    assert client.get("/applications/export.csv").status_code == 401


# ---------- stats ----------
def stats(client, headers, **params):
    r = client.get("/stats", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_stats_needs_login_and_validates_days(client, auth_headers):
    assert client.get("/stats").status_code == 401
    assert client.get("/stats", params={"days": 0}, headers=auth_headers).status_code == 422
    assert client.get("/stats", params={"days": 366}, headers=auth_headers).status_code == 422


def test_stats_counts_overrides_and_rule_failures(client, auth_headers):
    before = stats(client, auth_headers)
    failing = submit(client, auth_headers, "Stats Failing", Credit_History=0)  # breaks R1
    assert failing["recommendation"] == "Reject"
    # Approving against a "Reject" recommendation is an override (needs a reason).
    r = client.patch(f"/applications/{failing['id']}/review",
                     json={"officer_decision": "Approved", "reason": "Strong guarantor on file"},
                     headers=auth_headers)
    assert r.status_code == 200

    after = stats(client, auth_headers)
    assert after["total"] == before["total"] + 1
    assert after["approved"] == before["approved"] + 1
    assert after["reviewed"] == before["reviewed"] + 1
    assert after["overrides"] == before["overrides"] + 1
    assert 0 <= after["override_rate"] <= 1 and 0 <= after["approval_rate"] <= 1

    def r1(s):
        return next((f["count"] for f in s["rule_failures"] if f["id"] == "R1"), 0)
    assert r1(after) == r1(before) + 1


def test_stats_per_day_is_zero_filled_and_counts_today(client, auth_headers):
    before = stats(client, auth_headers, days=7)
    assert len(before["per_day"]) == 7
    submit(client, auth_headers, "Stats Daily")
    after = stats(client, auth_headers, days=7)
    assert after["per_day"][-1]["count"] == before["per_day"][-1]["count"] + 1
