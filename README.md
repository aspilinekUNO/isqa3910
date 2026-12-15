# MPS Information Retrieval Prototype

Student project developing an information retrieval system for Millard Public Schools. The goal is to help MPS staff find relevant district resources through a simple question-based interface.

## Current Progress

- Developed and tested an initial Python web crawler.
- Confirmed that the live MPS website blocks standard automated requests with an HTTP `403` response.
- Obtained a local parsed snapshot of MPS website content for development and testing.
- Developed a TF-IDF retrieval prototype capable of searching the parsed MPS document collection.
- Developed an initial curated MPS information tree containing resource categories, subcategories, descriptions, keywords, staff intents, and source URLs.
- Implemented information-tree search using natural-language user queries.
- Created a FastAPI backend and static JavaScript/HTML/CSS frontend.
- Connected the frontend to the retrieval backend through `/api/search`.
- Search results display ranked MPS resources with descriptions and links to the original sources.

## Current Architecture

```text
User Question
     ↓
Web Interface
     ↓
FastAPI /api/search
     ↓
Information Tree Search
     ↓
Curated MPS Resources
     ↓
Ranked Results
     ↓
Original MPS Resource Links
```

The project also contains a larger parsed MPS document collection that can be searched separately. Future work will investigate combining the curated information tree with full-document retrieval.

## Data Sources

### Curated Information Tree

`mps_resources.json` contains curated MPS resources with fields such as:

- Category and subcategory
- Resource name and type
- Description
- Search keywords
- Staff intent
- Original source URL

`mps_data.py` provides helper functions for reading and using this resource data.

### Parsed MPS Content

A local parsed-content export contains MPS webpages, Google Drive content, PDFs, calendars, Office documents, and other resources.

The dataset is used locally and is excluded from Git.

### Legacy Web Crawler

`crawler.py` was developed during early prototyping to investigate website ingestion. It successfully crawls websites that permit normal automated requests. Direct requests to the live MPS website currently return HTTP `403`, so development has shifted to the provided local MPS content snapshot.

## Setup

Create a virtual environment.

### Windows

```bash
python -m venv .venv
.venv\Scripts\activate
```

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install project dependencies:

```bash
python -m pip install -r requirements.txt
```

### App Service Microsoft sign-in

When Azure App Service Authentication (Easy Auth) is enabled, the application
uses its Microsoft identity and creates a database user on their first visit.
The stable tenant ID and user object ID identify the user; new users receive the
`user` role. Name and email are stored when provided, but no email is required.
Existing profiles and roles are not overwritten on later visits. There is no
registration UI.

Configure App Service Authentication with Microsoft Entra and decide who it
allows to sign in: **any Microsoft identity allowed by that configuration can
create a standard-user profile**. Keep HTTPS enabled, and enable the App Service
token store/claims mapping so the injected principal contains both `tid` and
`oid`. In the application's environment configure Azure SQL as in `.env.example`.
App Service mode is selected automatically when `WEBSITE_AUTH_ENABLED=true`;
`AUTH_MODE=app_service` can also be set explicitly. Never set the platform
`WEBSITE_AUTH_*` or `WEBSITE_SITE_NAME` variables yourself or run App Service
mode behind an untrusted proxy: the app trusts identity headers only because
Easy Auth strips external copies. Do not expose the app process directly.

For an existing Azure SQL database, apply this migration once before deploying
the new app (it can be rerun):

```bash
sqlcmd -S "$AZURE_SQL_SERVER" -d "$AZURE_SQL_DATABASE" -G -P "$TOKEN_FILE" -i "./migrate_app_service_users.sql" -b
```

The database principal needs SELECT, INSERT and UPDATE on `Users` and SELECT
and INSERT on `UserIdentities`. Run the migration using a schema-owner account.
For an existing local SQLite database, back it up and run
`python -m backend.app.manage_users migrate-local`. New databases created from
`azure_schema.sql` or by local SQLite initialization already contain the schema.

If an email matches an existing profile, sign-in stops for administrator review;
email alone never links histories. After independently verifying the user's
tenant ID and user object ID, link the existing profile explicitly:

```bash
python -m backend.app.manage_users link-app-service --identifier EXISTING_ID --tenant-id ENTRA_TENANT_ID --object-id ENTRA_USER_OBJECT_ID
```

