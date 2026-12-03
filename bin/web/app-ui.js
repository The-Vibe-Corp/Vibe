/* App UI — toasts, questions, cards, forms and the settings surface. */

const toastBox=el('div',{id:'toasts',class:'toasts',role:'status','aria-live':'polite','aria-atomic':'false'});
function toast(m){const t=el('div',{class:'toast'},el('span',{class:'toasttext'},String(m)),el('button',{class:'b x',type:'button','aria-label':tr('Meldung schließen'),title:tr('Meldung schließen'),on:{click:()=>t.remove()}},'×'));
 toastBox.prepend(t);while(toastBox.children.length>4)toastBox.lastElementChild.remove();setTimeout(()=>t.remove(),8000)}
/* Rückfragen (F16): Der Agent stellt eine Frage, das Dashboard zeigt sie mit
   den angebotenen Möglichkeiten und schreibt die Antwort zurück. */
const qbox=document.getElementById('questions'),qBaseTitle=document.title;qbox.setAttribute('aria-label',tr('Rückfragen'));
window.qSeen = new Set();
window.qSig = null;
function questionCard(q){
 const send=body=>answerQuestion(q.id,body);
 const opts=(q.options||[]).map((text,i)=>el('button',{class:'b'+(i===0?' p':''),type:'button','data-option':String(i),on:{click:()=>send({option:i})}},text));
 let free=null;
 if(q.free_text!==false){
  const inp=el('input',{type:'text','aria-label':tr('Eigene Antwort zu ')+q.id,placeholder:tr('Eigene Antwort …'),maxlength:'4000'});
  const go=()=>{const text=inp.value.trim();if(!text){inp.focus();return}send({text})};
  inp.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();go()}});
  free=el('div',{class:'qfree'},inp,el('button',{class:'b p',type:'button',on:{click:go}},tr('Antwort senden')));
 }
 const auto=q.project?el('button',{class:'b',type:'button',title:tr('Der Agent entscheidet ohne Antwort selbst; weitere Rückfragen sind im autonomen Modus nicht möglich'),on:{click:()=>setAutonomous(q.project)}},tr('Autonom entscheiden')):null;
 return el('section',{class:'qcard','data-question':q.id,'data-id':q.id},el('div',{class:'qhead'},el('span',{class:'pill warn'},tr('Rückfrage')),q.project?el('span',{class:'mut'},q.project):null,q.agent?el('span',{class:'mut'},tr('Agent: ')+q.agent):null),el('p',{class:'qtext'},q.text),opts.length?el('div',{class:'qopts'},...opts):null,free,auto?el('div',{class:'qopts'},auto):null);
}
function showQuestions(list){
 const fresh=list.filter(q=>!qSeen.has(q.id));qSeen=new Set(list.map(q=>q.id));
 const sig=JSON.stringify(list.map(q=>[q.id,q.project,q.agent,q.text,q.options,q.free_text]));
 if(sig!==qSig){qSig=sig;qbox.replaceChildren(...list.map(questionCard));qbox.hidden=!list.length}
 document.title=list.length?'('+list.length+') '+qBaseTitle:qBaseTitle;
 if(fresh.length)toast(tr('Neue Rückfrage')+(fresh[0].project?' ('+fresh[0].project+')':'')+': '+fresh[0].text);
}
async function answerQuestion(id,body){
 try{const r=await api('/api/questions',Object.assign({action:'answer',id},body));
  if(r.ok){toast(bt(r.message));showQuestions(r.questions||[])}else toast(bt(r.message)||tr('Antwort abgelehnt'))}catch(e){toast(tr('Antwort nicht gesendet: ')+String(e&&e.message||e))}
}
async function setAutonomous(name){
 try{const r=await api('/api/autonomous',{name,action:'on'});toast(bt(r.message));
  if(r.ok)showQuestions((await api('/api/questions')).questions||[])}catch(e){toast(tr('Autonomer Modus nicht geändert: ')+String(e&&e.message||e))}
}
async function pollQuestions(){try{showQuestions((await api('/api/questions')).questions||[])}catch(e){}}
function askInline(btn,q,okLabel,run){if(!btn.isConnected)return;
 const bar=btn.parentNode;if(bar&&bar.querySelector('.confirm'))return;
 const back=()=>{group.remove();btn.hidden=false;if(btn.isConnected)btn.focus()};
 const yes=el('button',{class:'b '+(btn.classList.contains('d')?'d':'p'),type:'button',on:{click:async()=>{yes.disabled=true;no.disabled=true;try{await run()}catch(e){showErr(e)}finally{back()}}}},okLabel);
 const no=el('button',{class:'b',type:'button',on:{click:back}},tr('Abbrechen'));
 const group=el('span',{class:'confirm',role:'group','aria-label':q},el('span',{class:'mut'},q),yes,no);
 group.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();back()}});
 btn.hidden=true;btn.after(group);yes.focus()}
