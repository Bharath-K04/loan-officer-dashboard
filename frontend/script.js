const API_URL = "http://127.0.0.1:8000";

const $ = (id) => document.getElementById(id);
const loginSection = $("login-section");
const appSection = $("app-section");
const loginForm = $("login-form");
const loanForm = $("loan-form");
const tableBody = $("applications-body");
const messageBox = $("message");
const filterForm = $("filter-form");
const detailDialog = $("detail-dialog");

const PAGE_SIZE = 25;
let pageOffset = 0;
let activeFilters = new URLSearchParams(); // what the table and the export currently use
let latestLoad = 0;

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
  if (detailDialog.open) detailDialog.close();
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
  if (name === "analytics") loadStats();
}

const pct = (rate) => (rate == null ? "–" : `${(rate * 100).toFixed(1)}%`);

async function loadStats() {
  try {
    const response = await fetch(`${API_URL}/stats?days=30`, {
      headers: { "Authorization": `Bearer ${getToken()}` },
    });
    if (response.status === 401) {
      showLogin();
      return;
    }
    if (!response.ok) {
      alert(`Loading analytics failed (status ${response.status}).`);
      return;
    }
    const s = await response.json();

    $("an-total").textContent = s.total;
    $("an-pending").textContent = s.pending;
    $("an-approval").textContent = pct(s.approval_rate);
    $("an-approval-lbl").textContent = `Approval rate (${s.approved} of ${s.reviewed} reviewed)`;
    $("an-override").textContent = pct(s.override_rate);
    $("an-override-lbl").textContent = `Officer override rate (${s.overrides} of ${s.reviewed} reviewed)`;

    const top = s.rule_failures.length ? s.rule_failures[0].count : 1;
    $("an-failures").innerHTML = s.rule_failures.length
      ? s.rule_failures.map((f) => `
          <div class="fail-row">
            <span>${esc(f.id)} · ${esc(f.title)}</span>
            <div class="fail-track"><div class="fail-bar" style="width:${(f.count / top) * 100}%"></div></div>
            <span>${f.count}</span>
          </div>`).join("")
      : '<p class="muted">No rule failures recorded.</p>';
    $("an-failures-note").textContent = s.rule_failures_not_recorded
      ? `${s.rule_failures_not_recorded} older application(s) have no per-rule results and are not counted.`
      : "";

    const peak = Math.max(...s.per_day.map((d) => d.count), 1);
    $("an-chart").innerHTML = s.per_day.map((d) =>
      `<div class="${d.count ? "" : "zero"}" style="height:${(d.count / peak) * 100}%" title="${esc(d.date)}: ${d.count}"></div>`
    ).join("");
    $("an-first").textContent = s.per_day[0].date;
    $("an-last").textContent = `${s.per_day[s.per_day.length - 1].date} (peak ${peak})`;
  } catch (error) {
    alert("Loading analytics crashed: " + error.message);
  }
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

function readFilters() {
  const params = new URLSearchParams();
  for (const [key, raw] of new FormData(filterForm)) {
    const value = raw.trim();
    if (!value) continue;
    // Officers type percentages; the API expects 0 to 1.
    params.set(key, key.endsWith("_score") ? Number(value) / 100 : value);
  }
  return params;
}

function applyFilters(filters) {
  activeFilters = filters;
  pageOffset = 0;
  loadApplications();
}

filterForm.addEventListener("submit", (event) => {
  event.preventDefault();
  applyFilters(readFilters());
});

$("clear-filters").addEventListener("click", () => {
  filterForm.reset();
  applyFilters(new URLSearchParams());
});

$("prev-page").addEventListener("click", () => {
  pageOffset = Math.max(0, pageOffset - PAGE_SIZE);
  loadApplications();
});

$("next-page").addEventListener("click", () => {
  pageOffset += PAGE_SIZE;
  loadApplications();
});

$("export-btn").addEventListener("click", async () => {
  try {
    // A plain link can't send the Authorization header, so fetch the file and save it from memory.
    const response = await fetch(`${API_URL}/applications/export.csv?${activeFilters}`, {
      headers: { "Authorization": `Bearer ${getToken()}` },
    });
    if (response.status === 401) {
      showLogin();
      return;
    }
    if (!response.ok) {
      alert(`Export failed (status ${response.status}).`);
      return;
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = "applications.csv";
    link.click();
    URL.revokeObjectURL(url);
  } catch (error) {
    alert("Export step crashed: " + error.message);
  }
});

async function loadApplications() {
  const loadId = ++latestLoad;
  try {
    const params = new URLSearchParams(activeFilters);
    params.set("limit", PAGE_SIZE);
    params.set("offset", pageOffset);
    const response = await fetch(`${API_URL}/applications?${params}`, {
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

    const page = await response.json();
    if (loadId !== latestLoad) return; // a newer request replaced this one

    // Reviewing the last row of the last page can leave us past the end.
    if (!page.items.length && page.total > 0 && pageOffset > 0) {
      pageOffset = Math.floor((page.total - 1) / PAGE_SIZE) * PAGE_SIZE;
      return loadApplications();
    }

    const applications = page.items;
    tableBody.innerHTML = "";
    if (!applications.length) {
      tableBody.innerHTML = '<tr><td colspan="7" class="muted">No applications found.</td></tr>';
    }

    applications.forEach((app) => {
      const status = app.status || "Pending Approval";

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
        <td><strong>#${app.id}</strong><div class="muted">${esc(app.created_at)}</div>
          <button class="secondary link" data-view="${app.id}">Details</button></td>
        <td>
          <strong>${esc(app.applicant_name || "Name not recorded")}</strong><br>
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

    $("count-pending").textContent = page.counts["Pending Approval"];
    $("count-approved").textContent = page.counts["Approved"];
    $("count-rejected").textContent = page.counts["Rejected"];

    $("page-info").textContent = page.total
      ? `Showing ${pageOffset + 1}–${pageOffset + applications.length} of ${page.total}`
      : "0 results";
    $("prev-page").disabled = pageOffset === 0;
    $("next-page").disabled = pageOffset + applications.length >= page.total;
  } catch (error) {
    alert("Loading the table crashed: " + error.message);
  }
}

tableBody.addEventListener("click", (event) => {
  const view = event.target.closest("button[data-view]");
  if (view) return showDetail(view.dataset.view);
  const btn = event.target.closest("button[data-id]");
  if (btn) reviewApplication(btn.dataset.id, btn.dataset.decision, btn.dataset.rec);
});

function renderRuleResults(reasons) {
  if (!reasons || !reasons.rule_results) return renderReasons(reasons); // older applications
  return reasons.rule_results.map((r) => {
    const [label, badge] = r.passed === true ? ["Passed", "approved"]
      : r.passed === false ? ["Failed", "rejected"] : ["Not checked", "pending"];
    return `<div class="rule"><span class="badge ${badge}">${label}</span>
      <strong>${esc(r.id)} · ${esc(r.title)}</strong><br>${esc(r.detail)}</div>`;
  }).join("");
}

function renderContributions(reasons) {
  if (!reasons || !reasons.contributions) {
    return '<p class="muted">Per-factor SHAP values were not recorded for this older application.</p>';
  }
  const largest = Math.max(...reasons.contributions.map((c) => Math.abs(c.value))) || 1;
  const rows = reasons.contributions.map((c) => `
    <div class="shap-row">
      <span>${esc(c.label)}</span>
      <div class="shap-track"><div class="shap-bar ${c.value > 0 ? "up" : "down"}"
        style="width:${(Math.abs(c.value) / largest) * 100}%"></div></div>
      <span>${c.value > 0 ? "+" : ""}${Number(c.value).toFixed(3)}</span>
    </div>`).join("");
  return '<p class="muted">SHAP values: positive (green) pushed towards approval, negative (red) towards rejection. Longer bars mattered more.</p>' + rows;
}

async function showDetail(id) {
  try {
    const response = await fetch(`${API_URL}/applications/${id}`, {
      headers: { "Authorization": `Bearer ${getToken()}` },
    });
    if (response.status === 401) {
      showLogin();
      return;
    }
    if (!response.ok) {
      alert(`Loading the application failed (status ${response.status}).`);
      return;
    }
    const app = await response.json();
    const facts = [
      ["Status", app.status || "Pending Approval"],
      ["Submitted", `${app.created_at} UTC by ${app.submitted_by || "unknown"}`],
      ["Gender", app.gender], ["Married", app.married],
      ["Dependents", app.dependents], ["Education", app.education],
      ["Self employed", app.self_employed], ["Property area", app.property_area],
      ["Applicant income", app.applicant_income], ["Co-applicant income", app.coapplicant_income],
      ["Loan amount (thousands)", app.loan_amount], ["Loan term (months)", app.loan_amount_term],
      ["Credit history", app.credit_history === 1 ? "Good" : "Not good"],
      ["Model approval odds", `${(app.confidence * 100).toFixed(1)}%`],
    ];
    if (app.reviewed_by) facts.push(["Reviewed", `${app.reviewed_at || ""} by ${app.reviewed_by}`]);
    if (app.override_reason) facts.push(["Review reason", app.override_reason]);

    $("detail-body").innerHTML = `
      <h2>#${esc(app.id)} · ${esc(app.applicant_name || "Name not recorded")}</h2>
      <div class="facts">${facts.map(([k, v]) => `<div><span class="muted">${esc(k)}</span><br>${esc(v)}</div>`).join("")}</div>
      <h3>Decision summary</h3>${renderSummary(app.summary)}
      <h3>Policy rules</h3>${renderRuleResults(app.reasons)}
      <h3>Model explanation</h3>${renderContributions(app.reasons)}
    `;
    detailDialog.showModal();
    detailDialog.scrollTop = 0; // focusing the Close button would otherwise open it at the bottom
  } catch (error) {
    alert("Opening the details crashed: " + error.message);
  }
}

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