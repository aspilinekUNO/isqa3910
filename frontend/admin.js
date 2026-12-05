'use strict';
const $ = id => document.getElementById(id);
let resources = [];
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
  data.feedback.forEach(item=>{const tr=document.createElement('tr');[item.submitted_at,item.resource_name,`${item.rating}/5`,item.access_method==='tree'?'Information Tree':'Search',item.topic||'—',item.query||'—',item.comment||'—'].forEach(x=>td(tr,x));$('reviews').appendChild(tr);});
  if (!data.summary.length) emptyRow('summary',6,'No ratings yet.');
  if (!(data.by_topic||[]).length) emptyRow('by-topic',5,'No ratings yet.');
  if (!(data.unanswered||[]).length) emptyRow('unanswered',5,'No rated searches without a match.');
  if (!count) emptyRow('reviews',7,'No feedback submitted yet.');
}
function renderDirectory() {
  const filter=$('filter').value.toLowerCase(); clear('directory');
  const matches=resources.filter(r=>[r.resource_id,r.resource_name,r.category,r.source_url].join(' ').toLowerCase().includes(filter));
  $('resource-count').textContent=`Showing ${matches.length} of ${resources.length} resources`;
  matches.forEach(r=>{const tr=document.createElement('tr');[r.resource_id,r.resource_name,r.category].forEach(x=>td(tr,x));
    const cell=document.createElement('td');const a=document.createElement('a');
    if (/^https?:\/\//i.test(r.source_url||'')){a.href=r.source_url;a.target='_blank';a.rel='noopener noreferrer';a.textContent='Open link';cell.appendChild(a);}else{cell.textContent='No valid URL';}
    tr.appendChild(cell);$('directory').appendChild(tr);});
}
async function renderHealth() {
  try {const data=await api('/api/admin/health');$('health-overall').textContent=`Overall: ${data.status}`;clear('checks');
    Object.entries(data.checks).forEach(([name,check])=>{const tr=document.createElement('tr');td(tr,name);td(tr,check.status || (check.exists?'Available':'Missing'));td(tr,check.detail || (check.bytes!=null?`${check.bytes} bytes`:''));$('checks').appendChild(tr);});
  } catch(e){$('health-overall').textContent=e.message;}
}
document.querySelectorAll('[data-tab]').forEach(button=>button.addEventListener('click',()=>{
  document.querySelectorAll('[data-tab]').forEach(b=>b.setAttribute('aria-selected',String(b===button)));
  document.querySelectorAll('main section').forEach(s=>s.hidden=s.id!==button.dataset.tab);
}));
$('back-to-search').addEventListener('click',()=>{window.location.href='/';});
$('filter').addEventListener('input',renderDirectory);
$('refresh-health').addEventListener('click',renderHealth);
(async()=>{try{const [feedback,directory]=await Promise.all([api('/api/admin/feedback'),api('/api/admin/resources')]);resources=directory.resources;renderFeedback(feedback);renderDirectory();await renderHealth();$('status').textContent='Dashboard loaded.';}catch(e){$('status').className='error';$('status').textContent=`Unable to load administrator data: ${e.message}. Check server credentials and configuration.`;}})();
