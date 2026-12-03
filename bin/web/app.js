/* Classic dashboard entry (GH-149).
 *
 * The former single-file app.js is split into real ES modules. This entry
 * imports them in their original execution order and then runs the top-level
 * browser wiring that used to follow the definitions. The modules publish
 * their top-level names on `window`, so the existing bare cross-file globals
 * (main, el, tr, api, toast, ...) keep working unchanged.
 */
import './app-core.js';
import './app-state.js';
import './app-ui.js';
import './app-api.js';
import './app-router.js';
import './app-views.js';
import './app-shell.js';

/* Bootstrap statements kept in their original order. */
NAV_TABS.forEach(([k,l])=>nav.append(el('button',{'data-t':k,on:{click:()=>setTab(k)}},tr(l))));
document.body.append(toastBox);
pollQuestions();
setInterval(pollQuestions,3000);
window.addEventListener('keydown',e=>{if(e.key==='Escape')exitLogFull()});
window.addEventListener('resize',()=>{if(LOG)LOG.fit()});
window.addEventListener('unhandledrejection',e=>showErr(e.reason));
window.addEventListener('vibe:langchange',()=>{
 const api=window.VIBE_I18N||window.I18N;if(!api)return;
 retranslateDOM();
 qbox.setAttribute('aria-label',tr('Rückfragen'));
 setTimeout(rerenderView,30);
});
boot();
