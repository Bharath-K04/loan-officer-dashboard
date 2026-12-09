LOAN_UNIT = 1000  # LoanAmount in the dataset is assumed to be in thousands

RULES = [
    {"id": "R1", "title": "Credit history",
     "text": "The applicant must have a good credit history."},
    {"id": "R2", "title": "Repayment burden",
     "text": "The monthly EMI (loan amount divided by the term in months) must not be more than 50% of total monthly income (applicant plus co-applicant)."},
    {"id": "R3", "title": "Minimum income",
     "text": "Total monthly income must be at least 1,000."},
    {"id": "R4", "title": "Loan term",
     "text": "The loan term must be between 12 and 480 months."},
]

FRIENDLY_NAMES = {
    "Gender": "Gender",
    "Married": "Marital status",
    "Dependents": "Number of dependents",
    "Education": "Education",
    "Self_Employed": "Self-employment status",
    "ApplicantIncome": "Applicant income",
    "CoapplicantIncome": "Co-applicant income",
    "LoanAmount": "Loan amount",
    "Loan_Amount_Term": "Loan term",
    "Credit_History": "Credit history",
    "Property_Area": "Property area",
}


def evaluate_rules(app):
    """One result per policy rule. passed is True, False, or None when the rule could not be checked."""
    total_income = app["ApplicantIncome"] + app["CoapplicantIncome"]
    term = app["Loan_Amount_Term"]
    term_ok = 12 <= term <= 480
    outcomes = {}

    if app["Credit_History"] == 1:
        outcomes["R1"] = (True, "Credit history is good.")
    else:
        outcomes["R1"] = (False, "Credit history is not good (R1).")

    if not term_ok:
        outcomes["R2"] = (None, "Not checked because the loan term is invalid.")
    elif total_income <= 0:
        outcomes["R2"] = (None, "Not checked because there is no income.")
    else:
        emi = app["LoanAmount"] * LOAN_UNIT / term
        if emi > 0.5 * total_income:
            outcomes["R2"] = (False, f"Monthly EMI of about {emi:,.0f} is more than 50% of total monthly income ({total_income:,.0f}) (R2).")
        else:
            outcomes["R2"] = (True, f"Monthly EMI of about {emi:,.0f} is within 50% of total monthly income ({total_income:,.0f}).")

    if total_income >= 1000:
        outcomes["R3"] = (True, f"Total monthly income of {total_income:,.0f} meets the minimum of 1,000.")
    else:
        outcomes["R3"] = (False, f"Total monthly income of {total_income:,.0f} is below the minimum of 1,000 (R3).")

    if term_ok:
        outcomes["R4"] = (True, f"Loan term of {term:.0f} months is within 12 to 480 months.")
    else:
        outcomes["R4"] = (False, f"Loan term of {term:.0f} months is outside the allowed 12 to 480 months (R4).")

    return [
        {"id": r["id"], "title": r["title"], "passed": outcomes[r["id"]][0], "detail": outcomes[r["id"]][1]}
        for r in RULES
    ]
