/* App views — costs tab and the agents/models views. */


/* ---------- Kosten ---------- */
const PRICE_SOURCE={user:'eigener Preis',system:'Systempreis',kostenlos:'kostenlos',unbekannt:'Preis unbekannt'};
const COSTS_POLL_MS=5000;
const COSTS_HEAD=['Projekt','Pakete','Sitzungen','Eingabe','davon cached','Ausgabe','Kosten'];
const PACKAGE_HEAD=['Paket / Modell','Sitzungen','Eingabe','davon cached','Ausgabe','Kosten'];
function i18nLocale(){const api=window.VIBE_I18N||window.I18N;return api&&typeof api.locale==='function'?api.locale():'en-US'}
function fmtN(n){return Number(n||0).toLocaleString(i18nLocale())}
function fmtEUR(v){return Number(v||0).toLocaleString(i18nLocale(),{minimumFractionDigits:4,maximumFractionDigits:4})+' €'}
function pricePill(src){return el('span',{class:'pill '+(src==='user'?'ok':src==='unbekannt'?'warn':'mut'),title:tr('Preisquelle: ')+tr(PRICE_SOURCE[src]||src)},tr(PRICE_SOURCE[src]||src))}
function tokenCells(t){return [el('td',{class:'num'},fmtN(t.input)),el('td',{class:'num'},fmtN(t.cached)),el('td',{class:'num'},fmtN(t.output))]}
function costsNote(d){return el('div',{class:'mut'},tr('Preise in ')+d.currency+tr(' je 1 Mio. Tokens. „Eingabe“ enthält die gecachten Tokens, „Ausgabe“ die Reasoning-Tokens. Unbekannte Modelle werden mit 0 € angesetzt, bis ein Preis eingetragen ist. Eigene Preise gelten nur für dieses Projekt und schlagen Systempreise.'))}
function costsStamp(){return new Date().toLocaleTimeString(i18nLocale())}
function costsRefreshError(node,error){node.textContent=tr('Aktualisierung fehlgeschlagen: ')+String(error&&error.message||error)}
function projectRow(p){
 return el('tr',{class:'row','data-project':p.name,on:{click:()=>costDetail(p.name).catch(showErr)}},
  el('td',{},p.name),el('td',{class:'num'},fmtN(p.packages)),el('td',{class:'num'},fmtN(p.sessions)),...tokenCells(p.tokens),el('td',{class:'num'},fmtEUR(p.cost)))
}
function projectSignature(p){return JSON.stringify([p.packages,p.sessions,p.tokens,p.cost])}
function fillProjectTotal(row,total){
 row.replaceChildren(el('td',{},el('b',{},tr('Gesamt'))),el('td',{}),el('td',{class:'num'},fmtN(total.sessions)),...tokenCells(total.tokens),el('td',{class:'num'},el('b',{},fmtEUR(total.cost))))
}
function packageNodes(p){
 const nodes=[el('tr',{class:'row','data-package':p.id||'ohne'},el('td',{},el('b',{},p.id||tr('Ohne Arbeitspaket')),p.title&&p.id?el('div',{class:'mut'},p.title):null),
  el('td',{class:'num'},fmtN(p.sessions)),...tokenCells(p.tokens),el('td',{class:'num'},fmtEUR(p.cost)))];
 p.models.forEach(m=>nodes.push(el('tr',{class:'mut','data-model-row':m.model},
  el('td',{style:'padding-left:22px'},m.agent+' · '+m.model+' ',pricePill(m.price_source)),
  el('td',{}),...tokenCells(m.tokens),el('td',{class:'num'},fmtEUR(m.cost)))));
 return nodes
}
function packageSignature(p){return JSON.stringify([p.sessions,p.tokens,p.cost,p.models])}
function fillPackageTotal(row,total){
 row.replaceChildren(el('td',{},el('b',{},tr('Summe Projekt'))),el('td',{class:'num'},fmtN(total.sessions)),...tokenCells(total.tokens),el('td',{class:'num'},el('b',{},fmtEUR(total.cost))))
}
async function costs(){
 const token=RENDER_TOKEN;
 clearInterval(timer);timer=null;
 const warning=el('div',{class:'warn',hidden:''});
 const empty=el('span',{class:'mut',hidden:''},tr('Keine Projekte gefunden.'));
 const table=el('table',{id:'costs-table'},el('tr',{},...COSTS_HEAD.map(h=>el('th',{},tr(h)))));
 const totalRow=el('tr',{id:'costs-total'});
 table.append(totalRow);
 const sourceNote=el('div',{class:'mut',style:'margin-top:8px'});
 const updated=el('span',{class:'mut',id:'costs-updated','aria-live':'polite'});
 const rows=new Map();let lastTotal=null,lastData='',lastStamp='';
 const render=d=>{
  warning.hidden=!!d.available;
  if(!d.available)warning.textContent=tr('Sitzungsdaten nicht verfügbar: ')+(d.message||tr('unbekannt'));
  const seen=new Set();let orderChanged=false;
  d.projects.forEach(p=>{
   seen.add(p.name);
   const sig=projectSignature(p);
   const old=rows.get(p.name);
   if(old&&old.sig===sig)return;
   const row=projectRow(p);
   if(old)old.tr.replaceWith(row);
   else orderChanged=true;
   rows.set(p.name,{tr:row,sig});
  });
  for(const[name,entry]of rows){
   if(seen.has(name))continue;
   entry.tr.remove();rows.delete(name);orderChanged=true;
  }
  if(orderChanged)d.projects.forEach(p=>{const entry=rows.get(p.name);if(entry)totalRow.before(entry.tr)});
  const totalSig=JSON.stringify([d.total.sessions,d.total.tokens,d.total.cost]);
  if(totalSig!==lastTotal){fillProjectTotal(totalRow,d.total);lastTotal=totalSig}
  table.hidden=!d.projects.length;
  empty.hidden=!!d.projects.length;
  if(!sourceNote.textContent)sourceNote.textContent=tr('Quelle: ')+(d.db||'—')+tr(' (nur lesend). Projekt anklicken für Arbeitspakete, Agenten und Modelle.');
  const dataSig=JSON.stringify([d.available,d.projects,d.total]);
  if(dataSig!==lastData){lastData=dataSig;const stamp=costsStamp();if(stamp!==lastStamp){lastStamp=stamp;updated.textContent=tr('Stand: ')+stamp}}
 };
 const clearRefreshError=()=>{if(updated.textContent.startsWith(tr('Aktualisierung fehlgeschlagen')))updated.textContent=lastStamp?tr('Stand: ')+lastStamp:''};
 const refresh=async()=>{
  try{render(await api('/api/costs'));clearRefreshError()}catch(e){costsRefreshError(updated,e)}
 };
 const initial=await api('/api/costs');
 render(initial);
 if(renderStale(token))return;
 main.replaceChildren(el('div',{class:'card',id:'costs'},el('div',{class:'bar'},el('b',{},tr('Kosten je Projekt')),el('span',{class:'mut'},tr('EUR je 1 Mio. Tokens'))),
  warning,empty,table,sourceNote,
  el('div',{class:'bar'},updated,el('button',{class:'b',on:{click:()=>costs().catch(showErr)}},tr('Aktualisieren')))));
 timer=setInterval(()=>{if(tab==='costs'&&!document.hidden)refresh()},COSTS_POLL_MS);
}
async function costDetail(name){
 clearInterval(timer);timer=null;
 const d=await api('/api/costs?name='+encodeURIComponent(name));
 const warning=el('div',{class:'warn',hidden:''});
 const statePill=el('span',{class:'pill '+(d.available?'ok':'bad')},d.available?tr('Daten gelesen'):tr('keine Daten'));
 const empty=el('span',{class:'mut',hidden:''},tr('Keine Sitzungen für dieses Projekt gefunden.'));
 const table=el('table',{id:'cost-detail-table'},el('tr',{},...PACKAGE_HEAD.map(h=>el('th',{},tr(h)))));
 const totalRow=el('tr',{id:'cost-detail-total'});
 table.append(totalRow);
 const priceArea=el('div',{id:'cost-price-area'});
 const updated=el('span',{class:'mut',id:'costs-updated','aria-live':'polite'});
 const packages=new Map();let lastTotal=null,lastData='',lastStamp='',priceSig=null;
 const priceCard=models=>{
  const priceInputs=[];
  const priceRows=models.map(m=>{
   const cur=m.price||{input:0,cached_input:0,output:0};
   const fields=[['input',tr('Eingabe')],['cached_input','cached'],['output',tr('Ausgabe')]].map(([f,l])=>{
    const inp=el('input',{type:'number',min:'0',step:'0.0001','data-model':m.model,'data-field':f,'aria-label':l+' '+m.model,value:String(cur[f]??0),style:'width:110px'});
    priceInputs.push(inp);return el('label',{style:'display:inline-flex;gap:4px;align-items:center;margin-right:12px'},l,inp)});
   const reset=el('button',{class:'b',on:{click:async()=>{const r=await api('/api/costs',{name,action:'prices',prices:{[m.model]:null}});toast(bt(r.message));if(r.ok)costDetail(name).catch(showErr)}}},tr('Systempreis'));
   return el('div',{class:'bar','data-price-model':m.model},el('b',{},m.model),pricePill(m.price_source),...fields,reset)});
  const save=el('button',{class:'b p',on:{click:async()=>{
    const prices={};
    for(const inp of priceInputs){const raw=String(inp.value).trim().replace(',','.');
     if(raw===''){toast(tr('Bitte für ')+inp.dataset.model+tr(' alle drei Preise eintragen.'));inp.focus();return}
     const num=Number(raw);
     if(!Number.isFinite(num)||num<0){toast(tr('Preis für ')+inp.dataset.model+tr(' ist ungültig.'));inp.focus();return}
     (prices[inp.dataset.model]=prices[inp.dataset.model]||{})[inp.dataset.field]=num}
    const r=await api('/api/costs',{name,action:'prices',prices});toast(bt(r.message));
    if(r.ok)costDetail(name).catch(showErr)}}},tr('Preise speichern'));
  return el('div',{class:'card',id:'cost-prices'},el('b',{},tr('Preise je 1 Mio. Tokens (nur dieses Projekt)')),
   el('div',{class:'mut'},tr('Eigene Preise schlagen systemische Preise. „Systempreis“ entfernt den eigenen Preis.')),
   ...(priceRows.length?priceRows:[el('span',{class:'mut'},tr('Noch keine Modelle in diesem Projekt verwendet.'))]),
   priceRows.length?el('div',{class:'bar'},save):null)
 };
 const renderPackages=d=>{
  const seen=new Set();let orderChanged=false;
  d.packages.forEach(p=>{
   const key=p.id||'';
   seen.add(key);
   const sig=packageSignature(p);
   const old=packages.get(key);
   if(old&&old.sig===sig)return;
   const nodes=packageNodes(p);
   if(old){const first=old.nodes[0];first.replaceWith(...nodes);old.nodes.slice(1).forEach(node=>node.remove())}
   else orderChanged=true;
   packages.set(key,{nodes,sig});
  });
  for(const[key,entry]of packages){
   if(seen.has(key))continue;
   entry.nodes.forEach(node=>node.remove());packages.delete(key);orderChanged=true;
  }
  if(orderChanged)d.packages.forEach(p=>{const entry=packages.get(p.id||'');if(entry)entry.nodes.forEach(node=>totalRow.before(node))});
 };
 const render=d=>{
  warning.hidden=!!d.available;
  if(!d.available)warning.textContent=tr('Sitzungsdaten nicht verfügbar: ')+(d.message||tr('unbekannt'));
  statePill.textContent=d.available?tr('Daten gelesen'):tr('keine Daten');
  statePill.className='pill '+(d.available?'ok':'bad');
  renderPackages(d);
  const totalSig=JSON.stringify([d.total.sessions,d.total.tokens,d.total.cost]);
  if(totalSig!==lastTotal){fillPackageTotal(totalRow,d.total);lastTotal=totalSig}
  table.hidden=!d.packages.length;
  empty.hidden=!!d.packages.length;
  const modelsSig=JSON.stringify(d.models.map(m=>[m.model,m.price_source,m.price]));
  if(modelsSig!==priceSig){priceSig=modelsSig;priceArea.replaceChildren(priceCard(d.models))}
  const dataSig=JSON.stringify([d.available,d.packages,d.total,d.models]);
  if(dataSig!==lastData){lastData=dataSig;const stamp=costsStamp();if(stamp!==lastStamp){lastStamp=stamp;updated.textContent=tr('Stand: ')+stamp}}
 };
 const clearRefreshError=()=>{if(updated.textContent.startsWith(tr('Aktualisierung fehlgeschlagen')))updated.textContent=lastStamp?tr('Stand: ')+lastStamp:''};
 const refresh=async()=>{
  try{render(await api('/api/costs?name='+encodeURIComponent(name)));clearRefreshError()}catch(e){costsRefreshError(updated,e)}
 };
 main.replaceChildren(
  el('div',{class:'bar'},el('button',{class:'b',on:{click:()=>costs().catch(showErr)}},tr('← alle Projekte')),el('h2',{style:'margin:0'},name),el('span',{class:'mut'},tr('Kosten in ')+d.currency)),
  el('div',{class:'card',id:'cost-detail','data-project':name},
   el('div',{class:'bar'},el('b',{},tr('Kosten je Arbeitspaket')),statePill),
   warning,
   costsNote(d),
   empty,table),
  priceArea,
  el('div',{class:'bar'},updated));
 render(d);
 timer=setInterval(()=>{if(tab==='costs'&&!document.hidden)refresh()},COSTS_POLL_MS);
}

