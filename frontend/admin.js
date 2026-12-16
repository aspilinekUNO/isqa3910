'use strict';
const $ = id => document.getElementById(id);
let resources = [];
let currentPage = 1;
const PAGE_SIZE = 50;
let directorySortColumn = -1;
let directoryAscending = true;
const directoryColumns = [
    'resource_id',
    'resource_name',
    'scope_name',
    'category',
    'subcategory',
    'source_url'
];
const feedbackTables = [
    {
        id: 'summary',
        placeholder: 'Search resource name or ID',
        filters: [
            { label: 'Average rating', column: 2, type: 'average' }
        ]
    },
    {
        id: 'by-topic',
        placeholder: 'Search topic',
        filters: [
            { label: 'Average rating', column: 2, type: 'average' }
        ]
    },
    {
        id: 'unanswered',
        placeholder: 'Search question or topic',
        filters: [
            { label: 'Topic', column: 1 }
        ]
    },
    {
        id: 'reviews',
        placeholder: 'Search resource, question, comment, or user ID',
        filters: [
            { label: 'Topic', column: 4 },
            { label: 'Stars', column: 2 },
            { label: 'Access method', column: 3 }
        ]
    }
];
const td = (row, value) => { const cell = document.createElement('td'); cell.textContent = String(value ?? ''); row.appendChild(cell); };
const clear = id => { $(id).replaceChildren(); };
const api = async url => { const response = await fetch(url, {credentials:'same-origin', cache:'no-store'}); if (!response.ok) { const body = await response.json().catch(()=>({})); throw new Error(typeof body.detail==='string' ? body.detail : `Request failed (${response.status})`); } return response.json(); };
const emptyRow = (id, columns, text) => { const tr=document.createElement('tr'); const cell=document.createElement('td'); cell.colSpan=columns; cell.className='muted'; cell.textContent=text; tr.appendChild(cell); $(id).appendChild(tr); };
function renderFeedback(data) {
  clear('stats'); clear('summary'); clear('reviews'); clear('unanswered'); clear('by-topic');
  const count = data.feedback.length;
  const average = count ? (data.feedback.reduce((s,r)=>s+r.rating,0)/count).toFixed(2) : '—';
  const access = data.by_access || {};
  [['Total ratings',count],['Average stars',average],['Resources rated',data.summary.filter(r=>r.resource_id!=='SEARCH-NO-MATCH').length],
   ['From search',access.search||0],['From Information Tree',access.tree||0],
   ['Searches with no match',(data.unanswered||[]).reduce((s,r)=>s+r.count,0)],
   ['Low ratings (1–2)',data.feedback.filter(r=>r.rating<=2).length]].forEach(([label,value])=>{
    const box=document.createElement('div');box.className='stat';box.textContent=label;
    const strong=document.createElement('strong');strong.textContent=value;box.appendChild(strong);$('stats').appendChild(box);
  });
  data.summary.forEach(item=>{const tr=document.createElement('tr');[item.resource_name,item.resource_id,item.average_rating,item.count,item.search_count,item.tree_count].forEach(x=>td(tr,x));$('summary').appendChild(tr);});
  (data.by_topic||[]).forEach(item=>{const tr=document.createElement('tr');[item.topic,item.count,item.average_rating,item.no_match_count,item.low_count].forEach(x=>td(tr,x));$('by-topic').appendChild(tr);});
  (data.unanswered||[]).forEach(item=>{const tr=document.createElement('tr');[item.query,item.topic||'—',item.count,item.average_rating,item.last_seen].forEach(x=>td(tr,x));$('unanswered').appendChild(tr);});
  data.feedback.forEach(item=>{const tr=document.createElement('tr');[item.submitted_at,item.resource_name,`${item.rating}/5`,item.access_method==='tree'?'Information Tree':'Search',item.topic||'—',item.query||'—',item.comment||'—',item.user_identifier||'Not recorded'].forEach(x=>td(tr,x));$('reviews').appendChild(tr);});
  if (!data.summary.length) emptyRow('summary',6,'No ratings yet.');
  if (!(data.by_topic||[]).length) emptyRow('by-topic',5,'No ratings yet.');
  if (!(data.unanswered||[]).length) emptyRow('unanswered',5,'No rated searches without a match.');
  if (!count) emptyRow('reviews',8,'No feedback submitted yet.');
}

