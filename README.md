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

## Information tree browsing

After sign-in, the frontend loads the category hierarchy from `GET /api/information-tree`. The
endpoint resolves each topic's resource IDs against `resource_catalog_candidate.json` and returns
each mapped resource once, keyed by ID. Empty topics remain visible with an explicit “No resources
mapped” state; unresolved IDs are reported but are not rendered as links. Document destinations
are labeled separately from ordinary webpages. Tree feedback continues to use the stable resource
IDs.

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
├── tree_tools/
│   ├── __init__.py
│   ├── inspect_dataset.py
│   ├── build_resource_candidates.py
│   ├── review_resource_candidates.py
│   ├── prepare_approved_resources.py
│   ├── verify_resource_links.py
│   └── publish_approved_resources.py
├── tests/
│   ├── test_feedback.py
│   ├── test_prepare_approved_resources.py
│   ├── test_publish_approved_resources.py
│   ├── test_resource_candidate_discovery.py
│   ├── test_review_resource_candidates.py
│   ├── test_search.py
│   ├── test_topic_filters.py
│   └── test_verify_resource_links.py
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

Run all `tree_tools` modules below from the repository root with `python -m`.

The terminal reviewer prioritizes candidates deterministically using the discovery summary's
generation date. Priority is a review aid, not an approval. Privacy-blocked documents are
withheld and cannot be approved by this workflow; they require a separate privacy review.

Generate a 40-candidate priority report and a separate duplicate/outdated/questionable report:

```bash
python -m tree_tools.review_resource_candidates --generate-reports
```

The reports are written under the Git-ignored `resource_candidate_discovery_output/` directory.
The reviewer's default interactive order is highest priority first. Examples:

```bash
python -m tree_tools.review_resource_candidates --topic Staff --resource-type staff_tools
python -m tree_tools.review_resource_candidates --unmapped-tree-topic "Attendance reporting"
python -m tree_tools.review_resource_candidates --manual-classification --priority-tier P2
python -m tree_tools.review_resource_candidates --edited-pending
python -m tree_tools.review_resource_candidates --sort candidate-id
python -m tree_tools.review_resource_candidates --summary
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

Generate a prioritized, grouped proposal batch for individual review:

```bash
python -m tree_tools.review_resource_candidates --generate-batch --batch-size 75
```

This writes `review_batch_proposals.json` and `review_batch_report.md` to the ignored discovery
output directory. Descriptions and keywords are derived from parsed source documents; topic and
tree suggestions include evidence-support notes, and uncertain assignments remain flagged.
Candidates with saved decisions, privacy concerns, outdated warnings, duplicate/catalog matches,
or source-integrity problems are held out. The batch is proposal-only and never approves or
publishes resources. Review its candidate IDs through the existing per-resource workflow:

```bash
python -m tree_tools.review_resource_candidates --batch-file resource_candidate_discovery_output/review_batch_proposals.json
```

The batch-file mode rechecks candidate privacy, source, duplicate, and currentness criteria before
review and refuses candidates with decisions saved since batch generation. Each candidate still
requires an individual approve, reject, or edit action; existing decisions are never overwritten.

Prepare a read-only catalog draft from approved decisions:

```bash
python -m tree_tools.prepare_approved_resources
```

The script validates approved candidates against their saved provenance, parsed source documents,
catalog, and information tree. It writes `prepared_approved_resources.json` and
`approval_preparation_report.md` under the Git-ignored `resource_candidate_discovery_output/`
directory. The script does not change approvals, the catalog, or the tree; inferred metadata and
questionable mappings are flagged for review. When available, saved URL verification results are
carried into the preparation output as warnings; HTTP 403 is not treated as proof a resource is
broken, and a Google viewer's HTTP 200 does not establish access or document identity. The report
classifies holds and may include title-based description or reviewer-metadata suggestions. These
suggestions do not change saved decisions or make a held record ready for publication.

Correct existing approvals held by preparation without rerunning the candidate approval flow:

```bash
python -m tree_tools.review_resource_candidates --edit-approvals
python -m tree_tools.review_resource_candidates --edit-approval CANDIDATE_ID
```

The queue mode shows approved records currently marked `needs_review`; the targeted form handles
one approved ID. Reviewers can replace topics/tree paths, confirm link type and source-backed
metadata, and record a manual URL check with its date and sign-in requirement. Manual evidence is
stored separately from automated link-verification results. Each saved correction keeps its
`approved` status, regenerates the prepared JSON/report, and shows updated readiness and flags.
Privacy, duplicate, source-evidence, and mapping holds are not cleared automatically; no catalog or
information-tree file is modified.

Verify approved resource URLs without changing review or catalog data:

```bash
python -m tree_tools.verify_resource_links
```

By default, the verifier checks approved candidates only. Use `--all-candidates` to include the
other candidate records. It follows public redirects manually, rejects local/private destinations,
uses HEAD plus a bounded streamed GET probe, and writes
`resource_link_verification.json` and `resource_link_verification_report.md` in the ignored
discovery-output directory. It does not use authentication, cookies, or environment proxies and
does not retain response bodies. A reachable result indicates accessibility only; it does not
verify that the linked document is the intended resource. Google-hosted HTML viewer shells are
reported as inconclusive unless a login/permission signal or recognizable file signature is found;
a 403 may also reflect automated-request blocking rather than a sharing-permission requirement.

Inspect the parsed snapshot or build a deterministic candidate batch with:

```bash
python -m tree_tools.inspect_dataset
python -m tree_tools.build_resource_candidates
```

Publish prepared, approved resources only after reviewing a dry-run:

```bash
python -m tree_tools.publish_approved_resources
```

The default run reports eligible additions and skipped records without changing the catalog or
tree. It publishes only records whose saved decision is approved and whose preparation status is
`ready`; it preserves review/provenance metadata and any available URL-verification warnings.
After reviewing the report,
`python -m tree_tools.publish_approved_resources --apply` explicitly enables updates. Apply mode
creates timestamped backups in the ignored
`resource_candidate_discovery_output/publish_backups/` directory, validates both resulting JSON
files, and rolls both back if either update fails.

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