/* ---------- Agenten, Modelle, Profile ---------- */
window.AG = null;
function mval(node){return node&&typeof node==='object'?String(node.wert??node.text??tr('unbekannt')):tr('unbekannt')}
function msrc(node){if(!node||!node.quelle)return tr('Quelle unbekannt');return node.quelle+(node.datum?' ('+node.datum+')':'')}
function mart(node){return node&&node.art?' ['+tr(node.art)+']':''}
function mAssert(label,node){return el('div',{class:'mut','data-assertion':label},el('b',{},tr(label),': '),tr(mval(node)),mart(node),el('span',{class:'mut'},' — '+msrc(node)))}
function mList(label,rows){return el('div',{},el('b',{},tr(label)),rows&&rows.length?el('ul',{class:'l'},rows.map(node=>el('li',{},tr(mval(node))+mart(node)+' — '+msrc(node)))):el('div',{class:'mut'},tr('keine Angaben')))}
function mPrice(m){const p=(m&&m.preis)||{};const rows=[el('div',{},el('b',{},tr('Preis: ')),p.text||tr('unbekannt'))];
 if(p.status&&p.status!=='unbekannt'){rows.push(el('div',{class:'mut'},tr('Währung: ')+(p.waehrung||'?')+tr(' · Einheit: ')+(p.einheit||'?')+tr(' · Stand: ')+(p.stand||'?')+tr(' · Quelle: ')+(p.quelle||'?')));
  const t=p.tarife||{};rows.push(el('div',{class:'mut'},tr('Tarife je Einheit: Eingabe ')+(t.eingabe??'?')+tr(', Ausgabe ')+(t.ausgabe??'?')+(t.cache_lesen!=null?tr(', Cache lesen ')+t.cache_lesen:'')+(t.cache_schreiben!=null?tr(', Cache schreiben ')+t.cache_schreiben:'')));
  (t.staffeln||[]).forEach(s=>rows.push(el('div',{class:'mut'},tr('Staffel ab ')+(s.ab_kontext??'?')+tr(' Kontext: ')+(s.eingabe??'?')+' / '+(s.ausgabe??'?'))))}
 else if(p.grund){rows.push(el('div',{class:'mut'},tr('Grund: ')+p.grund))}
 return el('div',{class:'mprice'},...rows)}
