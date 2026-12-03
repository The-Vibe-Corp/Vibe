/* App shell views — MCP, environment, login, security and language refresh. */

/* ---------- MCP-Tools ---------- */
async function mcp(){const token=RENDER_TOKEN;const d=await api('/api/mcp');
 const isPi=(await harnessSelected())==='pi';
 const tb=el('table',{},el('tr',{},...[tr('Name'),tr('Geltung'),tr('Typ'),tr('Ziel'),tr('aktiv'),''].map(h=>el('th',{},h))));
 d.servers.forEach(s=>{ if(s.error){tb.append(el('tr',{},el('td',{colspan:'6',class:'bad'},s.scope+tr(': Konfiguration nicht lesbar: ')+s.error)));return}
  tb.append(el('tr',{},el('td',{},s.name),el('td',{},s.scope==='global'?el('span',{class:'pill ok'},'global'):el('span',{class:'pill'},tr('Projekt: ')+s.scope)),el('td',{},s.type),el('td',{class:'mut'},s.target),el('td',{},badge(s.enabled?'ja':'nein')),
   el('td',{},el('div',{class:'bar',style:'margin:0'},el('button',{class:'b',on:{click:async()=>{const r=await api('/api/mcp',{action:'test',scope:s.scope,name:s.name});mcpResult(r)}}},tr('Testen')),
    el('button',{class:'b',on:{click:()=>mcpForm(s.scope,s.name).catch(showErr)}},tr('Bearbeiten')),
    el('button',{class:'b',on:{click:async()=>{const r=await api('/api/mcp',{action:'toggle',scope:s.scope,name:s.name});toast(s.name+' '+bt(r.message));mcp().catch(showErr)}}},s.enabled?tr('Ausschalten'):tr('Einschalten'))))))});
 const layouts=[...new Set(d.servers.filter(s=>s.layout).map(s=>s.scope+': '+s.layout+' → '+s.path))];
 if(renderStale(token))return;
 main.replaceChildren(el('div',{class:'card'},el('div',{class:'bar'},el('b',{},tr('MCP-Server (Model Context Protocol)')),el('button',{class:'b p',on:{click:()=>mcpForm(null,null).catch(showErr)}},tr('Neuer MCP-Server'))),
  d.servers.length?tb:el('span',{class:'mut'},tr('Keine MCP-Server konfiguriert.')),
  el('div',{class:'mut',style:'margin-top:8px'},tr('MCP-Server geben dem Agenten zusätzliche Werkzeuge (z. B. Notizen, Datenbanken, Dokumentation). Die Werkzeuge belegen Kontext und kosten dadurch Tokens: nur aktivieren, was gebraucht wird. Geheimnisse (Token, Schlüssel) werden hier maskiert; beim Speichern bleiben sie unverändert.')),
  el('div',{class:'mut'},tr('Verbindungstest: startet bei local ein Programm und stellt bei remote eine Netzverbindung her. Unterstützt werden local (stdio) und remote (Streamable HTTP); andere Transporte werden nicht getestet. Geprüft werden nur initialize und tools/list, keine fachlichen Werkzeuge. OAuth: vibe führt keine Anmeldung durch und liest keine Tokens. ')+(isPi?tr('Bei Pi werden MCP-Server vom Agentenlauf nicht eingebunden; die Konfiguration richtet sich auf opencode aus.'):tr('Bei OAuth-Servern zuerst „opencode mcp auth“ ausführen.'))),
  layouts.length?el('div',{class:'mut'},tr('Konfigurationsdateien: ')+layouts.join(' | ')):null),el('div',{id:'mcpres'}))}
function mcpResult(r,into){const t=r.result;const box=into||document.getElementById('mcpres');if(!box)return toast(bt(r.message));
 box.replaceChildren(el('div',{class:'card '+(t&&t.ok?'':'err')},el('b',{class:t&&t.ok?'ok':'bad'},t?(t.ok?tr('Test bestanden'):tr('Test fehlgeschlagen')):tr('Fehler')),r.ok?null:el('div',{class:'bad'},bt(r.message)),
  t&&t.warning?el('div',{class:'warn'},tr('Hinweis: ')+t.warning):null,
  t&&t.transport?el('div',{class:'mut'},tr('Transport: ')+t.transport):null,
  t&&t.category?el('div',{class:'mut'},tr('Fehlerart: ')+t.category):null,
  t&&t.server&&t.server.name?el('div',{class:'mut'},tr('Server: ')+t.server.name+' '+(t.server.version||'')):null,...(t?t.steps.map(s=>el('div',{class:'mut'},'✓ '+s)):[]),...(t&&t.notes?t.notes.map(n=>el('div',{class:'mut'},'ℹ '+n)):[]),
  t&&t.error?el('div',{class:'bad'},t.error):null,t&&t.hint?el('div',{class:'warn'},tr('Hinweis: ')+t.hint):null,
  t&&t.tools&&t.tools.length?el('div',{},el('b',{},t.tools.length+tr(' Werkzeuge')),el('ul',{class:'l'},t.tools.map(x=>el('li',{},el('b',{},x.name),x.description?' – '+x.description:'')))):null))}
