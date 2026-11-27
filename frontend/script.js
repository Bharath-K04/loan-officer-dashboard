const API_URL = "http://127.0.0.1:8000";

const $ = (id) => document.getElementById(id);
const loginSection = $("login-section");
const appSection = $("app-section");
const loginForm = $("login-form");
const loanForm = $("loan-form");
const tableBody = $("applications-body");
const messageBox = $("message");

function getToken() {
  return localStorage.getItem("token");
}

function esc(text) {
  const div = document.createElement("div");
  div.textContent = text == null ? "" : String(text);
  return div.innerHTML;
}

function renderSummary(summary) {
  if (!summary) return '<span class="muted">Not recorded (older application)</span>';
  return summary
    .split("\n")
    .map((line) => `<div style="margin-bottom:4px;">${esc(line)}</div>`)
    .join("");
}

function showMessage(text) {
  messageBox.textContent = text;
  messageBox.style.display = "block";
  setTimeout(() => (messageBox.style.display = "none"), 6000);
}

function showApp() {
  loginSection.style.display = "none";
  appSection.style.display = "block";
  switchTab("dashboard");
}

function showLogin() {
  appSection.style.display = "none";
  loginSection.style.display = "block";
}

function switchTab(name) {
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.style.display = panel.id === `tab-${name}` ? "block" : "none";
  });
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === name);
  });
  if (name === "dashboard") loadApplications();
  if (name === "support") loadRules();
}

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

if (getToken()) showApp();

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const response = await fetch(`${API_URL}/login`, {
      method: "POST",
      body: new URLSearchParams(new FormData(loginForm)),
    });
    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      alert(`Login failed: ${err.detail || "status " + response.status}`);
      return;
    }
    const data = await response.json();
    localStorage.setItem("token", data.access_token);
    loginForm.reset();
    showApp();
  } catch (error) {
    alert("Login step crashed: " + error.message);
  }
});

$("logout-btn").addEventListener("click", () => {
  localStorage.removeItem("token");
  showLogin();
});

loanForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const payload = Object.fromEntries(new FormData(loanForm).entries());
    payload.ApplicantIncome = Number(payload.ApplicantIncome);
    payload.CoapplicantIncome = Number(payload.CoapplicantIncome);
    payload.LoanAmount = Number(payload.LoanAmount);
    payload.Loan_Amount_Term = Number(payload.Loan_Amount_Term);
    payload.Credit_History = Number(payload.Credit_History);

    const response = await fetch(`${API_URL}/applications`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${getToken()}`,
      },
      body: JSON.stringify(payload),
    });

    if (response.status === 401) {
      showLogin();
      return;
    }
    if (!response.ok) {
      alert(`Submitting failed (status ${response.status}).`);
      return;
    }

    const result = await response.json();
    loanForm.reset();
    switchTab("dashboard");
    showMessage(`Application #${result.id} submitted. Status: ${result.status}.`);
  } catch (error) {
    alert("Submit step crashed: " + error.message);
  }
});

function renderReasons(reasons) {
  if (!reasons) return '<span class="muted">Not recorded (older application)</span>';

  let html = "";
  if (reasons.rule_failures.length) {
    html += "<strong>Policy rules failed:</strong><ul>";
    html += reasons.rule_failures.map((r) => `<li>${esc(r)}</li>`).join("");
    html += "</ul>";
  } else {
    html += "<strong>All policy rules passed.</strong>";
  }
  html += '<div class="muted" style="margin-top:6px;">Model\'s top factors:</div><ul>';
  html += reasons.model_factors.map((f) => `<li>${esc(f)}</li>`).join("");
  html += "</ul>";
  return html;
}

