# Banking starter

Use `bundle-manifest.json` and `image-lock.json` from your archive for the
exact compatibility requirements and images. This guide covers **v0.2.4**
with a **Platform v0.4.0** baseline, **`ai.astraform:sdk-java:0.4.6`** for Java banking,
**`astraform-sdk==0.3.6`** and **contracts 1.2.6**.

Since v0.2.3 the launcher prints a summary and saves detailed requests and results in the directory you select with `--output`. Older launchers can print full requests and results. Follow the guide included in your archive.

For samples v0.2.0, follow the bundled instructions for Java SDK 0.4.4,
Python SDK 0.3.4 and contracts 1.2.2.

Run a model-backed banking customer against a banking advice agent over A2A 1.0 JSON-RPC. The customer can read its own account through MCP; the advice agent reads the same partner-owned records through the banking API. Bank data lives in the starter's PostgreSQL database. Astraform stores simulation state and evidence separately. The bank is a domain provider; `remote-domain.v1` and its profile names identify its supported provider protocol.

Download the platform and one published starter archive, verify their checksums, and configure your models. The supplied images include the SDKs and launch tools; no private source checkout, image build or host SDK installation is required for the container workflow.

## Choose a banking scenario

| Variant | Example filename for v0.2.4 | Behavior |
| --- | --- | --- |
| Python issued | `astraform-banking-starter-v0.2.4.tar.gz` | Explain an existing January statement using the Python bank. |
| Java issued | `astraform-java-banking-issued-starter-v0.2.4.tar.gz` | The same enquiry using the Java bank. |
| Java monthly | `astraform-java-banking-monthly-starter-v0.2.4.tar.gz` | Generate January–March statements through the Java native provider. |

The issued customer, Avery, has AUD 100 available and wants to understand the bank's explanation of the AUD 48 minimum, AUD 1,200 full balance and due date. Reading account records can inform the customer's questions; a lookup alone does not satisfy this request for advice. The model chooses its questions, lookups and clarifications. This enquiry does not make or schedule a payment, monitor a due date or generate another statement.

The monthly scenario starts on 15 January and retains participation through 2 April. The bank generates statements through `remote-domain.native-reference-state.v1` and the `banking-reference` binding. The customer can wait, finish a conversation and react to later observations. No script advances a global clock or supplies follow-up messages. The March receipt is its configured goal boundary; inspect January/February work and horizon coverage separately.

`starter-config.json` identifies the selected implementation and scenario. Java uses bank port 8094, JDBC settings and domain `banking`; Python uses port 8092, its PostgreSQL URL and domain `banking-python`. Both use the same advice-agent image and Python customer launcher. A Java bank provider does not select a Java customer client; use the optional Java SDK route below for that.

## Download and extract