function setLogFull(on){if(!LOG)return;LOG.card.classList.toggle('full',on);document.body.classList.toggle('logfull',on);LOG.button.textContent=on?tr('Verkleinern'):tr('Vergrößern');if(on)LOG.pre.style.height='auto';else LOG.fit()}
function exitLogFull(){if(LOG&&LOG.card.classList.contains('full'))setLogFull(false)}
const GOOD=['sehr schnell','schnell','gering','geeignet','gut','ja'],MID=['mittel','bedingt','unklar'],BAD=['langsam','hoch','eingeschränkt','nicht empfohlen','nein'];
function badge(v){const raw=String(v||'?');return el('span',{class:'pill '+(GOOD.includes(raw)?'ok':MID.includes(raw)?'warn':BAD.includes(raw)?'bad':'mut')},tr(raw))}
/* AP7: Einstellungs-Tab neu gegliedert. Wichtiges (Agenten) steht offen oben,
   optionale Bereiche sind als sichtbare Aufklapunkte eingeklappt. Die
   Abschnittsleiste zeigt den Zustand je Bereich und springt bei Klick dorthin,
   sodass der Standardzustand ohne Scrollen bedienbar bleibt. */
function settingsSection(id,title,open,body){
 return el('details',{class:'card seccard',id,...(open?{open:'open'}:{})},
  el('summary',{},el('span',{},title)),el('div',{class:'secbody'},body))}
function sandboxStatus(s){
 const active=!!(s&&s.enabled),missing=(s&&s.missing_tools)||[];
 const state=!active?tr('aus'):(s.error?tr('Fehler'):(!s.bwrap?tr('bubblewrap fehlt'):(missing.length?tr('Werkzeuge fehlen'):tr('bereit'))));
 const tone=!active?'mut':(s.error||!s.bwrap||missing.length?'bad':'ok');
 return {state,tone}}
/* AP21 v2: Die Sprache ist eine GLOBALE Einstellung (ui.json), keine
   Projekt-Einstellung. Der Umschalter steht deshalb auf der eigenen
   Navigationsseite 'Settings' (letzter Nav-Tab) und nicht mehr im Projekt-
   Einstellungs-Tab. Der aria-label bleibt bewusst sprachunabhängig 'Language',
   damit der Selektor stabil bleibt. */
async function settings(){
 RENDER_TOKEN++;const token=RENDER_TOKEN;
 let data;
 try{data=await api('/api/language')}catch(e){data={language:'en',languages:['en','de']}}
 const apiObj=window.VIBE_I18N||window.I18N;
 const currentLang=()=>apiObj&&typeof apiObj.current==='function'?apiObj.current():(data.language||'en');
 const select=el('select',{'aria-label':'Language',on:{change:e=>{
   const next=e.target.value,previous=currentLang();
   if(next===previous)return;
   /* Optimistisch sofort lokal umstellen (I18N.set feuert vibe:langchange),
      dann serverseitig persistieren. Bei einem Fehler wird die vorherige
      Sprache wiederhergestellt und ein sichtbarer Toast angezeigt. */
   if(apiObj&&typeof apiObj.set==='function')apiObj.set(next);
   select.disabled=true;
   api('/api/language',{language:next}).then(r=>{
    if(!r.ok)throw new Error(errText(r,500));
    toast(bt(r.message||tr('Sprache gespeichert')));
    settings();
   }).catch(err=>{
    if(apiObj&&typeof apiObj.set==='function')apiObj.set(previous);
    select.value=previous;
    toast(tr('Sprache konnte nicht gespeichert werden: ')+String(err&&err.message||err));
   }).finally(()=>{select.disabled=false});
  }}});
 const names={en:'English',de:'Deutsch'};
 const codes=(apiObj&&typeof apiObj.available==='function'&&apiObj.available())||data.languages||['en','de'];
 codes.forEach(code=>select.append(el('option',{value:code},names[code]||code)));
 select.value=data.language||currentLang();
 if(renderStale(token))return;
 main.replaceChildren(el('div',{class:'card',id:'settings-language'},
   el('b',{},tr('Language')),
   el('div',{class:'mut'},tr('ui.language.hint')),select))}