async function loadApplications() {
  try {
    const response = await fetch(`${API_URL}/applications`, {
      headers: { "Authorization": `Bearer ${getToken()}` },
    });
    if (response.status === 401) {
      showLogin();
      return;
    }
    if (!response.ok) {
      alert(`Loading applications failed (status ${response.status}).`);
      return;
    }

    const applications = await response.json();
    let pending = 0, approved = 0, rejected = 0;
    tableBody.innerHTML = "";

    applications.forEach((app) => {
      const status = app.status || "Pending Approval";
      if (status === "Approved") approved++;
      else if (status === "Rejected") rejected++;
      else pending++;

      const badgeClass = status === "Approved" ? "approved" : status === "Rejected" ? "rejected" : "pending";

      let recommendation;
      if (app.recommendation) {
        recommendation = app.recommendation === "Approve" ? "Recommends approval" : "Recommends rejection";
      } else {
        recommendation = `Model said: ${app.decision}`;
      }

      const action = status === "Pending Approval"
        ? `<button class="approve" data-id="${app.id}" data-rec="${esc(app.recommendation || (app.decision === "Approved" ? "Approve" : "Reject"))}" data-decision="Approved">Approve</button>
           <button class="reject" data-id="${app.id}" data-rec="${esc(app.recommendation || (app.decision === "Approved" ? "Approve" : "Reject"))}" data-decision="Rejected">Reject</button>`
        : `<span class="muted">${esc(status)} by ${esc(app.reviewed_by || "officer")}</span>`;

      const row = document.createElement("tr");
      row.innerHTML = `
        <td><strong>#${app.id}</strong><div class="muted">${esc(app.created_at)}</div></td>
        <td>
          Income ${esc(app.applicant_income)}${app.coapplicant_income ? " + " + esc(app.coapplicant_income) : ""}
          <div class="muted">Loan ${esc(app.loan_amount)} over ${esc(app.loan_amount_term)} months</div>
        </td>
        <td><span class="badge ${badgeClass}">${esc(status)}</span></td>
        <td>${esc(recommendation)}<div class="muted">Model approval odds: ${(app.confidence * 100).toFixed(1)}%</div></td>
	<td>${renderSummary(app.summary)}</td>
        <td>${renderReasons(app.reasons)}</td>
        <td>${action}</td>
      `;
      tableBody.appendChild(row);
    });

    $("count-pending").textContent = pending;
    $("count-approved").textContent = approved;
    $("count-rejected").textContent = rejected;
  } catch (error) {
    alert("Loading the table crashed: " + error.message);
  }
}

tableBody.addEventListener("click", (event) => {
  const btn = event.target.closest("button[data-id]");
  if (btn) reviewApplication(btn.dataset.id, btn.dataset.decision, btn.dataset.rec);
});

async function reviewApplication(id, decision, recommendation) {
  // Disagreeing with the system's recommendation is an override and needs a written reason.
  const recommended = recommendation === "Approve" ? "Approved" : "Rejected";
  let reason = null;
  if (decision !== recommended) {
    reason = prompt(`You are overriding the recommendation (${recommended}). Please give a reason (min 10 characters):`);
    if (reason === null) return; // officer cancelled
  }
  try {
    const response = await fetch(`${API_URL}/applications/${id}/review`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${getToken()}`,
      },
      body: JSON.stringify({ officer_decision: decision, reason }),
    });
    if (response.status === 401) { localStorage.removeItem("token"); showLogin(); alert("Session expired. Please log in again."); return; }
    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      alert(`Could not save the decision: ${err.detail || "status " + response.status}`);
      return;
    }
    loadApplications();
  } catch (error) {
    alert("Review step crashed: " + error.message);
  }
}

async function loadRules() {
  try {
    const response = await fetch(`${API_URL}/rules`);
    const rules = await response.json();
    $("rules-list").innerHTML = rules
      .map((r) => `<div class="rule"><strong>${esc(r.id)} · ${esc(r.title)}</strong><br>${esc(r.text)}</div>`)
      .join("");
  } catch (error) {
    $("rules-list").textContent = "Could not load the rules right now.";
  }
}