function modelLabel(id,info){const m=info[id];if(!m)return id;return `${id} — ${(m.preis||{}).text||tr('unbekannt')} · ${tr(mval((m.einschaetzungen||{}).tempo))}, ${tr(mval((m.einschaetzungen||{}).aufwand))}${tr(' Aufwand, Daten ')}${tr(mval((m.fakten||{}).daten))}`}
function modelSelect(models,info,current,blank){const s=el('select',{});if(blank)s.append(el('option',{value:''},blank));const groups={};
 models.forEach(m=>{(groups[m.split('/')[0]]=groups[m.split('/')[0]]||[]).push(m)});if(current&&!models.includes(current))(groups[current.split('/')[0]]=groups[current.split('/')[0]]||[]).push(current);
 Object.entries(groups).forEach(([g,ms])=>{const og=el('optgroup',{label:g});ms.forEach(m=>og.append(el('option',{value:m},modelLabel(m,info))));s.append(og)});if(current)s.value=current;return s}
function allowedLabel(agent){
 if(agent.task_mode==='all')return tr('alle');
 if(agent.task_mode==='custom'&&agent.allowed_agents&&agent.allowed_agents.length)return agent.allowed_agents.join(', ');
 return tr('keine');
}
async function agents(){const token=RENDER_TOKEN;AG=await api('/api/agents');const d=AG;
 const isPi=(await harnessSelected())==='pi';
 // AP03: Die allgemeine Verwaltung zeigt und ändert ausschließlich
 // systemweite Agenten. Projektmodelle werden nur in den Projekteinstellungen
 // überschrieben; projektlokale Agentendateien erscheinen hier nicht.
 const va=d.vibe_agent||{};
 const vibeText=!va.name?tr('Kein Vibe-Agent definiert. In der Liste einem Agenten die Rolle „vibe“ zuweisen.')
  :(!va.configured?'Vibe-Agent '+va.name+tr(' hat kein Modell konfiguriert. Vorher können keine Projekte ausgeführt werden.')
   :'Vibe-Agent '+va.name+tr(' ist bereit. Standardmodell: ')+va.model+tr('. Ohne weitere Agenten übernimmt er alle Aufgaben.'));
 const status=el('div',{id:'vibe-status','data-vibe-configured':va.configured?'ja':'nein'},
  el('div',{class:'bar'},el('b',{},tr('Vibe-Agent')),el('span',{class:'pill '+(va.configured?'ok':'bad')},va.configured?tr('bereit'):tr('nicht konfiguriert'))),
  el('div',{class:'mut'},vibeText));
 const rows=d.global_agents||[];
 const tb=el('table',{},el('tr',{},...[tr('Agent'),tr('Rolle'),tr('Aufgabe'),tr('Ergebnis'),tr('Subagenten'),tr('Standardmodell'),''].map(h=>el('th',{},h))));
 rows.forEach(a=>{
  const role=el('select',{'data-role':a.name,'aria-label':tr('Rolle von ')+a.name},
   el('option',{value:''},tr('— keine Rolle —')),el('option',{value:'coder'},'coder'),
   el('option',{value:'reviewer'},'reviewer'),el('option',{value:'vibe'},tr('vibe (Standardagent)')),
   el('option',{value:'tester'},'tester'),el('option',{value:'analyst'},'analyst'),
   el('option',{value:'sonstiges'},tr('sonstiges')),el('option',{value:'content-creator'},'content-creator'));
  role.value=a.role||'';
  role.addEventListener('change',async()=>{const r=await api('/api/agent',{action:'role',scope:'global',name:a.name,role:role.value});
   toast(bt(r.message));if(r.ok)agents().catch(showErr);else role.value=a.role||''});
  tb.append(el('tr',{'data-agent':a.name,'data-scope':'global'},
   el('td',{},a.name,a.is_vibe?el('span',{class:'pill ok'},' vibe'):null,
    a.valid?null:el('span',{class:'pill bad',title:tr('Datei ist kein gültiger Agent – im Rohtexteditor bearbeitbar')},tr(' defekt'))),
   el('td',{},role),
   el('td',{'data-aufgabe':a.name},a.description||'—'),
   el('td',{class:'mut','data-ergebnis':a.name},a.result||'—'),
   el('td',{'data-erlaubt':a.name},allowedLabel(a)),
   el('td',{class:'mut','data-modell':a.name},a.model_missing?tr('— nicht gesetzt —'):a.model),
   el('td',{},el('button',{class:'b',type:'button',on:{click:()=>agentForm('global',a.name).catch(showErr)}},tr('Bearbeiten')))));
 });
 if(renderStale(token))return;
 main.replaceChildren(el('div',{class:'card',id:'agents'},
   el('div',{class:'bar'},el('b',{},tr('Agenten')),el('button',{class:'b p',type:'button',on:{click:()=>agentForm(null,null).catch(showErr)}},tr('Neuer Agent'))),
   status,
   rows.length?el('div',{class:'tablewrap'},tb):el('span',{class:'mut'},tr('Keine systemweiten Agenten vorhanden.')),
   el('div',{class:'mut',style:'margin-top:8px'},isPi
    ? tr('Bei Pi ist die Agentendatei nur die Prompt-Quelle: Der Lauf liest den Prompt-Text der Datei, Frontmatter (Beschreibung, Rechte, Modell) bleibt ungenutzt. Die Dateien liegen weiterhin unter ~/.config/opencode/agents und gelten für alle Projekte.')
    : tr('Systemweite Agenten liegen unter ~/.config/opencode/agents und gelten für alle Projekte. Ein Projekt verwendet ausschließlich diese Agenten; nur sein Modell lässt sich in den Projekteinstellungen überschreiben. Aufgabe, Ergebnis und Subagenten-Rechte sind hier direkt sichtbar.'))),
  profilesCard(d,isPi),modelsCard(d,isPi))}
