# MPS Information Retrieval System

A student-developed information retrieval system for Millard Public Schools (MPS). The application is designed to help MPS staff locate relevant school and district resources through natural-language searches and structured information browsing.

The system directs users to existing MPS resources rather than generating answers to their questions.

## Current Progress

- Obtained a local parsed snapshot of MPS website content.
- Constructed a hierarchical information tree containing 13,716 unique resources.
- Standardized school names and district resource associations.
- Developed topic categories, subcategories, keywords, descriptions, and inferred search intents.
- Removed duplicate URLs and identified low-value resources.
- Conducted targeted manual classification review and structural validation.
- Implemented lightweight TF-IDF retrieval, cached indexing, query expansion, and school and topic selection.
- Developed a FastAPI backend and JavaScript/HTML/CSS frontend.
- Integrated the expanded catalog with search and information tree browsing.
- Implemented star-rating feedback and an administrator dashboard with tabbed reports, resource filtering, pagination, and health checks.

The expanded information tree, search, sidebar, feedback, and administrator dashboard are integrated for the initial prototype release. Production readiness and Azure deployment remain to be verified.

## Architecture

The application consists of four primary components:

- **Frontend:** Provides the user interface for searching, filtering, browsing resources, and submitting feedback.
- **Backend:** Uses FastAPI to handle application requests and communicate with the retrieval system.
- **Search Engine:** Uses TF-IDF keyword and phrase matching, cosine similarity, and domain-specific query expansion to rank resources.
- **Information Tree:** Organizes MPS resources by school or district, category, and subcategory.

The retrieval workflow is:

User Query → Web Interface → FastAPI Backend → Information Tree Retrieval → Ranked Results → Original MPS Resource Links

The shared loader in `mps_data.py` reads `tree/information_catalog.jsonl` and withholds resources flagged by preliminary title-based privacy rules. Search, runtime tree browsing, feedback validation, and the administrator directory use this catalog. Numbered policies are grouped separately in search and sidebar browsing; the administrator directory retains original classifications.

## Information Tree

The information tree is constructed from a local MPS resource manifest using `construct-tree.py`.

The current tree contains 13,716 unique resources organized into the following hierarchy:

- School, district, or shared resources
  - Category
    - Subcategory
      - Individual resources

### Resource Categories

- About & Leadership
- Academics & Curriculum
- Activities & Athletics
- Forms & Documents
- News & Communications
- Operations & Services
- Policies & Governance
- Programs & Support
- Staff & Directory
- Students & Families
- Other / Unclassified

Each resource contains a unique identifier, title, original source URL, school or district association, category, subcategory, resource type, description, keywords, and inferred search intent.

Resources that cannot be confidently classified are retained under Other / Unclassified rather than removed.

### Tree Construction

The construction process includes:

1. Reading the resource manifest.
2. Removing duplicate URLs.
3. Standardizing school and district associations.
4. Identifying and excluding low-value resources.
5. Assigning categories and subcategories using title and URL-based classification rules.
6. Generating searchable metadata.
7. Constructing the hierarchical information tree.
8. Exporting the catalog, tree, and construction statistics.

To regenerate the information tree, run the following command from the repository root:

```bash
python construct-tree.py
```

The construction script requires the original resource manifest and `data/schools.csv`.

### Generated Files

The construction script generates the following files in the `tree/` directory:

| File | Purpose |
|---|---|
| `information_catalog.csv` | Resource catalog for manual review and maintenance |
| `information_catalog.jsonl` | Structured resource catalog for retrieval |
| `information_tree.json` | Hierarchical representation of MPS resources |
| `information_tree_summary.json` | Construction and classification statistics |
| `excluded_resources.csv` | Record of intentionally excluded resources |

Generated files should be updated through the construction script rather than edited directly.

## Data Sources

The project uses a local parsed snapshot of MPS website content, including webpages, Google Drive documents, PDFs, calendars, Office documents, and other resources.

The original parsed dataset is excluded from Git. The generated information tree and resource catalog are maintained separately.

The project also contains a legacy web crawler developed during early prototyping. Development shifted to the provided local snapshot after automated requests to the live MPS website returned HTTP 403 responses.

## Search

The retrieval system uses:

