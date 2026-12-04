/* App API — server-backed project list and detail renderers. */

async function header(){try{const s=await api('/api/server');
 const isPi=(s.harness||'opencode')==='pi';
 const quit=el('button',{class:'b quit',title:isPi?tr('Beendet diese App (das Dashboard), nicht laufende Agentenläufe in tmux'):tr('Beendet diese App (das Dashboard), nicht opencode'),on:{click:()=>askInline(quit,tr('Dashboard (diese App) beenden? Laufende Agentenläufe in tmux laufen weiter.'),tr('Ja, beenden'),async()=>{await api('/api/shutdown',{});
   main.replaceChildren(el('div',{class:'card'},tr('Dashboard beendet. Neu starten im Terminal: vibe ui')));srvbox.replaceChildren()})}},tr('Dashboard beenden'));
 srvbox.replaceChildren(el('span',{class:'ok'},tr('Harness: ')+(s.harness||'?')),el('span',{class:'sep'}),
  ...((isPi?[el('span',{class:'mut'},tr('Pi: Agentenläufe laufen ohne opencode-Server')),el('span',{class:'sep'})
      ]:[el('span',{class:s.up?'ok':'mut'},tr('opencode-Server: ')+(s.up?tr('an'):tr('aus'))),
      el('button',{class:'b',title:tr('Startet/stoppt nur den gemeinsamen opencode-Server (Weboberfläche), nicht dieses Dashboard'),on:{click:async()=>{toast((await api('/api/server',{action:s.up?'stop':'start'})).message);header()}}},s.up?tr('opencode stoppen'):tr('opencode starten')),el('span',{class:'sep'})])),
  quit)}catch(e){}}
/* F20: Welche Alternative gilt? Die Karten richten ihre Hinweise und
   steuerbaren Elemente nach der aktiv gewählten Harness-Auswahl aus. */
const harnessSelected=async()=>{try{const s=await api('/api/server');return (s&&s.harness)||'opencode'}catch(e){return 'opencode'}};
async function rootsCard(){const rs=await api('/api/roots');const inp=el('input',{placeholder:tr('/var/mnt/data/.../mein-entwicklungsordner')});
 const rows=rs.map(r=>el('div',{class:'bar'},el('b',{},r.path),el('span',{class:'mut'},r.projects.length+tr(' Projekt(e)')+(r.projects.length?': '+r.projects.join(', '):'')),
  r.fixed?el('span',{class:'pill'},tr('Standard')):el('button',{class:'b d',on:{click:async()=>{await api('/api/roots',{action:'remove',path:r.path});setTab('projects')}}},tr('entfernen'))));
 return el('div',{class:'card'},el('b',{},tr('Entwicklungsordner')),...rows,el('label',{},tr('Ordner hinzufügen und Projekte darin einlesen (jeder Unterordner mit .git)')),
  el('div',{class:'bar'},inp,el('button',{class:'b p',on:{click:async()=>{const r=await api('/api/roots',{action:'add',path:inp.value});toast(bt(r.message));setTab('projects')}}},tr('Einlesen')),
   el('button',{class:'b',on:{click:async()=>{await api('/api/roots',{action:'scan'});setTab('projects')}}},tr('Neu einlesen'))))}
