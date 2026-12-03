/* App router — tab switching plus the log and output view renderers. */

function setTab(t){RENDER_TOKEN++;exitLogFull();LOG=null;DTAB='arbeit';tab=t;CURRENT_PROJECT=null;if(es){es.close();es=null}clearInterval(timer);[...nav.children].forEach(b=>b.classList.toggle('on',b.dataset.t===t));Promise.resolve(({projects,agents,mcp,env,costs,security,settings}[t])()).catch(showErr);header()}
/* F19: Syntaxhervorhebung der Live-Ausgabe. Es werden ausschließlich
   DOM-Knoten erzeugt (kein innerHTML), damit Protokollinhalt nie als HTML
   interpretiert wird. Die Hervorhebung ist eine Darstellungshilfe und ändert
   den Text nicht. */
const HL_INLINE=/(`[^`\n]+`|"[^"\n]+"|\b[0-9a-f]{7,40}\b|(?:[A-Za-z0-9_.\/-]+\/)*[A-Za-z0-9_.-]+\.(?:py|js|css|html|sh|md|json|ya?ml|toml|env|png|txt|log|cfg|ini)\b|\b\d+(?:[.,]\d+)?\b)/g;
function hlLineClass(line){
 if(/^===.*===\s*$/.test(line)||/^diff --git |^@@ /.test(line))return 'hl-head';
 if(/^\[Fehler\]/.test(line))return 'hl-err';
 if(/^\[Subagent\]/.test(line))return 'hl-sub';
 if(/^\[Werkzeug\]/.test(line))return 'hl-tool';
 if(/^\[Denken\]/.test(line))return 'hl-think';
 if(/^\s*(?:\$|>)\s/.test(line))return 'hl-cmd';
 if(/^\+[^ ]/.test(line))return 'hl-add';
 if(/^-[^ ]/.test(line))return 'hl-del';
 return ''}
function hlLine(line){
 const cls=hlLineClass(line),span=cls?el('span',{class:cls}):el('span');
 /* AP16/AK4: Zeilen mit Markup-Zeichen bleiben als ein Textknoten
    unangetastet. So ist der Protokolltext wörtlich und unteilbar sichtbar
    und eine HTML-Interpretation bleibt ausgeschlossen. */
 if(/[<>]/.test(line)){span.append(document.createTextNode(line));return span}
 let last=0,m;HL_INLINE.lastIndex=0;
 while((m=HL_INLINE.exec(line))){
  if(m.index>last)span.append(document.createTextNode(line.slice(last,m.index)));
  const tok=m[0];
  let c='hl-num';
  if(tok[0]==='`')c='hl-code';else if(tok[0]==='"')c='hl-str';
  else if(/^[0-9a-f]{7,40}$/.test(tok))c='hl-sha';
  else if(/\.[A-Za-z0-9]+$/.test(tok))c='hl-path';
  span.append(el('span',{class:c},tok));last=HL_INLINE.lastIndex}
 if(last<line.length)span.append(document.createTextNode(line.slice(last)));
 return span}
function renderLogChunk(text){
 const frag=document.createDocumentFragment();
 String(text).split('\n').forEach((line,i)=>{
  if(i)frag.append(document.createTextNode('\n'));
  if(line)frag.append(hlLine(line))});
 return frag}
function logView(d,onRun){
 const pre=el('pre',{id:'log'});
 let logPaused=false,logBuf='',totalChars=0;
 function append(text){if(!text)return;const near=pre.scrollHeight-pre.scrollTop-pre.clientHeight<60;
  pre.append(renderLogChunk(text));totalChars+=String(text).length;
  if(totalChars>80000){while(totalChars>60000&&pre.firstChild){const n=pre.firstChild;totalChars-=(n.textContent||'').length;pre.removeChild(n)}}
  if(near)pre.scrollTop=pre.scrollHeight}
 function reset(text){pre.replaceChildren();totalChars=0;append(text);pre.scrollTop=pre.scrollHeight}
 reset((d.tail||[]).join('\n')||tr('(noch keine Ausgabe)'));
 const pauseBtn=el('button',{class:'b',type:'button'},tr('Pause')),fullBtn=el('button',{class:'b',type:'button'},tr('Vergrößern'));
 const runBtn=el('button',{class:'b',type:'button',title:tr('Verbindet die Ausgabe wieder mit dem Agentenlauf'),on:{click:onRun}},tr('Lauf-Log'));
 const card=el('div',{class:'card logcard'});
 const fit=()=>{if(card.classList.contains('full'))return;
  pre.style.height=Math.max(240,window.innerHeight-pre.getBoundingClientRect().top-18)+'px'};
 pauseBtn.addEventListener('click',()=>{logPaused=!logPaused;pauseBtn.textContent=logPaused?tr('Fortsetzen'):tr('Pause');pauseBtn.classList.toggle('p',logPaused);
  if(!logPaused&&logBuf){append(logBuf);logBuf='';pre.scrollTop=pre.scrollHeight}});
 fullBtn.addEventListener('click',()=>setLogFull(!card.classList.contains('full')));
 card.append(el('div',{class:'bar'},el('b',{},tr('Live-Ausgabe')),el('span',{class:'mut'},tr('Lauf-Ausgabe des aktuellen Projekts')),runBtn,pauseBtn,fullBtn),pre);
 LOG={card,pre,button:fullBtn,fit};
 return {card,pre,fit,
  clear:()=>{pre.replaceChildren();totalChars=0;logBuf=''},
  feed:text=>{if(logPaused){logBuf=(logBuf+text).slice(-80000);return}append(text)}}
}
/* B11/AP20: Die Ausgabeansicht zeigt Hauptagent und jeden laufenden
   Subagenten gleichzeitig. AP20 ergänzt eine kompakte Übersicht, einen
   einzigen panelweiten Scrollbereich, ein umbrechendes Kartenraster und
   einen geteilten Fokus-Modus. Der B11/F30-Vertrag bleibt unverändert:
   Zielauswahl, Anweisung, Senden/Fortsetzen, DOM-only-Highlighter und
   Vergrößerung. */
