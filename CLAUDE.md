# Loan officer dashboard

FastAPI + SQLite backend (`backend/`), plain HTML/JS frontend (`frontend/`), scikit-learn model with SHAP explanations (`model/`).

## Commands
Run backend commands from `backend/` (model paths are relative):
- Tests: `../venv/Scripts/python.exe -m pytest`
- Server: `../venv/Scripts/python.exe -m uvicorn main:app --reload` (port 8000)
- New officer: `../venv/Scripts/python.exe create_officer.py`

Other:
- Frontend: `venv/Scripts/python.exe -m http.server 5500 -d frontend`
- Docker (both services): `docker compose up --build`
- Retrain: from `model/`, `python train_model.py`

## Conventions
- `.env` holds `SECRET_KEY`; never read or commit it. `.env.example` lists the variables.
- SQL: user values go in as query parameters, never string formatting.
- Endpoints other than `/login` and `/rules` require `get_current_officer`.
- Record officer actions with `log_audit`.
- Schema changes: add the column to `new_columns` in `database.py` so existing databases migrate.
- `docs/` is intentionally untracked.