async function projects(){
 const token=RENDER_TOKEN;
 // AP13: Kein clientseitiger Token-Zwang mehr. Die Berechtigung prüft der
 // Server (Session-Cookie oder Token); ohne Berechtigung entscheidet boot()
 // über die Anmeldekarte, und die Anfrage scheitert strukturiert.
 const render=async()=>{const ps=await api('/api/projects');
  const tb=el('table',{},el('tr',{},...[tr('Projekt'),tr('Typ'),tr('Branch'),tr('Offen'),tr('Änd.'),tr('Lauf'),tr('Letzter Commit')].map(h=>el('th',{},h))));
  ps.forEach(p=>tb.append(el('tr',{class:'row',on:{click:()=>detail(p.name).catch(showErr)}},el('td',{},p.name,p.init?null:el('span',{class:'warn'},' ●')),el('td',{},p.type),el('td',{},p.branch),
   el('td',{class:p.open?'warn':'ok'},p.open),el('td',{},p.dirty),el('td',{},el('span',{class:'pill '+(p.running?'run':'')},p.running?tr('läuft'):'-'),p.pause_after?el('span',{class:'pill warn',title:tr('Nach dem aktuellen Arbeitspaket wird kein neues gestartet')},tr(' Pause')):null),el('td',{class:'mut'},p.last))));
  const rc=await rootsCard();
  if(renderStale(token))return;
 main.replaceChildren(el('div',{class:'card'},ps.length?tb:el('span',{class:'mut'},tr('Keine Projekte gefunden. Entwicklungsordner unten hinzufügen.')),ps.some(p=>!p.init)?el('div',{class:'warn',style:'margin-top:8px'},tr('● = noch nicht für vibe vorbereitet (Projekt öffnen → „Für vibe vorbereiten“)')):null),rc,newForm())};
 await render();let busy=false;timer=setInterval(async()=>{if(busy||document.hidden||tab!=='projects'||document.activeElement.matches('input,textarea,select'))return;busy=true;try{await render()}catch(e){}finally{busy=false}},5000)}
function newForm(){const types=el('select',{});api('/api/types').then(t=>t.forEach(x=>types.append(el('option',{},x))));
 const nm=el('input',{placeholder:tr('projektname (a-z, 0-9, -)')}),tp=el('input',{placeholder:tr('nur Android: Vorlage aus "android create --list"')});
 const gu=el('input',{placeholder:'https://github.com/owner/name.git','aria-label':tr('GitHub-Adresse zum Auschecken')});
 return el('div',{class:'card',id:'nf'},el('b',{},tr('Neues Projekt (im Standardordner)')),el('div',{class:'grid'},el('div',{},el('label',{},tr('Name')),nm),el('div',{},el('label',{},tr('Typ')),types)),el('label',{},tr('Android-Vorlage')),tp,
  el('label',{},tr('Oder aus GitHub auschecken')),gu,
  el('div',{class:'mut'},tr('Nach dem Anlegen öffnet der Projektassistent die fachlichen Schritte und legt SPEC.md sowie fehlende Grundlagen an. Beim Auschecken gilt die lokale vibe-Konfiguration dieses Rechners; aktive Agenten werden auf die lokal konfigurierten Agenten angepasst.')),
  el('div',{class:'bar'},el('button',{class:'b p',on:{click:async()=>{const r=await api('/api/new',{name:nm.value,type:types.value,tpl:tp.value});toast(bt(r.message));if(r.ok){DTAB='assistent';detail(nm.value).catch(showErr)}else setTab('projects')}}},tr('Anlegen und Assistent öffnen')),
   el('button',{class:'b',type:'button',on:{click:async()=>{const r=await api('/api/clone',{url:gu.value,name:nm.value});toast(bt(r.message)||'');if(r.ok&&r.project){await projects();setTimeout(()=>detail(r.project).catch(showErr),800)}else setTab('projects')}}},tr('Aus GitHub auschecken'))))}
