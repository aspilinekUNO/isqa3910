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

def normalize_text(text):
    '''find school abbreviations'''
    return re.sub(
        r'[^a-z0-9]+', ' ', unquote(text).lower()
    ).strip()


SCHOOL_ALIASES = {}

for partition, name in SCHOOL_MAP.items():
    if partition == 'www':
        continue

    full_name = normalize_text(name)

    aliases = {full_name}

    short_name = re.sub(
        r'\s+(elementary school|middle school|high school)$',
        '',
        full_name
    )

    aliases.add(short_name)

    if len(partition) >= 3:
        aliases.add(partition.lower())

    SCHOOL_ALIASES[name] = aliases

DISTRICT_PARTITIONS = {
    'www', 'boardrecordings', 'one-to-one', 'schoolsearch'
}

SHARED_PARTITIONS = {
    'gsites', 'smore', 'destiny', 'safari'
}

STOP={'the','and','for','with','from','this','that','millard','public','schools','school','page','home','of','to','in','a','an','on','at','is','mps','omaha','view'}
CATEGORY_RULES = [
    ('Staff & Directory', [
        'staff', 'directory', 'contact', 'phone',
        'faculty', 'teacher', 'teachers', 'employee',
        'employees', 'employment', 'benefits',
        'human resources', 'payroll', 'recruitment',
        'salary', 'retirement', 'insurance'
    ]),

    ('Policies & Governance', [
        'policy', 'policies', 'procedure', 'procedures',
        'board', 'governance', 'notice', 'rights',
        'title ix', 'regulation', 'regulations',
        'compliance', 'non discrimination',
        'applicable law'
    ]),

    ('Academics & Curriculum', [
        'academic', 'academics', 'curriculum',
        'course', 'courses', 'instruction', 'learning',
        'library', 'media center', 'graduation',
        'assessment', 'testing', 'stem',
        'grade', 'kindergarten', 'preschool',
        'classroom', 'homework', 'syllabus',
        'math', 'mathematics', 'science',
        'language arts', 'reading', 'literacy',
        'social studies', 'history', 'lesson',
        'lessons', 'worksheet', 'worksheets'
    ]),

    ('Activities & Athletics', [
        'athletic', 'athletics', 'sport', 'sports',
        'activity', 'activities', 'club', 'clubs',
        'fine arts', 'music', 'band', 'choir',
        'theatre', 'theater', 'orchestra',
        'football', 'basketball', 'volleyball',
        'soccer', 'baseball', 'softball', 'tennis',
        'wrestling', 'swimming', 'track and field',
        'cross country', 'cheerleading', 'golf',
        'scores', 'tournament'
    ]),

    ('Students & Families', [
        'student', 'students', 'family', 'families',
        'parent', 'parents', 'handbook', 'attendance',
        'registration', 'enroll', 'enrollment',
        'supply list', 'school supplies',
        'parentvue', 'studentvue', 'bullying',
        'orientation', 'back to school',
        'school hours', 'daily schedule'
    ]),

    ('Operations & Services', [
        'department', 'departments', 'nutrition',
        'menu', 'menus', 'facilities', 'technology',
        'finance', 'budget', 'safety', 'security',
        'transportation', 'bus', 'lunch', 'breakfast',
        'meal', 'meals', 'food service',
        'free reduced', 'maintenance', 'tech support'
    ]),

    ('Programs & Support', [
        'program', 'programs', 'special education',
        'support', 'services', 'intervention',
        'ell', 'gifted', 'counseling', 'counselor',
        'counselors', 'health', 'nurse', 'nursing',
        'mental health', 'behavior', 'mtss',
        'english learner', 'accessibility'
    ]),

    ('News & Communications', [
        'news', 'announcement', 'announcements',
        'newsletter', 'calendar', 'event', 'events',
        'smore', 'blog', 'updates', 'flyer',
        'bulletin', 'webcast'
    ]),

    ('About & Leadership', [
        'about', 'administration', 'principal',
        'leadership', 'superintendent', 'mission',
        'strategic', 'site plan', 'school information',
        'welcome to millard public schools',
        'partners for education', 'partners in education'
    ]),

    ('Forms & Documents', [
        'form', 'forms', 'document', 'documents',
        'download', 'pdf', 'report', 'application',
        'brochure'
    ])
]
SUBCATEGORY_RULES = {
    'About & Leadership': [
        ('Administration', [
            'administration', 'principal', 'superintendent',
            'leadership', 'director'
        ]),
        ('Mission & Planning', [
            'mission', 'vision', 'strategic', 'site plan',
            'goals', 'history'
        ]),
        ('Community Partnerships', [
            'partners', 'partnership', 'community',
            'volunteer'
        ]),
        ('School Information', [
            'about', 'welcome', 'school information'
        ])
    ],

    'Staff & Directory': [
        ('Employment', [
            'employment', 'recruitment', 'jobs',
            'careers', 'hiring'
        ]),
        ('Compensation & Benefits', [
            'salary', 'payroll', 'benefits', 'insurance',
            'retirement', 'compensation', 'wages'
        ]),
        ('Staff Resources', [
            'staff resources', 'staff links',
            'professional development', 'training'
        ]),
        ('Contact Information', [
            'contact', 'phone', 'email'
        ]),
        ('Staff Directory', [
            'staff', 'directory', 'faculty', 'teacher'
        ])
    ],

    'Academics & Curriculum': [
        ('Grade Levels', [
            'grade', 'kindergarten', 'preschool'
        ]),
        ('Courses & Subjects', [
            'course', 'courses', 'math', 'science',
            'history', 'language arts', 'social studies',
            'mathematics', 'reading'
        ]),
        ('Classroom Resources', [
            'classroom', 'homework', 'syllabus',
            'worksheet', 'lesson', 'lessons'
        ]),
        ('Curriculum & Instruction', [
            'curriculum', 'instruction', 'learning',
            'core knowledge', 'standards'
        ]),
        ('Assessment & Graduation', [
            'assessment', 'testing', 'graduation',
            'exam', 'exams'
        ]),
        ('Library & Media', [
            'library', 'media center', 'literacy'
        ])
    ],

    'Students & Families': [
        ('Enrollment & Registration', [
            'enrollment', 'enroll', 'registration',
            'orientation', 'admissions'
        ]),
        ('Attendance & School Hours', [
            'attendance', 'school hours', 'daily schedule',
            'absence', 'tardy'
        ]),
        ('Handbooks', [
            'handbook', 'handbooks'
        ]),
        ('School Supplies', [
            'supply list', 'school supplies'
        ]),
        ('Safety & Reporting', [
            'bullying', 'reporting', 'harassment'
        ]),
        ('Student & Parent Portals', [
            'parentvue', 'studentvue'
        ]),
        ('Parent Resources', [
            'parent', 'parents', 'family', 'families'
        ]),
        ('Student Resources', [
            'student', 'students'
        ])
    ],

    'Activities & Athletics': [
        ('Sports', [
            'athletics', 'athletic', 'sports', 'football',
            'basketball', 'volleyball', 'soccer', 'baseball',
            'softball', 'tennis', 'wrestling', 'swimming',
            'track and field', 'cross country', 'golf',
            'cheerleading', 'scores'
        ]),
        ('Clubs & Organizations', [
            'club', 'clubs', 'organization', 'organizations'
        ]),
        ('Fine Arts', [
            'music', 'band', 'choir', 'orchestra',
            'theatre', 'theater', 'fine arts'
        ]),
        ('Participation & Registration', [
            'registration', 'physical form',
            'participation', 'tryouts', 'clearance'
        ])
    ],

    'News & Communications': [
        ('Calendars & Events', [
            'calendar', 'calendars', 'event', 'events',
            'schedule', 'schedules'
        ]),
        ('Newsletters', [
            'newsletter', 'newsletters', 'smore'
        ]),
        ('Announcements', [
            'announcement', 'announcements',
            'bulletin', 'flyer'
        ]),
        ('News & Updates', [
            'news', 'updates', 'blog', 'webcast'
        ])
    ],

    'Operations & Services': [
        ('Transportation', [
            'transportation', 'bus', 'buses', 'parking'
        ]),
        ('Nutrition & Meals', [
            'nutrition', 'menu', 'menus', 'lunch',
            'breakfast', 'meal', 'meals', 'food service'
        ]),
        ('Technology', [
            'technology', 'tech support', 'computer',
            'device', 'cyber security'
        ]),
        ('Finance & Budget', [
            'finance', 'budget', 'financial', 'accounting'
        ]),
        ('Facilities & Maintenance', [
            'facilities', 'maintenance', 'buildings',
            'grounds', 'equipment'
        ]),
        ('Safety & Security', [
            'safety', 'security', 'emergency'
        ])
    ],

    'Policies & Governance': [
        ('Board of Education', [
            'board', 'agenda', 'agendas',
            'minutes', 'board meeting'
        ]),
        ('Legal & Compliance', [
            'law', 'legal', 'compliance', 'rights',
            'title ix', 'non discrimination'
        ]),
        ('Procedures & Regulations', [
            'procedure', 'procedures',
            'regulation', 'regulations'
        ]),
        ('Policies', [
            'policy', 'policies'
        ])
    ],

    'Programs & Support': [
        ('Special Education', [
            'special education', 'iep', 'disability',
            'accessibility'
        ]),
        ('Counseling', [
            'counseling', 'counselor', 'counselors'
        ]),
        ('Health & Wellness', [
            'health', 'nurse', 'nursing', 'mental health',
            'wellness'
        ]),
        ('Intervention & Behavior', [
            'intervention', 'behavior', 'mtss', 'pbis'
        ]),
        ('Gifted Education', [
            'gifted', 'high ability'
        ]),
        ('Language Support', [
            'ell', 'english learner', 'english learners'
        ]),
        ('Educational Programs', [
            'program', 'programs', 'montessori'
        ])
    ],

    'Forms & Documents': [
        ('Applications', [
            'application', 'applications'
        ]),
        ('Reports', [
            'report', 'reports'
        ]),
        ('Forms', [
            'form', 'forms'
        ]),
        ('Guides & Brochures', [
            'guide', 'guides', 'brochure'
        ])
    ],

    'Other / Unclassified': []
}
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

