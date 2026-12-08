"""Read-only, evidence-first suggestions for unmapped MPS information-tree topics.

Run from project root: python -m tree_tools.fill_tree_gaps
Uses only Python's standard library. Never modifies the catalog or tree.
"""
import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
STOP = set('the and for with from into about school schools millard public district student students staff resources resource information services service page pages link links forms form this that your our are can how where find access'.split())
WORD = re.compile(r"[a-z][a-z0-9]+")


def words(s):
    return set(WORD.findall(str(s or '').lower())) - STOP


def norm_url(url):
    p = urlsplit(str(url or '').strip())
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/') or '/', p.query, ''))


def topics(tree, known):
    for category in tree['categories']:
        for child in category.get('children', []):
            for topic in child.get('topics', []):
                if not any(rid in known for rid in topic.get('resource_ids', [])):
                    yield (' > '.join((category['label'], child['label'], topic['label'])), topic['label'])


def rank(topic, doc):
    """Conservative lexical retrieval only; scores are NOT confidence estimates."""
    q = words(topic)
    if not q:
        return 0
    title = words(doc['title'])
    excerpt = words(doc.get('excerpt', ''))
    description = words(doc.get('description', ''))
    overlap_title = q & title
    overlap_body = q & (excerpt | description)
    if not overlap_title and not overlap_body:
        return 0
    # Reward title matches, require actual supporting text for snapshot documents.
    if doc['origin'] == 'snapshot' and not overlap_body:
        return 0
    return 4 * len(overlap_title) + 2 * len(overlap_body) + (3 if q <= title else 0)


def snippet(body, query, maxlen=320):
    lines = [re.sub(r'\s+', ' ', x).strip(' #*>-') for x in body.splitlines()]
    q = words(query)
    scored = [(len(q & words(line)), line) for line in lines if len(line) >= 35]
    scored.sort(key=lambda x: x[0], reverse=True)
    if not scored or scored[0][0] == 0:
        return ''
    text = scored[0][1]
    return text[:maxlen] + ('...' if len(text) > maxlen else '')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--top', type=int, default=3)
    parser.add_argument('--max-documents', type=int, default=0, help='0 means all snapshot documents')
    args = parser.parse_args()
    root = args.root.resolve()
    catalog = json.loads((root / 'resource_catalog_candidate.json').read_text(encoding='utf-8'))['resources']
    tree = json.loads((root / 'information_tree.json').read_text(encoding='utf-8'))
    empty = list(topics(tree, {r['id'] for r in catalog}))
    if not empty:
        print('No empty topics found.')
        return
    output = root / 'resource_candidate_discovery_output'
    output.mkdir(parents=True, exist_ok=True)
    existing_urls = {norm_url(r.get('url')) for r in catalog if r.get('url')}
    docs = []
    for r in catalog:
        docs.append({'origin':'catalog','id':r['id'],'title':r.get('title',''), 'url':r.get('url',''),
                     'description':r.get('description',''), 'excerpt':str(r.get('staff_intent',''))+' '+ ' '.join(map(str,r.get('keywords',[])))})
    # Read snapshot only if present. Missing snapshot still yields catalog-only report.
    manifest = root / 'data' / 'MPS_Parsed_Content_2026-10-01' / 'manifest.csv'
    if manifest.is_file():
        from tree_tools.build_resource_candidates import clean_document_body
        with manifest.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            names = {x.lower(): x for x in reader.fieldnames or []}
            def get(row, *keys):
                return next((row.get(names[k], '') for k in keys if k in names), '')
            for i, row in enumerate(reader):
                if args.max_documents and i >= args.max_documents:
                    break
                url = get(row, 'source_url', 'url', 'original_url')
                title = get(row, 'title', 'name')
                rel = get(row, 'path', 'file_path', 'local_path')
                if not url or not title or not rel or norm_url(url) in existing_urls:
                    continue
                path = (manifest.parent / rel).resolve()
                if not path.is_relative_to(manifest.parent.resolve()) or not path.is_file():
                    continue
                # Cheap title-first shortlist; this intentionally misses synonym-only matches.
                candidate_topics = [(full, label) for full, label in empty if words(label) & words(title)]
                if not candidate_topics:
                    continue
                try:
                    body = clean_document_body(path.read_text(encoding='utf-8', errors='replace'), title)
                except OSError:
                    continue
                for full, label in candidate_topics:
                    evidence = snippet(body, label)
                    if not evidence:
                        continue
                    docs.append({'origin':'snapshot','id':None,'title':title,'url':url,
                                 'description':'','excerpt':evidence,'local_document_path':rel,
                                 'for_topic':full})
    results = []
    for full, label in empty:
        ranked = []
        for d in docs:
            if d.get('for_topic') and d['for_topic'] != full:
                continue
            s = rank(label, d)
            if s:
                ranked.append((s, d))
        ranked.sort(key=lambda x: (-x[0], x[1]['origin'] != 'catalog', x[1]['title'].lower()))
        seen = set()
        proposals = []
        for score, d in ranked:
            key = norm_url(d['url'])
            if key in seen:
                continue
            seen.add(key)
            proposals.append({'score_for_review_order_only':score, **d})
            if len(proposals) >= args.top:
                break
        results.append({'tree_path':full,'proposals':proposals})
    result = {'notice':'Suggestions are NOT approved or verified; review source relevance, privacy, currency, and mappings.',
              'empty_topic_count':len(empty),'topics':results}
    json_path = output / 'tree_gap_proposals.json'
    md_path = output / 'tree_gap_report.md'
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    lines = ['# MPS tree gap proposals', '', f'{len(empty)} currently empty topics.', '',
             '**Review-only. No mappings or approvals have been changed.**', '',
             'The lexical rank is not a confidence score. Blank sections mean no supported lexical match was found.', '']
    for item in results:
        lines.append('## '+item['tree_path'])
        lines.append('')
        if not item['proposals']:
            lines.append('No candidate found by this conservative search.\n')
        for p in item['proposals']:
            lines += [f"- **{p['title']}** ({p['origin']}, rank {p['score_for_review_order_only']})",
                      f"  - URL: {p['url']}",
                      f"  - Catalog ID: {p.get('id') or 'new resource; requires approval'}",
                      f"  - Evidence: {p.get('description') or p.get('excerpt') or 'Not available'}", '']
    md_path.write_text('\n'.join(lines), encoding='utf-8')
    print(f'Empty topics: {len(empty)}; topics with at least one proposal: {sum(bool(x["proposals"]) for x in results)}')
    print(f'Report: {md_path}')
    print(f'JSON: {json_path}')

if __name__ == '__main__':
    main()