function setupFeedbackTable(config) {
    const tbody = $(config.id);
    const table = tbody.closest('table');
    const scroll = table.closest('.scroll');

    // Store the original rows, excluding empty-state messages.
    const rows = Array.from(tbody.rows)
        .filter(row => row.cells.length > 1);

    const originalEmptyRow = rows.length === 0
        ? tbody.firstElementChild
        : null;

    const headers = Array.from(
        table.querySelectorAll('thead th')
    );

    let sortColumn = -1;
    let ascending = true;

    const controls = document.createElement('div');
    controls.className = 'directory-filters';

    const createField = (labelText, control) => {
        const field = document.createElement('div');
        field.className = 'filter-field';

        const label = document.createElement('label');
        label.textContent = labelText;
        label.htmlFor = control.id;

        field.append(label, control);
        controls.appendChild(field);
    };

    const search = document.createElement('input');
    search.id = `${config.id}-search`;
    search.placeholder = config.placeholder;

    createField('Search', search);

    const filters = config.filters.map(filter => {
        const select = document.createElement('select');
        select.id = `${config.id}-filter-${filter.column}`;
        select.add(new Option('All', ''));

        if (filter.type === 'average') {
            select.add(new Option('Low (1–2)', 'low'));
            select.add(new Option('Above 2, below 4', 'medium'));
            select.add(new Option('High (4–5)', 'high'));
        } else {
            const values = [...new Set(
                rows.map(row =>
                    row.cells[filter.column].textContent.trim()
                )
            )].filter(Boolean).sort((a, b) =>
                a.localeCompare(b, undefined, { numeric: true })
            );

            values.forEach(value => {
                select.add(new Option(value, value));
            });
        }

        createField(filter.label, select);

        return { ...filter, select };
    });

    const reset = document.createElement('button');
    reset.type = 'button';
    reset.textContent = 'Reset filters';
    reset.className = 'reset-table-filters';
    controls.appendChild(reset);

    const count = document.createElement('p');
    count.className = 'muted';

    scroll.before(controls, count);
        const updateTable = () => {
        const query = search.value.toLowerCase().trim();

        const matches = rows.filter(row => {
            const matchesText = row.textContent
                .toLowerCase()
                .includes(query);

            const matchesFilters = filters.every(filter => {
                const selected = filter.select.value;

                if (!selected) return true;

                const value = row.cells[filter.column]
                    .textContent.trim();

                if (filter.type === 'average') {
                    const rating = Number(value);

                    if (!value || !Number.isFinite(rating)) {
                        return false;
                    }

                    if (selected === 'low') return rating <= 2;
                    if (selected === 'medium') {
                        return rating > 2 && rating < 4;
                    }
                    if (selected === 'high') return rating >= 4;
                }

                return value === selected;
            });

            return matchesText && matchesFilters;
        });

        if (sortColumn !== -1) {
            matches.sort((a, b) => {
                const first = a.cells[sortColumn].textContent.trim();
                const second = b.cells[sortColumn].textContent.trim();

                const comparison = first.localeCompare(
                    second,
                    undefined,
                    { numeric: true, sensitivity: 'base' }
                );

                return ascending ? comparison : -comparison;
            });
        }

        tbody.replaceChildren(...matches);

        if (!matches.length) {
            if (originalEmptyRow) {
                tbody.appendChild(originalEmptyRow);
            } else {
                emptyRow(
                    config.id,
                    headers.length,
                    'No matching records.'
                );
            }
        }

        count.textContent =
            `Showing ${matches.length} of ${rows.length} records`;

        scroll.scrollTop = 0;
    };
        search.addEventListener('input', updateTable);

    filters.forEach(filter => {
        filter.select.addEventListener('change', updateTable);
    });

    reset.addEventListener('click', () => {
        search.value = '';

        filters.forEach(filter => {
            filter.select.value = '';
        });

        updateTable();
    });

    headers.forEach((header, index) => {
        const label = header.textContent.trim();

        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'sort-header';
        button.textContent = `${label} ↕`;

        header.replaceChildren(button);

        button.addEventListener('click', () => {
            if (sortColumn !== index) {
              sortColumn = index;
              ascending = true;
            } else if (ascending) {
              ascending = false;
            } else {
              sortColumn = -1;
              ascending = true;
            }

            headers.forEach((th, i) => {
                th.removeAttribute('aria-sort');

                const direction = i === sortColumn
                    ? (ascending ? ' ↑' : ' ↓')
                    : ' ↕';

                th.querySelector('button').textContent =
                    th.querySelector('button').dataset.label
                    + direction;
            });

            if (sortColumn !== -1) {
              header.setAttribute(
                'aria-sort',
                ascending ? 'ascending' : 'descending'
              );
            }

            updateTable();
        });

        button.dataset.label = label;
    });

    updateTable();
}