function settingsPanel(d,name,isPi){
 const g=d.github||{enabled:false};
 const sandbox=sandboxStatus(d.sandbox);
 const zustand={agenten:'…',
  rechte:d.write_dirs_error?'Fehler':(d.write_dirs_custom?{count:d.write_dirs.length}:'Standardliste'),
  sandbox:sandbox.state,github:g.enabled?tr('aktiv'):tr('aus')};
 const chipText=key=>{const v=zustand[key];
  return (key==='rechte'&&v&&typeof v==='object')?tr('{{count}} Verzeichnisse',v):tr(v)};
 const tone=key=>{
  if(key==='agenten')return 'mut';
  if(key==='rechte')return zustand.rechte==='Fehler'?'bad':'mut';
  if(key==='sandbox')return sandbox.tone;
  return g.enabled?'ok':'mut'};
 /* F29: Die Priorisierung ist in der Maske „Arbeit" zu Hause (Karte
    „Offene Arbeitspakete") und hat keinen Abschnitt mehr in Einstellungen. */
 const chips={},sections={};
 for(const[key,label] of [['agenten',tr('Agenten')],['rechte',tr('Schreibrechte')],['sandbox','Sandbox'],['github','Git & GitHub']]){
  chips[key]=el('button',{class:'b settingschip',type:'button','data-goto':key,
   on:{click:()=>to(key)},
   title:tr('Öffnet den Abschnitt „')+label+tr('“')},el('span',{},label),
   el('span',{class:'pill '+tone(key)},chipText(key)))}
 const to=key=>{const sec=sections[key];if(!sec)return;
  if(sec.tagName==='DETAILS')sec.open=true;sec.scrollIntoView({block:'start'})}
 const agentPill=chips.agenten.querySelector('.pill');
 const agentsSec=projectAgentsCard(name,(text,t)=>{agentPill.textContent=text;
  if(t)agentPill.className='pill '+t});
 const rechteSec=settingsSection('settings-rechte',tr('Schreibrechte (Agenten)'),false,rightsBody(d,name));
 const sandboxSec=settingsSection('sandbox',tr('Sandbox (optional)'),false,sandboxBody(d,name,isPi));
 const githubSec=settingsSection('github',tr('Git & GitHub (optional)'),false,githubBody(d,name));
 sections.agenten=agentsSec;sections.rechte=rechteSec;sections.sandbox=sandboxSec;sections.github=githubSec;
 return el('div',{class:'settingsstack'},
  el('div',{class:'settings-nav','aria-label':tr('Einstellungsbereiche')},...Object.values(chips)),
  agentsSec,rechteSec,sandboxSec,githubSec)}
