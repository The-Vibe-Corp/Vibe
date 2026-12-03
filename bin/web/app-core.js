/* App core — shared DOM/API helpers, translation bridge and render state.
 * Sliced from the classic app.js (GH-149) without renaming anything. */

const OC_URL=(document.querySelector('meta[name="vibe-opencode-url"]')||{}).content||'';
/* AP13: Der Token kommt nur aus dem #t=-Hash und wird ausschließlich im
   Speicher gehalten. Beim ersten Laden tauscht boot() ihn gegen einen
   Session-Cookie ein (POST /api/login), damit ein Neuladen ohne Hash
   angemeldet bleibt. Der frühere Weg über sessionStorage entfällt bewusst:
   Er hielt das Geheimnis dauerhaft im Browser-Speicher. */
const T=(()=>{const m=location.hash.match(/t=([^&]+)/);if(m)history.replaceState(null,'',location.pathname);return m?m[1]:''})();
function errText(j,status){const e=j&&j.error;return (e&&(e.message||e))||(j&&j.message)||('HTTP '+status)}
async function api(p,body){const o=body?{method:'POST',headers:{'X-Token':T,'Content-Type':'application/json'},body:JSON.stringify(body)}:{headers:{'X-Token':T}};
 const r=await fetch(p,o);const j=await r.json().catch(()=>({}));if(!r.ok&&!body)throw new Error(errText(j,r.status));return j}
function el(t,a={},...c){const e=document.createElement(t);for(const[k,v]of Object.entries(a)){if(k==='on')for(const[ev,f]of Object.entries(v))e.addEventListener(ev,f);else if(k==='class')e.className=v;else if(k==='value')e.value=v;else{e.setAttribute(k,v);
   if(v&&v.__i18n){(e.__i18nAttrs=e.__i18nAttrs||{})[k]=v.__i18n}}}
 for(const x of c.flat())if(x!==null&&x!==undefined&&x!==false){
   const n=x.nodeType?x:document.createTextNode(String(x));
   if(x&&x.__i18n)n.__i18n=x.__i18n;
   e.append(n)}return e}
const main=document.getElementById('main'),nav=document.getElementById('nav'),srvbox=document.getElementById('srv');window.tab = 'projects';
window.es = null;
window.timer = null;
window.LOG = null;
/* AP21: tr() delegates to i18n.js. 'tr' avoids shadowing by local t variables. */
function tr(key,vars){
 const api=window.VIBE_I18N||window.I18N;
 const value=api&&typeof api.t==='function'?api.t(key,vars):String(key);
 /* Boxed String: Traeger fuer den Ursprungsschluessel. el() markiert damit
    nur wirklich aus Woerterbuchern stammende Textknoten/Attribute. */
 const boxed=new String(value);boxed.__i18n={key:key,vars:vars};return boxed}
function setTx(node,value){node.textContent=value;
 if(value&&value.__i18n){node.__i18n=value.__i18n;node.__i18nOwn=true}}
window.CURRENT_PROJECT = null;

/* AP21 v2: Rendering-Renns. Asynchrone globale Renderer ersetzen main();
   ein Render, das zuerst terminiert, darf nicht einen neueren Render
   kaputtmachen (Beispiel: ein Agents-Render, das nach einem schnellen
   Navigationswechsel in die Projektdetail rendert und das Detail wegwischt).
   RENDER_TOKEN wird bei jedem Start eines Renderers/setTab/rerenderView
   erhöht; Renderer prüfen vor dem main.replaceChildren, ob sie noch aktuell
   sind — ist ein neueres Render gestartet, wird dieses Rendering übersprungen. */
window.RENDER_TOKEN = 0;
function renderStale(token){return token!==RENDER_TOKEN}

function bt(value){
 const text=String(value==null?'':value);if(!text)return text;
 const api=window.VIBE_I18N||window.I18N;
 /* Backend-Texte sind deutsch: in deutschem Modus unverändert anzeigen. */
 if(!api||api.current()!=='en')return text;
 if(STATE_LABELS[text])return STATE_LABELS[text];
 if(MESSAGE_MAP[text])return MESSAGE_MAP[text];
 if(api.DICTS&&api.DICTS.en&&Object.prototype.hasOwnProperty.call(api.DICTS.en,text))return tr(text);
 let out=text;
 MESSAGE_PHRASES.forEach(([from,to])=>{out=out.split(from).join(to)});
 Object.keys(DOCTOR_LABELS).forEach(k=>{if(out===k)out=DOCTOR_LABELS[k]});
 DOCTOR_PATTERNS.forEach(([re,to])=>{out=out.replace(re,to)});
 return out}
function gt(value){
 const text=String(value==null?'':value);if(!text)return text;
 const api=window.VIBE_I18N||window.I18N;
 if(!api||api.current()!=='en')return text;
 return GUIDE_TEXT[text]||text}
function showErr(e){main.replaceChildren(el('div',{class:'card err'},el('b',{class:'bad'},tr('Fehler: ')),String(e&&e.message||e)),el('button',{class:'b',on:{click:()=>setTab('projects')}},tr('← zur Projektliste')))}

/* ES-module bridge: publish the top-level names for the classic-style
   cross-file globals used by the other app modules. */
export { OC_URL, T, errText, api, el, main, nav, srvbox, tr, setTx, renderStale, bt, gt, showErr };
Object.assign(window, { OC_URL, T, errText, api, el, main, nav, srvbox, tr, setTx, renderStale, bt, gt, showErr });