function populateDirectoryFilters() {
    const populate = (id, values) => {
        const select = $(id);

        // Preserve the default "All" option.
        select.options.length = 1;

        const uniqueValues = [...new Set(values)]
            .filter(Boolean)
            .sort((a, b) => a.localeCompare(b));

        uniqueValues.forEach(value => {
            const option = document.createElement('option');
            option.value = value;
            option.textContent = value;
            select.appendChild(option);
        });
    };

    populate(
        'school-filter',
        resources.map(r => r.scope_name)
    );

    populate(
        'category-filter',
        resources.map(r => r.category)
    );
}
function renderDirectory() {
    const filter = $('filter').value.toLowerCase().trim();
    const school = $('school-filter').value;
    const category = $('category-filter').value;

    clear('directory');

    const matches = resources.filter(r => {
        const matchesText = [
            r.resource_id,
            r.resource_name,
            r.category,
            r.subcategory,
            r.scope_name,
            r.source_url
        ].join(' ').toLowerCase().includes(filter);

        const matchesSchool =
            !school || r.scope_name === school;

        const matchesCategory =
            !category || r.category === category;

        return matchesText &&
            matchesSchool &&
            matchesCategory;
    });

  if (directorySortColumn !== -1) {
    const key = directoryColumns[directorySortColumn];

    matches.sort((a, b) => {
      const first = String(a[key] ?? '');
      const second = String(b[key] ?? '');

      const comparison = first.localeCompare(
        second,
        undefined,
        { numeric: true, sensitivity: 'base' }
      );

      return directoryAscending
        ? comparison
        : -comparison;
    });
  }

  const totalPages = Math.max(
    1,
    Math.ceil(matches.length / PAGE_SIZE)
  );

  currentPage = Math.min(
    Math.max(currentPage, 1),
    totalPages
  );

  const start = (currentPage - 1) * PAGE_SIZE;
  const end = Math.min(start + PAGE_SIZE, matches.length);

  $('resource-count').textContent = matches.length
    ? `Showing ${start + 1}–${end} of ${matches.length.toLocaleString()} matching resources`
    : 'No matching resources';

  $('page-info').textContent =
    `Page ${currentPage} of ${totalPages}`;

  $('previous-page').disabled = currentPage === 1;
  $('next-page').disabled = currentPage === totalPages;

  matches.slice(start, end).forEach(r => {
    const tr = document.createElement('tr');

    [
      r.resource_id,
      r.resource_name,
      r.scope_name,
      r.category,
      r.subcategory
    ].forEach(x => td(tr, x));

    const cell = document.createElement('td');
    const a = document.createElement('a');

    if (/^https?:\/\//i.test(r.source_url || '')) {
      a.href = r.source_url;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.textContent = 'Open link';
      cell.appendChild(a);
    } else {
      cell.textContent = 'No valid URL';
    }

    tr.appendChild(cell);
    $('directory').appendChild(tr);
  });

  if (!matches.length) {
    emptyRow('directory', 6, 'No matching resources.');
  }
}

