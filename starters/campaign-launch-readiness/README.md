# Campaign launch readiness

Quinn wants to know why a campaign is blocked and what to do next. The Marketing Ops
provider checks launch readiness at 09:00 UTC. The Creative Agency advises Quinn on
the missing licence and possible next steps. It cannot approve the campaign or
contact a studio.

Use Docker with Compose v2, Python 3.10+ and a fresh, checksum-verified
[Platform bundle](https://github.com/astraform/releases/releases/tag/v0.5.2).
Configure the Platform model before connecting this starter. Use a trusted private
network. Model calls to a remote provider can incur charges.

## Build from source

If you already have the starter archive, skip to [Download and extract](#download-and-extract).
For a source build, keep these three folders together under one directory.

| Folder | What you can change |
| --- | --- |
| `starters/campaign-launch-readiness/` | Quinn's scenario, SDK launcher, connection settings and packaging |
| `agents/campaign-launch-readiness/` | The Creative Agency's advice and A2A responses |
| `providers/campaign-launch-readiness/` | Campaign state, approval rules and scheduled review |

From the directory containing those folders, choose a fresh output directory
outside the source tree. This command builds the three images locally and
creates an unpacked starter and its archive.

```sh
python3 starters/campaign-launch-readiness/build.py --output ../campaign-build &&
  cd ../campaign-build/astraform-marketing-scheduled-starter-*/
```

Continue with [Initialize and run](#initialize-and-run) in the unpacked directory.
Use the same Docker engine for the build and the run. Leave local images in place.
The source guide `starters/campaign-launch-readiness/INTEGRATION.md` also covers
running the Java services directly and customizing the Python SDK launcher.

## Compatibility

The provider uses `ai.astraform:sdk-java:0.4.6` and the customer launcher uses
`astraform-sdk==0.3.6`, with contracts 1.2.6. The provider implements
`remote-domain.v1`. Check `bundle-manifest.json` and `image-lock.json` in
your unpacked starter for its exact requirements.

The authored templates require a platform implementing both
`completionPolicy.requireCustomerFinish` and
`completionPolicy.requestFactBindingMode: "RESOLVE_TRUSTED"`. The Python SDK
preserves both fields. The domain image must implement `marketing-ops.native-events.v4`.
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

With trusted binding, Astraform supplies bound metadata from accepted domain
observations. The customer chooses whether to contact the agency, its message
and unbound facts. A qualifying agency response and a later customer FINISH are
both required; a received response alone does not establish advice quality.
A custom scenario omitting trusted-binding mode retains legacy exact-match
validation.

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

From the download directory, replace the example filename with the exact name
of your download and verify the checksum before extraction.
On Linux, you can use `sha256sum -c` in place of `shasum -a 256 -c`.

```sh
archive=astraform-marketing-scheduled-starter-v0.2.4.tar.gz
shasum -a 256 -c "$archive.sha256" &&
tar -xzf "$archive" &&
cd "${archive%.tar.gz}"
```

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

**When either role uses a slow Ollama model**, the scenario's 20-minute wall
limit can expire before the customer receives and reviews an agency reply.
Consider setting `launchRequestTemplate.completionPolicy.maxWallTimeMs` in the
extracted `scenario.json` to `7200000` (two hours) before a fresh launch.
Add `--timeout 8220` to the launch and inspection commands below to allow
time for finalization. Initialization leaves your scenario unchanged.

For a verified public archive, run `./starter.sh pull` from the unpacked
directory. Skip that step for local builds. Keep the same shell where you set
`platform`. Start Platform, reload the connections, then start the sample
services and launch one customer.

```sh
(cd "$platform" && ./astraform.sh up -d --wait &&
  ./astraform.sh up -d --force-recreate --wait agent-runtime) &&
  ./starter.sh config --quiet &&
  ./starter.sh up -d --wait &&
  ./starter.sh run --rm customer --output /runs/first --wait
```

A new launch creates and publishes one Catalog definition and launches one
journey. The helper saves the operation identities before its first write.
A response timeout never causes a replacement customer or launch.

After acceptance, the launcher prints the Catalog IDs, `launch.requestId` and
`launch.runId`. To resume inspection, replace `RUN_ID` with that run ID or
`runId` from `runs/first/manifest.json`. Use the same API deployment.

```sh
./starter.sh run --rm customer --inspect RUN_ID --output /runs/first --wait
```

The final summary shows `runId`, `status`, `goal.status` and `stopReason`.
If the platform supplies no goal status, `goal` is `null`. Under `runs/first/`,
read `launch-request.json` and `launch.json` for the full request and accepted
response. Review `run.json`, `ledger.json` and, once available, `evidence.zip`
to assess the advice. A successful export can contain a failed or abandoned goal.

The observer defaults to 1,500 seconds for the original 1,200-second wall
limit. Changing an observer timeout does not extend a simulation. `--inspect`
performs only reads. If the launch response never arrives, keep `session.json`
and `launch-request.json` for recovery. Do not launch a replacement.

Keep `.env`, `private/`, `runs/`, terminal output and logs private. For support,
share the versions, failed step and a redacted error. To discuss results,
summarize the fictional campaign blocker, whether the agency addressed it
and why the run stopped. Omit identifiers and raw messages.

## Scenario and provider configuration

The marketing example has one customer goal: understand the actual readiness
finding and get practical agency advice. The customer can clarify an answer or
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
`MARKETING_SAMPLE_FILE`. Edit the complete scenario before a fresh launch to
change its customer, facts or limits; existing runs retain their accepted
configuration. The source launcher also accepts a complete configuration through
`MARKETING_SAMPLE_FILE`.

All authored scenarios require a qualifying partner receipt **and a later
accepted customer FINISH** through `completionPolicy.requireCustomerFinish:true`.
A selected customer follow-up remains eligible for dispatch after the first
qualifying reply. These conditions do not verify the advice's factual quality or
prove that a proposed handoff was assessed or that the external production
studio supplied its missing licence. Inspect
the domain observations, actual advice, customer decisions and stop reason separately.
A model mistake remains in evidence; there is no scripted customer or fallback.

Use a domain image implementing `marketing-ops.native-events.v4` with the
updated templates and input schema. The provider publishes one `selectedReview`
with its approval identity, campaign, queue state, summary and explicit
`reviewFacts`. The facts separate completed review from blocked launch approval,
known document supplier from unknown coordination owner, and unknown rights,
licensing authority and delivery date. `KNOWN` carries a value; `UNKNOWN` and
`UNREPORTED` do not establish absence. Facts become visible only when the review
executes; historical missing facts remain unreported. Trusted agency bindings
use the same selected record. When changing the provider or schema from source,
rebuild the domain image and update its matching Runtime binding revision with
the schema before a fresh run. Unmodified public archives already include the
matching schema and image bindings.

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