const lines=s=>s.split('\n').map(x=>x.trim()).filter(Boolean);
const kv=(s,sep)=>{const o={};lines(s).forEach(l=>{const i=l.indexOf(sep);if(i>0)o[l.slice(0,i).trim()]=l.slice(i+1).trim()});return o};
const unkv=(o,sep)=>Object.entries(o||{}).map(([a,b])=>a+sep+b).join('\n');
async function mcpForm(scope,name){const d=await api('/api/mcp');let e={type:'local',command:[],enabled:true},digest=null;
 if(name){const loaded=await api('/api/mcp_entry?scope='+encodeURIComponent(scope)+'&name='+encodeURIComponent(name));e=loaded.entry;digest=loaded.digest}
 const isNew=!name;const nm=el('input',{value:name||'',placeholder:tr('name (Buchstaben, Ziffern, _ -)')});
 const sc=el('select',{},el('option',{value:'global'},tr('global (alle Projekte)')),...d.projects.map(p=>el('option',{value:p},tr('Projekt: ')+p)));sc.value=scope||'global';if(!isNew)sc.setAttribute('disabled','disabled');
 const ty=el('select',{},el('option',{value:'local'},tr('local (Programm starten, stdio)')),el('option',{value:'remote'},'remote (URL, Streamable HTTP)'));ty.value=e.type||'local';
 const cmd=el('textarea',{rows:4,placeholder:tr('ein Argument pro Zeile, z. B.\nnpx\n-y\n@modelcontextprotocol/server-everything')});cmd.value=(e.command||[]).join('\n');
 const envv=el('textarea',{rows:3,placeholder:tr('NAME=Wert (eine pro Zeile; {env:VARIABLE} erlaubt)')});envv.value=unkv(e.environment,'=');
 const cwd=el('input',{value:e.cwd||'',placeholder:'optional'});
 const url=el('input',{value:e.url||'',placeholder:'https://…/mcp'});
 const hdr=el('textarea',{rows:3,placeholder:tr('Name: Wert (eine pro Zeile, z. B. Authorization: Bearer {env:TOKEN})')});hdr.value=unkv(e.headers,': ');
 const noauth=el('input',{type:'checkbox'});noauth.checked=e.oauth===false;
 const en=el('input',{type:'checkbox'});en.checked=e.enabled!==false;
 const to=el('input',{value:String(e.timeout||''),placeholder:tr('ms, Standard 30000')});
 const loc=el('div',{},el('label',{},tr('Befehl (Programm und Argumente)')),cmd,el('label',{},tr('Umgebungsvariablen')),envv,el('label',{},tr('Arbeitsordner')),cwd);
 const rem=el('div',{},el('label',{},'URL'),url,el('label',{},'Header'),hdr,el('label',{},el('span',{},tr('OAuth abschalten (für Server mit Schlüssel im Header) ')),noauth));
 const show=()=>{loc.style.display=ty.value==='local'?'block':'none';rem.style.display=ty.value==='remote'?'block':'none'};ty.addEventListener('change',show);show();
 const build=()=>{const o={type:ty.value};if(ty.value==='local'){o.command=lines(cmd.value);const ev=kv(envv.value,'=');if(Object.keys(ev).length)o.environment=ev;if(cwd.value.trim())o.cwd=cwd.value.trim()}
  else{o.url=url.value.trim();const hv=kv(hdr.value,':');if(Object.keys(hv).length)o.headers=hv;if(noauth.checked)o.oauth=false;else if(e.oauth&&typeof e.oauth==='object')o.oauth=e.oauth}
  o.enabled=en.checked;if(to.value.trim())o.timeout=parseInt(to.value,10);return o};
 const res=el('div',{});
 const delMcp=isNew?null:el('button',{class:'b d',on:{click:()=>askInline(delMcp,'MCP-Server „'+name+tr('“ löschen?'),tr('Ja, löschen'),async()=>{const r=await api('/api/mcp',{action:'delete',scope,name});toast(bt(r.message));if(r.ok)mcp().catch(showErr)})}},tr('Löschen'));
 main.replaceChildren(el('div',{class:'bar'},el('button',{class:'b',on:{click:()=>mcp().catch(showErr)}},tr('← zurück')),el('h2',{style:'margin:0'},isNew?tr('Neuer MCP-Server'):tr('MCP-Server bearbeiten'))),
  el('div',{class:'card'},el('div',{class:'grid'},el('div',{},el('label',{},tr('Name (Werkzeuge erscheinen mit diesem Präfix)')),nm),el('div',{},el('label',{},tr('Geltung')),sc)),
   el('div',{class:'grid'},el('div',{},el('label',{},tr('Typ')),ty),el('div',{},el('label',{},'Timeout (ms)'),to)),loc,rem,el('label',{},el('span',{},tr('aktiv ')),en),
   el('div',{class:'mut',style:'margin-top:6px'},tr('Maskierte Werte (***) bleiben beim Speichern unverändert. Zum Ändern den ganzen Wert neu eintragen.')),
   el('div',{class:'mut'},tr('Beim Testen wird ein Programm gestartet (local) oder eine Netzverbindung hergestellt (remote). Der Test ruft nur initialize und tools/list auf, keine fachlichen Werkzeuge. OAuth-Anmeldungen führt vibe nicht durch.')),
   el('div',{class:'bar'},el('button',{class:'b p',on:{click:async()=>{const r=await api('/api/mcp',{action:'save',scope:isNew?sc.value:scope,name:nm.value,old_name:isNew?'':name,create:isNew,entry:build(),expected:digest});toast(bt(r.message));if(r.ok)mcp().catch(showErr)}}},tr('Speichern')),
    el('button',{class:'b',on:{click:async()=>{res.replaceChildren(el('div',{class:'mut'},tr('Teste … (kann bis zu einer Minute dauern, z. B. wenn npx Pakete lädt)')));const r=await api('/api/mcp',{action:'test',scope:isNew?sc.value:scope,name:isNew?'':name,entry:build()});mcpResult(r,res)}}},tr('Testen (mit den Werten oben)')),
    delMcp)),res)}