function outputView(name,d,isPi){
 const mainPre=el('pre',{class:'bv-log','aria-label':tr('Ausgabe des Hauptagenten')});
 const mainState=el('span',{class:'pill mut'},tr('gestoppt'));
 /* AP20: Der Fokus-Knopf des Hauptagenten teilt denselben Zustand wie die
    Übersichts- und Karten-Knöpfe. Er bleibt dauerhaft „fokussieren“ benannt;
    der Zustand steht in aria-expanded. */
 const mainToggle=el('button',{class:'b bv-focus-btn',type:'button','data-focus-session':'','aria-label':tr('Hauptagent fokussieren'),'aria-expanded':'false'},tr('Fokus'));
 const mainView=el('section',{class:'bv-view bv-main','data-agent-view':'','data-role':'main','data-session':'',role:'log','aria-label':tr('Hauptagent')},
  el('div',{class:'bv-head'},el('b',{},tr('Hauptagent')),el('div',{class:'bv-head-actions'},mainState,mainToggle)),mainPre);
 /* AP20: Kompakte Statusübersicht über alle aktiven Agenten (Hauptagent
    eingeschlossen). Keine Tabliste, kein Modal — nur Zeilen mit Name,
    gekürzter Beschreibung, Status-Pille und Fokus-Knopf. */
 const overview=el('section',{class:'bv-overview','aria-label':tr('Aktive Agenten'),'data-active-agents':'0'});
 const overviewCount=el('span',{class:'pill mut'},tr('0 Subagenten'));
 const overviewList=el('div',{class:'bv-overview-list'});
 const overviewEmpty=el('div',{class:'bv-overview-empty'},tr('Keine laufenden Subagenten.'));
 overview.append(el('div',{class:'bv-overview-head'},el('b',{},tr('Aktive Agenten')),overviewCount),overviewList,overviewEmpty);
 const subsBox=el('div',{class:'bv-subs','aria-label':tr('Laufende Subagenten')});
 const select=el('select',{'aria-label':tr('Ziel')});
 const ta=el('textarea',{rows:'2',maxlength:'4000','aria-label':tr('Zusatzanweisung für den gewählten Agenten'),placeholder:tr('Zusatzanweisung …')});
 const send=el('button',{class:'b p',type:'button'},tr('Anweisung senden'));
 const cont=el('button',{class:'b p',type:'button',hidden:''},tr('Fortsetzen'));
 const hint=el('span',{class:'mut'},isPi
  ?tr('Bei Pi ist das Steuern nicht möglich: Pi läuft im Print-Modus (--no-session) ohne fortsetzbare Session.')
  :tr('Die Anweisung geht an das in „Ziel“ gewählte Ziel und ist nur während eines Laufs möglich.'));
 const controls=el('section',{class:'card bv-controls'},
  el('div',{class:'bv-bar'},el('span',{class:'bv-label'},tr('Ziel')),select),
  el('div',{class:'bv-bar'},ta),
  el('div',{class:'bv-bar'},send,cont,hint));
 const card=el('div',{class:'bv-root'},overview,controls,mainView,subsBox);
 let mainText=(d.tail||[]).join('\n')||tr('(noch keine Ausgabe)');
 let lastRunning=false,optionKey='',rowKey='',focusedSession=null;
 const children=new Map(),rows=new Map();
 /* AP16: Die Ausgabeansicht nutzt denselben F19-Highlighter wie das
    Lauf-Log (renderLogChunk, DOM-only). Der Text bleibt unverändert; die
    Hervorhebung ist reine Darstellung. */
 function renderMain(){mainPre.replaceChildren(renderLogChunk(mainText))}
 renderMain();
 function nameOf(entry){return String(entry.agent||'Subagent')+(entry.description?' — '+entry.description:'')}
 function setText(node,text){
  if(node.text===text)return;
  node.text=text;
  const near=node.pre.scrollHeight-node.pre.scrollTop-node.pre.clientHeight<70;
  node.pre.replaceChildren(renderLogChunk(text||tr('(noch keine Ausgabe)')));
  if(near)node.pre.scrollTop=node.pre.scrollHeight}
 /* AP20: Ein einziger Fokus-Zustand für Karten-, Haupt- und
    Übersichts-Knöpfe. Klick auf denselben Knopf oder Escape hebt ihn auf. */
 function toggleFocus(session){focusedSession=focusedSession===session?null:session;applyFocus()}
 /* AP20: Der Fokus-Knopf des Hauptagenten schaltet exakt denselben
    geteilten Zustand wie Karten- und Übersichts-Knöpfe (Session des
    Hauptagenten zum Zeitpunkt des Klicks). */
 mainToggle.addEventListener('click',()=>toggleFocus(mainView.getAttribute('data-session')||''));
 function applyFocus(){
  card.classList.toggle('bv-focusing',!!focusedSession);
  const mainOn=!!focusedSession&&focusedSession===mainView.getAttribute('data-session');
  mainView.classList.toggle('enlarged',mainOn);
  mainToggle.textContent=mainOn?tr('Fokus beenden'):tr('Fokus');
  mainToggle.setAttribute('aria-label',tr('Hauptagent fokussieren'));
  mainToggle.setAttribute('aria-expanded',mainOn?'true':'false');
  for(const[id,node]of children){const on=focusedSession===id;
   node.view.classList.toggle('enlarged',on);
   node.toggle.textContent=on?tr('Fokus beenden'):tr('Fokus');
   node.toggle.setAttribute('aria-label',tr('Subagent fokussieren'));
   node.toggle.setAttribute('aria-expanded',on?'true':'false')}
  for(const[id,row]of rows)row.focus.setAttribute('aria-expanded',focusedSession===id?'true':'false')}
 function makeChild(entry){
  const pre=el('pre',{class:'bv-log'});
  const state=el('span',{class:'pill run'},tr('läuft'));
  /* F30/AP20: Der Knopf im Kartenkopf und der Übersichts-Knopf schalten
     denselben Zustand. Beim Entfernen des Subagenten verschwindet er mit. */
  const toggle=el('button',{class:'b',type:'button','aria-label':tr('Subagent fokussieren'),'aria-expanded':'false'},tr('Fokus'));
  const view=el('section',{class:'bv-view bv-sub','data-agent-view':'','data-role':'subagent','data-session':String(entry.session||''),role:'log','aria-label':nameOf(entry)},
   el('div',{class:'bv-head'},el('b',{},nameOf(entry)),el('div',{class:'bv-head-actions'},state,toggle)),pre);
  toggle.addEventListener('click',()=>toggleFocus(String(entry.session||'')));
  const node={view,pre,state,toggle,text:'',loading:false};
  setText(node,String(entry.output||''));
  return node}
 function makeRow(){
  const focus=el('button',{class:'b bv-focus-btn',type:'button','data-focus-session':'','aria-label':tr('fokussieren'),'aria-expanded':'false'},tr('Fokus'));
  const label=el('span',{class:'bv-ov-name'});
  const desc=el('span',{class:'bv-ov-desc'});
  const state=el('span',{class:'pill mut'});
  const row=el('div',{class:'bv-overview-row','data-overview-session':''},label,desc,state,focus);
  focus.addEventListener('click',()=>toggleFocus(String(row.getAttribute('data-overview-session')||'')));
  return {row,label,desc,state,focus}}
 async function loadChild(node,entry){
  if(node.loading)return;
  node.loading=true;
  try{const r=await api('/api/subagent-output?name='+encodeURIComponent(name)+'&session='+encodeURIComponent(entry.session||''));
   if(r&&r.ok)setText(node,String(r.text||''));
   else if(!node.text&&entry.output)setText(node,String(entry.output))}
  catch(e){}
  finally{node.loading=false}}
 function sync(data){
  const running=!!(data&&data.running),session=String((data&&data.session)||'');
  lastRunning=running;
  mainView.setAttribute('data-session',session);
  mainView.setAttribute('aria-label',tr('Hauptagent')+(session?' '+session:''));
  mainToggle.setAttribute('data-focus-session',session);
  mainState.textContent=running?tr('läuft'):tr('gestoppt');
  mainState.className='pill '+(running?'run':'mut');
  const subs=((data&&data.subagents)||[]).filter(s=>s&&s.session&&s.status==='running');
  const entries=[{session,label:tr('Hauptagent'),agent:tr('Hauptagent'),description:tr('Live-Ausgabe des Hauptagenten')}]
   .concat(subs.map(s=>({session:String(s.session),label:nameOf(s),agent:String(s.agent||'Subagent'),description:String(s.description||'')})))
   .filter(e=>e.session);
  /* Ein Sessionwechsel des Hauptagenten darf keinen verwaisten Fokus lassen. */
  if(focusedSession&&focusedSession!==session&&!children.has(focusedSession))focusedSession=null;
  const key=entries.map(e=>e.session).join('|');
  if(key!==optionKey){optionKey=key;select.replaceChildren(...entries.map(e=>el('option',{value:e.session},e.label)))}
  const values=new Set([...select.options].map(o=>o.value));
  select.value=values.has(select.value)?select.value:(values.has(session)?session:(entries[0]?entries[0].session:''));
  /* Übersicht: genau eine Zeile je laufendem Agenten, bei Sessionwechsel
     mitgezogen und ohne Duplikate. */
  for(const[id,row]of [...rows]){if(!entries.some(e=>e.session===id)){row.row.remove();rows.delete(id)}}
  entries.forEach(entry=>{
   const id=entry.session;let row=rows.get(id);
   if(!row){row=makeRow();rows.set(id,row)}
   row.row.setAttribute('data-overview-session',id);
   /* AP20: Die Zeile kürzt die Beschreibung per Ellipsis; der volle Text
      bleibt als Tooltip (Hover/Tastatur) ohne innerHTML verfügbar. */
   row.row.setAttribute('title',entry.agent+(entry.description?' — '+entry.description:''));
   row.label.textContent=entry.agent;
   row.desc.textContent=entry.description||'—';
   row.state.textContent=entry.session===session&&!running?tr('gestoppt'):tr('läuft');
   row.state.className='pill '+(entry.session===session&&!running?'mut':'run');
   row.focus.setAttribute('data-focus-session',id);
   row.focus.setAttribute('aria-label',entry.agent+tr(' fokussieren'))});
  if(key!==rowKey){rowKey=key;overviewList.replaceChildren(...entries.map(e=>rows.get(e.session).row))}
  overviewCount.textContent=subs.length+tr(' Subagenten');
  overview.setAttribute('data-active-agents',String(subs.length));
  /* Der Leerzustand bezieht sich auf Subagenten: Der Hauptagent bleibt auch
     ohne Subagenten als Zeile sichtbar. */
  overviewEmpty.hidden=subs.length>0;
  const wanted=new Set(subs.map(s=>String(s.session)));
  for(const[id,node]of [...children]){if(!wanted.has(id)){if(focusedSession===id)focusedSession=null;node.view.remove();children.delete(id)}}
  subs.forEach(s=>{const id=String(s.session);let node=children.get(id);
   if(!node){node=makeChild(s);children.set(id,node)}
   node.view.setAttribute('data-session',id);
   node.view.setAttribute('aria-label',nameOf(s));
   node.state.textContent=s.status||tr('läuft');
   if(!node.text&&s.output)setText(node,String(s.output));
   if(node.view.parentNode!==subsBox)subsBox.append(node.view);
   loadChild(node,s)});
  subsBox.hidden=!subs.length;
  cont.hidden=!(session&&!running);
  send.disabled=isPi||!running;
  ta.disabled=isPi||!running;
  applyFocus()}
 card.addEventListener('keydown',e=>{if(e.key==='Escape'&&focusedSession){e.preventDefault();toggleFocus(focusedSession)}});
 async function sendNow(){
  if(isPi){toast(tr('Bei Pi ist das Steuern nicht möglich: Pi läuft im Print-Modus (--no-session) ohne fortsetzbare Session.'));return}
  const text=ta.value.trim();
  if(!text){ta.focus();toast(tr('Bitte eine Zusatzanweisung eingeben.'));return}
  /* Sofort leeren: Eine zweite Anweisung darf nicht durch die verspätete
     Antwort der ersten gelöscht werden. */
  ta.value='';
  try{const body={name,text};const session=select.value;if(session)body.session=session;
   const r=await api('/api/steer',body);
   toast(bt(r.message)||(r.ok?tr('Zusatzanweisung übermittelt.'):tr('Zusatzanweisung abgelehnt.')))}
  catch(e){toast(tr('Zusatzanweisung nicht gesendet: ')+String(e&&e.message||e));if(!ta.value)ta.value=text}
  finally{send.disabled=isPi||!lastRunning}}
 function feedMain(text){
  if(!text)return;
  const near=mainPre.scrollHeight-mainPre.scrollTop-mainPre.clientHeight<70;
  mainText=(mainText+text).slice(-120000);
  renderMain();
  if(near)mainPre.scrollTop=mainPre.scrollHeight}
 function clearMain(){mainText='';renderMain()}
 function fit(){mainPre.scrollTop=mainPre.scrollHeight}
 cont.addEventListener('click',async()=>{
  cont.disabled=true;
  try{const r=await api('/api/continue',{name});
   toast(bt(r.message)||(r.ok?tr('Der Lauf wird fortgesetzt.'):tr('Fortsetzen abgelehnt.')));
   if(r.ok)detail(name).catch(showErr)}
  catch(e){toast(tr('Fortsetzen nicht gesendet: ')+String(e&&e.message||e))}
  finally{cont.disabled=false}});
 send.addEventListener('click',sendNow);
 ta.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key==='Enter'){e.preventDefault();sendNow()}});
 return {card,sync,feedMain,clearMain,fit}
}
function rightsBody(d,name){const inp=el('input',{placeholder:tr('/absoluter/pfad'),'aria-label':tr('Schreibverzeichnis')});
 const reset=el('button',{class:'b',on:{click:()=>askInline(reset,tr('Standardverzeichnisse wiederherstellen?'),tr('Ja, zurücksetzen'),async()=>{const r=await api('/api/rights',{name,action:'reset'});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)})}},tr('Standard wiederherstellen'));
 const rows=el('div',{},...(d.write_dirs.length?d.write_dirs.map(p=>el('div',{class:'bar'},el('span',{class:'mut'},p),
   el('button',{class:'b d',on:{click:async()=>{const r=await api('/api/rights',{name,action:'remove',path:p});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Entfernen')))):[el('span',{class:'mut'},tr('Keine Verzeichnisse – Schreiben ist gesperrt.'))]));
 const sandboxOn=!!(d.sandbox&&d.sandbox.enabled);
 return el('div',{},
  el('div',{class:'mut'},sandboxOn
   ? tr('Sandbox aktiv: Schreibwerkzeug (edit) und Shell-Befehle (bash) können nur in diesen Verzeichnissen, den Caches der Build-Werkzeuge und /tmp/opencode schreiben. MCP und Netzwerk bleiben erlaubt; Lesezugriffe werden nicht eingeschränkt.')
   : tr('Verzeichnisse für das Schreibwerkzeug (edit) der Projektagenten. Voreingestellt sind /tmp/opencode und das Projektverzeichnis. Agenten ohne Schreibrecht bleiben unverändert. Shell-Befehle (bash) bleiben erlaubt und können Dateien außerhalb dieser Liste ändern – die Liste ist keine Sandbox.')),
  d.write_dirs_error?el('div',{class:'bad'},tr('Liste nicht lesbar: ')+d.write_dirs_error):null,
  rows,
  el('div',{class:'bar'},inp,el('button',{class:'b p',on:{click:async()=>{const r=await api('/api/rights',{name,action:'add',path:inp.value});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Hinzufügen'))),
  el('div',{class:'bar'},reset,
   el('button',{class:'b',on:{click:async()=>{const r=await api('/api/rights',{name,action:'apply'});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Auf Projektagenten anwenden'))),
  el('div',{class:'mut'},d.write_dirs_custom?tr('Eigene Liste aktiv.'):tr('Standardliste aktiv.')))}
function sandboxBody(d,name,isPi){const s=d.sandbox||{enabled:false,tools:[],write_dirs:[],missing_tools:[],error:null,bwrap:''};
 const active=!!s.enabled,missing=s.missing_tools||[],dirs=s.write_dirs||[],tools=s.tools||[];
 const st=sandboxStatus(s),state=st.state,tone=st.tone;
 const inp=el('input',{value:tools.join(' '),placeholder:'git node npm','aria-label':tr('Build-Werkzeuge')});
 return el('div',{},el('div',{class:'bar'},el('span',{class:'pill '+tone},state),
   el('button',{class:'b'+(active?'':' p'),on:{click:async()=>{const r=await api('/api/sandbox',{name,action:active?'off':'on'});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},active?tr('Sandbox ausschalten'):tr('Sandbox einschalten')),
   el('button',{class:'b',on:{click:async()=>{const r=await api('/api/sandbox',{name,action:'check'});toast(bt(r.message))}}},tr('Prüfen'))),
  el('div',{class:'mut'},isPi
   ? tr('Aktiv läuft der Agent mit Pi im Print-Modus (ohne opencode-Server) in bubblewrap. Schreiben ist nur in den Verzeichnissen unten, in den Caches der Build-Werkzeuge und in einem privaten Temporärordner möglich; /tmp ist sonst schreibgeschützt. MCP und Netzwerk bleiben verfügbar; Lesezugriffe werden nicht eingeschränkt.')
   : tr('Aktiv läuft der Agent mit eigenem opencode-Server in bubblewrap. Schreiben ist nur in den Verzeichnissen unten, in den Caches der Build-Werkzeuge und in einem privaten Temporärordner möglich; /tmp ist sonst schreibgeschützt. MCP und Netzwerk bleiben verfügbar; Lesezugriffe werden nicht eingeschränkt.')),
  el('div',{class:'mut'},tr('Die Sandbox-Konfiguration (.vibe/project.env, .vibe/permissions.json) ist im Lauf schreibgeschützt.')),
  s.error?el('div',{class:'bad'},tr('Fehler: ')+s.error):null,
  missing.length?el('div',{class:'bad'},tr('Fehlende Werkzeuge: ')+missing.join(', ')):null,
  !active?el('div',{class:'mut'},tr('Ohne Sandbox bleiben Shell-Befehle (bash) außerhalb der Liste möglich.')):null,
  el('label',{},tr('Build-Werkzeuge (Leerzeichen oder Komma)')),inp,
  el('div',{class:'bar'},el('button',{class:'b',on:{click:async()=>{const r=await api('/api/sandbox',{name,action:'tools',tools:inp.value});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},tr('Werkzeuge speichern'))),
  el('b',{},tr('Erlaubte Schreibverzeichnisse (')+dirs.length+')'),el('div',{},...dirs.map(p=>el('div',{class:'mut'},p))))}

/* ---------- Git & GitHub (AP6: optional je Projekt; AP7: Aktionen erscheinen
   nur bei aktiver Verknüpfung, damit der aus-Zustand übersichtlich bleibt;
   B7: GitHub-Zugang (Token) direkt in der Karte hinterlegen und entfernen;
   fehlgeschlagene Aktionen bleiben dauerhaft in der Fehlerbox stehen;
   AP9: Token je Projekt verschlüsselt, Branch-Kontrolle, Verbindungsprüfung,
   Basis-Branch; der Läufer zieht bei GITHUB_ENABLED vor jedem Arbeitspaket
   den Haupt-Branch und pusht nach jedem abgeschlossenen Paket automatisch
   den Paket-Branch samt Merge-Request — das Zusammenführen bleibt manuell,
   solange GITHUB_AUTO_MERGE nicht gesetzt ist (dann mergt der Läufer den
   freigegebenen PR nach bestandener Schranke selbst; Standard aus)) ---------- */
function githubBody(d,name){
 const g=d.github||{enabled:false,repo:'',label:'vibe',api:'',base:'',branch:'-',remotes:[],branches:[],ahead:0,behind:0,unpushed:false};
 const active=!!g.enabled;
 const fact=(k,v)=>el('div',{class:'factrow'},el('span',{class:'mut'},k),el('span',{},String(v)));
 const errBox=el('div',{class:''});
 const setErr=message=>{errBox.className=String(message||'').length?'bad':'';errBox.textContent=String(message||'')};
 const refresh=()=>detail(name).catch(showErr);
 const post=async body=>{const r=await api('/api/github',body);toast(bt(r.message)||'');if(r.ok)setErr('');else setErr(bt(r.message));return r};
 const enabled=el('input',{type:'checkbox','aria-label':tr('GitHub-Verknüpfung aktiv')});enabled.checked=active;
 const repo=el('input',{value:g.repo||'',placeholder:'owner/name','aria-label':tr('GitHub-Repository (owner/name)')});
 const label=el('input',{value:g.label||'vibe',placeholder:'vibe','aria-label':tr('GitHub-Label für vibe-Aufgaben')});
 const apiIn=el('input',{value:(g.api&&g.api!=='https://api.github.com')?g.api:'',placeholder:tr('https://api.github.com (Standard)'),'aria-label':'GitHub-API-Basis'});
 /* AP9: Basis-Branch für Merge-Requests (GITHUB_BASE); Leerwert = Standard-Branch der origin (meist main). */
 const baseIn=el('input',{value:g.base||'',placeholder:tr('z. B. main (leer = Standard-Branch der origin)'),'aria-label':tr('Basis-Branch für Merge-Requests')});
 /* AP4 (T-G0): Auto-Merge-Schalter je Projekt (GITHUB_AUTO_MERGE). Standard
    aus = PR-only: der Läufer pusht und stellt den Merge-Request, der Eigentümer
    mergt und schließt danach mit "vibe package close". Bei "1" mergt der Läufer
    den freigegebenen PR nach bestandener Schranke selbst. */
 const autoMerge=el('input',{type:'checkbox','aria-label':tr('Auto-Merge aktivieren (Läufer mergt freigegebene Merge-Requests selbst)')});autoMerge.checked=!!(g.auto_merge);
 /* B7/AP9: GitHub-Zugang (Token) direkt in der Karte, ohne CLI oder Umgebungsvariable.
    Seit AP9 gilt der Token je Projekt und wird verschlüsselt im Zustandsordner
    abgelegt. Der Zustand spiegelt g.auth (set/source ohne Geheimnis) und wird
    nach speichern/entfernen unverzüglich in der Zeile aktualisiert (kein
    Refresh, damit der aufgeklappte Abschnitt geöffnet bleibt). */
 const authLine=el('div',{class:'mut','data-auth':''});
 const setAuth=source=>{
  const text=source==='umgebung'?tr('Zugang über die Umgebung (GITHUB_TOKEN/GH_TOKEN).')
    :source==='projekt'?tr('GitHub-Token für dieses Projekt gespeichert (verschlüsselt).')
    :source==='gespeichert'?tr('Zugang über den früher global gespeicherten Token (Rückfall, nicht projektbezogen).')
    :'';
  authLine.textContent=tr('GitHub-Zugang: ')+(text
    ||tr('Kein Token hinterlegt — für Push, private Repositories und Merge-Requests ist ein Token nötig. GitHub empfiehlt einen Personal Access Token.'));
 };
 setAuth(g.auth&&g.auth.set?g.auth.source:'');
 const tokenIn=el('input',{type:'password',placeholder:tr('GitHub-Token einfügen (Personal Access Token)'),'aria-label':tr('GitHub-Token einfügen')});
 const tokenSave=el('button',{class:'b p',on:{click:async()=>{
   const value=tokenIn.value.trim();
   if(!value){setErr(tr('Kein Token angegeben: GitHub-Token einfügen, dann speichern.'));return}
   const r=await api('/api/github',{name,action:'token.save',token:value});
   setErr(r.ok?'':bt(r.message));toast(bt(r.message)||'');
   if(r.ok){tokenIn.value='';setAuth(r.auth&&r.auth.set?r.auth.source:'')}}}},tr('Token hinterlegen'));
 const tokenClear=el('button',{class:'b',on:{click:async()=>{
   const r=await api('/api/github',{name,action:'token.clear'});
   setErr(r.ok?'':bt(r.message));toast(bt(r.message)||'');
   if(r.ok){tokenIn.value='';setAuth(r.auth&&r.auth.set?r.auth.source:'')}}}},tr('Token entfernen'));
 const save=el('button',{class:'b p',on:{click:async()=>{const r=await api('/api/github',{name,action:'settings',enabled:enabled.checked,repo:repo.value.trim(),label:label.value.trim(),api:apiIn.value.trim(),base:baseIn.value.trim(),auto_merge:autoMerge.checked});
   if(!r.ok)setErr(bt(r.message));toast(bt(r.message));if(r.ok){setErr('');refresh()}}}},tr('Speichern'));
 const linkBtn=el('button',{class:'b',on:{click:async()=>{
   const value=repo.value.trim();
   if(!value||!value.includes('/')){setErr(tr('Repository in der Form owner/name angeben'));return}
   const r=await api('/api/github',{name,action:'link',url:'https://github.com/'+value+'.git'});
   if(!r.ok)setErr(bt(r.message));toast(bt(r.message));if(r.ok){setErr('');refresh()}}}},tr('Mit GitHub verknüpfen'));
 const unlinkBtn=el('button',{class:'b',on:{click:async()=>{const r=await api('/api/github',{name,action:'unlink'});
   if(!r.ok)setErr(bt(r.message));toast(bt(r.message));if(r.ok){setErr('');refresh()}}}},tr('Verknüpfung lösen'));
 const fetchBtn=el('button',{class:'b',on:{click:async()=>{const r=await post({name,action:'fetch'});if(r.ok)refresh()}}},tr('Abrufen (fetch, kein Merge)'));
 const pushTarget=el('input',{placeholder:tr('Ziel-Branch (leer = gleicher Name)'),'aria-label':tr('Ziel-Branch für Push (optional)')});
 const pushBtn=el('button',{class:'b',on:{click:async()=>{const r=await post({name,action:'push',target:pushTarget.value.trim()});if(r.ok)refresh()}}},tr('Push (aktueller Branch)'));
 const pullBtn=el('button',{class:'b',on:{click:async()=>{const r=await post({name,action:'pull'});if(r.ok)refresh()}}},tr('Pull (aufholen, --ff-only)'));
 /* AP9: Verbindungsprüfung in der Karte — Fernseite (origin) und GitHub-REST
    werden geprüft; das Ergebnis bleibt als Zeile mit ok/fehler-Kennung stehen. */
 const connLine=el('div',{class:'mut','data-connection':''});
 const testBtn=el('button',{class:'b',on:{click:async()=>{
   const r=await api('/api/github',{name,action:'connection'});
   const c=r.connection||{};
   connLine.className=c.ok?'ok':'bad';
   connLine.textContent=tr('Verbindung: ')+(c.ok?'OK':tr('FEHLER'))+' — '+String(r.message||c.message||'');
   toast(bt(r.message)||'')}}},tr('Verbindung testen'));
 const syncBtn=el('button',{class:'b p',on:{click:async()=>{const r=await post({name,action:'issues.sync'});if(r.ok)refresh()}}},tr('Issues synchronisieren'));
 const prBtn=el('button',{class:'b p',on:{click:()=>{askInline(prBtn,tr('Merge-Request stellen: Erst den aktuellen Branch nach origin pushen, dann den Merge-Request über GitHub anlegen. Fortfahren?'),tr('Ja, stellen'),async()=>{
   const r=await api('/api/github',{name,action:'pr',confirm:true});
   if(!r.ok)setErr(bt(r.message));toast(bt(r.message)||tr('Fehler beim Merge-Request'));if(r.ok)refresh()})}}},tr('Merge-Request stellen'));
 const facts=[fact(tr('Zustand'),active?tr('aktiv'):tr('aus')),fact(tr('Repository'),g.repo||'—'),fact(tr('Branch'),g.branch||'-'),
   fact(tr('Ahead/Behind'),(g.ahead||0)+' / '+(g.behind||0)+(g.unpushed?tr(' (ungesendete Commits)'):''))];
 if(g.error)facts.push(fact(tr('Hinweis'),String(g.error)));
 const remoteRows=(g.remotes||[]).map(r=>el('div',{class:'mut'},tr('Remote ')+r.name+': '+r.url));
 /* AP9: Branch-Kontrolle je Zeile — „Wechseln“ checkt den Branch aus
    (erzeugt ihn bei Bedarf aus origin/<branch>), „Push“ überträgt ihn
    nach origin. Meldungen landen im Toast, Fehler in der Fehlerbox. */
 const branchRows=(g.branches||[]).map(b=>el('div',{class:'mut'},
  (b.current?'* ':'  ')+b.name+' (Ahead/Behind '+b.ahead+'/'+b.behind+')',
  el('div',{class:'bar'},
   el('button',{class:'b',on:{click:async()=>{const r=await post({name,action:'checkout',branch:b.name});if(r.ok)refresh()}}},tr('Wechseln')),
   el('button',{class:'b',on:{click:async()=>{const r=await post({name,action:'push',branch:b.name});if(r.ok)refresh()}}},'Push'))));
 const conn=el('div',{},
   el('div',{class:'mut'},tr('GitHub ist optional je Projekt. Die Einstellungen gelten nur für dieses Projekt; die Knöpfe bleiben bewusste Aktionen. Bei aktiver Verknüpfung überträgt der Läufer nach jedem abgeschlossenen Paket den Paket-Branch und stellt einen Merge-Request — ohne Push und Merge-Request blockiert der Abschluss (kein Häkchen, kein lokaler Merge); das Zusammenführen bleibt manuell, solange Auto-Merge aus ist (Standard aus = PR-only: der Eigentümer mergt und schließt danach mit „vibe package close“).')),
   authLine,
   el('div',{class:'bar'},tokenIn,tokenSave,tokenClear),
   el('label',{class:'inline'},enabled,tr(' GitHub-Verknüpfung aktiv')),
   el('label',{},tr('Repository (owner/name)')),repo,
   el('label',{},tr('Label für vibe-Aufgaben')),label,
   el('label',{},tr('API-Basis (optional)')),apiIn,
   /* AP9: Basis-Branch für Merge-Requests (GITHUB_BASE); leer = Standard-Branch der origin. */
   el('label',{},tr('Basis-Branch für Merge-Requests (optional)')),baseIn,
   el('label',{class:'inline'},autoMerge,tr(' Auto-Merge aktivieren (Läufer mergt freigegebene Merge-Requests selbst)')),
   el('div',{class:'bar'},save,linkBtn,unlinkBtn));
 const actions=active?el('div',{class:'gh-actions'},
   ...facts,
   remoteRows.length?el('div',{'data-remotes':''},...remoteRows):null,
   el('div',{class:'bar'},fetchBtn,pushBtn,pullBtn),
   branchRows.length?el('details',{},el('summary',{},tr('Branches (')+branchRows.length+')'),el('div',{},...branchRows))
                    :el('div',{class:'mut'},tr('Keine lokalen Branches erkannt.')),
   /* AP9: Verbindungsprüfung mit dauerhafter Ergebniszeile in der Karte. */
   el('div',{class:'bar'},testBtn),
   connLine,
   el('div',{class:'bar'},prBtn),
   el('hr'),
   el('b',{},tr('Issues als Arbeitspakete')),
   el('div',{class:'mut'},tr('Der einheitliche Sync zieht offene Issues samt Text, pusht neue Tickets, schließt gelöschte Tickets best effort und setzt erledigte Tickets über geschlossene Issues zurück.')),
   g.issues_enabled?el('div',{class:'bar'},syncBtn):null):null;
 return el('div',{},conn,actions,errBox)}

/* ---------- Offene Arbeitspakete (F29: Die Reihenfolge der Arbeitspakete
   wird direkt hier per Drag&Drop am Handle je Paket geändert und als
   PACKAGE_ORDER gespeichert — statt versteckt im Einstellungs-Tab, wo sie
   beim Speichern wegen eines nicht gesetzten ok den UnboundLocalError
   auslöste. Der Läufer wählt den ersten geeigneten Eintrag dieser Liste vor
   der Standardordnung; erledigte oder gesperrte Einträge halten ihn nicht
   auf.) ---------- */
function openPackagesCard(d,name){
 const stateOf={};(d.items||[]).forEach(i=>{stateOf[i.id]=i.state});
 const list=el('div',{class:'itemlist','data-open-packages':''},el('span',{class:'mut'},tr('Lade Reihenfolge …')));
 const errBox=el('div',{});
 const hintBox=el('div',{class:'mut'});
 const setErr=message=>{errBox.className=String(message||'').length?'bad':'';errBox.textContent=String(message||'')};
 let rows=[],dragId=null;
 const rowFor=r=>{
  const handle=el('span',{class:'draghandle','data-drag-handle':r.id,role:'button',tabindex:'0',
   'aria-label':tr('Paket ')+r.id+tr(' verschieben (Pfeiltasten auf/ab)'),'title':tr('Paket ')+r.id+tr(' verschieben')},'⋮⋮');
  const row=el('div',{class:'item packitem',draggable:'true','data-item':r.id},handle,
   el('span',{},el('b',{},r.id+' '),r.title?el('span',{class:'mut'},r.title):null),
   r.state?el('span',{class:'pill '+({BLOCKIERT:'bad','WARTET AUF MERGE':'warn'})[r.state]||'warn'},r.state):null,
   r.ordered===undefined?null:el('span',{class:'pill '+(r.ordered?'ok':'mut')},r.ordered?tr('priorisiert'):tr('Standardordnung')));
  handle.addEventListener('keydown',e=>{
   if(e.key!=='ArrowUp'&&e.key!=='ArrowDown')return;
   e.preventDefault();
   const i=rows.findIndex(x=>x.id===r.id),n=e.key==='ArrowUp'?i-1:i+1;
   if(i<0||n<0||n>=rows.length)return;
   [rows[i],rows[n]]=[rows[n],rows[i]];draw();
   const h=list.querySelector('[data-drag-handle="'+r.id+'"]');if(h)h.focus()});
  row.addEventListener('dragstart',e=>{dragId=r.id;row.classList.add('dragging');
   e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',r.id)});
  row.addEventListener('dragend',()=>{dragId=null;row.classList.remove('dragging');
   /* F29-Review: Indikator auch zurücksetzen, wenn ohne Ablage beendet wird. */
   list.querySelectorAll('.dropbefore').forEach(x=>x.classList.remove('dropbefore'))});
  row.addEventListener('dragover',e=>{e.preventDefault();e.dataTransfer.dropEffect='move';
   const rect=row.getBoundingClientRect();
   row.classList.toggle('dropbefore',e.clientY<rect.top+rect.height/2)});
  row.addEventListener('dragleave',()=>row.classList.remove('dropbefore'));
  row.addEventListener('drop',e=>{e.preventDefault();
   const before=row.classList.contains('dropbefore');row.classList.remove('dropbefore');
   if(!dragId||dragId===r.id)return;
   const from=rows.findIndex(x=>x.id===dragId);if(from<0)return;
   const moved=rows.splice(from,1)[0];
   let to=rows.findIndex(x=>x.id===r.id);
   if(to<0){rows.splice(from,0,moved);draw();return}
   if(!before)to+=1;
   rows.splice(to,0,moved);draw()});
  return row};
 const draw=()=>{list.replaceChildren(...rows.map(rowFor))};
 const render=data=>{
  /* F29-Review M1: Die Anzeige folgt der gespeicherten Reihenfolge
     (data.order), nicht der Auswahl-Queue — gesperrte und abhängigkeits-
     geblockte Pakete fehlen in der Queue, gehören aber mit ihrer gezogenen
     Position in die Karte, damit sie vorn stehen, sobald sie frei sind.
     F29-Review 2 M1: Offene Pakete ohne Eintrag in der Priorisierung folgen
     in der Läufer-Standardordnung (data.standard: TICKETS vor FEEDBACK,
     innerhalb der TICKETS nach Priorität) — blankes Speichern legt sonst
     eine Ordnung ab, die der Läufer ohne Priorisierung nicht wählen würde.
     Erledigte und unbekannte Einträge (fehlt) erscheinen nicht als Zeile;
     unbekannte werden im Hinweis genannt und beim nächsten Speichern aus
     PACKAGE_ORDER entfernt. */
  const order=data.order||[];
  const visible=new Set((d.items||[]).map(i=>i.id));
  const configured=new Set(),missing=[];
  rows=order.filter(o=>{
   if(!visible.has(o.id)){if(o.status==='fehlt')missing.push(o.id);return false}
   return true})
   .map(o=>({id:o.id,title:o.title,ordered:true,state:stateOf[o.id]}));
  order.forEach(o=>configured.add(o.id));
  const shown=new Set(rows.map(r=>r.id));
  const byId=new Map((d.items||[]).map(i=>[i.id,i]));
  const remaining=(d.items||[]).filter(i=>!configured.has(i.id));
  const ids=data.standard&&data.standard.length
   ?data.standard.map(o=>o.id):remaining.map(i=>i.id);
  ids.concat(remaining.filter(i=>!ids.includes(i.id)).map(i=>i.id))
   .forEach(id=>{
    const i=byId.get(id);
    if(i&&!shown.has(id)){shown.add(id);
     rows.push({id:i.id,title:i.title,state:i.state,ordered:false})}});
  hintBox.textContent=missing.length
   ?(tr('Unbekannte Kennungen in der gespeicherten Priorisierung (nicht in diesem Projekt): ')+missing.join(', ')+tr('. Sie werden beim nächsten Speichern entfernt.'))
   :'';
  draw()};
 const save=el('button',{class:'b p',type:'button',on:{click:async()=>{
  setErr('');const r=await api('/api/priority',{name,action:'set',order:rows.map(x=>x.id).join(' ')});
  toast(bt(r.message)||'');if(!r.ok)setErr(bt(r.message));
  if(r.ok&&r.priority)render(r.priority)}}},tr('Speichern'));
 const clear=el('button',{class:'b',type:'button',on:{click:async()=>{
  setErr('');const r=await api('/api/priority',{name,action:'clear'});
  toast(bt(r.message)||'');if(!r.ok)setErr(bt(r.message));
  if(r.ok&&r.priority)render(r.priority)}}},tr('Leeren (Standardordnung)'));
 rows=(d.items||[]).map(i=>({id:i.id,title:i.title,state:i.state}));
 draw();
 api('/api/priority?name='+encodeURIComponent(name)).then(render)
  .catch(e=>setErr(tr('Priorisierung nicht verfügbar: ')+String(e&&e.message||e)));
 return el('div',{class:'card','data-open-packages-card':''},
  el('div',{class:'bar'},el('b',{},tr('Offene Arbeitspakete (')+d.items.length+')')),
  d.items.length?el('div',{},list,
   el('div',{class:'mut'},tr('Reihenfolge am Handle ändern — durch Ziehen oder mit den Pfeiltasten am Handle. „Speichern“ legt sie als PACKAGE_ORDER ab (für die Agentenläufe verbindlich); „Leeren“ stellt die Standardordnung wieder her.')),
   el('div',{class:'bar'},save,clear),hintBox,errBox)
  :el('span',{class:'ok'},tr('Alles abgehakt')))}

/* ES-module bridge: publish the top-level names for the classic-style
   cross-file globals used by the other app modules. */
export { setTab, HL_INLINE, hlLineClass, hlLine, renderLogChunk, logView, outputView, rightsBody, sandboxBody, githubBody, openPackagesCard };
Object.assign(window, { setTab, HL_INLINE, hlLineClass, hlLine, renderLogChunk, logView, outputView, rightsBody, sandboxBody, githubBody, openPackagesCard });
