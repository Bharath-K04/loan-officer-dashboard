import os
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score
from sklearn.metrics import (
    accuracy_score, precision_score, recall_score, f1_score, roc_auc_score
)
import joblib

# ----------------------------
# LOAD DATA
# ----------------------------
df = pd.read_csv("synthetic_loan_dataset.csv")

# ----------------------------
# ENCODE CATEGORICAL COLUMNS
# (and remember each encoder so we can reuse it later)
# ----------------------------
encoders = {}
for col in df.select_dtypes(include="object").columns:
    le = LabelEncoder()
    df[col] = le.fit_transform(df[col])
    encoders[col] = le

# ----------------------------
# TRAIN-TEST SPLIT
# ----------------------------
X = df.drop("Loan_Status", axis=1)
y = df["Loan_Status"]
X_train, X_test, y_train, y_test = train_test_split(
    X, y, test_size=0.2, random_state=42
)

# ----------------------------
# TRAIN THE MODEL
# ----------------------------
model = RandomForestClassifier(n_estimators=200, random_state=42)
model.fit(X_train, y_train)

# ----------------------------
# EVALUATION
# ----------------------------
preds = model.predict(X_test)
probs = model.predict_proba(X_test)[:, 1]

acc = accuracy_score(y_test, preds)
precision = precision_score(y_test, preds)
recall = recall_score(y_test, preds)
f1 = f1_score(y_test, preds)
roc_auc = roc_auc_score(y_test, probs)

print(f"Accuracy:  {acc:.4f}")
print(f"Precision: {precision:.4f}")
print(f"Recall:    {recall:.4f}")
print(f"F1 Score:  {f1:.4f}")
print(f"ROC-AUC:   {roc_auc:.4f}")

importances = pd.Series(model.feature_importances_, index=X.columns).sort_values(ascending=False)
print("\nWhat the model weighs most heavily:")
print(importances)
# ----------------------------
# SAVE EVERYTHING TO DISK
# ----------------------------
os.makedirs("saved", exist_ok=True)
joblib.dump(model, "saved/loan_model.pkl")
joblib.dump(encoders, "saved/encoders.pkl")
joblib.dump(list(X.columns), "saved/feature_columns.pkl")

print("Saved model, encoders, and column order to model/saved/")