function harnessCard(hs){
 const sel=el('select',{id:'harness-select','aria-label':'Harness'});
 const result=el('div',{});
 const feedback=el('div',{id:'harness-install-feedback',hidden:''});
 const entryNodes=[];
 const setSel=(d)=>{
  // B18: Nicht installierte Harnesses sind deaktiviert — die Auswahl ist
  // per UI nur dann wirksam, wenn das Programm tatsächlich läuft.
  sel.replaceChildren(...d.harnesses.map(h=>{
   const option=el('option',{value:h.harness},
    h.name+' ('+h.harness+')'+(h.installed?'':String(tr(' (nicht installiert)'))));
   if(!h.installed)option.setAttribute('disabled','');
   return option;
  }));
  sel.value=d.selected;
 };
 const installBtn=(h)=>el('button',{class:'b harness-install',id:'harness-install-'+h.harness,type:'button',
  'data-harness':h.harness,on:{click:async()=>{
   try{
    const r=await api('/api/harness',{action:'install',harness:h.harness});
    // Erst Kind, dann Sichtbarkeit: der Test liest die Rückmeldung direkt
    // nach der Sichtbarkeit, nicht nach einem leeren Feedback.
    feedback.replaceChildren(el('span',{class:(r.ok?'ok':'bad')},r.message||''));
    feedback.hidden=false;
    if(r.ok){const fresh=await api('/api/harness');setSel(fresh);drawEntries(fresh)}}
   catch(e){feedback.replaceChildren(el('span',{class:'bad'},String(e&&e.message||e)));feedback.hidden=false;}
  }}},tr('Installieren'));
 const drawEntries=(d)=>{
  entryNodes.forEach(n=>n.remove());
  entryNodes.length=0;
  d.harnesses.forEach(h=>{
   const div=el('div',{class:'mut'},el('b',{},h.name+' ('+h.harness+')'),
    el('span',{class:h.installed?'ok':'bad'},h.installed?tr('Installiert'):tr('Nicht installiert')),
    h.version?el('span',{class:'mut'},' '+tr('Version ')+h.version):null,
    h.hint?el('div',{},h.hint):null,
    h.official?el('div',{},tr('Offiziell: ')+h.official):null,
    h.install_command&&h.install_command.length?el('div',{},tr('Einrichten: ')+h.install_command.join(' ')):null,
    h.installed?null:installBtn(h));
   card.append(div);
   entryNodes.push(div)});
 };
 const use=el('button',{class:'b p',id:'harness-use',on:{click:async()=>{
  use.disabled=true;
  try{const r=await api('/api/harness',{action:'use',harness:sel.value});
   result.replaceChildren(el('span',{class:r.ok?'ok':'bad'},r.message));
   if(r.ok){
    // B18: Neuzeichnung aus dem frischen GET (nicht lokaler Wunschzustand).
    const fresh=await api('/api/harness');setSel(fresh);drawEntries(fresh)}
   else{
    // B18: Ablehnung zeigt die Backend-Meldung und setzt die
    // Auswahlanzeige auf den persistierten Wert zurück.
    const fresh=await api('/api/harness');sel.value=fresh.selected}
   if(r.ok)header()}
  catch(e){result.replaceChildren(el('span',{class:'bad'},String(e&&e.message||e)))}
  finally{use.disabled=false}}}}, tr('Harness verwenden'));
 const card=el('div',{class:'card',id:'harness'},el('b',{},'Harness'),
  el('div',{class:'bar'},el('label',{style:'margin:0'},el('span',{},tr(' Aktiver Harness ')),sel),use),result,feedback,
  el('div',{class:'mut'},tr('Die Auswahl gilt für neue Agentenläufe; laufende Prozesse werden nicht umgestellt. Ohne gespeicherte Auswahl bleibt opencode der Standard.')));
 setSel(hs);
 drawEntries(hs);
 return card}