function setupDirectorySorting() {
    const table = $('directory').closest('table');

    const headers = Array.from(
        table.querySelectorAll('thead th')
    );

    headers.forEach((header, index) => {
        const label = header.textContent.trim();

        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'sort-header';
        button.dataset.label = label;
        button.textContent = `${label} ↕`;

        header.replaceChildren(button);

        button.addEventListener('click', () => {
            if (directorySortColumn !== index) {
                directorySortColumn = index;
                directoryAscending = true;
            } else if (directoryAscending) {
                directoryAscending = false;
            } else {
                directorySortColumn = -1;
                directoryAscending = true;
            }

            headers.forEach((th, i) => {
                th.removeAttribute('aria-sort');

                const direction = i === directorySortColumn
                    ? (directoryAscending ? ' ↑' : ' ↓')
                    : ' ↕';

                const sortButton = th.querySelector('button');

                sortButton.textContent =
                    sortButton.dataset.label + direction;
            });

            if (directorySortColumn !== -1) {
                header.setAttribute(
                    'aria-sort',
                    directoryAscending
                        ? 'ascending'
                        : 'descending'
                );
            }

            currentPage = 1;
            renderDirectory();

            $('directory').closest('.scroll').scrollTop = 0;
        });
    });
}

async function renderHealth() {
  try {const data=await api('/api/admin/health');$('health-overall').textContent=`Overall: ${data.status}`;clear('checks');
    Object.entries(data.checks).forEach(([name,check])=>{const tr=document.createElement('tr');td(tr,name);td(tr,check.status || (check.exists?'Available':'Missing'));td(tr,check.detail || (check.bytes!=null?`${check.bytes} bytes`:''));$('checks').appendChild(tr);});
  } catch(e){$('health-overall').textContent=e.message;}
}
async function renderFlaggedMessages() {
  const status = $('flagged-status');
  $('refresh-flagged').disabled = true;
  status.className = 'muted';
  status.textContent = 'Loading flagged messages…';
  try {
    const data = await api('/api/admin/flagged-messages');
    clear('flagged-messages');
    data.messages.forEach(item => {
      const tr = document.createElement('tr');
      [item.created_at, item.display_name || 'Unavailable', item.user_identifier,
       item.email || 'Not recorded', item.original_question ?? 'Unavailable (previously redacted)',
       item.block_reason || 'Not recorded', item.topic || '—', item.conversation_id || 'Legacy']
        .forEach(value => td(tr, value));
      $('flagged-messages').appendChild(tr);
    });
    if (!data.messages.length) emptyRow('flagged-messages', 8, 'No flagged messages.');
    status.textContent = `${data.messages.length} flagged messages`;
  } catch (error) {
    clear('flagged-messages');
    status.className = 'error';
    status.textContent = `Unable to load flagged messages: ${error.message}`;
  } finally {
    $('refresh-flagged').disabled = false;
  }
}
document.querySelectorAll('[data-tab]').forEach(button=>button.addEventListener('click',()=>{
  document.querySelectorAll('[data-tab]').forEach(b=>b.setAttribute('aria-selected',String(b===button)));
  document.querySelectorAll('main section').forEach(s=>s.hidden=s.id!==button.dataset.tab);
  if (button.dataset.tab === 'flagged') renderFlaggedMessages();
}));
$('refresh-flagged').addEventListener('click', renderFlaggedMessages);
$('back-to-search').addEventListener('click',()=>{window.location.href='/';});
$('filter').addEventListener('input', () => {
  currentPage = 1;
  renderDirectory();
});

$('school-filter').addEventListener('change', () => {
    currentPage = 1;
    renderDirectory();
});

$('category-filter').addEventListener('change', () => {
    currentPage = 1;
    renderDirectory();
});

$('reset-directory-filters').addEventListener('click', () => {
    $('filter').value = '';
    $('school-filter').value = '';
    $('category-filter').value = '';

    currentPage = 1;
    renderDirectory();
});

$('previous-page').addEventListener('click', () => {
  currentPage--;
  renderDirectory();
  $('directory').closest('.scroll').scrollTop = 0;
});

$('next-page').addEventListener('click', () => {
  currentPage++;
  renderDirectory();
  $('directory').closest('.scroll').scrollTop = 0;
});
$('refresh-health').addEventListener('click',renderHealth);
(async()=>{try{const [feedback,directory]=await Promise.all([api('/api/admin/feedback'),api('/api/admin/resources')]);
  resources = directory.resources;
  populateDirectoryFilters();
  renderFeedback(feedback);
  feedbackTables.forEach(setupFeedbackTable);
  setupDirectorySorting();
  renderDirectory();
  await renderHealth();
  $('status').textContent='Dashboard loaded.';}catch(e){$('status').className='error';
    $('status').textContent=`Unable to load administrator data: ${e.message}. Check server credentials and configuration.`;}})();