window.DTAB = 'arbeit';
const DTABS=[['arbeit','Arbeit'],['ausgabe','Ausgabe'],['assistent','Assistent'],['einstellungen','Einstellungen']];
function tile(k,v,tone){return el('div',{class:'tile'},el('div',{class:'k'},k),el('div',{class:'v'+(tone?' '+tone:'')},String(v)))}
function tabPanel(key,...c){return el('section',{class:'tabpanel',role:'tabpanel',id:'panel-'+key,'data-panel':key,'aria-labelledby':'tab-'+key,hidden:''},...c)}
function showDetailTab(key,panels,btns,focus){DTAB=key;
 DTABS.forEach(([k])=>{const on=k===key;btns[k].setAttribute('aria-selected',on?'true':'false');btns[k].tabIndex=on?0:-1;panels[k].hidden=!on});
 if(key!=='ausgabe')exitLogFull();
 /* B20: Beim Öffnen der Ansicht die Vorschaufenster an den Fuß setzen. Die
    Logs können gefüllt worden sein, während das Panel noch verborgen war;
    dann war scrollHeight=0 und die Autoscroll-Logik in setText/feedMain
    konnte nicht zum Fuß scrollen. */
 if(key==='ausgabe'){
  if(LOG&&LOG.card.isConnected)LOG.fit();
  panels[key].querySelectorAll('[data-agent-view] .bv-log').forEach(p=>{p.scrollTop=p.scrollHeight})}
 if(focus&&btns[key])btns[key].focus()}
function detailTabs(panels){const btns={},list=el('div',{class:'tabs',role:'tablist','aria-label':tr('Projektbereiche')});
 DTABS.forEach(([k,label])=>{const b=el('button',{type:'button',role:'tab',id:'tab-'+k,'aria-controls':'panel-'+k},tr(label));
  b.addEventListener('click',()=>showDetailTab(k,panels,btns));btns[k]=b;list.append(b)});
 list.addEventListener('keydown',e=>{const keys=DTABS.map(d=>d[0]);const i=Math.max(0,keys.indexOf(DTAB));let n=null;
  if(e.key==='ArrowRight')n=(i+1)%keys.length;else if(e.key==='ArrowLeft')n=(i-1+keys.length)%keys.length;
  else if(e.key==='Home')n=0;else if(e.key==='End')n=keys.length-1;else return;
  e.preventDefault();showDetailTab(keys[n],panels,btns,true)});
 showDetailTab(DTAB in panels?DTAB:'arbeit',panels,btns);
 return {list,btns}}