async function env(){const token=RENDER_TOKEN;const d=await api('/api/doctor');const rel=await api('/api/health');const hs=await api('/api/harness');
 const origin=rel.release_origin==='installation'?'Installation':rel.release_origin==='quelle'?tr('Quelle'):tr('unbekannt');
 if(renderStale(token))return;
 main.replaceChildren(el('div',{class:'card'},el('b',{},'Release'),el('div',{},tr('Version ')+rel.version+(rel.commit?tr(' · Commit ')+rel.commit:'')+' · '+origin)),
  harnessCard(hs),
  el('div',{class:'card'},el('b',{},tr('Umgebungsprüfung')),...d.map(c=>el('div',{},el('span',{class:c.ok?'ok':'bad'},c.ok?'OK   ':tr('FEHL ')),bt(c.label),c.ok||!c.hint?null:el('span',{class:'mut'},'  → '+bt(c.hint))))))}
/* ---------- AP13: Anmeldung und Karte „Zugriffssicherheit“ ---------- */
/* AP13: Ohne Token prüft der Start die Berechtigung direkt am Server und
   zeigt andernfalls die Anmeldekarte. Ein Token aus dem #t=-Hash wird beim
   ersten Laden gegen einen Session-Cookie eingetauscht (POST /api/login),
   damit ein Neuladen ohne Hash angemeldet bleibt. Die Prüfung läuft bewusst
   über eine echte Anfrage statt über clientseitige Annahmen: Nur der Server
   kennt den wirklichen Berechtigungszustand. */
async function boot(){
 try{
  // Token → Session-Cookie tauschen; ohne Token bleibt der Aufruf weg.
  if(T)await api('/api/login',{token:T});
  await api('/api/projects');
  setTab('projects');
 }catch(e){showLogin()}}
function showLogin(){
 const inp=el('input',{type:'password',placeholder:tr('Kennwort oder Token'),'aria-label':tr('Kennwort oder Token')});
 const go=()=>doLogin(inp);
 const btn=el('button',{class:'b p',type:'button',on:{click:go}},tr('Anmelden'));
 inp.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();go()}});
 main.replaceChildren(el('div',{class:'card',id:'login'},el('b',{},tr('Anmeldung')),
  el('div',{class:'mut'},tr('Diese Oberfläche ist geschützt. Bitte Kennwort oder Token eingeben.')),
  el('label',{},tr('Kennwort oder Token')),inp,el('div',{class:'bar'},btn)));
 inp.focus()}
