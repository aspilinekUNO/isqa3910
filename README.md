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
├── tests/
│   ├── test_feedback.py
│   ├── test_resource_candidate_discovery.py
│   ├── test_review_resource_candidates.py
│   ├── test_search.py
│   └── test_topic_filters.py
├── crawler.py
├── mps_data.py
├── mps_resources.json
├── search.py
├── search_tests.json
├── README.md
├── requirements.txt
└── .gitignore
```

## Tests

Run the full pytest suite from the repository root:

```bash
python -m pytest tests/ -q
```

Run the standalone search regression script from the repository root:

```bash
python tests/test_search.py
```

The regression data remains in the root-level `search_tests.json`.

## Resource candidate review

The terminal reviewer prioritizes candidates deterministically using the discovery summary's
generation date. Priority is a review aid, not an approval. Privacy-blocked documents are
withheld and cannot be approved by this workflow; they require a separate privacy review.

Generate a 40-candidate priority report and a separate duplicate/outdated/questionable report:

```bash
python review_resource_candidates.py --generate-reports
```

The reports are written under the Git-ignored `resource_candidate_discovery_output/` directory.
The reviewer's default interactive order is highest priority first. Examples:

```bash
python review_resource_candidates.py --topic Staff --resource-type staff_tools
python review_resource_candidates.py --unmapped-tree-topic "Attendance reporting"
python review_resource_candidates.py --manual-classification --priority-tier P2
python review_resource_candidates.py --edited-pending
python review_resource_candidates.py --sort candidate-id
python review_resource_candidates.py --summary
```

Priority tiers are P1 (36+), P2 (22–35), P3 (8–21), and P4 (below 8), with privacy-blocked
candidates kept outside those tiers. Base type points favor forms/handbooks (+18), calendars
(+15), procedures (+14), guides (+11), staff tools (+12; +6 when the title identifies an
application/system), department resources (+9), and directories (+7); policy-like documents
receive −4. Direct destinations add 8, hubs subtract 14, and uncertain destination types subtract
4. A candidate gets the +30 tree-gap bonus only when every meaningful word in an unmapped topic's
label appears in its extracted document excerpt. Topic/tree assignments add 4 each (missing
assignments subtract 4), outdated candidates lose 20, catalog overlaps lose 14, repeated content
at another URL loses 7, and unverified access loses 3.

Unmapped-tree filtering includes exact suggested paths, including suggestions that still need
evidence review. Only suggestions whose meaningful topic-label terms are all present in the
document excerpt receive the tree-gap priority bonus. Saved review decisions remain keyed by
candidate ID and are not changed when reports are generated or candidates are filtered.

Prepare a read-only catalog draft from approved decisions:

```bash
python prepare_approved_resources.py
```

The script validates approved candidates against their saved provenance, parsed source documents,
catalog, and information tree. It writes `prepared_approved_resources.json` and
`approval_preparation_report.md` under the Git-ignored `resource_candidate_discovery_output/`
directory. The script does not change approvals, the catalog, or the tree; inferred metadata and
questionable mappings are flagged for review.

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

## Search regression baseline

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