async function detail(name){
 RENDER_TOKEN++;const token=RENDER_TOKEN;
 CURRENT_PROJECT=name;
 clearInterval(timer);if(es){es.close();es=null}exitLogFull();LOG=null;window.scrollTo(0,0);
 const d=await api('/api/project?name='+encodeURIComponent(name));
 const isPi=(await harnessSelected())==='pi';
 const runPill=el('span',{id:'runstate',class:'pill '+(d.running?'run':''),title:d.running?tr('Der Paket-Läufer ist aktiv.'):tr('Der Agentenlauf ist beendet.')},d.running?tr('läuft'):tr('gestoppt'));
 const refreshRun=async()=>{const s=await api('/api/run-state?name='+encodeURIComponent(name));
  runPill.textContent=s.running?tr('läuft'):tr('gestoppt');runPill.className='pill '+(s.running?'run':'');
  runPill.title=s.running?tr('Der Paket-Läufer ist aktiv.'):tr('Der Agentenlauf ist beendet.');return s};
 const act=(p,b)=>async()=>{const r=await api(p,b);toast(bt(r.message));detail(name).catch(showErr)};
 let openTab=()=>{};
 const itemsCard=openPackagesCard(d,name);
 const fact=(k,v)=>el('div',{class:'factrow'},el('span',{class:'mut'},k),el('span',{},String(v)));
 const factsCard=el('div',{class:'card'},el('b',{},tr('Projekt')),fact(tr('Pfad'),d.path),fact(tr('Typ'),d.type),fact(tr('Branch'),d.branch),fact(tr('Letzter Commit'),d.last||'—'),fact(tr('Vorbereitet'),d.init?tr('ja'):tr('nein')));
 const startVerify=mode=>async()=>{openTab('ausgabe');const r=await api('/api/verify',{name,mode});toast(bt(r.message));if(r.ok)stream('verify')};
 const checksCard=el('div',{class:'card'},el('b',{},tr('Prüfungen')),
  el('div',{class:'mut'},tr('quick prüft Struktur und Sicherheit, package führt die Paketprüfung aus (VERIFY_PACKAGE), full zusätzlich Unit- und Browsertests. Die Ausgabe erscheint im Bereich „Ausgabe“.')),
  el('div',{class:'bar'},el('button',{class:'b',type:'button',on:{click:startVerify('quick')}},tr('Prüfung quick')),
   el('button',{class:'b',type:'button',on:{click:startVerify('package')}},tr('Prüfung package')),
   el('button',{class:'b',type:'button',on:{click:startVerify('full')}},tr('Prüfung full')),
   isPi?null:el('a',{href:OC_URL,target:'_blank'},tr('opencode-Weboberfläche'))));
 const tsel=el('select',{});api('/api/types').then(t=>t.forEach(x=>{const o=el('option',{},x);if(x===d.type)o.selected=true;tsel.append(o)}));
 const initCard=d.init?null:el('div',{class:'card warnbox'},el('b',{class:'warn'},tr('Noch nicht für vibe vorbereitet')),el('div',{class:'mut'},tr('Ergänzt fehlende Dateien (AGENTS.md, .vibe/project.env) und sichert .vibe/ über die .gitignore ab. Vorhandenes wird nie überschrieben, es wird nichts committet.')),
  el('div',{class:'bar'},tsel,el('button',{class:'b p',type:'button',on:{click:act('/api/init',{name,type:tsel.value})}},tr('Für vibe vorbereiten'))));
 const head=el('div',{class:'bar detailbar'},
  el('button',{class:'b',type:'button',on:{click:()=>setTab('projects')}},tr('← zurück')),
  el('div',{class:'dhead'},el('h2',{},name),runPill,el('span',{class:'mut dmeta',title:d.path},d.type+' · '+d.branch+' · '+d.dirty+tr(' Änderungen · ')+d.path)),
  el('div',{class:'bar dactions'},
   d.dirty?el('button',{class:'b',type:'button',on:{click:function(){askInline(this,tr('Nicht committete Änderungen bleiben unverändert. Lauf trotzdem starten?'),tr('Trotz Änderungen starten'),async()=>{const r=await api('/api/run',{name,keep_changes:true});toast(bt(r.message));detail(name).catch(showErr)})}}},tr('Trotz Änderungen starten')):null,
   el('button',{class:'b p',type:'button',on:{click:act('/api/run',{name})}},tr('Agentenlauf starten')),el('button',{class:'b',type:'button',on:{click:act('/api/stop',{name})}},tr('Stoppen'))));
 const tiles=el('div',{class:'tiles'},tile(tr('Offene Arbeitspakete'),d.items.length,d.items.length?'warn':'ok'),tile(tr('Änderungen'),d.dirty,d.dirty?'warn':'ok'),tile(tr('Branch'),d.branch,'small'),tile(tr('Letzter Commit'),d.last||'—','small'));
 const L=logView(d,()=>stream('run'));
 /* B11: Die Ausgabeansicht wird von Grund auf neu aufgebaut. Sie zeigt den
    Hauptagenten und jeden laufenden Subagenten gleichzeitig; beendete
    Subagenten verschwinden. Die frühere Protokollkarte bleibt nur als
    Rückfall für Projekte ohne Agentenlauf (und für Prüfungsläufe) bestehen. */
 const O=outputView(name,d,isPi);
 const sessionsCardView=await sessionsCard(name);
 const ausgabePanel=tabPanel('ausgabe');
 let outputMode='';
 let outputPinned='';
 function setOutputMode(mode){
  if(mode===outputMode)return;
  outputMode=mode;
  ausgabePanel.classList.toggle('bv-agent',mode==='agent');
  if(mode==='agent')ausgabePanel.replaceChildren(O.card);else ausgabePanel.replaceChildren(L.card);
  if(mode==='legacy')L.fit();else O.fit()}
 const panels={arbeit:tabPanel('arbeit',tiles,el('div',{class:'grid'},
   el('div',{},itemsCard,ticketCard(d,name),ticketFormCard(d,name),feedbackCard(d,name),bugFormCard(d,name),feedbackFormCard(d,name)),
   el('div',{},pauseCard(d,name),sessionsCardView,autonomousCard(d,name),checksCard,factsCard))),
  ausgabe:ausgabePanel,
  assistent:tabPanel('assistent',guideCard(name)),
  einstellungen:tabPanel('einstellungen',settingsPanel(d,name,isPi))};
 const tabs=detailTabs(panels);
 openTab=k=>showDetailTab(k,panels,tabs.btns);
 if(renderStale(token))return;
 main.replaceChildren(...[head,initCard,tabs.list,panels.arbeit,panels.ausgabe,panels.assistent,panels.einstellungen].filter(Boolean));
 setOutputMode('legacy');
 let streamKind='run';
 function stream(kind){if(es)es.close();streamKind=kind;L.clear();O.clearMain();
  if(kind==='verify'){outputPinned='verify';setOutputMode('legacy')}else{outputPinned='';}
  es=new EventSource('/api/stream?name='+encodeURIComponent(name)+'&kind='+kind+'&t='+encodeURIComponent(T));
  es.onmessage=ev=>{const text=JSON.parse(ev.data).join('\n')+'\n';L.feed(text);O.feedMain(text)}}
 function applyAgents(data){
  if(outputPinned==='verify'){setOutputMode('legacy');return}
  const running=!!(data&&data.running),session=String((data&&data.session)||'');
  setOutputMode(running||session?'agent':'legacy');
  O.sync(data)}
 async function pollAgents(){try{applyAgents(await api('/api/subagents?name='+encodeURIComponent(name)))}catch(e){}}
 stream('run');refreshRun().catch(()=>{});pollAgents();
 let runBusy=false,agentsBusy=false;
 timer=setInterval(async()=>{
  if(!runBusy&&!document.hidden){runBusy=true;try{await refreshRun()}catch(e){}finally{runBusy=false}}
  if(!agentsBusy&&!document.hidden){agentsBusy=true;try{await pollAgents()}catch(e){}finally{agentsBusy=false}}
 },2000)}
