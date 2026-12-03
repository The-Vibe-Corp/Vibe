/* Nova core entry (GH-149).
 *
 * The former 54 KB nova-core.js is split into real ES modules. This entry
 * imports them in order; the final nova-boot.js tag starts the asynchronous
 * boot. The imports publish the classic-style globals other files rely on.
 */
import './nova-core-base.js';
import './nova-core-shell.js';

/* boot() runs from the final nova-boot.js module after every Nova module has
   registered its view. */
