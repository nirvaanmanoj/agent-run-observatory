# Development

Two ways to run the project. Both need a `.env` file: copy `.env.example` and fill it in.

## Native Windows (daily work)

Needs Python 3.13, Node.js 26 and PostgreSQL 18. Run commands in PowerShell from the project folder.

### Install PostgreSQL without administrator rights

1. Download the 18.x Windows x86-64 ZIP from the
   [EDB page linked by postgresql.org](https://www.enterprisedb.com/download-postgresql-binaries), and
   compare its SHA-256 with the `.sha256` file at the same address.
2. Extract `pgsql\bin`, `pgsql\lib` and `pgsql\share`, including subfolders, to
   `C:\dev\tools\postgresql-18.7`.
3. Create the database files. It asks for a password for the `postgres` administrator:

   ```powershell
   C:\dev\tools\postgresql-18.7\bin\initdb.exe -D C:\dev\data\agent-run-observatory -U postgres -W --auth=scram-sha-256 --encoding=UTF8 --locale=C --locale-provider=builtin --builtin-locale=C.UTF-8
   ```

4. In `postgresql.conf` set `listen_addresses = 'localhost'`. In `pg_hba.conf` keep only the
   `127.0.0.1/32` and `::1/128` lines for `all all`, with `scram-sha-256`.
5. Start the server, then open `psql` as `postgres` and create the application account:

   ```sql
   CREATE ROLE aro_app LOGIN PASSWORD 'choose-one' NOSUPERUSER NOCREATEDB NOCREATEROLE;
   CREATE DATABASE aro_dev OWNER aro_app;
   CREATE DATABASE aro_test OWNER aro_app;
   ```

Folders directly under `C:\` can often be read by other accounts on the computer. Restrict `.env` and
the data folder to your own account if you share it.

### Everyday commands

| Task | Command |
|---|---|
| Start the database | `powershell -ExecutionPolicy Bypass -File scripts\db.ps1 start` |
| Stop the database | `powershell -ExecutionPolicy Bypass -File scripts\db.ps1 stop` |
| Install or update packages | `.venv\Scripts\python -m pip install -e "backend[dev]" -e "sdk[dev]"` |
| Apply migrations | `.venv\Scripts\python -m app.migrate` |
| Run the API | `.venv\Scripts\uvicorn app.main:create_app --factory --reload` |
| Run the dashboard | `npm.cmd run dev` in `frontend`, then open http://localhost:5173 |
| Create a `SECRET_KEY` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| Backend tests | `.venv\Scripts\python -m pytest backend` |
| SDK tests | `.venv\Scripts\python -m pytest sdk` |
| Browser tests | `npm.cmd run e2e` in `frontend`. Uses the installed Chrome |
| Lint and format | `.venv\Scripts\ruff check .` and `.venv\Scripts\ruff format .` |

PostgreSQL does not start with Windows. API documentation is at http://127.0.0.1:8000/docs.
Backend tests **erase** the database in `TEST_DATABASE_URL`, and refuse any name not ending in `_test`.
Browser tests use the same database, so do not run both at once. They start their own servers.

### Run the example agent

With the database and API running:

1. `.venv\Scripts\python -m examples.local setup` creates a local account, saves an API key in `.env`
   and stores the success criteria.
2. `.venv\Scripts\python -m examples.repair_agent` repairs a copy of a small broken project and sends
   the trace.
3. `.venv\Scripts\python -m examples.local show` prints the trace, verdict and findings. Or log in to
   the dashboard with the same account.

`backend/app/redaction.py` and the SDK's `_redaction.py` must stay identical. A test checks this.

### Change the database schema

1. Edit `backend/app/models.py`.
2. From `backend`, run `..\.venv\Scripts\alembic revision --autogenerate --rev-id 0002 -m "what changed"`,
   using the next number.
3. Read the generated file, because autogeneration misses some changes. Then apply it and commit it.

A test fails if the models and migrations disagree.

## Docker Compose (optional)

Set `COMPOSE_DB_PASSWORD` and `SECRET_KEY` in `.env`, then run `docker compose up --build`. It starts PostgreSQL, the
backend and the dashboard (http://localhost:5173), and applies migrations. They are available only on this
computer, and the database only to the backend container.

## Benchmark

Start the backend, then create a project and a `manage` API key in the dashboard. The project ID is in the
page address. Commit your changes first, because the results name the commit that produced them.

```powershell
$env:ARO_MANAGE_KEY = Get-Clipboard
.venv\Scripts\python -m benchmark --project PROJECT_ID
```

This rewrites `benchmark/results` and adds the comparison to the project's **Benchmarks** page. Never edit those
files by hand. Add `--url https://NAME.pages.dev` to use the live site instead.
