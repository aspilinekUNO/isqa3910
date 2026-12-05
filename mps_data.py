"""Read-only MPS resource data adapter. No web crawling or search implementation."""
import json
from pathlib import Path

DATA_PATH = Path(__file__).resolve().with_name('mps_resources.json')


def load_resources():
    """Return the complete list of MPS resource dictionaries."""
    with DATA_PATH.open(encoding='utf-8') as handle:
        return json.load(handle)


def get_resource(resource_id):
    """Return a resource by its stable ID, or None."""
    return next((r for r in load_resources() if r['resource_id'] == resource_id), None)


def get_categories():
    """Return sorted top-level categories for an information tree."""
    return sorted({r['category'] for r in load_resources()})
