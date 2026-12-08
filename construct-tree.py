import csv, json, re, hashlib
from pathlib import Path
from urllib.parse import urlparse, unquote
from collections import defaultdict, Counter

IN = Path(__file__).resolve().parent / 'data' / 'MPS_Parsed_Content_2026-10-01' / 'manifest.csv'
OUT = Path(__file__).resolve().parent / 'tree'
OUT.mkdir(parents=True, exist_ok=True)

SCHOOLS = Path(__file__).resolve().parent / 'data' / 'schools.csv'

with SCHOOLS.open(encoding='utf-8-sig') as f:
    SCHOOL_MAP = {
        urlparse(r['School Website']).hostname.split('.')[0]:
        r['School Name'].strip()
        for r in csv.DictReader(f)
    }

DISTRICT_PARTITIONS={'www','gsites','smore','destiny'}
STOP={'the','and','for','with','from','this','that','millard','public','schools','school','page','home','of','to','in','a','an','on','at','is','mps','omaha','view'}
CATEGORY_RULES=[
 ('About & Leadership', ['about','administration','principal','leadership','board','superintendent','mission','history','strategic']),
 ('Academics & Curriculum', ['academic','academics','curriculum','course','courses','instruction','learning','library','media-center','graduation','assessment','testing','stem']),
 ('Students & Families', ['student','students','family','families','parent','parents','handbook','attendance','registration','enroll','counsel','health','nurse','transportation']),
 ('Staff & Directory', ['staff','directory','contact','phone','faculty','teacher','teachers','employee']),
 ('Activities & Athletics', ['athletic','athletics','sport','sports','activity','activities','club','clubs','fine-arts','music','band','choir','theatre']),
 ('News & Communications', ['news','announcement','announcements','newsletter','calendar','event','events','smore','blog']),
 ('Operations & Services', ['department','departments','nutrition','menu','menus','facilities','technology','finance','budget','human-resources','safety','security']),
 ('Policies & Governance', ['policy','policies','procedure','procedures','board','governance','notice','rights','title-ix']),
 ('Programs & Support', ['program','programs','special-education','support','services','intervention','el','ell','gifted']),
 ('Forms & Documents', ['form','forms','document','documents','download','pdf','report','plan']),
]
INTENT_RULES=[
 ('contact someone', ['contact','directory','phone','staff','administration']),
 ('find a date or event', ['calendar','event','schedule','announcements']),
 ('complete a task or application', ['form','apply','application','register','registration','enroll']),
 ('read a policy or requirement', ['policy','procedure','handbook','rights','requirement']),
 ('find academic information', ['course','curriculum','academic','graduation','assessment']),
 ('access a document or download', ['pdf','document','report','plan','minutes']),
 ('get student or family support', ['counsel','health','nurse','support','transportation','nutrition','menu']),
 ('learn about a school or program', ['about','program','mission','history','principal']),
 ('find news or an update', ['news','announcement','newsletter','smore']),
 ('find activities or athletics', ['athletic','sport','activity','club','music','band','choir']),
]

def clean_title(title):
    t=(title or '').strip()
    t=re.sub(r'\s*\|\s*.*?(Millard Public Schools|MPS).*$', '', t, flags=re.I)
    return re.sub(r'\s+',' ',t).strip() or 'Untitled resource'

def toks(text):
    return [x for x in re.findall(r'[a-z0-9]+', unquote((text or '').lower()).replace('_','-')) if len(x)>1 and x not in STOP]

def choose(rules, text, default):
    tt=set(toks(text))
    best=(0,default)
    for name, keys in rules:
        score=sum(1 for k in keys if k in tt or k.replace('-','') in ''.join(tt))
        if score>best[0]: best=(score,name)
    return best[1]

def resource_type(r):
    st=r['source_type'].lower(); u=r['source_url'].lower()
    if st=='md_pdf' or '.pdf' in u: return 'PDF'
    if st=='md_drive': return 'Google Drive document'
    if st=='md_calendar': return 'Calendar'
    if st=='md_directory': return 'Directory/contact listing'
    if st=='md_images': return 'Image/media resource'
    if st=='md_office': return 'Microsoft Office document'
    return 'Web page/direct link'

