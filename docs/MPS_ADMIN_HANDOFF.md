# MPS Administrator Dashboard — Technical Handoff

## Scope

This add-on provides staff resource feedback (1–5 stars and optional comment), an administrator-only dashboard with flagged searches, a read-only resource directory, system health checks, and maintenance documentation. It does **not** add resource editing or link crawling.

## Source of truth

`tree/information_catalog.jsonl` is the active resource catalog. `mps_data.py` provides the shared cached loader for search, runtime Information Tree browsing, feedback validation, and the administrator resource directory. Preliminary title-based privacy exclusions are applied by the loader. The generated `tree/information_tree.json` is retained for structural validation and maintenance. Feedback is associated with resources by `resource_id`; historical feedback may reference retired IDs.

Staff can rate the tool in every way they interact with it:

| Staff interaction | Feedback stored as |
|---|---|
| Search returns results | Each result card has a 1–5 star form (`access_method = search`, the question is saved in `query`) |
| Search returns no match | Star form on the "no match" reply (`resource_id = SEARCH-NO-MATCH`, question saved); shown on the dashboard under **Unanswered questions** |
| Clicking any Information Tree link | Star form appears in the chat (`access_method = tree`) |

Sidebar links are generated dynamically from the filtered catalog. The feedback tests verify catalog membership for tree resources and submit representative ratings. Run `python -m pytest tests/test_feedback.py tests/test_information_tree_api.py -q` after catalog changes.

The dashboard separates resource ratings, topic ratings, unanswered questions, recent feedback, flagged messages, the resource directory, system health, and the maintenance guide into tabs. The directory supports text, school, and category filtering and displays 50 resources per page. It shows original catalog classifications, which may differ from the runtime District Policies grouping.

The **Flagged messages** tab lists blocked searches, including the original
message, user name, user ID, email when available, UTC time, reason, topic,
and conversation ID. Select the tab or **Refresh messages** to load it.
Previously blocked messages remain listed, but their original text and reason
are unavailable if they were not saved at the time. This view does not send
automatic notifications.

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

The repository contains Azure deployment workflows. Confirm the active workflow, deployment target, and triggers before deploying; deployment has not yet been verified for this release. Besides the admin settings below, set `SESSION_SECRET` (used by the staff login) to a long random value in Application settings.

1. In the App Service, open **Configuration > Application settings** and add `MPS_ADMIN_USERNAME` and `MPS_ADMIN_PASSWORD`. Without them the dashboard returns HTTP 503 with a message saying they are missing.
2. Startup command: `python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000`.
3. Configure Azure SQL and apply `migrate_feedback.sql` before deploying. For an existing chat database, apply `migrate_chat_history.sql`, `migrate_conversations_bookmarks.sql`, and then `migrate_flagged_messages.sql` before deploying. The application principal needs SELECT and INSERT on `dbo.feedback` and `dbo.ChatHistory`, and SELECT on `dbo.Users`; the existing migrations grant the chat and feedback permissions to `db_user_manager` when present. New feedback is linked to the authenticated user. Older feedback stays in `/home/data/feedback.sqlite3` and is not included in the Azure SQL dashboard.
4. After deploying, open `/api/admin`, check the **System health** tab shows every row as OK, submit one rating from the staff page, and confirm it appears on the dashboard.

## Security and privacy

The application uses Microsoft sign-in and requires an administrator session plus HTTP Basic credentials for administrator access. Basic credentials are configured through server environment variables. Missing credentials fail closed. Basic credentials must never be sent over plaintext HTTP on a network. Administrator JSON endpoints require the same authorization as the dashboard.

New blocked searches retain their original text in the chat database for
administrator review, alongside the submitting user's identifier and block
reason. They may contain sensitive student information or credentials. Regular
chat history continues to show the privacy placeholder; database access can
still expose the original text, so protect database accounts and backups as well
as the dashboard. No automatic deletion or retention period is implemented.
Obtain district privacy approval and establish retention and secure deletion
procedures before production use. New feedback includes the user's identifier
and is not anonymous; avoid collecting passwords or sensitive personal
information in comments. Add rate limiting, audit monitoring, and privacy
review before launch. Review CORS and restrict it to approved origins in
deployment. Title-based exclusions and query safety checks do not guarantee
that sensitive resources are absent. Review resource permissions and catalog
contents before production access.

## Storage and recovery

When Azure SQL is configured, feedback is stored there with the authenticated user identifier. Otherwise feedback is stored by default in `runtime/feedback.sqlite3` (or `/home/data/feedback.sqlite3` on App Service), and `MPS_FEEDBACK_DB` overrides that path. Older SQLite records lack user identifiers. Switching to Azure SQL does not migrate those records or show them on the Azure-backed dashboard; retain the SQLite database separately. Back up the selected database securely; use SQLite's backup API or a coordinated snapshot for SQLite. Restore from a verified backup and test dashboard visibility. Decide backup cadence and retention with MPS IT.

Flagged searches use the chat database, not the feedback database: Azure SQL
when configured, otherwise `runtime/app.db` or the `MPS_LOCAL_DB` path. Local
SQLite adds the required columns automatically. Switching databases does not
migrate existing chats or flags. Secure backups of the chat database because
they include original blocked messages.

## Operations

- To update resources, obtain the approved source manifest, update construction rules in `construct-tree.py` as needed, and regenerate the files in `tree/`. Review exclusions, classifications, and resource permissions; preserve stable IDs where possible. Restart the backend to refresh cached data and indexes, run functional and regression tests, and redeploy only after review.
- To troubleshoot ratings, check that the resource ID exists in the active filtered catalog, the configured feedback database is available with write permissions, and `POST /api/feedback` returns HTTP 201.
- To troubleshoot the dashboard, verify admin environment variables and `GET /api/admin/health`. Missing variables return HTTP 503 with an explanation; wrong credentials return HTTP 401; missing administrator role may return HTTP 403.
- The health page tests file presence and feedback database connectivity, not search ranking, external link status, or MPS SSO availability.
- Some dashboard statistics are based on recent feedback rather than all historical records.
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
- [x] Information Tree links are integrated with the feedback form.
- [ ] Verify resource permissions and complete privacy review.
- [ ] Verify deployment and database persistence in the target environment.