async function doLogin(inp){
 const v=String(inp.value||'').trim();
 if(!v){inp.focus();return}
 // Der Wert wird als Token und als Kennwort angeboten; der Server prüft
 // zuerst das Token und fällt sonst auf das Kennwort zurück. So genügt eine
 // Eingabe für beide Anmeldearten, ohne dass die Oberfläche den Unterschied
 // raten muss. Kennwort und Token erscheinen in keiner Meldung.
 try{const r=await api('/api/login',{token:v,password:v});
  if(r.ok){toast(bt(r.message)||tr('Angemeldet.'));setTab('projects')}
  else toast(bt(r.message)||tr('Anmeldung fehlgeschlagen.'))}
 catch(e){toast(tr('Anmeldung fehlgeschlagen: ')+String(e&&e.message||e))}}
/* AP13: Karte „Zugriffssicherheit“. Sie zeigt den laufenden Zustand (Port,
   Bind-Adresse, Allowlist, Passwortstatus) und speichert Änderungen in
   ui.json; sie wirken erst nach einem Neustart des Dashboards, deshalb der
   dauerhafte Hinweis und die Zusatzwarnung, wenn gespeicherte Werte vom
   laufenden Server abweichen. Der Tab ist bewusst nicht Teil des
   periodischen Pollings: Nach jeder Aktion wird die Ansicht einmalig neu
   geladen. Die Ansicht enthält keine Kennwort- oder Hash-Auskunft. */
async function security(){
 const token=RENDER_TOKEN;
 let s=await api('/api/security');
 const fact=(k,v)=>el('div',{class:'factrow'},el('span',{class:'mut'},k),el('span',{},String(v)));
 const facts=el('div',{});
 const warn=el('div',{class:'warn',hidden:''},tr('Wirksame Änderung steht aus: Der gespeicherte Port oder die Bind-Adresse weicht vom laufenden Server ab. Damit die Änderung greift, das Dashboard neu starten („vibe ui“ beenden und erneut starten).'));
 const portInp=el('input',{inputmode:'numeric',placeholder:tr('neuer Port (leer = unverändert)'),'aria-label':'Port'});
 const bindInp=el('input',{placeholder:tr('neue Bind-Adresse, z. B. 0.0.0.0 (leer = unverändert)'),'aria-label':tr('Bind-Adresse')});
 // „Leer = unverändert": Ein leeres Eingabefeld ändert die gespeicherte
 // Allowlist nicht; sie lässt sich nur über den Knopf „Alle Clients
 // zulassen" leeren.
 const allowInp=el('input',{placeholder:tr('IPs oder Netze, getrennt durch Leerzeichen oder Komma (leer = unverändert)'),'aria-label':tr('IP-Allowlist')});
 const passInp=el('input',{type:'password',placeholder:tr('neues Passwort (mind. 8 Zeichen)'),'aria-label':tr('Neues Passwort')});
 const draw=()=>{
  facts.replaceChildren(
   fact('Port',s.port),fact(tr('Bind-Adresse'),s.bind),
   fact(tr('Allowlist'),(s.allowlist&&s.allowlist.length)?s.allowlist.join(', '):tr('alle Clients erlaubt')),
   fact(tr('Passwort'),s.password_set?tr('gesetzt'):tr('nicht gesetzt')));
  warn.hidden=!s.restart_required;
  removeBtn.hidden=!s.password_set};
 const refresh=async()=>{try{s=await api('/api/security')}catch(e){/* Ansicht bleibt beim letzten Stand */}draw()};
 const saveBtn=el('button',{class:'b p',type:'button',on:{click:async()=>{
  const port=portInp.value.trim();
  if(port&&!/^\d+$/.test(port)){toast(tr('Bitte eine gültige Portnummer eingeben.'));portInp.focus();return}
  const bind=bindInp.value.trim();
  const allow=allowInp.value.trim()?allowInp.value.split(/[\s,]+/).filter(Boolean):[];
  const pw=passInp.value;
  saveBtn.disabled=true;
  try{
   // Leere Felder werden nicht gesendet: Der Server ändert dann nichts.
   // So setzt ein reines Kennwort-Speichern weder Port noch Bind-Adresse
   // noch Allowlist nebenbei zurück.
   const update={action:'save'};
   if(port)update.port=Number(port);
   if(bind)update.bind=bind;
   if(allow.length)update.allowlist=allow;
   const r=await api('/api/security',update);toast(bt(r.message)||'');
   if(r.ok&&pw){const rp=await api('/api/security',{action:'password',password:pw});toast(rp.message||'')}
  }catch(e){toast(tr('Speichern fehlgeschlagen: ')+String(e&&e.message||e))}
  finally{saveBtn.disabled=false}
  portInp.value='';bindInp.value='';allowInp.value='';passInp.value='';
  await refresh()}}},tr('Speichern'));
 const removeBtn=el('button',{class:'b',type:'button',on:{click:()=>askInline(removeBtn,tr('Passwort entfernen? Die Anmeldung mit Token bleibt möglich.'),tr('Ja, entfernen'),async()=>{
  try{const r=await api('/api/security',{action:'password',clear:true});toast(bt(r.message)||'')}
  catch(e){toast(tr('Entfernen fehlgeschlagen: ')+String(e&&e.message||e))}
  await refresh()})}},tr('Passwort entfernen'));
 const clearBtn=el('button',{class:'b',type:'button',on:{click:()=>askInline(clearBtn,tr('Allowlist entfernen? Danach dürfen alle Clients im Netz zugreifen; der lokale Rechner (Loopback) bleibt immer zugelassen.'),tr('Ja, zulassen'),async()=>{
  try{const r=await api('/api/security',{action:'save',allowlist:[]});toast(bt(r.message)||'')}
  catch(e){toast(tr('Zulassen fehlgeschlagen: ')+String(e&&e.message||e))}
  await refresh()})}},tr('Alle Clients zulassen'));
 draw();
 if(renderStale(token))return;
 main.replaceChildren(el('div',{class:'card',id:'security'},el('b',{},tr('Zugriffssicherheit')),facts,
  el('div',{class:'mut'},tr('Änderungen an Port, Bind-Adresse und Allowlist werden in ui.json im Zustandsordner gespeichert und wirken erst nach einem Neustart des Dashboards. Ohne Allowlist sind alle Clients zugelassen; der lokale Rechner (Loopback) bleibt immer zugelassen.')),
  warn,
  el('label',{},'Port'),portInp,
  el('label',{},tr('Bind-Adresse')),bindInp,
  el('label',{},tr('IP-Allowlist')),allowInp,
  el('label',{},tr('Neues Passwort')),passInp,
  el('div',{class:'bar'},saveBtn,clearBtn,removeBtn)))}
