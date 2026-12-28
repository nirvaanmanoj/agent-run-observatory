# Deployment

```
browser or SDK -> Cloudflare Pages (dashboard, forwards /api) -> Render (backend) -> Neon (PostgreSQL)
```

All three have free plans. Do not add a payment method unless you want one: without it, a used-up limit
pauses the site instead of costing money. Never paste the secrets below into chats, issues or commits.

## First setup

Sign in to each service with GitHub. When asked which repositories to share, choose only this one.

### 1. Database: Neon

1. At https://console.neon.tech create a project: PostgreSQL **18**, region **AWS Asia Pacific (Singapore)**.
2. Click **Connect**, turn **Connection pooling off** (the backend has its own pool), and copy the
   connection string. It starts with `postgresql://` and contains `sslmode=require`.

### 2. Dashboard: Cloudflare Pages

1. Log in to Cloudflare and open https://dash.cloudflare.com/?to=/:account/workers-and-pages. Click **Create
   application**. The large options create a Worker, which is a different product: use the small Pages link at
   the bottom, then **Import an existing Git repository**.
2. Choose this repository, branch `main`, and set:

   | Setting | Value |
   |---|---|
   | Framework preset | None |
   | Build command | `npm run build` |
   | Build output directory | `dist` |
   | Root directory (advanced) | `frontend` |

3. Deploy, and note the address, such as `https://NAME.pages.dev`. Cloudflare adds a suffix if the name is
   taken, so copy the address instead of guessing it. Until step 4 the site says that the server is not
   available.

### 3. Backend: Render

1. At https://dashboard.render.com choose **New**, then **Blueprint**, and pick this repository. It reads
   `render.yaml`.
2. Fill in `DATABASE_URL` with the Neon connection string, and `ALLOWED_ORIGINS` with
   `["https://NAME.pages.dev"]`, using your address and no slash at the end.
3. Apply, and wait until the service is live. Note its address, such as `https://NAME.onrender.com`.

### 4. Connect the two

1. In Render, open the service's **Environment** page and copy the value of `PROXY_SECRET`.
2. In Cloudflare, open the Pages project's **Settings**, then **Variables and Secrets**, and add for
   **Production** only:

   | Name | Type | Value |
   |---|---|---|
   | `BACKEND_URL` | Text | the Render address |
   | `PROXY_SECRET` | Secret | the value from Render |

3. Under **Deployments**, in the **All deployments** table, open the **⋯** menu of the latest one and choose
   **Retry deployment**, because new settings apply only to new deployments.

### 5. Send a trace

Create an account, a project and an API key on the site. In `.env` set `ARO_URL=https://NAME.pages.dev` and
`ARO_API_KEY`, then run `.venv\Scripts\python -m examples.repair_agent`.

## Afterwards

- A push to `main` deploys the backend once CI passes, and the dashboard at once. Migrations run when the
  backend starts, so make each one work with the previous version of the code.
- Render skips a push whose last commit changes nothing in `backend/`, even if earlier commits in that push do
  (seen on 2026-12-28; its documentation does not say). Push backend changes last, or use **Manual Deploy**.
- `/api/v1/health` shows which commit is running.
- To close registration, set `REGISTRATION_OPEN` to `false` in Render.
- To go back to an earlier version, use **Rollback** in Render and in Cloudflare. This does not undo migrations.
- If a secret leaks: reset the Neon password and update `DATABASE_URL`; or replace `PROXY_SECRET` in both
  places; or replace `SECRET_KEY`, which logs everyone out for at most one refresh.

## Known limits

- After 15 idle minutes the backend sleeps, and the next visit waits up to about a minute (29 seconds when
  measured on 2026-12-28).
- Neon pauses the database if its 100 monthly compute hours run out. Constant traffic could cause that.
- There is no password reset, email check or self-service account deletion yet.