- TF-IDF keyword and phrase matching
- Cosine similarity
- Cached search indexing
- Domain-specific query expansion
- School-based filtering and ranking
- Topic-based ranking
- Dedicated district policy retrieval
- Absolute and relative relevance thresholds
- Query safety checks

The search engine operates without pretrained language models or external AI services, reducing deployment requirements and improving resource efficiency.

Example search queries include:

- Where can I find information about my employee benefits?
- How do I reset my MPS account password?
- How do I report a student's absence?
- Where can I find professional development opportunities?
- What is the district's policy on student technology use?
- How do I report a bullying incident?
- Where can I find the administrative calendar?
- How do I request technical support?

These queries represent common staff information needs and serve as examples for evaluating retrieval from the expanded information tree.

## Setup

Create and activate a Python virtual environment.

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

Run the FastAPI application from the repository root:

```bash
uvicorn backend.app.main:app --reload
```

Open the application at:

```text
http://localhost:8000
```

Additional endpoints:

| Endpoint | Purpose |
|---|---|
| `/docs` | FastAPI API documentation |
| `/api/health` | Backend health check |
| `/api/search` | Resource retrieval |
| `/api/information-tree` | Information tree browsing |
| `/api/admin` | Administrator dashboard |

## Project Structure

Key project files and directories include:

```text
isqa3910/
├── backend/             # FastAPI backend
├── frontend/            # Application interface
├── data/                # Source data and school information
├── tree/                # Generated information tree and catalog
├── tests/               # Application and retrieval tests
├── docs/                # Project documentation
├── construct-tree.py    # Information tree construction
├── crawler.py           # Legacy web crawler
├── mps_data.py          # Resource loading utilities
├── search.py            # Resource retrieval logic
├── topics.py            # Topic matching and ranking
├── search_tests.json    # Search regression test data
├── requirements.txt    # Python dependencies
└── README.md
```

## Testing

Run the pytest suite from the repository root:

```bash
python -m pytest tests/ -q
```

Run the search regression tests separately:

```bash
python -m pytest tests/test_search.py -q
```

Install test dependencies if needed: `python -m pip install pytest httpx`. The full suite includes known retrieval failures documented below.

The information tree has been structurally validated for resource uniqueness, hierarchy consistency, branch counts, and consistency between the generated catalog and tree.

Functional and regression tests have been run locally; final end-to-end and hosting checks remain pending.

## Administrator Feedback

Search results, no-match replies, and sidebar links support optional star ratings and comments. The administrator dashboard at `/api/admin` requires an administrator session and server-configured credentials. It provides feedback reports, a searchable and filterable read-only resource directory, and system health checks.

See [MPS Administrator Handoff Documentation](docs/MPS_ADMIN_HANDOFF.md) for setup, dashboard access, data handling, and additional limitations.

## Known Limitations

- Resource classifications are primarily derived from manifest titles and URLs.
- Descriptions and search intents are inferred from metadata rather than full document contents.
- Some resources remain unclassified or have uncertain school associations.
- Resource accessibility, currentness, and sharing permissions have not been individually verified for every resource.
- Structural validation does not guarantee classification accuracy or search relevance.
- Title-based privacy exclusions and query safety rules are preliminary safeguards, not comprehensive privacy protection.
- Staff authentication is a mock implementation; district-approved identity and access controls are required before production use.

### Irrelevant Queries
The search engine uses lightweight TF-IDF retrieval rather than a pretrained semantic language model to reduce deployment requirements. While this approach performs well for tested staff resource queries, it may return loosely related resources for questions outside the application's intended scope.

Initial testing produced the following results:

- Functional and integration tests: 37/37 passed.
- Supported search queries: 6/6 passed.
- Unsafe query rejection: 8/8 passed.
- Legitimate sensitive-topic queries: 9/9 passed.
- Irrelevant query rejection: 0/8 passed.

Improving intent recognition and out-of-domain query rejection remains an opportunity for future development. These results represent the current test dataset and do not guarantee retrieval accuracy or comprehensive privacy protection.

## Remaining Work

- Complete Azure deployment and end-to-end testing.
- Confirm district-approved authentication, resource access, privacy review, retention, and backup procedures before production use.
- Improve out-of-domain query rejection and retrieval relevance in future development.
- Verify external resource accessibility and maintain catalog classifications as MPS resources change.
