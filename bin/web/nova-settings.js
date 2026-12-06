/* Nova settings entry (GH-149).
 *
 * The former 96 KB nova-settings.js is split into real ES modules. The
 * side-effect imports publish the existing helpers and register the settings
 * view through NV.views.settings as before.
 */
import './nova-settings-base.js';
import './nova-settings-models.js';
import './nova-settings-teams.js';
import './nova-settings-mcp.js';
