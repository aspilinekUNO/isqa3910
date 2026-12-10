# MPS Administrator Dashboard — Technical Handoff

## Scope

This add-on provides staff resource feedback (1–5 stars and optional comment), an administrator-only feedback dashboard, a read-only resource directory, system health checks, and maintenance documentation. It does **not** add editing, link crawling, a production identity provider, or logging of searches that staff did not choose to rate.

## Source of truth

`mps_resources.json` is the resource dataset used by search. `resource_catalog.json` holds the direct destinations used by the Information Tree sidebar. Feedback is validated against **both** files and joined to resources by `resource_id`.

Staff can rate the tool in every way they interact with it:

| Staff interaction | Feedback stored as |
|---|---|
| Search returns results | Each result card has a 1–5 star form (`access_method = search`, the question is saved in `query`) |
| Search returns no match | Star form on the "no match" reply (`resource_id = SEARCH-NO-MATCH`, question saved); shown on the dashboard under **Unanswered questions** |
| Clicking any Information Tree link | Star form appears in the chat (`access_method = tree`) |

Every sidebar link in `frontend/index.html` has a `data-resource-id`. When adding a link, add a matching entry to `resource_catalog.json` (or reuse an ID from `mps_resources.json`) and run `python -m pytest tests/test_feedback.py -q`; the test fails if any sidebar link cannot be rated.

## Start locally

From repository root:

```bash
python -m pip install -r requirements.txt
cp .env.example .env        # then edit MPS_ADMIN_USERNAME / MPS_ADMIN_PASSWORD
uvicorn backend.app.main:app --reload
```

On Windows PowerShell use `Copy-Item .env.example .env`. `.env` is ignored by Git, so passwords are never committed. Environment variables set in the shell also work.

- Staff interface: `http://localhost:8000/`
- Admin interface: `http://localhost:8000/api/admin`
- Basic health: `http://localhost:8000/api/health`
- Feedback API: `POST /api/feedback` with `resource_id`, `rating`, `comment`, `access_method`, optional `query`.
- Tests: `python -m pip install pytest httpx` then `python -m pytest tests/test_feedback.py -q`

## Azure App Service (deploy from GitHub)

The team workflow `.github/workflows/azure-webapps-python.yml` deploys automatically when changes are merged into `main`; feature branches are not deployed. Besides the admin settings below, set `SESSION_SECRET` (used by the staff login) to a long random value in Application settings.

1. In the App Service, open **Configuration > Application settings** and add `MPS_ADMIN_USERNAME` and `MPS_ADMIN_PASSWORD`. Without them the dashboard returns HTTP 503 with a message saying they are missing.
2. Startup command: `python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000`.
3. Feedback is stored at `/home/data/feedback.sqlite3` on App Service, which survives GitHub redeployments (the app folder is replaced on each deploy). Override with `MPS_FEEDBACK_DB` if needed.
4. After deploying, open `/api/admin`, check the **System health** tab shows every row as OK, submit one rating from the staff page, and confirm it appears on the dashboard.

## Security and privacy

The prototype uses HTTP Basic authentication, configured through server environment variables. Missing credentials fail closed. This is suitable only for local testing or HTTPS-protected controlled environments; **replace with MPS-approved SSO/role-based access before district deployment**. Basic credentials must never be sent over plaintext HTTP on a network. Administrator JSON endpoints require the same authorization as the dashboard. Staff feedback is anonymous; avoid collecting names, email addresses, passwords, or sensitive personal information in comments. Add an approved retention policy, rate limiting, audit monitoring, and privacy review before launch. The API currently has permissive CORS inherited from the original project; restrict it to approved origins in deployment.

## Storage and recovery

Feedback is stored by default in `runtime/feedback.sqlite3` and excluded from Git. Set `MPS_FEEDBACK_DB` to override. Ensure the server account can write to its parent directory. Back up the SQLite database using SQLite's backup API or a coordinated filesystem snapshot, not an unsafe copy during active writes. Restore from a verified backup and test that dashboard feedback is visible. Decide backup cadence and retention with MPS IT.

## Operations

- To update resources, edit `mps_resources.json`, preserve stable `resource_id` values, validate JSON, run existing search tests, and redeploy.
- To troubleshoot ratings, check that the resource ID exists in `mps_resources.json` or `resource_catalog.json`, the backend can write to SQLite, and `POST /api/feedback` returns HTTP 201.
- To troubleshoot the dashboard, verify admin environment variables and `GET /api/admin/health`. Missing variables return HTTP 503 with an explanation; wrong credentials return HTTP 401.
- The health page tests file presence and feedback database connectivity, not search ranking, external link status, or MPS SSO availability.
- Review feedback regularly; this implementation does not automatically generate tickets or notify administrators.

## Acceptance checklist

- [x] Staff can submit 1–5 stars with an optional comment for a search result.
- [x] Staff can rate a search that found no matching resource.
- [x] Submissions reject invalid ratings and unknown resource IDs.
- [x] Staff cannot read feedback or resource administration APIs without administrator credentials.
- [x] Administrators can see feedback, aggregate ratings, unanswered questions, and the read-only resource directory.
- [x] Health checks report missing resource files and database errors.
- [ ] Backups and recovery are tested in the target hosting environment.
- [ ] MPS confirms hosting, authentication, privacy, and retention policies.
- [x] Every Information Tree link is integrated with the feedback form.