function profilesCard(d,isPi){const P=JSON.parse(JSON.stringify(d.profiles));const names=Object.keys(P.profile);const cur=el('select',{},...names.map(n=>el('option',{value:n},n+(n===P.aktiv?tr(' (aktiv)'):''))));cur.value=P.aktiv;
 const roles=['coder','reviewer'];const body=el('div',{});
 const draw=()=>{const prof=P.profile[cur.value];body.replaceChildren(
   el('table',{},el('tr',{},el('th',{},tr('Rolle')),el('th',{},tr('Agenten in dieser Rolle')),el('th',{},tr('Modell im Profil „')+cur.value+tr('“'))),
    ...roles.map(r=>{const ms=modelSelect(d.models,d.info,prof[r]||'',tr('— nicht ändern —'));ms.addEventListener('change',()=>{prof[r]=ms.value});
      return el('tr',{},el('td',{},r),el('td',{class:'mut'},Object.entries(P.rollen).filter(([a,x])=>x===r).map(([a])=>a).join(', ')||'—'),el('td',{},ms))})))};
 cur.addEventListener('change',draw);draw();
 const roleRows=(d.global_agents||[]).filter(a=>a.role).map(a=>a.name+' → '+a.role);
 const rol=el('div',{class:'mut'},tr('Rollen werden in der Agentenliste gesetzt (Rolle je Agent). ')+(roleRows.length?roleRows.join(' · '):tr('Noch keine Rolle zugewiesen.')));
 return el('div',{class:'card'},el('details',{open:'open'},el('summary',{},tr('Profile – Modelle pro Rolle umschalten (z. B. kostenlos ↔ bezahlt)')),
  el('div',{class:'mut',style:'margin:6px 0'},tr('Ein Profil legt fest, welches Modell die Rollen Coder und Reviewer nutzen. „Anwenden“ schreibt die model:-Zeile der zugeordneten globalen Agenten (mit Sicherung). ')+(isPi?tr('Bezahlte Modelle erscheinen erst, wenn der Anbieter in Pi angemeldet ist (Ergebnis von „pi --list-models“).'):tr('Bezahlte Modelle erscheinen erst, wenn der Anbieter verbunden ist (/connect bzw. opencode auth login).'))),
  el('div',{class:'bar'},cur,el('button',{class:'b',on:{click:async()=>{const r=await api('/api/profiles',{action:'save',data:P});toast(bt(r.message))}}},tr('Profile speichern')),
   el('button',{class:'b p',on:{click:async()=>{await api('/api/profiles',{action:'save',data:P});const r=await api('/api/profiles',{action:'use',profile:cur.value});toast(bt(r.message));if(r.ok)agents().catch(showErr)}}},tr('Speichern und anwenden'))),body,rol))}
