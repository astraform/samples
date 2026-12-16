# Campaign launch readiness from source

To run the whole scenario with Docker, follow the [starter guide](README.md).
For custom local development, use JDK 21, Maven 3.9+ and Python 3.12+.
The following commands start the [provider](../../providers/campaign-launch-readiness/README.md)
and [agent](../../agents/campaign-launch-readiness/README.md) on your host, then
connect them to [Astraform Platform v0.5.2](https://github.com/astraform/releases/releases/tag/v0.5.2).
Verify the Platform bundle's checksum before extraction. Run source commands from
the folder containing `agents/`, `providers/` and `starters/`.

The templates require `completionPolicy.requestFactBindingMode: "RESOLVE_TRUSTED"`
on the platform and a typed customer SDK that preserves the field. Python SDK
0.3.6 and Java SDK 0.4.6 support it through contracts 1.2.6. Platform v0.3.0
supports strict FINISH but lacks trusted binding.
The creative agency exposes A2A 1.0 JSON-RPC through the A2A Java SDK.

The source checkout’s Python launch tools use published `astraform-sdk==0.3.6`
from PyPI. Do not install it alongside `astraform-remote-domain-author-kit`;
both distributions provide the same import packages.

## Native customer simulation

Run the marketing example using [`run-customer.py`](run-customer.py) and its
default [`sample-configuration.json`](sample-configuration.json). One real-model
customer, Quinn, seeks to understand the actual readiness finding and get
practical advice from the Creative Agency. Clarifying that advice or proposing
a handoff for agency feedback belongs to the same conversation and customer goal.

The launcher creates a Catalog draft, publishes
it and launches it once with generated `AgentJourneysApi.launch_agent_journey`.
It neither sends follow-up
turns nor advances simulated time. Astraform owns subsequent execution and simulated-time progression after
that launch; the helper does not drive later customer turns.

The sample starts at **2026-01-15 08:30 UTC**. The existing provider has one
pending campaign approval and a **daily 09:00 UTC** escalation review. The
provider owns that business rule and publishes the next due time. Astraform
admits the durable work at that boundary and supplies the resulting current
observation to Quinn. No global clock or elapsed real-time delay drives the
review. The customer chooses its messages and actions using its persona and
goal; its outcome is not guaranteed.

Quinn seeks an **actionable recommendation** for the observed external
launch dependency: who should take the next step, what they should do and how
that addresses the dependency. A generic instruction to monitor or wait without
those details does not give Quinn a practical next step. Quinn can ask for material
clarification or propose a handoff and ask the agency what it addresses and what
remains unverified. One adequate reply may resolve the enquiry; further feedback
can help when a useful question remains. The customer chooses its proposals,
messages, waits and stopping decision. The sample does not script follow-up,
force a FINISH decision or enforce a minimum number of turns.

The Creative Agency provides advice and proposal feedback; a request does not
contact the production studio, assign work, obtain a licence or clear the launch.
Quinn's goal concerns understanding the finding and getting practical advice.
If an escalation coordinator is unknown, a useful clarification distinguishes an established
responsibility from a recommendation about which person or role should coordinate
the next step or contact the studio. Repeating a request for execution through an
advice-only service is not progress, and model summaries cannot establish work
that has no confirming observation. Quinn's actual message should ask the specific
clarification identified in the customer's intent, rather than resend a broad
request while merely describing a more focused question in a summary.

The customer and agency instructions distinguish unreported information from an
explicit negative fact and preserve the scope of observed responsibilities. Both
roles are asked to acknowledge supplied answers, including unknown or unavailable
answers, and ask again only for a distinct material detail or changed evidence.
Information to obtain later belongs in proposed next steps. Agreement with advice
does not establish a new execution commitment. These instructions guide the
models; original unsupported or repetitive answers remain observable.
The agency also distinguishes a completed readiness review from blocked launch
approval; completion of the review does not mean the campaign is approved.
The provider reports separate `reviewCompletionStatus` and `launchApprovalStatus`
facts. Customer memory should preserve those distinctions. These are domain-owned
business facts, rather than platform-wide status fields or output validation.

The scheduled review separates its narrative evidence, `payload.reviewFinding`,
from explicit domain-owned `payload.reviewFacts`:

| Fact | Evidence after the scheduled review |
| --- | --- |
| Review completion | `COMPLETED` |
| Launch approval | `BLOCKED` |
| Licence document | Known to be `MISSING` |
| Document supplier | Known to be the external production studio |
| Coordination owner, rights holder, licensing authority and delivery date | Explicitly `UNKNOWN` |

The supplier is responsible for supplying the signed usage licence for the hero
photograph; that responsibility does not establish ownership or licensing
authority. An unknown coordination owner does not establish an unassigned role.
Each knowledge-bearing fact contains `knowledge: "KNOWN"`, `"UNKNOWN"` or
`"UNREPORTED"`; only a known fact contains a `value`. `UNREPORTED` means the
provider has not reported that fact, rather than an explicit finding that its
answer is unknown. The two status fields independently report review completion
and launch approval.

The payload names the seeded approval `brand-refresh-social-review` explicitly.
The provider publishes the finding and its structured facts in `selectedReview`
only when the 09:00 work executes. Before then, the customer sees the pending
review description and unreported review facts. The future fixture remains in
operator configuration, not advance knowledge in the customer's initial facts.
Historical checkpoints without structured facts also remain unreported; the
provider does not infer facts from their prose.

The customer chooses whether and when to contact the agency and what to ask.
The proposed request must first satisfy [the input schema](input.schema.json).
With `requestFactBindingMode: "RESOLVE_TRUSTED"`, Astraform then uses the
accepted review observation as the source of the five bound fields at dispatch.
The agency decides what to recommend. Configured success requires an
actual JSON response with scenario `launch-blocker` and disposition `ESCALATE`
or `UNBLOCK_PLAN`; those existing conditions are unchanged. All templates also
set `completionPolicy.requireCustomerFinish:true`: a qualifying receipt alone
does not stop a customer-selected follow-up. Success requires the qualifying
advice and the customer's own later FINISH decision within the existing limits.
The customer remains free to ask for clarification, wait or stop; no fixed turn
sequence or answer is prescribed. Receipt matching and FINISH do not establish
advice quality, assessment of a specific proposal, an executed escalation or a
resolved campaign blocker. Evaluate the original conversation against Quinn's
goal, including any clarification or proposal feedback requested, as well as its
execution status. Invalid or unhelpful model behavior and unmet completion
requirements remain observable.

### Start the two sample services

From the samples repository root, build and start the marketing provider:

```bash
mvn -f providers/campaign-launch-readiness/pom.xml -DskipTests package
ASTRAFORM_NATIVE_SIMULATION_ENABLED=true \
  java -jar providers/campaign-launch-readiness/target/marketing-ops-remote.jar --server.port=18090
```

In another terminal start the agency. JSON business responses are opt-in;
legacy clients still receive plain text by default. The native customer's
model remains independent of the agency's generation mode. First load the
[agency provider configuration](../../agents/campaign-launch-readiness/README.md#provider-profiles),
including its required inbound token. Run the profile commands from the samples
repository root. Set `CREATIVE_AGENCY_LLM_MODEL` to the exact chat model ID
available from your provider.
The agency uses LLM generation by default.

```bash
mvn -f agents/campaign-launch-readiness/pom.xml -DskipTests package
CREATIVE_AGENCY_A2A_RESPONSE_FORMAT=json \
MARKETING_OPS_CREATIVE_AGENCY_BASE_URL=http://host.docker.internal:18091 \
  java -jar agents/campaign-launch-readiness/target/marketing-ops-creative-agency.jar --server.port=18091
```

To use Ollama for the agency's decisions and advice, apply its
[Ollama configuration](../../agents/campaign-launch-readiness/README.md#ollama-on-the-same-machine)
before starting it. Allow enough output and response time for that model, and
configure its required partner token in both the agency and Astraform target.
The customer uses the independent real-model binding below. For Gemini, use
[the Gemini configuration](#gemini-model-selection).

For standalone Ollama, run `ollama list` and export `CREATIVE_AGENCY_LLM_MODEL`
with the installed model name and tag. Allow enough context on the server for
the input and output budget. The standalone example also uses these settings.

```dotenv
CREATIVE_AGENCY_LLM_REASONING_EFFORT=high
CREATIVE_AGENCY_LLM_TEMPERATURE=1.0
CREATIVE_AGENCY_LLM_TOP_P=0.95
CREATIVE_AGENCY_LLM_MAX_OUTPUT_TOKENS=32768
CREATIVE_AGENCY_LLM_MAX_RESPONSE_BYTES=1048576
CREATIVE_AGENCY_LLM_READ_TIMEOUT=840s
CREATIVE_AGENCY_LLM_MAX_ATTEMPTS=1
CREATIVE_AGENCY_A2A_AGENT_TIMEOUT_SECONDS=870
CREATIVE_AGENCY_LLM_BINDING_REVISION=agency-ollama-v1
```

Ollama gets one attempt with thinking enabled and an 840-second read timeout.
The 870-second agency deadline also allows for connection and error handling.
A timeout fails the attempt without a retry or fallback answer. Existing private
profiles remain unchanged until you update them. Start a fresh run to use the
new settings.

### Configure Astraform Runtime

Initialize the extracted platform bundle for Gemini or Ollama and configure
`AI_CHAT_MODEL` in `private/model.env`, following the bundle README. Its
default customer binding key is `local-customer`. The customer's model, memory
and timeout settings are independent of the creative agency's provider settings.

Add these connections to the bundle's `private/runtime.properties`, preserving
any existing bindings. These examples reach sample services on the Docker host.
On Linux, host services must listen on an interface reachable from Docker;
replace `host.docker.internal` with a reachable private address where appropriate.
The example below uses Gemini. For Ollama, change both A2A timeouts
(`request-timeout` and `poll-timeout`) to `900s` and set the creative agency
target's `binding-revision` to the agency's `CREATIVE_AGENCY_LLM_BINDING_REVISION`
(`agency-ollama-v1` in the standalone example). Use the actual revision from
the running agency for either provider, including any custom model changes.

```properties
simulation.event.runtime.domain.bindings.marketing-ops.base-url=http://host.docker.internal:18090
simulation.event.runtime.domain.bindings.marketing-ops.domain-id=marketing-ops
simulation.event.runtime.domain.bindings.marketing-ops.binding-revision=marketing-ops-native-review-facts-v4
simulation.event.runtime.domain.bindings.marketing-ops.allow-insecure-http=true
simulation.event.runtime.a2a.enabled=true
simulation.event.runtime.a2a.request-timeout=150s
simulation.event.runtime.a2a.poll-timeout=150s
simulation.event.runtime.a2a.targets.creative-agency.base-url=http://host.docker.internal:18091
simulation.event.runtime.a2a.targets.creative-agency.binding-revision=agency-gemini-v1
simulation.event.runtime.a2a.targets.creative-agency.allow-insecure-http=true
```

If the agency requires a token, configure
`simulation.event.runtime.a2a.targets.creative-agency.token` using your existing
secret configuration. Never place that secret in the Catalog or launch body.

Set the target's `input-schema-json` from [input.schema.json](input.schema.json).
An agency request must pass that schema before trusted binding. In
`partnerRequest.facts`, set `scenario` to `launch-blocker` and include
`approvalId`, `campaignKey`, `queueState`, `reviewSummary` and `reviewFacts`
from the same `/domain/observation/selectedReview` record. Preserve the exact
review summary and structured facts. Use the current observation only.
The provider can report `review_pending`, `blocked`, `active` or `clear`.
Before 09:00, the summary describes the pending task and the findings
are unreported. The provider publishes its finding when the review runs.

A missing or malformed required field can cause `MODEL_RESPONSE_INVALID_SCHEMA`
before dispatch. Check the customer model's structured request and the
active input schema. Never infer missing fields from narrative text or
substitute an aggregate queue state. For a valid request,
`requestFactBindingMode: "RESOLVE_TRUSTED"` uses `requestFactBindings` to
source those five fields from the latest accepted provider observation.
Missing trusted evidence still prevents dispatch. Omitting the mode or using
`VALIDATE` retains exact-match validation.

The current provider revision is
`marketing-ops.native-events.v4`; update its Runtime binding and the target's
input schema/revision together before creating new runs.

Quinn may legitimately contact the agency before the review. The LLM receives the
current facts and chooses its advice. `AWAIT_REVIEW` and `NO_EXTERNAL_BLOCKER`
do not achieve the configured advice goal; `ESCALATE` and `UNBLOCK_PLAN` do.
The agency does not override a valid model decision based on the queue state.
Quinn chooses whether to enquire, wait or follow up; the sample does not
prescribe that sequence. Plain-text requests use the same selected generator.
Free-text claims are not checked by the platform's structured field bindings.

From this directory, print the correctly escaped properties line:

```bash
python3 - <<'PYSCHEMA'
import json
from pathlib import Path
schema = json.dumps(json.loads(Path('input.schema.json').read_text()), separators=(',', ':'))
print('simulation.event.runtime.a2a.targets.creative-agency.input-schema-json=' + schema.replace('\\', '\\\\'))
PYSCHEMA
```

Append the printed schema line to the bundle's `private/runtime.properties`.
From the extracted bundle, recreate Runtime after installing the bindings:

```bash
./astraform.sh config --quiet
./astraform.sh up -d --force-recreate --wait agent-runtime
```

Start the complete bundle first if this is a fresh installation. Changes apply to
new runs; existing runs retain their accepted binding revisions and configuration.

### Launch and inspect

The marketing templates require `completionPolicy.requireCustomerFinish:true`
and `completionPolicy.requestFactBindingMode: "RESOLVE_TRUSTED"`. **Astraform Python SDK 0.3.6** preserves both fields. Use it with a
platform that supports these policies.

For slower Ollama runs, the default 20-minute window may expire before the next
customer decision. To allow two hours, copy the selected scenario, set
`launchRequestTemplate.completionPolicy.maxWallTimeMs` to `7200000` and export
`MARKETING_SAMPLE_FILE` with the path to that copy before launch. Add
`--timeout 8220` to the command when using `--wait` for a longer run.

Use [customers.json](customers.json) to choose a campaign customer's
persona and goal. The first entry is the default. Each launch appends the
personal goal to the shared goal and keeps the same provider-owned review
and trusted fact bindings. To run a group from a packaged starter, see
[Run one customer or the group](README.md#run-one-customer-or-the-group).

From the repository root, install the published package in Python 3.12+
and launch a customer by ID.

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install 'astraform-sdk==0.3.6'
ASTRAFORM_API_BASE=http://localhost:8084 \
  python3 starters/campaign-launch-readiness/run-customer.py \
  --profile quinn --output /tmp/marketing-advice --wait
```

`MARKETING_SAMPLE_FILE` overrides the default with a complete configuration.
Set it to `starters/campaign-launch-readiness/current-state-configuration.json` to use
the existing [current-boundary variant](current-state-configuration.json), whose
start and horizon are both the 09:00 review boundary. It keeps the same customer
goal while admitting due work at the current boundary instead of starting before
the review. Use a fresh output directory for each intentional launch. You can
also supply an edited complete configuration through the same override.
The launcher reads `customers.json` beside the chosen configuration and falls
back to the file beside the launcher if the configuration has no roster.

The current provider source uses Java SDK/conformance **0.4.6** from Maven
Central with shared contract **1.2.6**. These domain callbacks do not provide the
customer-launch behavior in the server. The new mode requires both the
published typed client and a supporting platform implementation. Rebuild customized images after changing SDK versions.

The native provider supplies the marketing run identity. A custom scenario can
also declare `launchRequestTemplate.domainId: "marketing-ops"`, which must match
that provider. It is run classification, not an access grant or tenant boundary.
Python SDK 0.3.6 preserves this optional field. The platform
must also support explicit domain identity. The launcher rejects an
invalid or unsupported declaration before output or Catalog writes. Omitting it
retains existing provider-derived identity and compatibility; it is never
silently removed or manually inserted into raw HTTP.

The launcher uses the generated Catalog and Agent Journey APIs. Its local
[`customer-run-evidence.py`](customer-run-evidence.py) helper saves requests,
polls for status and exports the same run through the SDK. The standalone archive
mounts the launcher, customer definitions and evidence helper read-only.

For the authored templates and a custom `MARKETING_SAMPLE_FILE` supplying
`completionPolicy.requireCustomerFinish` as either `true` or `false`, the launcher
checks the raw Boolean and native typed SDK serialization before writing output
or creating, publishing or launching a Catalog definition. With Python
SDK 0.3.2, this launcher rejects either explicit value. A custom scenario that omits the field
retains the existing receipt-only behavior; omission does not satisfy these
strict customer-completion requirements. The selected SDK must preserve the
configured value. Any explicit `requestFactBindingMode` must be `VALIDATE` or
`RESOLVE_TRUSTED` and survive native typed serialization. Python SDK 0.3.6
preserves both explicit modes. Older 0.3.3 clients cannot preserve them.
Omission retains legacy validation. These checks
run before output or Catalog/launch writes. There is no transport bridge, manual
field insertion or silent mode removal. Check that your platform and the SDK
in your selected image support these fields.

On acceptance, the launcher in this checkout prints only the Catalog agent and
revision IDs, `launch.requestId` and `launch.runId`. With `--output DIRECTORY`,
the full launch request and response stay in that directory alongside the
scenario. Keep those files private. If the launch response is uncertain, retain
the request ID and avoid launching again.

Defaults can be changed with
`ASTRAFORM_API_BASE` (legacy development default `http://localhost:8384`;
set `http://localhost:8084` for the bundle as shown above),
`CUSTOMER_MODEL_BINDING_KEY`, `MARKETING_DOMAIN_BINDING_KEY`,
`CREATIVE_AGENCY_TARGET_KEY`, or `MARKETING_SAMPLE_FILE` for an edited sample.
Each invocation creates a fresh Catalog definition and run. The updated platform
gateway accepts the generated client's canonical `/api/...` routes; older
`ASTRAFORM_API_BASE` values ending in `/api/dashboard` or `/api` are normalized
to the service origin before configuring that client.

Use the existing launcher's [`--inspect` SDK workflow](#same-run-evidence-and-local-image-only-starter)
with the saved run ID and API deployment. It reads status, ledger and terminal
export through generated `SimulationRunsApi` methods without creating another
run. Review `run.json`, `ledger.json` and `evidence.zip`. The evidence should show
the initial review-pending observation, the provider's 09:00 escalation, the
customer's actual decision and message, the agency receipt and the final stop
reason. A failed or ungrounded customer decision remains a failed result; the
helper does not repair it or retry with scripted behavior.

The configuration caps the run at **10 customer decisions, 4 partner
interactions, 8 domain operations, 20 real minutes**, and a simulated horizon
of **2026-01-16 10:00 UTC**. These are scenario limits, not platform claims about
months, years or population capacity. No customer tools are granted by this
scenario; marketing state is supplied through native domain observations.
The provider checkpoint is per customer, and this sample does not establish a
shared marketing database.

### Gemini model selection

Use the [agency Gemini profile](../../agents/campaign-launch-readiness/README.md#google-gemini-through-its-openai-compatibility-endpoint)
from the samples repository root to configure the endpoint, key, model and
generation settings. The agency requests high reasoning effort and up to
16,384 output tokens via `max_completion_tokens`. Choose a model that supports
these settings and structured replies. To use the same model for the customer,
set `AI_CHAT_MODEL` in the platform's `private/model.env` to the agency's
`CREATIVE_AGENCY_LLM_MODEL` value. Rotate `AI_BINDING_REVISION` when the
customer model changes. For an agency model change, choose a new
`CREATIVE_AGENCY_LLM_BINDING_REVISION`.

Use the agency revision in the Runtime A2A target binding. Restart the agency
and Runtime before launching a new run. The complete provider request has a
60-second deadline with one attempt inside the 70-second agency deadline.
Configure Runtime request and poll budgets to `150s`. The outer
transport budget does not extend model generation or enable retries. Banking
and marketing retain independent token ceilings. Changing either model requires
restarting its service and creating a fresh simulation; it does not change an
accepted run or rewrite an existing private profile.

## Direct protocol 1.0 proof

To check A2A without a model call, start the agent in deterministic mode
on loopback in a fresh shell.

```bash
mvn -f agents/campaign-launch-readiness/pom.xml -DskipTests package
CREATIVE_AGENCY_GENERATION_MODE=deterministic \
  java -jar agents/campaign-launch-readiness/target/marketing-ops-creative-agency.jar \
  --server.address=127.0.0.1 --server.port=8091
```

In a second shell, run the check with Bash, curl and jq after startup.
Stop the test agent with Ctrl+C in the first shell.

```bash
./starters/campaign-launch-readiness/check-creative-agency-a2a-v1-live.sh
```

This checks the sample's A2A protocol handling only. It does not launch an
Astraform customer or establish real-model simulation success. Use the SDK
workflow above for that purpose. Native simulations use supported SDK operations;
retired clock-runtime workflows are not supported launch instructions.


## Same-run evidence and local image-only starter

The existing launcher accepts `--output DIRECTORY --wait` to save the create,
publish and launch identities before their requests, then inspect the accepted
run and export terminal evidence. A new launch requires an empty directory;
a transport timeout never causes a new customer or request. If the domain
temporarily has no launch capacity, the SDK launcher can submit the same
request up to three times. Use the returned run ID to resume.

```sh
ASTRAFORM_API_BASE=http://localhost:8084 \
  python3 starters/campaign-launch-readiness/run-customer.py \
  --inspect RUN_ID --output /tmp/marketing-advice --wait
```

`--inspect` is read-only. Status/ledger/export reads can retry bounded temporary
transport errors against that same run. The observer waits up to 1,500 seconds
by default. Changing `--timeout` changes only that wait. If it expires, inspect
the same run again. If you saved `launch-request.json` but never received a run
ID, replace `--inspect RUN_ID` with `--resume-launch` on that same deployment.
It submits the original request and may start the Journey if it was never
accepted. Saved evidence keeps unsuccessful goals and original messages.

[The campaign starter](README.md)
packages the launcher, selected scenario and private-network image topology. Use images
and a platform with the capabilities required by the selected configuration;
the source templates do not update existing published images or archives.
Current domain source uses Java SDK 0.4.6, and the customer templates use Python
SDK 0.3.6. If you customize the templates, use a tools image with a compatible SDK.
