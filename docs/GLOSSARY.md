# Glossary

Technical terms used in the Vibe interface, explained in plain language.
The same definitions are available in the dashboard at `#/glossary` and in
German in `docs/handbuch.md`.

| Term | Meaning |
| --- | --- |
| Harness | The program that drives the AI models and works inside the project. Vibe currently uses OpenCode. |
| OpenCode | A program for AI-assisted programming. Vibe starts and monitors it. |
| Provider | The company where you use AI models, e.g. with an API key. |
| API key | A secret access code that lets OpenCode use models at your provider. |
| Model | The AI model that does the work. It differs in quality, speed and price. |
| Agent | A role with fixed instructions, e.g. programmer or reviewer. |
| Team | A combination of agents, optionally with its own model per agent. |
| Work package | A bounded task with a goal and acceptance criteria. |
| Run | One pass in which an agent works on a work package. |
| Runner | The part of Vibe that coordinates packages, work folders, checks and completion. |
| Worktree | A separate working folder for a package so your main checkout stays untouched. |
| Verification and gate | Automatic checks that must pass before a package counts as done. |
| MCP | An interface that lets agents use additional tools. |
| Sandbox | A protective boundary that only lets the agent write to permitted folders. |
| Setup assistant | The guided first-run flow at `#/setup` with six steps from the system check to the first work package. |
| OAuth token | A temporary sign-in token from a provider or from OpenCode. It is stored outside the repository and never appears in logs or command-line arguments. |
| Workspace | The folder where Vibe keeps settings and runtime data. It is separate from project sources. |
| Pull request and merge | The proposal to apply the change, and the actual application. |

## Term help in the interface

- Terms in the interface have a dotted underline. Hovering or focusing them
  shows their explanation; clicking, tapping, or pressing Enter/Space toggles
  the explanation, and Escape closes it.
- Every explanation links to the glossary. The first occurrence of a term is
  marked once per view.
- The interface and the glossary are available in German and English.