function projectAgentsCard(name,onPill){
 const body=el('div',{},el('span',{class:'mut'},tr('Lade Agenten …')));
 let showUnconfigured=false;
 const rowFor=(data,a)=>{
  const cb=el('input',{type:'checkbox','data-configure':a.name,'aria-label':'Agent '+a.name+tr(' konfigurieren')});
  cb.checked=!!a.configured;
  if(a.is_vibe){cb.checked=true;cb.disabled=true}
  cb.addEventListener('change',async()=>{const r=await api('/api/project-agents',{name,agent:a.name,selected:cb.checked});
   toast(bt(r.message));if(r.ok)load().catch(showErr);else cb.checked=!!a.configured});
  const mo=modelSelect(data.models,data.info,a.override,tr('— Standard aus Agentendatei —'));
  mo.setAttribute('data-model-override',a.name);mo.setAttribute('aria-label',tr('Modell für ')+a.name);
  mo.addEventListener('change',async()=>{const r=await api('/api/project-agents',{name,agent:a.name,model:mo.value});
   toast(bt(r.message));if(r.ok)load().catch(showErr)});
  return el('tr',{'data-project-agent':a.name,'data-configured':a.configured?'ja':'nein','data-opencode':a.opencode?'ja':'nein'},
   el('td',{},cb),
   el('td',{},a.name,a.is_vibe?el('span',{class:'pill ok'},' vibe'):null,a.opencode?el('span',{class:'pill','data-opencode':''},' ',tr('OpenCode')):null),
   el('td',{'data-aufgabe':a.name},a.description||'—'),
   el('td',{class:'mut','data-ergebnis':a.name},a.result||'—'),
   el('td',{'data-erlaubt':a.name},allowedLabel(a)),
   el('td',{class:'mut','data-wirksam':a.name},a.effective_model||a.model||'—'),
   el('td',{},mo))};
 const rowsCard=(data)=>{
  const visible=data.agents.filter(a=>showUnconfigured||a.configured||a.is_vibe).map(a=>rowFor(data,a));
  const hidden=data.agents.filter(a=>!a.configured&&!a.is_vibe).length;
  const toggle=el('input',{type:'checkbox','data-toggle':'unconfigured','aria-label':tr('Nicht konfigurierte Agenten anzeigen')});
  toggle.checked=showUnconfigured;
  toggle.addEventListener('change',()=>{showUnconfigured=toggle.checked;rowsCard(data)});
  const parts=[
   el('div',{class:'mut'},tr('Projekte verwenden ausschließlich systemweite Agenten. Standardmäßig ist nur der Vibe-Agent konfiguriert; weitere Agenten lassen sich einblenden und auswählen. Das Modell gilt nur für dieses Projekt und ändert die Agentendatei nicht.')),
   el('div',{class:'mut'},tr('OpenCode-Agenten (general, explore) sind eingebaute Subagenten ohne eigene Datei. Abwählen sperrt ihr Aufrufen durch andere Agenten in Läufen dieses Projekts; ihr Modell lässt sich hier je Projekt überschreiben.')),
   el('label',{style:'margin:6px 0'},toggle,tr(' Nicht konfigurierte Agenten anzeigen (')+hidden+')'),
   el('div',{class:'tablewrap'},el('table',{},el('tr',{},...[tr('Aktiv'),tr('Agent'),tr('Aufgabe'),tr('Ergebnis'),tr('Subagenten'),tr('Wirksames Modell'),tr('Modell für dieses Projekt')].map(h=>el('th',{},h))),...visible))];
  if(!visible.length)parts.push(el('span',{class:'mut'},tr('Keine Agenten sichtbar.')));
  if(data.error)parts.push(el('div',{class:'bad'},data.error));
  body.replaceChildren(...parts)};
 const load=async()=>{const data=await api('/api/project-agents?name='+encodeURIComponent(name));rowsCard(data);
  if(onPill)onPill(String(data.agents.filter(a=>a.configured||a.is_vibe).length)+tr(' aktiv'))};
 load().catch(e=>{body.replaceChildren(el('div',{class:'bad'},tr('Agentenauswahl nicht verfügbar: ')+String(e&&e.message||e)));
  if(onPill)onPill(tr('Fehler'),'bad')});
 return el('section',{class:'card',id:'project-agents'},el('b',{},tr('Agenten in diesem Projekt')),body)}
function guideCard(name){
 const body=el('div',{},el('span',{class:'mut'},tr('Lade Projektassistent …')));
 const load=async()=>{const g=await api('/api/guide?name='+encodeURIComponent(name));body.replaceChildren(...drawGuide(g,name))};
 load().catch(e=>body.replaceChildren(el('div',{class:'bad'},tr('Projektassistent nicht verfügbar: ')+String(e&&e.message||e))));
 return el('div',{class:'card',id:'guide'},body)}
