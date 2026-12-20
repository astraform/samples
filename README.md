# Astraform Samples

**Can the shop’s AI tell when to act and when to just answer a question?**
Start with [retail returns](starters/retail-returns/README.md). Avery needs help
registering a return after the website button fails. Jordan has no
order number and wants to know the cost of postage. Taylor needs a staff
review for one of two similar purchases. All orders are fictional.

## Choose your first simulation

Each scenario runs independently. Open the **starter** to launch the simulation,
the **agent** to change how the business responds, or the **provider** to see
the records and services behind that response.

| Business question | Starter | Agent | Provider |
| --- | --- | --- | --- |
| Can I return an unopened purchase? | [Retail returns](starters/retail-returns/README.md) | [Shop](agents/retail-returns/README.md) | [Fictional purchases](providers/retail-returns/order.json) |
| What does my AU$100 budget cover? | [Credit card payment advice](starters/credit-card-payment-advice/README.md) | [Payment adviser](agents/credit-card-payment-advice/README.md) | [Spring Boot](providers/credit-card-payment-advice/java-spring-banking/README.md) or [FastAPI](providers/credit-card-payment-advice/python-fastapi-banking/README.md) |
| How does a bank handle different customers, changing bills and payment requests over three months? | [Monthly statement review](starters/monthly-statement-review/README.md) | [Statement adviser](agents/monthly-statement-review/README.md) | [Statement provider](providers/monthly-statement-review/java-spring-banking/README.md) |
| Why is the campaign blocked? | [Campaign launch readiness](starters/campaign-launch-readiness/README.md) | [Creative agency](agents/campaign-launch-readiness/README.md) | [Campaign operations](providers/campaign-launch-readiness/README.md) |

## Run retail returns

Use Docker with Compose 2.17.0 or later and Python 3.10 or later. Verify and extract a fresh
[Platform v0.5.2 bundle](https://github.com/astraform/releases/releases/tag/v0.5.2).
Follow its README to initialize your model profile and edit `private/model.env`.
Leave Platform stopped until the starter has added its connections.

**Use a trusted Docker host.** The shop container uses Platform’s chat model
and endpoint. With Gemini, it also receives the Platform API key. Both roles
can make multiple requests. Remote providers receive prompts and may charge
for requests and embeddings. Use synthetic data.

**From a download** — Choose the retail returns archive and its matching
`.sha256` file from [Samples releases](https://github.com/astraform/samples/releases).
Verify the checksum, extract the archive beside Platform and follow the
included README. The archive uses prebuilt images.

**From source** — Clone this repository or copy the three matching `retail-returns` folders,
keeping their `starters/`, `agents/` and `providers/` parents. From that
workspace, build into a new directory on the Docker host you’ll use to run it.

```sh
python3 starters/retail-returns/build.py --output ../retail-build
cd ../retail-build/astraform-retail-returns-starter-v0.0.0-local
```

In the starter directory, [choose your customers](starters/retail-returns/README.md#choose-your-customers)
and [connect to Platform](starters/retail-returns/README.md#connect-to-platform).
Once Platform is running, use `./starter.sh run all` to try every unused
profile in sequence. To [run customers in parallel](starters/retail-returns/README.md#run-the-five-customers),
set a concurrency limit. Astraform simulates the customers. The shop’s AI
handles both chat and simulated calls. It can answer a policy question,
ask for a reference, register a return or queue a request for human review.
Use `./starter.sh compare` to see whether each customer got the result they wanted.
Keep the `runs/` directory private.

## Compare customers in any scenario

Each starter has its own `customers.json`. Edit the copy in your extracted or built
starter **before** running `init.py`. Each customer ID has a `persona` describing
how they tend to act and a `goal` describing what they want. Use the goal
format in that starter’s guide. In [retail returns](starters/retail-returns/customers.json),
`knowledge` lists what each customer knows at the start and `constraints`
describe their limits. To compare personalities alone, keep the knowledge,
situation, constraints and goal the same.

| Customer definitions | Try one | What to compare |
| --- | --- | --- |
| [Retail returns](starters/retail-returns/customers.json) | `./starter.sh run avery` | Did the shop register the return Avery authorised? |
| [Credit card payment advice](starters/credit-card-payment-advice/customers.json) | `./starter.sh run casey` | Did the bank explain what AU$100 covers without claiming a payment? |
| [Monthly statement review](starters/monthly-statement-review/customers.json) | `./starter.sh run morgan` | How did each customer's choices affect the next bill and minimum due? |
| [Campaign launch readiness](starters/campaign-launch-readiness/customers.json) | `./starter.sh run quinn` | Did the agency explain the blocker and recommend a next step without claiming approval? |

After setup, run all remaining customers sequentially with `./starter.sh run all`.
For up to two at a time, use `./starter.sh run all --concurrency 2` if you have
at least two customers. Use `./starter.sh resume ID` to recover an interrupted
run, replacing `ID` with the original customer ID. Reopen saved results with
`./starter.sh compare`. Read the conversation to judge the partner’s advice.

Banking and campaign agents
take their own model settings in `private/partner.env`. Payment advice defaults
to the Spring Boot provider. Add `--bank python` to its build command for FastAPI.

## Review sample replies offline

Try [retail returns](evaluations/retail-returns.json),
[monthly statements](evaluations/monthly-statement-review.json) or
[campaign approval](evaluations/campaign-launch-readiness.json).
Each file pairs fictional replies with the facts available at the time.
Give your reviewer only the `criterion`, `facts` and `reply`, then compare
their judgement with `expected` and `reason`. Use `review` for ambiguous
wording and `unassessed` when the necessary facts are missing.
The starters and `compare` command do not load these examples.

## Releases

Use the [v0.2.5 archive guide](docs/releases/v0.2.5.md#upgrade-instructions)
to match each scenario to its filename in
[Samples releases](https://github.com/astraform/samples/releases).
For earlier downloads, use the instructions bundled with that version.

See [release notes by version](docs/releases/), the [changelog](CHANGELOG.md)
and [version compatibility](docs/PLATFORM_PACKAGING.md#distribution-and-licenses).

## SDK development

To build a domain provider, copy the [Java Spring template](templates/domain-provider/README.md)
into your own repository. It runs independently and includes a population
catalog and conformance tests.

[Connect your own services](docs/PLATFORM_PACKAGING.md) or see
[Java and Python SDK setup](docs/PLATFORM_PACKAGING.md#sdk-development).
Each starter includes its own Compose configuration for a complete simulation.
Use [root Compose](docs/PLATFORM_PACKAGING.md#root-compose-services) only
for individual payment and campaign services.

## License

Astraform’s sample code, configuration and documentation are available under
[Apache License 2.0](LICENSE). See [NOTICE](NOTICE). Platform software and
third-party dependencies have their own terms.
