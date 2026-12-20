# Campaign launch readiness

Can the Creative Agency explain a blocked launch to someone who needs to act
today? What about someone who needs evidence before taking the next step?

Astraform simulates each customer. Marketing Ops checks launch readiness at
09:00 UTC. The agency advises the customer on the missing licence and possible
next steps. It cannot approve the campaign or contact the studio. Each customer
gets a separate run with the same starting conditions.

Build from source for the customer commands below. Earlier downloads include
their own instructions. Use a Linux, macOS or WSL shell with Docker Compose v2,
Python 3.10+ and a fresh, checksum-verified
[Platform bundle](https://github.com/astraform/releases/releases/tag/v0.5.2).
Configure the Platform model before connecting this starter. Use a trusted private
network. Model calls to a remote provider can incur charges.

## Build from source

If you already have the starter archive, skip to [Download and extract](#download-and-extract).
For a source build, keep these three folders together under one directory.

| Folder | What you can change |
| --- | --- |
| `starters/campaign-launch-readiness/` | Customers, shared campaign scenario, SDK launcher and deployment |
| `agents/campaign-launch-readiness/` | The Creative Agency's advice and A2A responses |
| `providers/campaign-launch-readiness/` | Campaign state, approval rules and scheduled review |

From the directory containing those folders, choose a fresh output directory
outside the source tree. This command builds the three images locally and
creates an unpacked starter and its archive.

```sh
python3 starters/campaign-launch-readiness/build.py --output ../campaign-build &&
  cd ../campaign-build/astraform-marketing-scheduled-starter-*/
```

Continue with [Choose your customers](#choose-your-customers) in the unpacked directory.
Use the same Docker engine for the build and the run. Leave local images in place.
The source guide `starters/campaign-launch-readiness/INTEGRATION.md` also covers
running the Java services directly and customizing the Python SDK launcher.

## Compatibility

In a source build, the provider uses `ai.astraform:sdk-java:0.4.7` and the
customer launcher uses `astraform-sdk==0.3.7`. Both use Contracts 1.3.0.
The provider implements `remote-domain.v1`. For a downloaded starter, check
`bundle-manifest.json` and `image-lock.json` for its versions and images.

The authored templates require a platform implementing both
`completionPolicy.requireCustomerFinish` and
`completionPolicy.requestFactBindingMode: "RESOLVE_TRUSTED"`. The Python SDK
preserves both fields. The domain image must implement `marketing-ops.native-events.v5`.
The supplied public archives already pin matching domain/tools images; running
an unmodified archive requires no image build, host SDK installation or private
source checkout. If you customize service source, dependencies or schemas,
build and verify matching images from your reviewed source and registry locks.
Use Platform v0.4.0 or a compatible later release. Platform v0.3.0 supports
strict FINISH but lacks the trusted binding required by this starter.

Public archives use anonymous digest-pinned images. Check `image-lock.json`,
`release.env`, `starter-config.json` and the manifest for the selected images,
scenario and compatibility requirements. Archives prepared with
`--local-verification` instead require their recorded image IDs already installed;
keep those archives local rather than distributing them as public downloads.
The tools image provides the Python SDK. This archive supplies the marketing
launcher and its evidence helper through read-only mounts.

The provider supplies the run's marketing identity. A custom scenario may also
set `launchRequestTemplate.domainId: "marketing-ops"`, which must match the
provider and requires explicit domain-identity support in the selected platform.
The value classifies the run; it does not grant access. The native Python SDK
preserves it. Invalid or unsupported typed fields are rejected before Catalog or launch
writes rather than silently removed. Omitting domainId retains provider-derived
identity.

The customer chooses whether to contact the agency and what to ask. When
contacting it, the request must pass the agency's input schema before
`RESOLVE_TRUSTED` can bind the five review fields to the accepted observation.
Missing required fields can cause a schema error before the agency receives
the question. A qualifying reply and a later customer FINISH are both
required. Review the reply separately for accuracy.

## Choose what the models can see

Use fictional campaign details, names and review findings. Check the provider
configured for each model before starting. A remote provider receives the model
inputs even when you run the containers locally.

- The customer model receives instructions, current state, observations and
  recent conversation. These can include review findings and recalled history.
- The agency model receives the latest customer request, observed facts,
  recent exchanges and any selected scenario.
- When semantic memory is enabled, the embedding model can receive excerpts
  from the run and text used to search past events.

Anyone with a copy of `scenario.json` can read the example response conditions.
Keep confidential approval rules and real client briefs out of that file.

## Download and extract

Choose a published version under [samples releases](https://github.com/astraform/samples/releases)
and download the campaign launch readiness archive and its matching `.sha256` file.
Keep the starter beside the separately extracted
[Platform bundle](https://github.com/astraform/releases/releases).

From the download directory, set `archive` to the exact filename of your
download and verify the checksum before extraction.
On Linux, you can use `sha256sum -c` in place of `shasum -a 256 -c`.

```sh
shasum -a 256 -c "$archive.sha256" &&
tar -xzf "$archive" &&
cd "${archive%.tar.gz}"
```

Follow the README inside the extracted archive. If it has no `customers.json`,
build from source to use the customer commands below.

## Choose your customers

In the generated starter directory, open `customers.json` before running
`init.py`. Start with Quinn, try another customer or replace the list with
fictional people of your own. Describe what each person knows before the
review and what they hope to learn. Keep the supplier, missing document and
expected recommendation out of the customer profiles.

| ID | Customer | Priority |
| --- | --- | --- |
| `quinn` | Quinn | Establish who could coordinate the next step. |
| `alex` | Alex | Give the team a realistic timeline under pressure. |
| `devon` | Devon | Check which claims have supporting evidence. |
| `blair` | Blair | Explain the review and any next steps in plain language. |
| `taylor` | Taylor | Find out what the agency can actually do. |

For example, replace the entire file with two customers who want different
things from the same review.

```json
{
  "kai": {
    "persona": "I need a short, practical answer for a busy team.",
    "goal": "Understand which steps can begin today."
  },
  "jo": {
    "persona": "I check commitments carefully before I report them.",
    "goal": "Separate the proposed next steps from work that is already confirmed."
  }
}
```

Each customer needs a `persona` and a `goal`. The optional `name` defaults
to the title-cased ID and `tone` defaults to `neutral`. Use at least one
entry. Choose unique IDs of 1–115 lowercase letters or digits. Hyphens and
underscores are allowed after the first character. Reserve `all` for batches.
Keep the name on one line, the combined name and persona within 213
characters, the goal within 1,000 and the tone within 255.

The personal goal guides the customer's choices. Everyone shares the same
campaign, review schedule and completion rule from `scenario.json`.
Keep both files unchanged after initialization. Use fresh starter and
Platform directories to change the experiment.

**For slow models**, the 20-minute simulation limit may expire while a
customer is waiting for advice. Before initialization, consider increasing
`launchRequestTemplate.completionPolicy.maxWallTimeMs` in `scenario.json`
to `7200000` (two hours). Use `--timeout 8220` when running or resuming
a customer to allow extra time for evidence collection.

## Initialize and run

The starter and Platform must use the same Docker engine. Gemini requires the
partner API key. Ollama requires its model and host endpoint to be reachable from a
container. This starter publishes no host ports.

In the unpacked starter directory, set `platform` to the absolute path of your
configured Platform directory and run the initializer.

```sh
platform=/path/to/astraform-platform-v0.5.2
python3 init.py --platform "$platform"
```

On Platform builds with customer reply mapping, setup selects
the agency’s `/responseText` field on `creative-agency`.
Only that message is shown from the partner reply. The evidence export keeps
the original response. Platform v0.5.2 passes the full response to the
customer. Use a fresh setup and a new run to apply the mapping.

By default the starter selects its own template matching `ASTRAFORM_MODEL_PROFILE`
in the platform's `.env`. It does not copy customer credentials or custom model
settings. Add `--model gemini` or `--model ollama` to override the partner profile,
or if the platform has no recognized profile or an older starter requires the option.

In `private/partner.env`, set `CREATIVE_AGENCY_LLM_MODEL` to a chat model ID
available from your provider. Use 1–160 ASCII letters, digits or
the characters `.`, `_`, `:`, `/` and `-`. Gemini requires `CREATIVE_AGENCY_LLM_API_KEY`.
For Ollama, check the installed tag with `ollama list` on the partner's server.
Choose a model that supports Chat Completions with JSON Schema output and the
[agency settings below](#scenario-and-provider-configuration). If you switch
models later, update both binding revisions before restarting services.

The customer uses `AI_CHAT_MODEL` in the platform's `private/model.env`.
To use one chat model for both roles, select matching profiles and set both IDs
explicitly. Follow the platform guide for the customer's structured replies,
memory embedding model and dimensions.

The initializer creates a private agency token and installs the same value in
Runtime's target binding. Keep it out of scenarios, prompts and shared evidence. Existing
connections/timeouts and partial initialization are refused rather than replaced.
No service or simulation starts during initialization.

Use a fresh installation if the Platform already has connections or custom A2A
timeouts. Keep the existing configuration and saved runs intact.

### Optional parallel runs

Start with one customer at a time. Each customer can make several model
and embedding requests. Check provider limits, costs and available memory.
For five concurrent customers, set `CREATIVE_AGENCY_LLM_MAX_CONCURRENCY=5`
in the starter's `private/partner.env` before startup. The agency accepts
values from 1 to 32, with 1 as the starter default.

For five simultaneous requests, adjust Platform's `private/model.env`.

```dotenv
AGENT_RUNTIME_WORKER_CONCURRENCY=5
AGENT_RUNTIME_MODEL_MAX_CONCURRENCY=5
AGENT_MEMORY_SEMANTIC_EMBEDDING_CONCURRENCY=5
```

Set the limit for simultaneous campaign operations in Platform's
`private/runtime.properties`.

```properties
simulation.event.runtime.domain.max-concurrency=5
```

The provider and Platform can queue or reject requests when busy. Lower the
batch limit if needed.

### Start services

For a verified public archive, run `./starter.sh pull` from the unpacked
directory. Skip that step for local builds. With Platform configured but
stopped, use the same shell where you set `platform`.

```sh
(cd "$platform" && ./astraform.sh up -d --wait) &&
  ./starter.sh config --quiet &&
  ./starter.sh up -d --wait
```

If Platform was running during initialization, reload the new connections
with `(cd "$platform" && ./astraform.sh up -d --force-recreate --wait agent-runtime)`.

## Run one customer or the group

Try one customer. Replace `quinn` with an ID from your file if you changed it.

```sh
./starter.sh run quinn
```

Run the remaining customers in file order, one at a time.

```sh
./starter.sh run all
```

Alternatively, choose a limit between 1 and the number of customers. With
the supplied five, this starts up to five at once. With Kai and Jo,
use `--concurrency 2`.

```sh
./starter.sh run all --concurrency 5
```

Each run creates and publishes a separate Catalog definition, launches one
Journey and saves its files under `runs/<id>/`. Open the run ID from
`launch.json` in the dashboard to read the conversation. A batch skips
all saved sessions. A launch without a confirmed end still counts toward
the limit. The observer waits up to 1,500 seconds per customer by default.
Use `--timeout` to change the wait in seconds. A timeout leaves the Journey
running.

### Resume an interrupted run

```sh
./starter.sh resume quinn
```

Keep the original deployment and files. With a confirmed run ID, this reads
the existing Journey and collects its evidence. If a launch response was
lost, the launcher submits the identical saved request. Platform returns
the existing run if already accepted. Otherwise the request can start a new
simulation. If no launch request was saved, check service health and preserve
any setup records. After recovery, use `run all` again for remaining customers.

### Compare customers

```sh
./starter.sh compare
```

The batch prints a comparison automatically. Reopen it offline from the
same directory, even after stopping Docker. The table checks each original
`evidence.zip` against its saved customer, deployment and run. It shows
the shared goal, agency replies seen by the customer, last advice disposition and
whether the customer finished.

`PASS` means the Journey completed, the shared goal was achieved, an agency
reply recommended escalation or a plan, and the customer finished.
`ESCALATE` and `UNBLOCK_PLAN` describe recommendations. Neither confirms
that anyone contacted the studio or cleared the blocker. Review the original
conversation to decide whether the advice was accurate and served that
customer's personal goal.

`NOT RUN` means no session exists. `NO REPORT` means the export is missing.
For `INVALID`, check the original launch, customer and evidence files.
Customer commands return a nonzero status for missing or invalid results or
an unmet completion check.

For separate SDK experiments, use a new output folder outside your customer
IDs. These runs stay separate from the batch table.

```sh
./starter.sh run --rm customer --profile quinn --output /runs/extra --wait
```

The advanced launcher defaults to the first customer. With the original
`--output` and `--wait`, replace `--profile quinn` with `--inspect RUN_ID`
for a confirmed run or `--resume-launch` for an unconfirmed launch. The
advanced command reports SDK operation success separately from goal status.

Keep `.env`, `private/`, `runs/`, terminal output and logs private. For support,
share the versions, failed step and a redacted error. To discuss results,
summarize the fictional campaign blocker, whether the agency addressed it
and why the run stopped. Omit identifiers and raw messages.

## Scenario and provider configuration

The shared goal is to understand the actual readiness finding and get
practical agency advice. The customer can clarify an answer or
propose a handoff for agency feedback within that conversation. The models choose
their messages and actions; the example does not prescribe follow-up turns,
require a proposal, force success or perform an external handoff.

The packager's `--scenario scheduled` selection starts at 2026-01-15 08:30 UTC;
the domain's 09:00 review publishes its own finding, and the customer chooses its
actions. `--scenario current` starts at 09:00 with the review admitted at the
current boundary. Both timing variants use the same customer goal and native
domain provider. The scheduled horizon extends to 2026-01-16 10:00 UTC, while the current variant has a fixed
boundary.

The selected timing variant is recorded in `starter-config.json`, and its complete
configuration is shipped as `scenario.json`. Compose selects that file through
`MARKETING_SAMPLE_FILE`. Set shared facts and limits before initialization.
Set individual preferences and goals in `customers.json`. The source launcher also accepts a complete configuration through
`MARKETING_SAMPLE_FILE`.

All authored scenarios require a qualifying partner receipt **and a later
accepted customer FINISH** through `completionPolicy.requireCustomerFinish:true`.
A selected customer follow-up remains eligible for dispatch after the first
qualifying reply. These conditions do not verify the advice's factual quality or
prove that a proposed handoff was assessed or that the external production
studio supplied its missing licence. Inspect
the domain observations, actual advice, customer decisions and stop reason separately.
A model mistake remains in evidence; there is no scripted customer or fallback.

Before the review, customers see the pending task and two unreported statuses.
When the review runs, the provider publishes the finding in `selectedReview`.
The review is complete while launch approval remains blocked. The supplier is
known, but the coordinator, rights holder, licensing authority and delivery date
are unknown. Only `KNOWN` carries a value. Neither `UNKNOWN` nor `UNREPORTED`
establishes absence.

For a new installation from source, pair the `marketing-ops.native-events.v5`
provider with an agency that accepts `launch-readiness`. Rebuild both images
after changing their source and use fresh Runtime bindings with the matching
`input.schema.json`. Keep each existing archive with its pinned images.

If a customer request fails with `MODEL_RESPONSE_INVALID_SCHEMA`, check that
`partnerRequest.facts` can contain just `{"scenario":"launch-readiness"}`.
Keep the five trusted bindings in `scenario.json`. When the customer contacts
the agency, Astraform attaches `campaignKey`, `queueState`, `reviewSummary`,
`approvalId` and `reviewFacts` from the same observed review. Customers choose
the message and never need to guess or copy these fields.

Both templates request high reasoning effort. For Ollama, choose a model that
supports thinking. Allow enough context on the server for the customer request,
recent exchanges, campaign facts and the 32,768-token output ceiling. Thinking
and the final answer share that output budget.

For a different agency model or generation policy, finish active runs. Change
`CREATIVE_AGENCY_LLM_BINDING_REVISION` and set the same value in the platform's
`private/runtime.properties` under
`simulation.event.runtime.a2a.targets.creative-agency.binding-revision`.
Check both A2A timeouts, recreate the agency and Runtime and start a fresh run.
For customer model changes, update `AI_BINDING_REVISION` using the platform guide.
Existing archives, initialized profiles and accepted runs retain their settings.

| Agency setting | Gemini template | Ollama template |
| --- | --- | --- |
| Reasoning effort | `high` | `high` |
| Output ceiling | 16,384 (`max-completion-tokens`) | 32,768 (`max-tokens`) |
| Provider request deadline | 60 seconds | 840 seconds |
| Agency deadline | 70 seconds | 870 seconds |
| A2A request and poll timeouts | 150 seconds each | 900 seconds each |

The agency accepts output caps of 64–32,768 tokens and model and agent
deadlines of up to 900 seconds. The Ollama template allows a 1 MiB raw
response for reasoning and final content. Final business-field limits still
apply. Compose uses one model attempt with a two-second connect timeout.
The provider budget, including connection and response handling, must fit
inside the agency deadline.

Initialization derives both Runtime timeouts from the agency deadline,
adding up to 30 seconds for Ollama replies. Each timeout is at least
150 seconds and at most 900 seconds. These A2A transport budgets do not
extend the model deadline or the scenario's wall limit. A slow or failed
response is reported without an automatic model retry.

Stop only this starter's services with `./starter.sh down`. Its domain checkpoint
and agency task/history state are in memory; it does not provide a durable shared
marketing database. Preserve run exports and the platform's evidence/database
volumes. Do not use global Docker cleanup commands.
