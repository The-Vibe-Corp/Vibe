# Set up OpenCode

OpenCode is the harness that Vibe uses to run agents. Vibe plans, starts, monitors, and verifies the work; OpenCode drives the AI models and does the programming. The setup assistant at `#/setup` asks for OpenCode only as the harness.

## Install

Install OpenCode with npm:

```bash
npm install -g @opencode/cli
```

Alternatively, install the system package provided by your distribution. If the global npm install fails for lack of write permissions (for example on `/usr/local`), the setup assistant offers a user-local install with `npm install -g @opencode/cli --prefix ~/.local`. Check the installed version:

```bash
opencode --version
```

If an older 1.x installation is present, remove the legacy package first:
both packages provide the same `opencode` command, so npm refuses to
overwrite it.

```bash
npm uninstall -g opencode-ai
npm install -g @opencode/cli
```

Vibe probes the version at startup and in `vibe doctor`. Without a readable version Vibe does not start OpenCode, does not list models, and does not run writing MCP actions. Upstream documentation is available at <https://opencode.ai/docs/>.

## Connect a provider

OpenCode needs access to at least one model provider. During first start, the OpenCode step offers a searchable provider explorer: search or choose a provider, then paste the API key from that provider's account. The list comes from OpenCode's local models.dev cache (`$XDG_CACHE_HOME/opencode/models.json`, then `$HOME/.cache/opencode/models.json`) with an embedded fallback when no cache exists; catalog names keep their original spelling and are never translated. Vibe supports two connection paths:

- **API key through the Vibe vault.** In the setup explorer, enter the key for the chosen provider; Vibe stores it encrypted in the vault. The CLI remains available: `vibe keys add <name> --provider <provider>` reads the key with hidden input and stores it encrypted; `vibe keys select <name>` selects it for the next run. Do not pass the secret as `--secret` on the command line.
- **OAuth sign-in through OpenCode.** Run `opencode auth login` (or `/connect` inside OpenCode) and complete the provider's sign-in. Vibe does not perform the OAuth login itself; it reads the existing connection with `opencode auth list`.

After connecting, the OpenCode step is ready; choosing a model is optional. The optional model list in the assistant's OpenCode step (`#/setup/opencode`) is collapsed by default, and `vibe models` lists the available models. Only models from connected providers are selectable; other providers stay disabled with a reason.

## Sandbox and OAuth tokens

- With an active sandbox, an expired OAuth token may not be renewable. An API key in the vault is more robust for unattended runs.
- OAuth tokens and API keys stay outside the repository. Vibe stores keys encrypted in its runtime data and never writes them to project files, agent files, logs, error messages, or command-line arguments.
- Provider names and model IDs keep their original spelling and are never translated.

See also [Installation](INSTALLATION.md), [Models](MODELS.md), and [Security](SECURITY.md).
