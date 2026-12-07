# Models and teams

Vibe manages models from multiple providers. Agents carry a default model; **teams** are named combinations of agents that may override the model of individual members. A project selects a default team and may allow a team per work package.

## Model overview

The model table provides an overview and assessment of available models. It includes:

- Model ID
- Provider
- Availability
- Context size
- Image support
- Strengths and weaknesses
- Speed
- Effort
- Data terms
- Price

Unknown values are explicitly marked as unknown. Vibe does not invent model IDs or capabilities.

<img src="screenshots/models-dark.png" alt="Model list in Vibe with model ID, provider, price, source and availability status" width="700">

*The model list: model ID, provider, price, source, and availability status per model, shown with fictional demo data.*

## Keeping model data current

Model data is refreshed on application startup, once per day, and whenever you
press the refresh button in the model list toolbar of the **Models** tab in
**Agents & Teams** (`#/models`, shown when the `models` feature is enabled).

Each refresh rebuilds the list from scratch:

- All models and providers reported by the configured harness are queried.
- Details are retrieved from `https://models.dev/api.json` (or the underlying
  catalogue when unavailable) and matched to the harness model IDs.
- Name, provider, context size, maximum output, image support, release and
  update dates, status and price are stored with their source and date.
- Values no source provides remain explicitly unknown with an explanation.

The result is persisted in `<state>/models-cache.json` with an atomic write, so
it survives restarts and serves later lookups; a cache older than 24 hours
triggers a new refresh. After a successful refresh only models still reported
by the harness are shown, so removed entries disappear and new ones appear.

If several steps fail, all errors appear in one aggregated notification. Data
from steps that succeeded is still kept and displayed, and a failed refresh
leaves the previous data intact so it can be retried safely.

## Facts, measurements, and assessments

Vibe distinguishes facts, measurements, user reports, and assessments. Where applicable, it provides the source, date, and test method.

Stale information is marked as stale. Old assessments or prices are not copied without verification.

## Pricing

Prices specify currency, unit, input and output rates, and effective date. Cache pricing, tiers, and surcharges are displayed separately.

## Teams and model selection

Teams are managed in the **Agents & Teams** view. A team contains at least one agent and may override the model of each member; an empty override means the agent's default model. Teams can be created, viewed, edited, and deleted; the default team always exists and cannot be deleted.

Runtime resolution is: team on the work package > project team > default team > agent default model. The runner applies the resolved models to every team member, so an agent cannot choose a different model for a run.

The former model-profile administration was removed from the dashboard in GH-257. A one-time migration clears saved model profiles while preserving agent role assignments; the legacy CLI and API remain for compatibility.

## Cost and paid models

Vibe never automatically switches from a free model to a paid model.

Credentials do not belong in agent files or this repository. Vibe distinguishes between a listed model and a model the user is authorized to use.