def classification_path(url):
    parsed = urlparse(url)
    host = parsed.hostname or ''

    if host in {
        'drive.google.com',
        'docs.google.com',
        'calendar.google.com'
    }:
        return ''

    return unquote(parsed.path)

def choose(rules, title, path, default):
    title = normalize_text(title)
    path = normalize_text(path)

    best_score = 0
    best_category = default

    for name, keys in rules:
        score = 0

        for key in keys:
            key = normalize_text(key)
            pattern = r'\b' + re.escape(key) + r'\b'

            if re.search(pattern, title):
                score += 3

            if re.search(pattern, path):
                score += 1

        if score > best_score:
            best_score = score
            best_category = name

    return best_category

def refine_intent(intent, category, subcategory):

    subcategory_intents = {
        'Board of Education': 'find board meeting information',
        'Staff Directory': 'contact someone',
        'Contact Information': 'contact someone',
        'Employment': 'find employment information',
        'Compensation & Benefits': 'find employee benefits',
        'Enrollment & Registration': 'complete a task or application',
        'Attendance & School Hours': 'find school hours or attendance information',
        'Handbooks': 'read a policy or requirement',
        'School Supplies': 'find school supply information',
        'Student & Parent Portals': 'access an online portal',
        'Transportation': 'find transportation information',
        'Nutrition & Meals': 'find meal or menu information',
        'Calendars & Events': 'find a date or event',
        'Policies': 'read a policy or requirement',
        'Procedures & Regulations': 'read a policy or requirement'
    }

    category_intents = {
        'Academics & Curriculum': 'find academic information',
        'Activities & Athletics': 'find activities or athletics',
        'Programs & Support': 'get student or family support',
        'About & Leadership': 'learn about a school or program',
        'News & Communications': 'find news or an update',
        'Students & Families': 'find student or family information',
        'Operations & Services': 'find district services',
        'Policies & Governance': 'read a policy or requirement',
        'Staff & Directory': 'find staff information',
        'Forms & Documents': 'access a document or download'
    }

    if subcategory in subcategory_intents:
        return subcategory_intents[subcategory]

    if intent != 'locate general information':
        return intent

    return category_intents.get(category, intent)