function modelsCard(d,isPi){const used={};d.agents.forEach(a=>{(used[a.model]=used[a.model]||[]).push(a.name+(a.scope==='global'?'':'@'+a.scope))});
 const K=d.katalog||{};const known=d.models.length>0;
 const ids=d.models.filter(m=>m.startsWith('opencode/')||d.info[m]);Object.keys(d.info).forEach(i=>{if(!ids.includes(i))ids.push(i)});
 const other={};d.models.filter(m=>!m.startsWith('opencode/')&&!d.info[m]).forEach(m=>{other[m.split('/')[0]]=(other[m.split('/')[0]]||0)+1});
 const tb=el('table',{},el('tr',{},...[tr('Modell'),tr('Anbieter'),tr('Preis'),tr('Tempo'),tr('Aufwand'),tr('Daten'),tr('Bilder'),tr('Coder'),tr('Reviewer'),tr('in Verwendung')].map(h=>el('th',{},h))));
 ids.forEach(id=>{const m=d.info[id]||null;const gone=!!m&&known&&!d.models.includes(id);
  let det;
  if(!m){det=el('tr',{class:'detail','data-model-detail':id},el('td',{colspan:'10'},el('div',{'data-model-unknown':'1'},
    el('b',{},tr('Kein Katalogeintrag')),el('div',{class:'mut'},tr('Für dieses verbundene Modell liegen keine belegten Fakten, Einschätzungen oder Preise vor.')))));det.style.display='none'}
  else{const facts=Object.entries(m.fakten||{}).map(([k,n])=>mAssert(k,n));
   const assessments=Object.entries(m.einschaetzungen||{}).map(([k,n])=>mAssert(k,n));
   const beleg=m.id_beleg||{};
   det=el('tr',{class:'detail','data-model-detail':id},el('td',{colspan:'10'},el('div',{class:'grid3'},
    el('div',{class:'mfacts'},el('b',{},tr('Fakten (Quelle/Datum)')),...(facts.length?facts:[el('div',{class:'mut'},tr('keine Angaben'))])),
    el('div',{class:'mopinion'},el('b',{},tr('Einschätzungen (Quelle/Datum)')),...(assessments.length?assessments:[el('div',{class:'mut'},tr('keine Angaben'))]),mList(tr('Stärken'),m.staerken),mList(tr('Schwächen'),m.schwaechen)),
    el('div',{class:'mproof'},el('b',{},tr('Preis und Beleg')),mPrice(m),
     el('div',{class:'mut'},tr('ID-Beleg: ')+(beleg.quelle||'—')+(beleg.datum?' ('+beleg.datum+')':'')),
     el('div',{class:'mut'},tr('ID-Status: '),tr(m.id_status||'unbekannt')),
     gone?el('div',{class:'bad'},isPi
      ?tr('Nicht in „pi --list-models“ (Pi meldet dieses Modell nicht; Anbieter in Pi abgemeldet oder Modell entfernt).')
      :tr('Nicht in „opencode models“ (Anbieter nicht verbunden oder Modell entfernt).')):null,
     m.id_status==='entfernt'?el('div',{class:'bad'},tr('Als entfernt geführt'),m.entfernt_am?el('span',{},tr(' seit '),m.entfernt_am):null,m.entfernt_quelle?el('span',{},' (',m.entfernt_quelle,')'):null):null))));
   det.style.display='none'}
  const price=(m&&m.preis)||{};
  const removed=!!m&&(gone||m.id_status==='entfernt');
  tb.append(el('tr',{class:'row','data-model-row':id,on:{click:()=>{det.style.display=det.style.display==='none'?'table-row':'none'}}},
   el('td',{},'▸ '+((m&&m.name)||id),removed?el('span',{class:'pill bad'},tr(' nicht mehr gelistet')):null,el('div',{class:'mut'},id)),
   el('td',{class:'mut'},(m&&m.anbieter)||'?'),
   el('td',{class:'mprice-cell','data-price-status':price.status||tr('unbekannt')},price.text||tr('unbekannt')),
   el('td',{},badge(mval(m&&(m.einschaetzungen||{}).tempo))),el('td',{},badge(mval(m&&(m.einschaetzungen||{}).aufwand))),
   el('td',{},badge(mval(m&&(m.fakten||{}).daten))),el('td',{},badge(mval(m&&(m.fakten||{}).bild))),
   el('td',{},badge(mval(m&&(m.einschaetzungen||{}).coder))),el('td',{},badge(mval(m&&(m.einschaetzungen||{}).reviewer))),
   el('td',{class:'mut'},(used[id]||[]).join(', ')||'—')));tb.append(det)});
 const findings=K.findings||[];
 const findingBox=findings.length?el('div',{class:'card err','data-catalog-findings':findings.length},el('b',{},tr('Katalogbefunde (')+findings.length+')'),el('ul',{class:'l'},findings.map(f=>el('li',{},f.text)))):null;
 const legacy=K.legacy?el('div',{class:'bad'},tr('Altkatalog (Schema 1): Die Angaben sind nicht erneut geprüft und nur als Altbestand lesbar.')):null;
 const nei=K.nicht_uebernommen||[];
 const altbestand=nei.length?el('details',{'data-not-adopted':'1'},el('summary',{},tr('Nicht übernommene Altbestände (')+nei.length+')'),
   el('div',{class:'mut'},tr('Diese Modelle standen im Altkatalog, sind aber am Prüftag nicht bestätigt und werden deshalb nicht als Fakten geführt.')),
   el('ul',{class:'l'},nei.map(x=>el('li',{},el('b',{},x.id),' – '+(x.grund||tr('kein Grund')))))):null;
 const sources=(K.quellen||[]).map(q=>q.name+(q.datum?' ('+q.datum+')':''));
 return el('div',{class:'card',id:'models'},el('details',{},el('summary',{},tr('Modelle – Fakten, Einschätzungen und Preise (aufklappen, Zeile anklicken für Details)')),
   el('div',{class:'mut',style:'margin:8px 0'},tr('Stand ')+(d.stand||'?')+tr(' · Katalog ')+(K.version||'?')+'. '+bt(d.hinweis)),
   legacy,findingBox,
   el('div',{class:'mut','data-catalog-sources':'1'},tr('Quellen: ')+(sources.length?sources.join('; '):tr('keine Quellen im Katalog'))),
   tb,
   altbestand,
   Object.keys(other).length?el('div',{class:'mut',style:'margin-top:8px'},tr('Weitere verbundene Anbieter (ohne Katalogeintrag): ')+Object.entries(other).map(([k,v])=>k+' ('+v+tr(' Modelle)')).join(', ')):null))}
