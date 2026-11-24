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


def check_rules(app):
    failures = []
    total_income = app["ApplicantIncome"] + app["CoapplicantIncome"]
    term = app["Loan_Amount_Term"]

    if app["Credit_History"] != 1:
        failures.append("Credit history is not good (R1).")

    if term < 12 or term > 480:
        failures.append(f"Loan term of {term:.0f} months is outside the allowed 12 to 480 months (R4).")
    else:
        emi = app["LoanAmount"] * LOAN_UNIT / term
        if total_income > 0 and emi > 0.5 * total_income:
            failures.append(
                f"Monthly EMI of about {emi:,.0f} is more than 50% of total monthly income ({total_income:,.0f}) (R2)."
            )

    if total_income < 1000:
        failures.append(f"Total monthly income of {total_income:,.0f} is below the minimum of 1,000 (R3).")

    return failures