def scope(r):
    p = r['source_partition'].strip().lower()

    if p == 'www':
        return ('District', 'District')

    if p in SCHOOL_MAP:
        return ('Single school/program', SCHOOL_MAP[p])

    if p in DISTRICT_PARTITIONS:
        return ('District/shared resource', 'Shared Resources')

    return ('Unassigned', 'Unassigned Resources')

def path_parts(url):
    return [unquote(x).replace('-',' ').replace('_',' ').strip().title() for x in urlparse(url).path.split('/') if x]

def keywords(title,url,category,rtype,school):
    vals=toks(' '.join([title,urlparse(url).path,category,rtype,school]))
    seen=[]
    for v in vals:
        if v not in seen: seen.append(v)
    return seen[:18]

def description(title,category,rtype,scope_name,intent):
    return f'{rtype} titled “{title}” for {scope_name}, categorized under {category}. Likely useful to people trying to {intent}.'

rows=list(csv.DictReader(IN.open(encoding='utf-8-sig',errors='replace')))
# Deduplicate by URL; prefer richer/larger captured record.
best={}
for r in rows:
    u=r['source_url'].strip()
    if not u: continue
    if u not in best or int(r.get('bytes') or 0)>int(best[u].get('bytes') or 0): best[u]=r
records=[]
for u,r in best.items():
    title=clean_title(r['title']); parts=path_parts(u)
    text=' '.join([title,u,r['source_type']])
    cat=choose(CATEGORY_RULES,text,'Other / Unclassified')
    intent=choose(INTENT_RULES,text,'locate general information')
    sc,scname=scope(r); rt=resource_type(r)
    hierarchy=[scname,cat]+parts
    rec={
      'id':hashlib.sha1(u.encode()).hexdigest()[:16],
      'title':title,'source_url':u,'local_path':r['path'],
      'scope':sc,'scope_name':scname,'source_partition':r['source_partition'],
      'category':cat,'subcategory':parts[0] if parts else 'Home',
      'topic_path':' > '.join(parts) if parts else 'Home',
      'resource_type':rt,
      'description':description(title,cat,rt,scname,intent),
      'keywords':keywords(title,u,cat,rt,scname),
      'search_intent':intent,
      'hierarchy':hierarchy,
      'source_type':r['source_type'],'bytes':int(r.get('bytes') or 0),
      'sha256':r['sha256'],'file_modified_utc':r['file_modified_utc'],
      'classification_basis':'manifest metadata and URL/title heuristics'
    }
    records.append(rec)
records.sort(key=lambda x:(x['scope_name'],x['category'],x['topic_path'],x['title']))

fields=['id','title','source_url','local_path','scope','scope_name','source_partition','category','subcategory','topic_path','resource_type','description','keywords','search_intent','source_type','bytes','sha256','file_modified_utc','classification_basis']
with (OUT/'information_catalog.csv').open('w',newline='',encoding='utf-8-sig') as f:
    w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
    for x in records:
        y=x.copy(); y['keywords']='; '.join(y['keywords']); w.writerow({k:y[k] for k in fields})
with (OUT/'information_catalog.jsonl').open('w',encoding='utf-8') as f:
    for x in records: f.write(json.dumps(x,ensure_ascii=False)+'\n')

def node(): return {'count':0,'children':{}}
root=node()
for x in records:
    n=root; n['count']+=1
    for part in x['hierarchy']:
        n=n['children'].setdefault(part,node()); n['count']+=1
    n.setdefault('resources',[]).append({'id':x['id'],'title':x['title'],'url':x['source_url'],'resource_type':x['resource_type'],'intent':x['search_intent']})
with (OUT/'information_tree.json').open('w',encoding='utf-8') as f: json.dump(root,f,ensure_ascii=False,indent=2)
summary={
 'manifest_rows':len(rows),'unique_resources':len(records),'duplicate_url_rows_removed':len(rows)-len(records),
 'by_scope':Counter(x['scope'] for x in records),'by_resource_type':Counter(x['resource_type'] for x in records),
 'by_category':Counter(x['category'] for x in records),'by_intent':Counter(x['search_intent'] for x in records),
 'limitations':['Descriptions and intent are inferred from manifest title, URL, and source type.','For content-grounded summaries and richer keywords, rerun with the files referenced by local_path available under the snapshot root.']
}
with (OUT/'information_tree_summary.json').open('w',encoding='utf-8') as f: json.dump(summary,f,ensure_ascii=False,indent=2)
print(json.dumps(summary,indent=2,default=dict))