def resource_type(r):
    st=r['source_type'].lower(); u=r['source_url'].lower()
    if st=='md_pdf' or '.pdf' in u: return 'PDF'
    if st=='md_drive': return 'Google Drive document'
    if st=='md_calendar': return 'Calendar'
    if st=='md_directory': return 'Directory/contact listing'
    if st=='md_images': return 'Image/media resource'
    if st=='md_office': return 'Microsoft Office document'
    return 'Web page/direct link'

def detect_school(r):
    title = normalize_text(r.get('title', ''))
    url = urlparse(r['source_url'])

    text = title

    # Google Sites paths can contain meaningful school names.
    # Google Drive document IDs generally do not.
    if url.hostname == 'sites.google.com':
        text += ' ' + normalize_text(url.path)

    matches = set()

    for school, aliases in SCHOOL_ALIASES.items():
        for alias in aliases:
            pattern = r'\b' + re.escape(alias) + r'\b'

            if re.search(pattern, text):
                matches.add(school)
                break

    if len(matches) == 1:
        return next(iter(matches))

    return None

def scope(r):
    p = r['source_partition'].strip().lower()

    if p in DISTRICT_PARTITIONS:
        return ('District', 'District')

    if p in SCHOOL_MAP:
        return ('Single school/program', SCHOOL_MAP[p])

    if p in SHARED_PARTITIONS:
        school = detect_school(r)

        if school:
            return ('Single school/program', school)

        title = normalize_text(r.get('title', ''))

        if 'superintendent' in title:
            return ('District', 'District')

        return ('District/shared resource', 'Shared Resources')

    return ('Unassigned', 'Unassigned Resources')