async function agentForm(scope,name){const d=AG||await api('/api/agents');const isNew=!name;
 let text='',digest=null,fields={},backups=[];
 if(!isNew){const loaded=await api('/api/agent?scope='+encodeURIComponent(scope)+'&name='+encodeURIComponent(name));text=loaded.text;digest=loaded.digest;fields=loaded.fields||{};backups=loaded.backups||[]}
 const structured=!fields.invalid;
 // AP03: In der allgemeinen Verwaltung werden ausschließlich systemweite
 // Agenten angelegt und bearbeitet. Projekte überschreiben nur das Modell.
 const row=(d.global_agents||[]).find(a=>a.name===name)||{};
 const nm=el('input',{'aria-label':tr('Name'),placeholder:'name (a-z, 0-9, -, _)'});if(!isNew){nm.value=name;nm.setAttribute('disabled','disabled')}
 const sc=el('select',{'aria-label':tr('Geltung')},el('option',{value:'global'},tr('global (alle Projekte)')));sc.value='global';sc.setAttribute('disabled','disabled');
 const ds=el('input',{'aria-label':tr('Beschreibung'),placeholder:tr('Wofür ist der Agent da? (Pflicht)'),value:fields.description||''});
 const md=el('select',{'aria-label':tr('Modus')},el('option',{value:''},tr('— nicht gesetzt —')),el('option',{value:'subagent'},tr('subagent (wird von anderen aufgerufen)')),el('option',{value:'primary'},tr('primary (direkt startbar)')),el('option',{value:'all'},'all'));
 md.value=fields.mode||(isNew?'subagent':'');
 const mo=modelSelect(d.models,d.info,fields.model||'',tr('— Standardmodell —'));mo.setAttribute('aria-label',tr('Modell'));
 // AP03: Rolle, Ergebnis und Subagenten-Rechte. Die Rolle wird in
 // profiles.json geführt, das Ergebnis getrennt von der Agentendatei.
 const ro=el('select',{'aria-label':tr('Rolle')},el('option',{value:''},tr('— keine Rolle —')),
  el('option',{value:'coder'},'coder'),el('option',{value:'reviewer'},'reviewer'),
  el('option',{value:'vibe'},tr('vibe (Standardagent)')));
 ro.value=row.role||'';
 const rs=el('input',{'aria-label':tr('Ergebnis'),placeholder:tr('Was liefert der Agent?'),value:row.result||''});
 const tm=el('select',{'aria-label':tr('Subagenten-Rechte')},el('option',{value:'keine'},tr('keine')),
  el('option',{value:'ausgewählt'},tr('ausgewählt')),el('option',{value:'alle'},tr('alle')));
 tm.value=row.task_mode==='all'?'alle':(row.task_mode==='custom'?'ausgewählt':'keine');
 const allowed=new Set(row.allowed_agents||[]);
 // F32: Den eigenen Namen separat führen; bei isNew gibt es ihn noch nicht.
 if(!isNew)allowed.delete(name);
 let selfOn=(row.allowed_agents||[]).includes(name);
 const otherAgents=(d.global_agents||[]).filter(a=>a.name!==name&&(a.mode==='subagent'||a.mode==='all')).map(a=>a.name);
 const subBox=el('div',{'data-subagents':'1'});
 const drawSubs=()=>{subBox.replaceChildren();
  if(tm.value!=='ausgewählt')return;
  subBox.append(el('div',{class:'mut'},tr('Erlaubte Subagenten (nur systemweite Agenten):')));
  otherAgents.forEach(a=>{const cb=el('input',{type:'checkbox','data-subagent':a,'aria-label':'Subagent '+a});
   cb.checked=allowed.has(a);
   cb.addEventListener('change',()=>{if(cb.checked)allowed.add(a);else allowed.delete(a)});
   subBox.append(el('label',{style:'display:block'},cb,' ',a))});
  // F32: Vibe-Rolle hat Vorrang vor dem Modus; sonst die Opt-in-Checkbox.
  if(ro.value==='vibe'){
   subBox.append(el('div',{class:'mut'},tr('Der Vibe-Agent ruft keine Subagenten seines eigenen Typs auf.')));
  }else if(md.value==='primary'){
   subBox.append(el('div',{class:'mut'},tr('Subagenten des eigenen Typs erfordern den Modus subagent oder all.')));
  }else{
   const cb=el('input',{type:'checkbox'});
   cb.checked=selfOn;
   cb.addEventListener('change',()=>{selfOn=cb.checked});
   subBox.append(el('label',{style:'display:block'},cb,tr(' Subagenten des eigenen Typs erlauben (Parallelisierung)')),
    el('div',{class:'mut'},tr('Kein Standard: nur aktivieren, wenn dieser Agent Arbeit an Agenten desselben Typs parallelisieren soll.')));
  }};
 tm.addEventListener('change',drawSubs);md.addEventListener('change',drawSubs);ro.addEventListener('change',drawSubs);drawSubs();
 const permsFor=()=>d.perms;
 const pm=el('select',{'aria-label':tr('Rechte')});
 const setPerms=()=>{const keep=pm.value;const list=Object.entries(permsFor()).map(([k,v])=>el('option',{value:k},v));
  if(!isNew)list.unshift(el('option',{value:''},fields.permission_custom?tr('individuell – unverändert lassen'):tr('— nicht gesetzt —')));
  pm.replaceChildren(...list);
  pm.value=keep&&permsFor()[keep]?keep:(isNew?'lesen':(fields.permission&&permsFor()[fields.permission]?fields.permission:''))};
 setPerms();
 const tp=el('input',{'aria-label':tr('Temperatur'),placeholder:tr('z. B. 0.1'),value:isNew?'0.1':(fields.temperature||'')});
 const st=el('input',{'aria-label':tr('Max. Schritte'),placeholder:tr('z. B. 60'),value:isNew?'':(fields.steps||'')});
 const pr=el('textarea',{'aria-label':tr('Prompt'),rows:5,placeholder:tr('System-Prompt: Rolle, Regeln, Ausgabeformat'),value:isNew?'':(fields.prompt||'')});
 const raw=el('textarea',{class:'raw','aria-label':tr('Datei (Frontmatter + Prompt)')});raw.value=text;
 // F17: Ausgangsstand der strukturierten Felder. Beim Speichern werden nur
 // geänderte Felder übernommen; freie Rohtextänderungen an anderer Stelle
 // bleiben erhalten und eine geänderte Modellauswahl geht nicht verloren.
 const formValues=()=>({description:ds.value,mode:md.value,model:mo.value,temperature:tp.value,steps:st.value,permission:pm.value,prompt:pr.value});
 let baseline=formValues();
 const hint=el('div',{class:'mut'});
 const updHint=()=>{const dirs=sc.value==='global'?null:(d.write_dirs[sc.value]||[]);const err=sc.value==='global'?null:(d.write_dirs_errors||{})[sc.value];
  hint.textContent=err?tr('Schreibrechte nicht lesbar: ')+err:(sc.value==='global'?tr('Global: volle Schreibrechte ohne Verzeichnisgrenze.'):tr('Schreibrechte (edit, voll) nur in: ')+(dirs&&dirs.length?dirs.join(', '):tr('keine Verzeichnisse – Schreiben gesperrt'))+tr('. Shell (bash) bleibt erlaubt.'))};
 updHint();
 const unknown=el('div',{class:'mut',id:'agent-unknown'},
  fields.invalid?tr('Strukturierte Bearbeitung nicht möglich: ')+fields.invalid:
  (fields.unknown&&fields.unknown.length?tr('Unbekannte Felder bleiben beim Speichern erhalten: ')+fields.unknown.join(', '):tr('Keine unbekannten Frontmatter-Felder.')));
 const gen=async()=>{const r=await api('/api/agent_template',{description:ds.value,mode:md.value,model:mo.value,temperature:tp.value,steps:st.value,perm:pm.value||'lesen',prompt:pr.value,scope:sc.value});if(r.ok)raw.value=r.message;else toast(bt(r.message))};
 const apply=async()=>{if(!structured){toast(tr('Strukturierte Bearbeitung nicht möglich: ')+fields.invalid);return}
  const r=await api('/api/agent',{action:'render',scope:sc.value,name:name,text:raw.value,values:{description:ds.value,mode:md.value,model:mo.value,temperature:tp.value,steps:st.value,permission:pm.value,prompt:pr.value}});
  toast(bt(r.message));if(r.ok)raw.value=r.text};
 // AP03: Vibe unterstützt aktiv bei der Formulierung des Prompts. Das Gerüst
 // stellt Aufgabe und Ergebnis in den Mittelpunkt und kapselt die Aufgabe ab.
 const scaffold=async()=>{const r=await api('/api/agent',{action:'scaffold',aufgabe:ds.value,ergebnis:rs.value});
  toast(bt(r.message));if(r.ok)pr.value=r.message};
 sc.addEventListener('change',()=>{setPerms();updHint();if(isNew)gen().catch(showErr)});
 if(isNew)setTimeout(()=>gen().catch(showErr),0);
 const kopf=isNew?el('div',{},el('div',{class:'grid'},el('div',{},el('label',{},tr('Name')),nm),el('div',{},el('label',{},tr('Geltung')),sc))):
  el('div',{},el('div',{class:'bar'},el('b',{},name),el('span',{class:'pill'},scope==='global'?'global':tr('Projekt: ')+scope),
   el('span',{class:'mut'},(d.agents.find(a=>a.name===name&&a.scope===scope)||{}).priority||'')));
 const felder=el('div',{id:'agent-fields'},
  el('label',{},tr('Beschreibung')),ds,
  el('div',{class:'grid3'},el('div',{},el('label',{},tr('Modus')),md),el('div',{},el('label',{},tr('Modell')),mo),el('div',{},el('label',{},tr('Rechte')),pm)),
  hint,
  el('div',{class:'grid'},el('div',{},el('label',{},tr('Temperatur')),tp),el('div',{},el('label',{},tr('Max. Schritte')),st)),
  el('div',{class:'grid'},el('div',{},el('label',{},tr('Rolle')),ro),el('div',{},el('label',{},tr('Ergebnis')),rs)),
  el('label',{},tr('Subagenten-Rechte')),tm,subBox,
  el('label',{},tr('Prompt')),pr,unknown,
  el('div',{class:'bar'},isNew?el('button',{class:'b',type:'button',on:{click:()=>gen()}},tr('Datei aus Eingaben erzeugen')):
   el('button',{class:'b',type:'button',on:{click:()=>apply()}},tr('In Rohtext übernehmen')),
   el('button',{class:'b',type:'button',on:{click:()=>scaffold()}},tr('Prompt-Gerüst')),
   el('span',{class:'mut'},tr('Das Ergebnis unten kann vor dem Speichern frei bearbeitet werden.'))));
 const save=async()=>{const n=isNew?nm.value:name,s='global';
  if(!n){toast(tr('Name fehlt'));return}
  // Ein laufendes Speichern sperrt den Knopf, damit ein zweiter Klick nicht
  // mit veralteter Prüfsumme geschrieben wird.
  saveBtn.disabled=true;
  try{
   const payload={action:'save',scope:s,name:n,text:raw.value,create:isNew,expected:digest};
   if(structured){const current=formValues(),changed={};for(const k in current)if(current[k]!==baseline[k])changed[k]=current[k];
    if(Object.keys(changed).length)payload.values=changed}
   const own=isNew?nm.value.trim():name;
   const allowedNow=[...allowed].sort();
   if(own){if(selfOn){if(!allowedNow.includes(own))allowedNow.push(own)}
    else{const i=allowedNow.indexOf(own);if(i>=0)allowedNow.splice(i,1)}}
   allowedNow.sort();
   const allowedBefore=[...(row.allowed_agents||[])].sort();
   const modeNow=tm.value==='alle'?'all':(tm.value==='ausgewählt'?'custom':'none');
   const taskChanged=isNew||modeNow!==(row.task_mode||'none')||(modeNow==='custom'&&allowedNow.join(',')!==allowedBefore.join(','));
   if(isNew||ro.value!==(row.role||''))payload.role=ro.value;
   if(isNew||rs.value!==(row.result||''))payload.result=rs.value;
   if(taskChanged){if(modeNow==='all')payload.task_all=true;else payload.task_allowed=modeNow==='custom'?allowedNow:[]}
   const r=await api('/api/agent',payload);toast(bt(r.message));
   if(r.ok){baseline=formValues();row.role=ro.value;row.result=rs.value;row.task_mode=modeNow;row.allowed_agents=allowedNow;
    if(isNew)agents().catch(showErr);else{digest=r.digest;raw.value=r.text}}
  }finally{saveBtn.disabled=false}};
 const saveBtn=el('button',{class:'b p',type:'button',on:{click:save}},tr('Speichern'));
 const delAgent=isNew?null:el('button',{class:'b d',type:'button',on:{click:()=>askInline(delAgent,'Agent „'+name+tr('“ löschen? Eine Sicherung bleibt in agent-backups.'),tr('Ja, löschen'),async()=>{const r=await api('/api/agent',{action:'delete',scope,name});toast(bt(r.message));if(r.ok)agents().catch(showErr)})}},tr('Löschen'));
 const backupBox=el('div',{id:'agent-backups'},el('span',{class:'mut'},tr('Noch keine Sicherung.')));
 const drawBackups=()=>{backupBox.replaceChildren(...(backups.length?backups.map(b=>{const btn=el('button',{class:'b',type:'button',on:{click:()=>askInline(btn,tr('Sicherung „')+b+tr('“ wiederherstellen? Der aktuelle Stand wird vorher gesichert.'),tr('Ja, wiederherstellen'),async()=>{const r=await api('/api/agent',{action:'restore',scope,name,backup:b});toast(bt(r.message));if(r.ok)agentForm(scope,name).catch(showErr)})}},tr('Wiederherstellen'));
  return el('div',{class:'bar'},el('span',{class:'mut'},b),btn)}):[el('span',{class:'mut'},tr('Noch keine Sicherung vorhanden.'))]))};
 const backupBtn=isNew?null:el('button',{class:'b',type:'button',on:{click:async()=>{const loaded=await api('/api/agent?scope='+encodeURIComponent(scope)+'&name='+encodeURIComponent(name));backups=loaded.backups||[];drawBackups();backupBox.hidden=false;toast(backups.length?backups.length+tr(' Sicherung(en).'):tr('Noch keine Sicherung vorhanden.'))}}},tr('Sicherungen anzeigen'));
 main.replaceChildren(el('div',{class:'bar'},el('button',{class:'b',type:'button',on:{click:()=>agents().catch(showErr)}},tr('← zurück')),el('h2',{style:'margin:0'},isNew?tr('Neuer Agent'):tr('Agent bearbeiten'))),
  el('div',{class:'card'},kopf,felder,el('label',{},tr('Datei (Frontmatter + Prompt)')),raw,
   el('div',{class:'bar'},saveBtn,
    isNew?null:backupBtn,delAgent)),
  isNew?null:el('div',{class:'card'},el('b',{},tr('Sicherungen')),el('div',{class:'mut'},tr('Vor jedem Speichern wird der bisherige Stand gesichert. Die Wiederherstellung sichert zuerst den aktuellen Stand.')),backupBox))}

/* ES-module bridge: publish the top-level names for the classic-style
   cross-file globals used by the other app modules. */
export { PRICE_SOURCE, COSTS_POLL_MS, COSTS_HEAD, PACKAGE_HEAD, i18nLocale, fmtN, fmtEUR, pricePill, tokenCells, costsNote, costsStamp, costsRefreshError, projectRow, projectSignature, fillProjectTotal, packageNodes, packageSignature, fillPackageTotal, costs, costDetail, mval, msrc, mart, mAssert, mList, mPrice, modelLabel, modelSelect, allowedLabel, agents, profilesCard, modelsCard, agentForm };
Object.assign(window, { PRICE_SOURCE, COSTS_POLL_MS, COSTS_HEAD, PACKAGE_HEAD, i18nLocale, fmtN, fmtEUR, pricePill, tokenCells, costsNote, costsStamp, costsRefreshError, projectRow, projectSignature, fillProjectTotal, packageNodes, packageSignature, fillPackageTotal, costs, costDetail, mval, msrc, mart, mAssert, mList, mPrice, modelLabel, modelSelect, allowedLabel, agents, profilesCard, modelsCard, agentForm });