function drawGuide(g,name){
 const out=[],ask={};
 const tone=s=>s==='gefüllt'?'ok':(s==='offen'?'warn':'mut');
 const status=g.complete?el('span',{class:'pill ok'},tr('vollständig')):el('span',{class:'pill warn'},g.filled+'/'+g.total+tr(' Pflichtschritte'));
 out.push(el('div',{class:'bar'},el('b',{},tr('Projektassistent')),el('span',{class:'mut'},tr('Fachliche Grundlagen')),status));
 out.push(el('div',{class:'mut'},tr('Der Assistent schreibt SPEC.md und legt fehlende Grundlagen an. Vorhandene Dateien und gefüllte Abschnitte bleiben unverändert, außer du änderst sie hier ausdrücklich.')));
 out.push(el('div',{class:'mut'},tr('Dateien: ')+g.files.map(f=>(f.exists?'✓ ':'✗ ')+f.path).join(' · ')));
 if(g.missing_files.length)out.push(el('div',{class:'warn'},tr('Fehlende Pflichtdateien: ')+g.missing_files.join(', ')));
 g.steps.forEach(s=>{const ta=el('textarea',{rows:4,value:s.value||''});ask[s.id]=ta;
  const note=el('input',{placeholder:tr('Hinweis für den Agenten (optional)'),'aria-label':tr('Hinweis für ')+gt(s.title)});
  const block=el('div',{class:'gstep','data-step':s.id},
   el('div',{class:'bar'},el('b',{},gt(s.title)),el('span',{class:'pill '+tone(s.status)},gt(s.status)),el('span',{class:'mut'},s.required?tr('Pflicht'):'optional')),
   el('label',{},gt(s.question)),ta,el('div',{class:'mut'},gt(s.help)),
   el('div',{class:'bar'},el('button',{class:'b',on:{click:async()=>{const r=await api('/api/guide',{name,action:'agent',step:s.id,note:note.value});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Mit Agent entwerfen')),note));
  if(s.draft)block.append(el('div',{class:'mut'},el('b',{},tr('Entwurf des Agenten')),el('pre',{},g.drafts[s.id]||''),
   el('div',{class:'bar'},el('button',{class:'b p',on:{click:async()=>{const r=await api('/api/guide',{name,action:'draft_apply',step:s.id});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Entwurf übernehmen')),
    el('button',{class:'b',on:{click:async()=>{const r=await api('/api/guide',{name,action:'draft_discard',step:s.id});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Entwurf verwerfen')))));
  out.push(block)});
 if(g.agent&&(g.agent.running||g.agent.log))out.push(el('div',{class:'card'},el('div',{class:'bar'},el('b',{},tr('Agentenauftrag')),el('span',{class:'pill '+(g.agent.running?'run':'mut')},g.agent.running?tr('läuft'):tr('beendet'))),
  el('div',{class:'mut'},tr('Sitzung ')+g.agent.session+tr(' · Agent ')+(g.agent.agent||'?')+(g.agent.log?tr(' · Log ')+g.agent.log:'')),
  el('pre',{},(g.agent.log_tail||[]).join('\n')||tr('(noch keine Ausgabe)'))));
 out.push(el('div',{class:'bar'},el('button',{class:'b p',on:{click:async()=>{
   const answers={},replace=[];
   g.steps.forEach(s=>{const v=(ask[s.id].value||'').trim();if(!v)return;answers[s.id]=v;if(s.value&&v!==s.value.trim())replace.push(s.id)});
   if(!Object.keys(answers).length){toast(tr('Noch keine Antworten eingetragen.'));return}
   const r=await api('/api/guide',{name,action:'save',answers,replace});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Antworten speichern und Dateien anlegen'))));
 out.push(agentsFileCard(name));
 return out}
/* F31: AGENTS.md ansehen und in den freien Teilen bearbeiten. Ein noch
   vorhandener Legacy-Block wird schreibgeschützt dargestellt und bleibt
   beim Speichern byte-identisch; die Karte lädt nach dem Speichern bzw.
   Anlegen ihren Inhalt neu. */
function agentsFileCard(name){
 const body=el('div',{},el('span',{class:'mut'},tr('Lade AGENTS.md …')));
 const load=async()=>{const v=await api('/api/agents_file?name='+encodeURIComponent(name));body.replaceChildren(...drawAgentsFile(v,name,load))};
 load().catch(e=>body.replaceChildren(el('div',{class:'bad'},tr('AGENTS.md nicht verfügbar: ')+String(e&&e.message||e))));
 return el('div',{class:'card'},body)}
function drawAgentsFile(v,name,reload){
 const before=el('textarea',{rows:5,'aria-label':tr('AGENTS.md: freier Teil vor dem verwalteten Block'),placeholder:tr('Freier Text vor dem verwalteten Block')});
 before.value=v.before||'';
 const after=el('textarea',{rows:5,'aria-label':tr('AGENTS.md: freier Teil nach dem verwalteten Block'),placeholder:tr('Freier Text nach dem verwalteten Block')});
 after.value=v.after||'';
 const save=el('button',{class:'b p',type:'button',on:{click:async()=>{
  try{const r=await api('/api/agents_file',{name,action:'save',before:before.value,after:after.value,digest:v.digest});toast(bt(r.message));if(r.ok)await reload()}
  catch(e){toast(tr('AGENTS.md nicht gespeichert: ')+String(e&&e.message||e))}}}},tr('Speichern'));
 const create=el('button',{class:'b',type:'button',on:{click:async()=>{
  try{const r=await api('/api/agents_file',{name,action:'create'});toast(bt(r.message));if(r.ok)await reload()}
  catch(e){toast(tr('AGENTS.md nicht angelegt: ')+String(e&&e.message||e))}}}},tr('Aus Vorlage anlegen'));
 const out=[el('b',{},tr('AGENTS.md — Regeln für Agenten')),
   el('div',{class:'mut'},tr('Die Datei entsteht aus der Vorlage des Projekttyps. Ein vorhandener verwalteter Block wird nicht mehr bei jedem Agentenlauf auf den aktuellen Stand gebracht und ist in der Bearbeitung geschützt; er bleibt byte-identisch erhalten. Nicht committete Änderungen bleiben beim Speichern erhalten.')),
  el('div',{class:'mut'},v.exists?tr('Freier Teil vor dem verwalteten Block:'):tr('Die Datei fehlt noch. „Aus Vorlage anlegen“ erzeugt sie aus der Typvorlage.')),
  before,
  v.managed!==null?el('pre',{},v.managed):el('div',{class:'mut'},tr('Kein verwalteter Block vorhanden.')),
  el('div',{class:'mut'},tr('Freier Teil nach dem verwalteten Block:')),
  after,
  el('div',{class:'bar'},v.exists?save:null,v.exists?null:create)];
 return out}
function feedbackCard(d,name){const list=el('div',{});const cls=s=>({erledigt:'ok',BLOCKIERT:'bad','WARTET AUF MERGE':'warn'})[s]||'warn';
 const done=d.feedback.filter(i=>i.completed),pending=d.feedback.filter(i=>!i.completed);let showDone=false;
 const toggle=el('button',{class:'b'});
 const delBtn=i=>{const b=el('button',{class:'b d',on:{click:()=>askInline(b,'Feedback '+i.id+tr(' wirklich löschen?'),tr('Ja, löschen'),async()=>{const r=await api('/api/feedback',{name,action:'delete',id:i.id});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)})}},tr('Löschen'));return b};
 const rowFor=i=>{const row=el('div',{class:'fbentry','data-id':i.id});
  row.append(el('div',{},el('span',{class:'pill '+cls(i.state)},i.state),i.kind==='bug'?el('span',{class:'pill bad'},' Bug'):null,el('b',{},' '+i.id+' '+i.title)),
   ...(i.description?[el('div',{class:'mut fbdesc'},i.description)]:[]),
   el('div',{class:'bar'},
    ...(i.completed?[el('span',{class:'mut'},tr('abgeschlossen – nicht bearbeitbar'))]:[el('button',{class:'b',on:{click:()=>edit(i,row)}},tr('Bearbeiten'))]),
    delBtn(i)));
  return row};
 const draw=()=>{const shown=showDone?d.feedback:pending;
  list.replaceChildren(...(shown.length?shown.map(rowFor):[el('span',{class:'mut'},showDone?tr('Noch kein Feedback vorhanden.'):tr('Keine offenen Feedback-Punkte.'))]));
  toggle.textContent=showDone?tr('Abgeschlossene ausblenden'):tr('Abgeschlossene anzeigen (')+done.length+')';
  toggle.classList.toggle('p',showDone);toggle.setAttribute('aria-expanded',showDone?'true':'false');
  toggle.style.display=done.length?'':'none'};
 const edit=(i,row)=>{const t=el('input',{value:i.title}),b=el('textarea',{rows:4,value:i.description||''});
  const ed=el('div',{class:'fbentry','data-id':i.id},el('label',{},tr('Titel')),t,el('label',{},tr('Beschreibung')),b,
   el('div',{class:'bar'},el('button',{class:'b p',on:{click:async()=>{const r=await api('/api/feedback',{name,action:'update',id:i.id,title:t.value,description:b.value});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Speichern')),
    el('button',{class:'b',on:{click:()=>ed.replaceWith(row)}},tr('Abbrechen'))));
  row.replaceWith(ed)};
 toggle.addEventListener('click',()=>{showDone=!showDone;draw()});
 draw();
 return el('div',{class:'card',id:'feedback'},el('div',{class:'bar'},el('b',{},'Feedback ('+d.feedback.length+')'),toggle),list)}
function ticketCard(d,name){const list=el('div',{});const cls=s=>({erledigt:'ok',BLOCKIERT:'bad','WARTET AUF MERGE':'warn'})[s]||'warn';
 const done=d.tickets.filter(i=>i.completed),pending=d.tickets.filter(i=>!i.completed);let showDone=false;
 const toggle=el('button',{class:'b'});
 const delBtn=i=>{const b=el('button',{class:'b d',on:{click:()=>askInline(b,tr('Arbeitspaket ')+i.id+tr(' wirklich löschen?'),tr('Ja, löschen'),async()=>{const r=await api('/api/ticket',{name,action:'delete',id:i.id});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)})}},tr('Löschen'));return b};
 const rowFor=i=>{const row=el('div',{class:'fbentry','data-id':i.id});
  row.append(el('div',{},el('span',{class:'pill '+cls(i.state)},i.state),el('b',{},' '+i.id+' '+i.title)),
   ...(i.description?[el('div',{class:'mut fbdesc'},i.description)]:[]),
   el('div',{class:'bar'},
    ...(i.completed?[el('span',{class:'mut'},tr('abgeschlossen – nicht bearbeitbar'))]:[el('button',{class:'b',on:{click:()=>edit(i,row)}},tr('Bearbeiten'))]),
    delBtn(i)));
  return row};
 const draw=()=>{const shown=showDone?d.tickets:pending;
  list.replaceChildren(...(shown.length?shown.map(rowFor):[el('span',{class:'mut'},showDone?tr('Noch keine Arbeitspakete vorhanden.'):tr('Keine offenen Arbeitspakete.'))]));
  toggle.textContent=showDone?tr('Abgeschlossene ausblenden'):tr('Abgeschlossene anzeigen (')+done.length+')';
  toggle.classList.toggle('p',showDone);toggle.setAttribute('aria-expanded',showDone?'true':'false');
  toggle.style.display=done.length?'':'none'};
 const edit=(i,row)=>{const t=el('input',{value:i.title}),b=el('textarea',{rows:4,value:i.description||''});
  const ed=el('div',{class:'fbentry','data-id':i.id},el('label',{},tr('Titel')),t,el('label',{},tr('Beschreibung')),b,
   el('div',{class:'bar'},el('button',{class:'b p',on:{click:async()=>{const r=await api('/api/ticket',{name,action:'update',id:i.id,title:t.value,description:b.value});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Speichern')),
    el('button',{class:'b',on:{click:()=>ed.replaceWith(row)}},tr('Abbrechen'))));
  row.replaceWith(ed)};
 toggle.addEventListener('click',()=>{showDone=!showDone;draw()});
 draw();
 return el('div',{class:'card',id:'tickets'},el('div',{class:'bar'},el('b',{},tr('Arbeitspakete (')+d.tickets.length+')'),toggle),list)}
/* GH-48/GH-82: Zustandsauswahl für Ticket-/Feedback-Formulare. Die
   Optionswerte sind die vom Nutzer setzbaren Speicherzustände draft/open
   (Labels übersetzt); in-progress und done bleiben dem Läufer vorbehalten.
   Voreinstellung ist open. */
function ticketStateSelect(){
 const s=el('select',{'aria-label':tr('Zustand')},
  el('option',{value:'draft'},tr('Entwurf')),
  el('option',{value:'open'},tr('Offen')));
 s.value='open';return s}
function ticketFormCard(d,name){
 const f={id:el('input',{placeholder:tr('leer lassen: automatisch vergebene ID'),'aria-label':tr('ID des Arbeitspakets')}),t:el('input',{}),b:el('textarea',{rows:3,placeholder:tr('Was soll umgesetzt werden?')}),state:ticketStateSelect()};
 return el('div',{class:'card',id:'ticket-new'},el('b',{},tr('Neues Arbeitspaket')),el('label',{},tr('ID (automatisch vergeben, wenn leer)')),f.id,el('label',{},tr('Titel')),f.t,el('label',{},tr('Beschreibung')),f.b,el('label',{},tr('Zustand')),f.state,
  el('div',{class:'bar'},el('button',{class:'b p',type:'button',on:{click:async()=>{const r=await api('/api/ticket',{name,action:'add',id:f.id.value,title:f.t.value,description:f.b.value,state:f.state.value});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Arbeitspaket anlegen'))))}
function bugFormCard(d,name){
 const f={t:el('input',{}),b:el('textarea',{rows:3,placeholder:tr('Was funktioniert nicht?')}),state:ticketStateSelect()};
 return el('div',{class:'card',id:'bug-new'},el('b',{},tr('Bug melden')),el('label',{},tr('Titel')),f.t,el('label',{},tr('Beschreibung')),f.b,el('label',{},tr('Zustand')),f.state,
  el('div',{class:'bar'},el('button',{class:'b p',type:'button',on:{click:async()=>{const r=await api('/api/feedback',{name,kind:'bug',title:f.t.value,description:f.b.value,state:f.state.value});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Bug melden'))))}
function feedbackFormCard(d,name){
 const f={t:el('input',{}),b:el('textarea',{rows:3,placeholder:tr('Was soll geändert oder ergänzt werden?')}),state:ticketStateSelect()};
 return el('div',{class:'card',id:'feedback-new'},el('b',{},tr('Feedback eintragen')),el('label',{},tr('Titel')),f.t,el('label',{},tr('Beschreibung')),f.b,el('label',{},tr('Zustand')),f.state,
  el('div',{class:'bar'},el('button',{class:'b p',type:'button',on:{click:async()=>{const r=await api('/api/feedback',{name,title:f.t.value,description:f.b.value,state:f.state.value});toast(bt(r.message));detail(name).catch(showErr)}}},tr('Eintragen'))))}

/* ES-module bridge: publish the top-level names for the classic-style
   cross-file globals used by the other app modules. */
export { toastBox, toast, qbox, qBaseTitle, questionCard, showQuestions, answerQuestion, setAutonomous, pollQuestions, askInline, setLogFull, exitLogFull, GOOD, MID, BAD, badge, settingsSection, sandboxStatus, settings, settingsPanel, projectAgentsCard, guideCard, drawGuide, agentsFileCard, drawAgentsFile, feedbackCard, ticketCard, ticketStateSelect, ticketFormCard, bugFormCard, feedbackFormCard };
Object.assign(window, { toastBox, toast, qbox, qBaseTitle, questionCard, showQuestions, answerQuestion, setAutonomous, pollQuestions, askInline, setLogFull, exitLogFull, GOOD, MID, BAD, badge, settingsSection, sandboxStatus, settings, settingsPanel, projectAgentsCard, guideCard, drawGuide, agentsFileCard, drawAgentsFile, feedbackCard, ticketCard, ticketStateSelect, ticketFormCard, bugFormCard, feedbackFormCard });