function pauseCard(d,name){
 const active=!!d.pause_after;
 const btn=el('button',{class:'b'+(active?' p':''),on:{click:async()=>{const r=await api('/api/pause',{name,action:active?'off':'on'});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},active?tr('Pause aufheben'):tr('Nach aktuellem Paket anhalten'));
 return el('div',{class:'card'},el('div',{class:'bar'},el('b',{},tr('Arbeitspaket-Pause')),el('span',{class:'pill '+(active?'warn':'mut')},active?tr('Pause angefordert'):tr('keine Pause')),btn),
  el('div',{class:'mut'},tr('Der laufende Agent wird nicht unterbrochen. Nach dem aktuellen Arbeitspaket startet der Läufer kein neues Paket; die Anforderung gilt einmalig und wird beim Anhalten verbraucht.')))}
function autonomousCard(d,name){
 const active=!!d.autonomous;
 const btn=el('button',{class:'b'+(active?'':' p'),type:'button',on:{click:async()=>{const r=await api('/api/autonomous',{name,action:active?'off':'on'});toast(bt(r.message));if(r.ok)detail(name).catch(showErr)}}},active?tr('Autonomen Modus ausschalten'):tr('Autonomen Modus einschalten'));
 return el('div',{class:'card',id:'autonomous'},el('div',{class:'bar'},el('b',{},tr('Autonomer Modus')),el('span',{class:'pill '+(active?'warn':'mut')},active?tr('aktiv'):tr('aus')),btn),
  el('div',{class:'mut'},tr('Im autonomen Modus sind Rückfragen nicht möglich; der Agent entscheidet offene Punkte selbst. Rückfragen, die vor dem Einschalten entstanden sind, beantwortet der Agent selbst und dokumentiert die Entscheidung. Die Einstellung lässt sich auch während eines Laufs ändern und gilt nur für dieses Projekt.')))}
/* AP19: Erfasste Sessions im Projektpanel. Die Karte lädt die Liste einmalig
   beim Öffnen (kein Polling) und zeigt Zustand, Agent und lesbare Zeit. */
function sessionTone(state){
  return state==='running'?'run':state==='finished'?'ok':state==='aborted'?'warn':state==='failed'?'bad':'mut'}
function sessionTime(value){
   const n=Number(value);if(!Number.isFinite(n)||n<=0)return '—';
   const date=new Date(n*1000);
   const api=window.VIBE_I18N||window.I18N;
   const loc=api&&typeof api.locale==='function'?api.locale():'en-US';
   try{return new Intl.DateTimeFormat(loc,{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(date)}
   catch(e){const p=x=>String(x).padStart(2,'0');return p(date.getDate())+'.'+p(date.getMonth()+1)+'.'+date.getFullYear()+' '+p(date.getHours())+':'+p(date.getMinutes())}}
async function sessionsCard(name){
  const card=el('div',{class:'card'},el('div',{class:'bar'},el('b',{},tr('Sessions'))));
  let data;
  try{data=await api('/api/sessions?name='+encodeURIComponent(name))}
  catch(e){card.append(el('div',{class:'mut'},tr('Sessions konnten nicht geladen werden: ')+String(e&&e.message||e)));return card}
  const list=Array.isArray(data&&data.sessions)?data.sessions:[];
  const canResume=!!(data&&data.resume_supported)&&!(data&&data.running);
  if(!list.length)card.append(el('div',{class:'mut'},tr('Noch keine erfassten Sessions.')));
  for(const s of list){
    const btn=canResume?el('button',{class:'b',type:'button','aria-label':'Session '+s.session+tr(' fortsetzen'),on:{click:async()=>{
      try{const r=await api('/api/sessions',{name,session:s.session,action:'continue'});
        toast(r&&r.ok?(bt(r.message)||tr('Fortsetzen gestartet.')):tr('Fortsetzen abgelehnt: ')+((r&&r.message)?bt(r.message):tr('Unbekannter Grund.')))}
      catch(e){toast(tr('Fortsetzen nicht gestartet: ')+String(e&&e.message||e))}
    }}},tr('Fortsetzen')):null;
    const attachment=(s.package_id||s.worktree_path)?el('span',{class:'mut','data-attachment':''},tr('Paket ')+String(s.package_id||'?')+tr(' · Arbeitskopie ')+String(s.worktree_path||'?')):null;
    card.append(el('div',{class:'bar','data-session':String(s.session)},
      el('span',{class:'pill '+sessionTone(s.state)},bt(s.state_label||s.state||'?')),
      el('span',{},' '+s.session),
      el('span',{class:'mut'},s.agent||'?'),
      el('span',{class:'mut'},sessionTime(s.last_seen)),attachment,btn));
  }
  if(list.length&&data&&data.resume_supported===false)
    card.append(el('div',{class:'mut'},tr('Fortsetzen ist bei Pi nicht möglich (--no-session): Pi läuft ohne fortsetzbare Session.')));
  return card}

/* ES-module bridge: publish the top-level names for the classic-style
   cross-file globals used by the other app modules. */
export { header, harnessSelected, rootsCard, projects, newForm, DTABS, tile, tabPanel, showDetailTab, detailTabs, detail, pauseCard, autonomousCard, sessionTone, sessionTime, sessionsCard };
Object.assign(window, { header, harnessSelected, rootsCard, projects, newForm, DTABS, tile, tabPanel, showDetailTab, detailTabs, detail, pauseCard, autonomousCard, sessionTone, sessionTime, sessionsCard });