Choose a published version under [samples releases](https://github.com/astraform/samples/releases)
and download the archive for your scenario and its matching `.sha256` file.
Keep the starter beside the separately extracted
[Platform bundle](https://github.com/astraform/releases/releases).

Replace the example filename with the exact name of your download.

```sh
archive=astraform-banking-starter-v0.2.4.tar.gz
shasum -a 256 -c "$archive.sha256" &&
tar -xzf "$archive" &&
cd "${archive%.tar.gz}"
```

On Linux, `sha256sum -c` can replace `shasum -a 256 -c`. Keep `bundle-manifest.json`, `image-lock.json`, `release.env` and `starter-config.json` with the extracted files. They record compatibility, package contents and the pinned images; platform and samples versions are independent.

## Prerequisites

- Platform v0.4.0 or a compatible later release, initialized for Gemini or Ollama, with its customer model configured. Substitute your extracted folder name for `astraform-platform-v0.4.0` in the examples.
- Docker Engine/Desktop with Compose v2, Python 3.10+ for initialization, and the platform bundle's stated resources and image-store requirements. Run both bundles on the same Docker engine.
- A partner model. Gemini requires a key. Ollama requires the selected model to be installed and reachable from a container. On Linux, a loopback-only listener may be unreachable from the Docker bridge.

The starter publishes no host ports. Partner services connect to the platform's private Docker network; the bank database stays on a separate private network. Use a trusted local/private environment.

### Choose what the models can see

Use synthetic accounts and statements. Check the provider configured for each model before starting. A remote provider receives the model inputs even when you run the containers locally.

- The customer model receives the customer's instructions, current state, observations and recent conversation. These can include account lookups, replies and recalled history.
- The advice model receives the customer's question, account records and statement details, including amounts and dates.
- When semantic memory is enabled, the embedding model can receive excerpts from the run and text used to search past events.

Anyone with a copy of `scenario.json` can read the example response conditions. Keep confidential decision rules out of that file.

## Upgrade from v0.2.3

For an existing banking connection, use the same bank and scenario. Finish
active runs and back up the platform's `private/runtime.properties`, your
starter configuration, volumes and saved runs. Skip `init.py` on this path.

1. In the freshly extracted v0.2.4 directory, run `mkdir -m 700 private runs`.
   Copy the existing starter's `.env` and `private/partner.env` to the same
   paths in the new directory with owner-only access. Keep the original
   project name, network and database password. Use the new archive's
   `image-lock.json` and `release.env`.
2. From the new starter directory, print the updated connection setting.

   ```sh
   python3 - <<'PY'
   import json
   with open("bank-backend.input.schema.json") as source:
       schema = json.dumps(json.load(source), separators=(",", ":"))
   print("simulation.event.runtime.a2a.targets.banking-advice.input-schema-json=" + schema.replace(chr(92), chr(92) * 2))
   PY
   ```

3. Replace the existing `banking-advice.input-schema-json` line in the
   platform's `private/runtime.properties` with that single line. Preserve
   other connections and timeouts. Choose a new `BANKING_LLM_BINDING_REVISION`
   in `private/partner.env` and set the same value for
   `simulation.event.runtime.a2a.targets.banking-advice.binding-revision`.
4. From the platform directory, run `./astraform.sh up -d --wait` to ensure
   the platform and its network are available. If Runtime was running when
   you edited the file, run `./astraform.sh up -d --force-recreate --wait agent-runtime`
   to load the updated schema.
5. Run `./starter.sh config --quiet`, `./starter.sh pull` and
   `./starter.sh up -d --wait` from the new starter directory.
   Review your [scenario](#configure-the-customer-and-scenario) before a fresh launch.

## Connect and start

For a fresh platform connection map, initialize from the extracted starter directory. To add Java monthly banking to an existing marketing installation, skip this initializer and use [the complete second-domain procedure below](#add-java-monthly-banking-to-an-existing-marketing-installation).

```sh
python3 init.py --platform ../astraform-platform-v0.4.0
```

Use the actual platform folder name. By default the starter selects its own template matching `ASTRAFORM_MODEL_PROFILE` in the platform's `.env`. It does not copy customer credentials or custom model settings. Add `--model gemini` or `--model ollama` to override the partner profile, or if the platform has no recognized profile or an older starter requires the option.

Initialization writes `.env` and `private/partner.env`, creates `runs/`, backs up the platform Runtime connection file and appends the starter's MCP/A2A bindings and, for monthly banking, its native-domain binding. It starts no services or simulations. Existing banking bindings, request/poll timeouts or an already initialized starter are refused. Use the second-domain procedure for the supported monthly-on-marketing case.

In `private/partner.env`, keep the supplied `BANKING_LLM_MODEL` or enter a chat model ID of up to 512 characters available from your provider. Use unquoted single-line values. Set `BANKING_LLM_API_KEY` for Gemini. The advice agent needs an OpenAI-compatible Chat Completions endpoint that accepts `max_tokens` and the configured reasoning effort and returns a complete text answer.

The customer uses `AI_CHAT_MODEL` in the platform's `private/model.env`. The two roles may use different providers. To use one chat model for both, select matching profiles and set both model IDs explicitly. Keep the scenario's `local-customer` binding and follow the platform guide for the customer's structured replies, memory embedding model and dimensions.

| Partner setting | Gemini template | Ollama template |
| --- | --- | --- |
| Reasoning | `BANKING_LLM_REASONING_EFFORT=high` | `BANKING_LLM_REASONING_EFFORT=high` (thinking enabled) |
| Output ceiling | 32,768 tokens | 32,768 tokens |
| Temperature | `1.0` | `1.0` |
| Model deadline | 60 seconds | 840 seconds |
| A2A request and poll timeouts | 120 seconds each | 900 seconds each |
| Model attempts | One, without automatic retries | One, without automatic retries |

For Ollama, install the model named by `BANKING_LLM_MODEL` on the server used by the partner. Use `ollama list` there to check the exact tag. The partner's OpenAI-compatible API cannot set context per request. [Configure the Ollama server](https://docs.ollama.com/api/openai-compatibility#setting-the-local-context-size) for at least 65,536 context tokens so the input and output ceiling fit. The platform's Ollama customer profile also enables thinking and uses a 65,536-token context and 32,768-token output ceiling.

For a model or generation-setting change, finish existing runs first. Update `private/partner.env` and `BANKING_LLM_BINDING_REVISION`. Align the Runtime target's `simulation.event.runtime.a2a.targets.banking-advice.binding-revision` and check that both A2A timeouts cover the new budget. Recreate `advice` and `agent-runtime` and launch a fresh run. For customer-model changes, follow the platform guide, including its `AI_BINDING_REVISION` and memory-store requirements. Initialization does not rewrite an existing private profile.

Start the platform using its included guide, then start the starter:

```sh
# From the platform bundle directory:
./astraform.sh up -d --wait

# From this starter directory:
./starter.sh config --quiet
./starter.sh pull
./starter.sh up -d --wait
```

On a cold start, the Java bank can take a minute or more to load. Docker
allows two minutes for startup and starts the advice agent as soon as the
bank passes its health check. If startup fails, run `./starter.sh ps` and
`./starter.sh logs --tail 100 bank`. Once the bank is healthy, repeat
`./starter.sh up -d --wait` in the same directory. This preserves bank data.

If Runtime was already running during initialization, recreate it to load the new connections. From the platform directory:

```sh
./astraform.sh up -d --force-recreate --wait agent-runtime
```

Initialization reserves 60 seconds beyond the model deadline for bank reads and response handling. Both A2A timeouts must fit within the platform's 900-second limit, so a custom partner template can set `BANKING_LLM_TIMEOUT_SECONDS` up to 840. Those timeouts do not extend the model deadline or retry model generation. The platform's separate root-event recovery budget handles durable A2A receipts.

The advice agent bounds the full upstream response, including reasoning, to 1 MiB and accepts a final answer of at most 4,096 characters. Truncated, oversized or late responses fail without repairing the answer, substituting advice or automatically retrying the model. Thinking and a successful transport response do not guarantee accurate advice or customer understanding; inspect the actual answer against bank records.

## Add Java monthly banking to an existing marketing installation

Use this route with the **Java monthly v0.2.4 archive** on a compatible platform installation that already runs the marketing starter. Extract a new monthly-banking archive beside that platform and work from the new starter directory. Do not rerun either initializer, reinitialize the platform or reuse an already configured banking starter. The fixed `banking`, `banking-advice` and `banking-reference` binding names must not already be in use.

Finish active simulations before changing Runtime connections. Keep the existing platform project, model files, marketing credentials, database/evidence volumes and saved run IDs. Adding these static connections requires one Runtime recreation; it is not live domain registration. After setup, both configured domains use the same platform SDK endpoint and dashboard.

### 1. Check the existing installation

Use the actual platform folder name in every block. Read its deployment identity and relevant connections:

```sh
platform=../astraform-platform-v0.4.0
grep '^COMPOSE_PROJECT_NAME=' "$platform/.env"
grep -nE '^[[:space:]]*simulation[.]event[.]runtime[.]a2a[.](request-timeout|poll-timeout)[[:space:]]*[=:]' "$platform/private/runtime.properties"
if grep -Eq '^[[:space:]]*simulation[.]event[.]runtime[.](mcp[.]bindings[.]banking[.]|a2a[.]targets[.]banking-advice[.]|domain[.]bindings[.]banking-reference[.])' "$platform/private/runtime.properties"; then
  printf 'Banking connections already exist; stop this procedure.\n'
else
  printf 'No existing banking connections found.\n'
fi
```

The project value identifies the **platform**. Check that no banking connections exist and that both shared A2A budgets cover every connected agent. The supplied Gemini bank requires `120s` and the Ollama bank requires `900s`. Check the template in your archive for older or custom profiles and allow 60 seconds beyond its model deadline. If either budget is missing or too short, stop and review the configuration before continuing. For example, a marketing installation with `150s` timeouts can add the Gemini bank but needs both timeouts increased to `900s` for the supplied Ollama bank. Edit existing keys in place and preserve longer budgets. Leave the customer model deadline and durable A2A recovery settings unchanged.

### 2. Prepare private banking configuration

The following block generates a separate bank project and database password, joins the existing platform network, copies the selected partner profile and writes only a banking connection fragment. It refuses an existing starter or conflicting banking bindings before creating files. It does not change the platform yet.

Set `partner_model` to `gemini` or `ollama` to copy the profile you checked above. The input schema is read from the downloaded archive and escaped for the Java properties file. Do not paste an unescaped JSON schema into that file.

```sh
(
  set -eu
  umask 077
  platform=../astraform-platform-v0.4.0
  runtime="$platform/private/runtime.properties"
  partner_model=gemini
  test -f "$platform/.env"
  test -f "$runtime"

  python3 - <<'PY'
import json
configuration = json.load(open("starter-config.json"))
if (configuration.get("bankImplementation"), configuration.get("scenario")) != ("java", "monthly"):
    raise SystemExit("Use the Java monthly starter for this procedure")
PY
  for candidate in .env private runs; do
    if [ -e "$candidate" ]; then
      printf 'Use a fresh starter extraction; preserving %s\n' "$candidate" >&2
      exit 1
    fi
  done
  if grep -Eq '^[[:space:]]*simulation[.]event[.]runtime[.](mcp[.]bindings[.]banking[.]|a2a[.]targets[.]banking-advice[.]|domain[.]bindings[.]banking-reference[.])' "$runtime"; then
    printf 'Banking connections already exist; do not append another banking starter.\n' >&2
    exit 1
  fi
  platform_project=$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' "$platform/.env")
  case "$platform_project" in
    ''|[!a-z0-9]*|*[!a-z0-9_-]*) printf 'Check the existing platform project name.\n' >&2; exit 1 ;;
  esac
  test "${#platform_project}" -le 63
  bank_project=astraform-bank-$(python3 -c 'import secrets; print(secrets.token_hex(5))')
  bank_password=$(python3 -c 'import secrets; print(secrets.token_hex(24))')
  schema=$(python3 - <<'PY'
import json
with open("bank-backend.input.schema.json") as source:
    schema = json.dumps(json.load(source), separators=(",", ":"))
print(schema.replace(chr(92), chr(92) * 2))
PY
  )

  mkdir -m 700 private runs
  cp "models/$partner_model.env.example" private/partner.env
  revision=$(sed -n 's/^BANKING_LLM_BINDING_REVISION=//p' private/partner.env)
  test -n "$revision"
  cat > .env <<EOF
COMPOSE_PROJECT_NAME=$bank_project
ASTRAFORM_NETWORK=${platform_project}_default
BANKING_DB_PASSWORD=$bank_password
BANKING_SERVICE_PORT=8094
BANKING_NATIVE_ENABLED=true
LOCAL_UID=$(id -u)
LOCAL_GID=$(id -g)
EOF
  cat > private/runtime-bindings.properties <<EOF

# Banking starter: $bank_project
simulation.event.runtime.mcp.bindings.banking.endpoint=http://$bank_project-bank:8094/mcp
simulation.event.runtime.mcp.bindings.banking.binding-revision=$revision
simulation.event.runtime.mcp.bindings.banking.allowed-tool-names=get_customer_accounts
simulation.event.runtime.mcp.bindings.banking.allow-insecure-http=true
simulation.event.runtime.a2a.targets.banking-advice.base-url=http://$bank_project-advice:8099
simulation.event.runtime.a2a.targets.banking-advice.binding-revision=$revision
simulation.event.runtime.a2a.targets.banking-advice.allow-insecure-http=true
simulation.event.runtime.a2a.targets.banking-advice.input-schema-json=$schema
simulation.event.runtime.domain.bindings.banking-reference.base-url=http://$bank_project-bank:8094
simulation.event.runtime.domain.bindings.banking-reference.domain-id=banking
simulation.event.runtime.domain.bindings.banking-reference.binding-revision=$revision
simulation.event.runtime.domain.bindings.banking-reference.allow-insecure-http=true
EOF
  chmod 600 .env private/partner.env private/runtime-bindings.properties
)
```

For Gemini, set `BANKING_LLM_API_KEY` in the new starter's `private/partner.env`. Leave the platform's `private/model.env` and the marketing starter's private files alone. The generated `ASTRAFORM_NETWORK` joins the existing project; the new `COMPOSE_PROJECT_NAME` owns only the bank stack. Keep the generated database password private.

### 3. Install only the new connections

Review `private/runtime-bindings.properties`. It contains the banking MCP endpoint and scoped tool, banking-advice A2A endpoint and input schema, and the monthly native-provider endpoint. Its revisions come from the copied partner profile. It deliberately contains no shared A2A timeout, model setting or marketing credential.

Append it once, retaining a private backup and the existing Runtime file inode:

```sh
(
  set -eu
  umask 077
  platform=../astraform-platform-v0.4.0
  runtime="$platform/private/runtime.properties"
  test -f "$runtime"
  test -f private/runtime-bindings.properties
  test ! -e private/runtime.properties.before-starter
  if grep -Eq '^[[:space:]]*simulation[.]event[.]runtime[.](mcp[.]bindings[.]banking[.]|a2a[.]targets[.]banking-advice[.]|domain[.]bindings[.]banking-reference[.])' "$runtime"; then
    printf 'Banking connections already exist; nothing was appended.\n' >&2
    exit 1
  fi
  cp "$runtime" private/runtime.properties.before-starter
  chmod 600 private/runtime.properties.before-starter
  cat private/runtime-bindings.properties >> "$runtime"
)
```

The backup is a snapshot, not a general rollback command: restoring it later could remove connections added afterward. Do not replace the platform file with the banking fragment or remove the existing marketing block.

Start only the new partner stack and load its connections into Runtime:

```sh
# From the new monthly starter directory:
./starter.sh config --quiet
./starter.sh pull
./starter.sh up -d --wait

# From the existing platform directory:
./astraform.sh up -d --force-recreate --wait agent-runtime
```

### 4. Check the shared platform without launching

From the monthly starter directory, inspect the configured banking tool through the native Python SDK:

```sh
./starter.sh run --rm --entrypoint python customer -c '
import os
from astraform_platform_client import ApiClient, Configuration
from astraform_platform_client.api.simulation_events_api import SimulationEventsApi
with ApiClient(Configuration(host=os.environ["ASTRAFORM_API_BASE"], retries=0)) as client:
    result = SimulationEventsApi(client).inspect_public_customer_mcp_capabilities("banking")
    print("Binding:", result.binding_key)
    print("Tools:", ", ".join(tool.name for tool in (result.tools or [])))
'
```

Check that the response identifies binding `banking` and tool `get_customer_accounts`. This discovers capabilities; it does not seed bank records, create a Catalog definition, launch a Journey or invoke a customer/partner model. It does not replace a real simulation when you intentionally choose to run one.

If this read returns HTTP 503 while services are starting, wait a few
seconds and repeat the read. If it persists, check the bank's health and
the Platform runtime connection before launching.

Read a saved marketing run through the same platform, replacing `EXISTING_MARKETING_RUN_ID` with its ID from the dashboard:

```sh
./starter.sh run --rm customer --inspect EXISTING_MARKETING_RUN_ID \
  --output /runs/retained-marketing --timeout 60
```

This inspection performs only SDK reads and exports. Confirm the saved result is unchanged. After an intentional monthly launch below, the dashboard's simulation library should show both domains. Preserve the same platform project and storage when restarting; stop or remove only the chosen starter when you no longer need its services.

## Configure the customer and scenario

Review `scenario.json` before a new launch. Persona and goal describe a human purpose; response conditions check configured receipt evidence rather than prescribing the customer's words.

| What you control | Field in `scenario.json` |
| --- | --- |
| Persona and purpose | `catalogDraftRequest.draft.role`, `purpose`, `constraints`, `additionalInstructions` |
| Customer goal | `catalogDraftRequest.draft.goals` |
| Customer model binding | `catalogDraftRequest.draft.execution.modelBindingKey` (`local-customer` for either profile) |
| Tool allowance | `catalogDraftRequest.draft.tools`: customer-scoped `get_customer_accounts` and its `maxCalls` limit |
| Bank seed | `bankCustomerSeed.accounts` and `bankCustomerSeed.statements` |
| Initial personal facts | `launchRequestTemplate.facts` and `initialAgentState` |
| Required partner evidence | `launchRequestTemplate.completionPolicy.partnerResponseConditions` |
| Wait for customer completion | `launchRequestTemplate.completionPolicy.requireCustomerFinish` |
| Stopping bounds | `launchRequestTemplate.maxPartnerInteractions`; `completionPolicy.maxCustomerDecisions`, `maxRepeatedExchanges`, `maxWallTimeMs` |

Issued banking permits four partner interactions, ten customer decisions, three repeated exchanges and two hours of wall time. Its `requireCustomerFinish: true` waits for an accepted customer FINISH after matching bank evidence so a useful clarification can continue. It neither forces the customer to finish nor scores whether the prose explains the AUD 100 budget correctly. Omission or explicit false retains receipt-qualified completion. An explicit Boolean still requires a typed SDK that preserves it; the launcher rejects unsupported serialization before bank seeding or Catalog/Journey writes.

The issued bank seed and launch time must match. Extending its horizon alone does not enable monthly statement generation. The monthly archive supplies its own scenario, empty initial statements, native binding and `THROUGH_HORIZON` participation. It omits `requireCustomerFinish`, permits twenty customer decisions and has a ten-minute wall-time bound. Goal status and participation through the horizon are separate results; model failures and exhausted limits remain recorded outcomes.

**Monthly banking with Ollama** can exhaust ten minutes during a single model call. If either role uses a slow local model, consider setting `launchRequestTemplate.completionPolicy.maxWallTimeMs` in the extracted `scenario.json` to `7200000` (two hours) before a fresh launch. Initialization leaves your scenario unchanged. The observation command below allows extra time for accepted work and finalization.

The launcher creates a fresh bank context, discovers the actual MCP descriptor and pins its binding/schema identities. It binds access to `customer-a`; leave the corresponding placeholders in the scenario. The LLM does not select another customer identity or account. The partner reads the same scoped bank records through its own banking API. Use a separate new run directory for an intentional experiment, and change the scenario only before that launch.

### Compatibility

Issued banking's strict-FINISH behavior requires Platform v0.3.0 or later, and its explicit `domainId` raises the requirement to v0.4.0. The monthly scenario requires retained-participation support. Installing a newer SDK does not upgrade platform images.

Older Python SDK 0.3.2 cannot preserve an explicit `requireCustomerFinish` field; do not substitute it for the issued launcher. The historical Samples v0.1.0 archive targets Platform v0.2.0 and Python 0.3.2 instead; follow that archive's own guide and manifest. Initialization never upgrades platform images or silently removes a completion criterion.

## Launch once, then inspect the same run

The `advice` image includes `run-customer.py` and its shared SDK evidence observer in `/app`. From the starter directory:

```sh
./starter.sh run --rm customer --output /runs/first-run --wait --timeout 8220
```

The native SDK launcher seeds the isolated bank context, discovers the scoped tool, creates and publishes one customer, launches one Journey and waits for its evidence. It saves operation identities before writes. `runs/first-run/manifest.json` records the accepted run and Catalog IDs.

The default observation wait is 8,220 seconds, allowing a two-hour admission window and additional time for accepted work and finalization. It does not extend a model deadline or the scenario wall-time bound.

If the local wait expires after launch, replace `RUN_ID` with `launch.runId` from the launch summary or `runId` from the saved manifest. Continue reading the same run.

```sh
./starter.sh run --rm customer --inspect RUN_ID --output /runs/first-run --wait --timeout 8220
```

If you have no run ID and the launch response was interrupted, keep the
original deployment, database and output directory. With a saved
`launch-request.json` and no `launch.json`, use the same request again.

```sh
./starter.sh run --rm customer --resume-launch --output /runs/first-run --wait --timeout 8220
```

This can start the simulation if the first request never reached the
Platform. If it was accepted, the Platform returns the existing run.
Do not edit the saved files, restore an older database or point the starter
at a different deployment. A fresh launch creates a new request and can
incur additional model charges.

The launcher retries selected temporary HTTP 503 errors once during tool
discovery or launch preflight. It keeps the same
launch request and never repeats bank setup or customer publication for
that retry. Model generation has its own limits.

If tool discovery failed before customer creation, there is no launch
to resume. Check service health and the banking connection, then start
in a fresh output directory. Keep the original directory for diagnosis.

For a new intentional simulation, choose a new directory such as `/runs/second-run`. Keep host-owned references out of model-authored messages and retain failed outcomes rather than rewriting them to make a run pass.

## Use the Java customer SDK

The container launcher uses Python even when the bank provider is Java. To let Java own customer creation, publication, launch and export, prepare the selected banking scenario first:

```sh
./starter.sh run --rm customer --prepare-only --output /runs/java-prepared
```

This seeds one bank context and discovers the scoped MCP descriptor. It writes `runs/java-prepared/prepared-scenario.json` with top-level `catalog` and `launch` objects, plus setup receipts. Preparation writes partner-bank data but makes no Catalog create/publish or Journey launch request and invokes no customer model. Use a new empty directory for each intentional preparation.

Follow the [Java client and SDK setup guide](https://astraform.ai/docs/starters/java-banking/#java-sdk-client).
To match the current samples source, set the client POM dependency to
`ai.astraform:sdk-java:0.4.6`. This changes only the client you build locally.
Pass the prepared banking JSON to `FirstSimulation launch SCENARIO OUTPUT`.
Use its absolute host path, such as
`/absolute/path/to/starter/runs/java-prepared/prepared-scenario.json`.
The container path `/runs/java-prepared` and the generic returns scenario
are unsuitable for this launch.

Set `ASTRAFORM_API_BASE` to the platform's deployment origin without `/api`. Choose a separate Java output directory that does not yet exist, such as `first-run`; do not create it in advance. The Java client validates typed field preservation before Catalog writes. Use its inspect/resume commands with the original saved directory and identities after an uncertain response; do not prepare or launch a replacement. The downloadable Java client is separate from the starter archive and requires JDK 21+ and Maven on the host.

## Read the result

The launcher prints the Catalog IDs, `launch.requestId` and `launch.runId` after acceptance. When the run ends, the summary shows `runId`, `status`, `goal.status` and `stopReason`. If the platform supplies no goal status, `goal` is `null`. Check the files under `runs/first-run/` for details.

- `manifest.json`: run and Catalog identities.
- `run.json`: platform status, goal state and stopping reason.
- `ledger.json`: up to 100 entries per ledger category for bounded inspection.
- `evidence.zip`: exported exchanges and tool activity once the export is ready.
- `launch-request.json` and `launch.json`: the full launch request and accepted response.

Check `status`, `metadata.nativeProgress.goal.status` and `metadata.nativeProgress.stopReason` in `run.json`. A completed run and achieved configured goal do not establish that the answer is correct. Inspect the actual customer messages, partner replies and MCP activity in the export. For monthly banking, also inspect statement periods, domain work and horizon coverage; a March receipt alone does not establish the earlier review or customer understanding.

Exit 0 means the SDK operation or evidence collection succeeded, including collection of a failed or abandoned goal. Exit 1 indicates a client/API error, 2 invalid arguments and 3 a local observation deadline. Real models can make different communication and tool choices; the launcher does not rewrite them.

For service diagnosis, use `./starter.sh ps` and `./starter.sh logs --tail 100 bank advice`. The advice agent's health endpoint does not call the model provider or check whether Ollama has the requested model. The simulation exercises the actual model, MCP and A2A path.

Keep `.env`, `private/`, `runs/`, Java output, terminal output and logs private. For support, share the starter variant, versions, failed step and a redacted error. To discuss results, summarize whether the advice matches the synthetic statement and why the run stopped. Omit identifiers and raw messages.

## Stop and preserve data

Stop this starter before taking down the platform network:

```sh
./starter.sh down
```

Ordinary `down` removes its containers and internal network while retaining bank data and the host `runs/` directory. Preserve the platform's database and evidence volumes as well. Use `./starter.sh down -v` only when this starter's bank database is confirmed disposable after saving evidence. Do not use global Docker cleanup commands.

To disconnect permanently, remove this starter's marked banking block from the platform Runtime connection file. Restore the initializer's backup only if no later connection changes need preserving.

## License

Astraform-authored code, configuration and documentation in this component are licensed under [Apache License 2.0](LICENSE); see [NOTICE](NOTICE). Third-party dependencies retain their own terms. This grant does not license Astraform's platform software or other sample components.
