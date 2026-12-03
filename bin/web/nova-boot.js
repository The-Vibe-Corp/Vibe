/* Nova boot entry (GH-149).
 *
 * The new shell starts only after every Nova module has registered its
 * NV.views renderer. Previously nova-core.js called boot() synchronously and
 * relied on the first await; with deferred ES modules that could race the
 * later script tags. This final module keeps the original order and guarantees
 * the asynchronous boot starts after all definitions exist.
 */
boot();