def path_parts(url):
    return [unquote(x).replace('-',' ').replace('_',' ').strip().title() for x in urlparse(url).path.split('/') if x]

def keywords(title, url, category, subcategory, school):
    text = ' '.join([
        title,
        classification_path(url),
        category,
        subcategory,
        school
    ])

    vals = toks(text)
    seen = []

    for v in vals:
        if v not in seen:
            seen.append(v)

    return seen[:25]

def description(title, category, subcategory, rtype, scope_name, intent):
    return (f'{title}. '
        f'Resource associated with {scope_name}. '
        f'Topic: {category} - {subcategory}. '
        f'Resource type: {rtype}. '
        f'Likely purpose: {intent}.')

def exclusion_reason(r):
    title = normalize_text(clean_title(r.get('title', '')))
    parsed = urlparse(r['source_url'])
    host = parsed.hostname or ''
    path = parsed.path.lower().rstrip('/')

    # Error pages
    if title == 'system unavailable':
        return 'Unavailable resource'

    if 'connection timed out' in title:
        return 'Connection error'

    # Generic MPS website search pages
    if host.endswith('.mpsomaha.org'):
        if title == 'search' and path == '/search':
            return 'Generic search page'

    # Generated library browsing results
    if host == 'destiny.mpsomaha.org':
        if title in {
            'webpath express',
            'heading browse results',
            'search results'
        }:
            return 'Generated library browsing results'

    return None

def improve_title(title, url):
    parsed = urlparse(url)

    if parsed.hostname == 'boardrecordings.mpsomaha.org':
        name = unquote(parsed.path.rstrip('/').split('/')[-1])

        if name:
            return name

    return title