This preserves the existing identifier and chat history. Profiles linked by
the earlier application-managed Entra flow also need this explicit tenant link.
Inactive accounts remain blocked. App Service handles sign-out; the Microsoft
browser session may remain signed in.

### Local application-managed Entra sign-in

When App Service Authentication is not enabled, the previous single-tenant
application-managed flow remains available. Set `ENTRA_TENANT_ID`,
`ENTRA_CLIENT_ID`, `ENTRA_CLIENT_SECRET`, `ENTRA_REDIRECT_URI`, and a random
`SESSION_SECRET` (at least 32 characters); these must be set as environment
variables, not merely placed in `.env`. Register the exact web callback URL,
such as `http://localhost:8000/api/auth/callback`, in Entra. Set
`SESSION_HTTPS_ONLY=false` only for local HTTP.

This mode uses administrator-provisioned profiles: use
`python -m backend.app.manage_users add --help` or `link --help`. Its signed
client-side sessions cannot be individually revoked after theft; deactivate the
user or rotate `SESSION_SECRET` to invalidate access.

Run the FastAPI app:

```bash
uvicorn backend.app.main:app --reload
```

Open the application:

```text
http://localhost:8000
```

FastAPI API documentation is available at:

```text
http://localhost:8000/docs
```

### Chat history

Search questions and their result snapshots are saved per authenticated user and
restored after signing in. Queries blocked by the existing student-privacy check
are stored as `[withheld for privacy]` instead of the original text. That check
is limited and does not guarantee that other questions contain no sensitive data.
Searches that fail before they are saved cannot be restored.

SQLite is used by default at `runtime/app.db`; set `MPS_LOCAL_DB` to change the
path. Ensure the database is on persistent storage in a deployed environment.
For Azure SQL, configure the database variables in `.env.example` in the
application environment. For an existing Azure database, apply the non-destructive
migration once (or again safely):

```bash
sqlcmd -S "$AZURE_SQL_SERVER" -d "$AZURE_SQL_DATABASE" -G -P "$TOKEN_FILE" -i "./migrate_chat_history.sql" -b
```

New databases created with `azure_schema.sql` already include the table. The
application's database principal needs SELECT and INSERT access to `ChatHistory`.
Existing browser-only conversations cannot be recovered.

The backend health endpoint is available at:

```text
http://localhost:8000/api/health
```

## Project Structure

```text
isqa3910/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   └── main.py
├── frontend/
│   ├── assets/
│   ├── app.js
│   ├── index.html
│   └── styles.css
├── crawler.py
├── mps_data.py
├── mps_resources.json
├── mps_pages.json
├── search.py
├── README.md
├── requirements.txt
└── .gitignore
```

## Search

The current application searches the curated information tree and returns the MPS resources that most closely match the user's question.

Example queries include:

- `Where can I find employee benefits?`
- `I need help with my computer`
- `I need the sports physical form`
- `Where is the administrative calendar?`

The retrieval system currently uses TF-IDF and cosine similarity to rank resources. Generative AI is not currently required for resource retrieval.

## Planned Work

- Expand the curated information tree with additional MPS resources.
- Test retrieval against realistic staff questions.
- Improve handling of low-confidence or ambiguous searches.
- Integrate information-tree retrieval with the larger parsed MPS document collection.
- Improve retrieval from long documents through section/chunk-based indexing.
- Determine how source authority and resource scope should affect ranking.
- Continue accessibility and usability testing.
- Refine the interface and prepare project documentation for MPS handoff.

## test_search.py
A test file for return accuracy and relevance

Baseline:
Overall:    8/13
Supported:  6/6
Irrelevant: 2/7

TF-IDF intent gate:
Overall:    8/13
Supported:  5/6
Irrelevant: 3/7

Semantic:
Overall:    12/13 passed
Supported:  5/6 passed
Irrelevant: 7/7 passed

## Administrator feedback prototype

See [docs/MPS_ADMIN_HANDOFF.md](docs/MPS_ADMIN_HANDOFF.md) for setup, dashboard access, data handling, limitations, and handoff checklist. Staff search results now include an optional feedback form. The administrator page is at `/api/admin` and requires server-configured credentials.