/* AP21: Sprachewechsel. retranslateDOM aktualisiert nur Knoten, die von tr()
   stammen (Marker aus el()); Protokoll- und Nutzerdaten bleiben unberuehrt.
   Danach wird die active Ansicht neu gerendert, damit auch zusammengesetzte
   Texte (z. B. „Paket '+id+' verschieben“) vollstaendig umschalten. */
window.RERENDER_BUSY = false;
function retranslateDOM(){
 const walk=node=>{
  if(node.nodeType===3){
   const mark=node.__i18n;
   if(mark&&node.parentNode&&!node.parentNode.closest('[aria-label="Language"]'))
    node.nodeValue=String(tr(mark.key,mark.vars));
   return}
  if(node.nodeType!==1||node.closest('[aria-label="Language"]'))return;
  const own=node.__i18n;
  if(node.__i18nOwn&&own)setTx(node,tr(own.key,own.vars));
  const attrs=node.__i18nAttrs;
  if(attrs)Object.keys(attrs).forEach(a=>{
   const m=attrs[a];node.setAttribute(a,String(tr(m.key,m.vars)))});
  [...node.childNodes].forEach(walk)};
 walk(document.body);
}
function rerenderView(){
 if(RERENDER_BUSY)return;
 RERENDER_BUSY=true;RENDER_TOKEN++;
 try{
  if(CURRENT_PROJECT)Promise.resolve(detail(CURRENT_PROJECT)).catch(()=>{});
  else if(tab)Promise.resolve(({projects,agents,mcp,env,costs,security,settings}[tab])()).catch(()=>{});
 }finally{setTimeout(()=>{RERENDER_BUSY=false},0)}
}

/* ES-module bridge: publish the top-level names for the classic-style
   cross-file globals used by the other app modules. */
export { mcp, mcpResult, lines, kv, unkv, mcpForm, harnessCard, env, boot, showLogin, doLogin, security, retranslateDOM, rerenderView };
Object.assign(window, { mcp, mcpResult, lines, kv, unkv, mcpForm, harnessCard, env, boot, showLogin, doLogin, security, retranslateDOM, rerenderView });