rows=list(csv.DictReader(IN.open(encoding='utf-8-sig',errors='replace')))
# Deduplicate by URL; prefer richer/larger captured record.
best={}
for r in rows:
    u=r['source_url'].strip()
    if not u: continue
    if u not in best or int(r.get('bytes') or 0)>int(best[u].get('bytes') or 0): best[u]=r

records = []
excluded = []
for u, r in best.items():
    reason = exclusion_reason(r)

    if reason:
        excluded.append({
            'title': r['title'],
            'source_url': u,
            'reason': reason
        })
        continue

    title = clean_title(r['title'])
    title = improve_title(title, u)
    path = classification_path(u)
    parsed = urlparse(u)
    host = parsed.hostname or ''
    url_path = parsed.path.lower()

    # Assign initial category.
    cat = choose(
        CATEGORY_RULES,
        title,
        path,
        'Other / Unclassified'
    )

    # Override categories for known website structures.
    if re.match(r'^\d{4}(?:\.\d+)*\s*:', title):
        cat = 'Policies & Governance'

    elif host == 'boardrecordings.mpsomaha.org':
        cat = 'Policies & Governance'

    elif host.endswith('.mpsomaha.org'):
        if re.search(r'/staff(?:/|$)', url_path):
            cat = 'Staff & Directory'

        elif re.search(r'/administration(?:/|$)', url_path):
            cat = 'About & Leadership'

        elif url_path in ('', '/'):
            if host.split('.')[0] in SCHOOL_MAP:
                cat = 'About & Leadership'

    # Assign subcategory using the finalized category.
    subcat = choose(
        SUBCATEGORY_RULES.get(cat, []),
        title,
        path,
        'General'
    )

    # Override subcategories where appropriate.
    if re.match(r'^\d{4}(?:\.\d+)*\s*:', title):
        subcat = 'Policies'

    elif host == 'boardrecordings.mpsomaha.org':
        subcat = 'Board of Education'

    elif cat == 'Other / Unclassified':
        subcat = 'Needs Review'

    # Assign search intent.
    intent = choose(
        INTENT_RULES,
        title,
        path,
        'locate general information'
    )
    intent = refine_intent(intent, cat, subcat)

    sc,scname=scope(r); rt=resource_type(r)
    hierarchy=[scname,cat, subcat]
    rec={
      'id':hashlib.sha1(u.encode()).hexdigest()[:16],
      'title':title,'source_url':u,'local_path':r['path'],
      'scope':sc,'scope_name':scname,'source_partition':r['source_partition'],
      'category':cat,'subcategory': subcat,
      'topic_path': ' > '.join(hierarchy),
      'resource_type':rt,
      'description': description(title, cat, subcat, rt, scname, intent),
      'keywords': keywords(title, u, cat, subcat, scname),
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
 'manifest_rows':len(rows),'unique_resources':len(records),'duplicate_url_rows_removed': sum(1 for r in rows if r['source_url'].strip()) - len(best),
 'blank_url_rows_removed': sum(1 for r in rows if not r['source_url'].strip()),
 'excluded_resources': len(excluded),'excluded_by_reason': Counter(x['reason'] for x in excluded),
 'by_scope':Counter(x['scope'] for x in records),'by_resource_type':Counter(x['resource_type'] for x in records),
 'by_category':Counter(x['category'] for x in records),'by_intent':Counter(x['search_intent'] for x in records),
 'limitations':['Descriptions and intent are inferred from manifest title, URL, and source type.','For content-grounded summaries and richer keywords, rerun with the files referenced by local_path available under the snapshot root.']
}
with (OUT/'information_tree_summary.json').open('w',encoding='utf-8') as f: json.dump(summary,f,ensure_ascii=False,indent=2)
print(json.dumps(summary,indent=2,default=dict))
with (OUT / 'excluded_resources.csv').open('w', newline='', encoding='utf-8-sig') as f:
    writer = csv.DictWriter(f, fieldnames=['title', 'source_url', 'reason'])
    writer.writeheader()
    writer.writerows(excluded)
