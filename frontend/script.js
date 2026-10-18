const API_URL = "http://127.0.0.1:8000";

const loginSection = document.getElementById("login-section");
const dashboardSection = document.getElementById("dashboard-section");
const loginForm = document.getElementById("login-form");
const logoutBtn = document.getElementById("logout-btn");
const form = document.getElementById("loan-form");
const tableBody = document.getElementById("applications-body");

function getToken() {
  return localStorage.getItem("token");
}

function showDashboard() {
  loginSection.style.display = "none";
  dashboardSection.style.display = "block";
  loadApplications();
}

function showLogin() {
  loginSection.style.display = "block";
  dashboardSection.style.display = "none";
}

if (getToken()) showDashboard();

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const formData = new FormData(loginForm);
    const response = await fetch(`${API_URL}/login`, {
      method: "POST",
      body: new URLSearchParams(formData),
    });

    if (!response.ok) {
      alert(`Login failed (status ${response.status}). Check your username and password.`);
      return;
    }

    const data = await response.json();
    if (!data.access_token) {
      alert("Server answered but sent no token: " + JSON.stringify(data));
      return;
    }

    localStorage.setItem("token", data.access_token);
    loginForm.reset();
    showDashboard();
  } catch (error) {
    alert("Login step crashed: " + error.message);
  }
});

logoutBtn.addEventListener("click", () => {
  localStorage.removeItem("token");
  showLogin();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const formData = new FormData(form);
    const payload = Object.fromEntries(formData.entries());
    payload.ApplicantIncome = Number(payload.ApplicantIncome);
    payload.CoapplicantIncome = Number(payload.CoapplicantIncome);
    payload.LoanAmount = Number(payload.LoanAmount);
    payload.Loan_Amount_Term = Number(payload.Loan_Amount_Term);
    payload.Credit_History = Number(payload.Credit_History);

    const response = await fetch(`${API_URL}/predict`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${getToken()}`,
      },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      alert(`Submitting failed (status ${response.status}).`);
      return;
    }

    const result = await response.json();
    if (result.top_factors) {
      const factorsText = result.top_factors
        .map((f) => `• ${f.feature} ${f.impact} the approval odds`)
        .join("\n");
      alert(`Decision: ${result.decision} (${(result.confidence * 100).toFixed(1)}%)\n\nTop factors:\n${factorsText}`);
    } else {
      alert(`Decision: ${result.decision} (${(result.confidence * 100).toFixed(1)}%)`);
    }

    form.reset();
    loadApplications();
  } catch (error) {
    alert("Submit step crashed: " + error.message);
  }
});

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
    tableBody.innerHTML = "";

    applications.forEach((app) => {
      const row = document.createElement("tr");
      const decisionClass = app.decision === "Approved" ? "approved" : "rejected";
      const officerDecision = app.officer_decision || "Pending review";

      row.innerHTML = `
        <td>${app.id}</td>
        <td>${app.applicant_income}</td>
        <td>${app.loan_amount}</td>
        <td class="${decisionClass}">${app.decision}</td>
        <td>${(app.confidence * 100).toFixed(1)}%</td>
        <td>${officerDecision}</td>
        <td>
          <button class="approve-btn" data-id="${app.id}">Approve</button>
          <button class="reject-btn" data-id="${app.id}">Reject</button>
        </td>
      `;
      tableBody.appendChild(row);
    });

    document.querySelectorAll(".approve-btn").forEach((btn) => {
      btn.addEventListener("click", () => reviewApplication(btn.dataset.id, "Approved"));
    });
    document.querySelectorAll(".reject-btn").forEach((btn) => {
      btn.addEventListener("click", () => reviewApplication(btn.dataset.id, "Rejected"));
    });
  } catch (error) {
    alert("Loading the table crashed: " + error.message);
  }
}

async function reviewApplication(id, decision) {
  await fetch(`${API_URL}/applications/${id}/review`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
      "Authorization": `Bearer ${getToken()}`,
    },
    body: JSON.stringify({ officer_decision: decision }),
  });
  loadApplications();
}