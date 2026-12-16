# Astraform Samples

**Can Avery return these unopened headphones?** Start with
[retail returns](starters/retail-returns/README.md). Ask the shop on day 30,
then try day 31. Compare the shop’s actual advice with its 30-day policy.
The shop reads a fictional order and cannot issue a refund.

## Choose your first simulation

Each scenario runs independently. Open the **starter** to launch the simulation,
the **agent** to change how the business responds, or the **provider** to see
the records and services behind that response.

| Business question | Starter | Agent | Provider |
| --- | --- | --- | --- |
| Can I return an unopened purchase? | [Retail returns](starters/retail-returns/README.md) | [Shop](agents/retail-returns/README.md) | [Fictional order](providers/retail-returns/order.json) |
| What does my AU$100 budget cover? | [Credit card payment advice](starters/credit-card-payment-advice/README.md) | [Payment adviser](agents/credit-card-payment-advice/README.md) | [Java bank](providers/credit-card-payment-advice/java-spring-banking/README.md) or [Python bank](providers/credit-card-payment-advice/python-fastapi-banking/README.md) |
| What do I owe across three monthly statements? | [Monthly statement review](starters/monthly-statement-review/README.md) | [Statement adviser](agents/monthly-statement-review/README.md) | [Java bank](providers/monthly-statement-review/java-spring-banking/README.md) |
| Why is the campaign blocked? | [Campaign launch readiness](starters/campaign-launch-readiness/README.md) | [Creative agency](agents/campaign-launch-readiness/README.md) | [Campaign operations](providers/campaign-launch-readiness/README.md) |

## Run one example from source

Use Docker with Compose v2 and Python 3.10 or later. Verify and extract a fresh
[Platform v0.5.2 bundle](https://github.com/astraform/releases/releases/tag/v0.5.2).
Follow its README to initialize your model profile and edit `private/model.env`.
Leave Platform stopped until the starter has added its connections.

**Use a trusted Docker host.** The shop container uses Platform’s chat model
and endpoint. With Gemini, it also receives the Platform API key. Both roles
can make multiple requests. Remote providers receive prompts and may charge
for requests and embeddings. Use synthetic data.

Clone this repository or copy the three matching `retail-returns` folders,
keeping their `starters/`, `agents/` and `providers/` parents. From that
workspace, build into a new directory on the Docker host you’ll use to run it.

```sh
python3 starters/retail-returns/build.py --output ../retail-build
cd ../retail-build/astraform-retail-returns-starter-v0.0.0-local
```

Follow [Connect to Platform](starters/retail-returns/README.md#connect-to-platform)
from the generated starter directory. Once Platform is running, use
`./starter.sh run day-30` and check `runs/day-30/policy.json`. Repeat with
`./starter.sh run day-31` to see whether the shop changes its advice.
For a harder case, [compare five customers](starters/retail-returns/README.md#when-the-return-button-breaks)
on the last eligible day. Astraform simulates the customer. The shop’s AI
handles both chat and simulated calls. It can answer, use its return tool
or queue a request for human review. Use `./starter.sh compare` to see
which requests resulted in a registration and which still need attention.
Keep the `runs/` directory private.

For another scenario, use its starter guide above. Banking and campaign agents
take their own model settings in `private/partner.env`. Payment advice defaults
to the Java bank. Add `--bank python` to its build command to use Python.

## Releases

[Samples v0.2.4 downloads](https://github.com/astraform/samples/releases/tag/v0.2.4)
include the [banking starters](https://github.com/astraform/samples/blob/v0.2.4/deploy/banking-starter/README.md#choose-a-banking-scenario)
and [scheduled marketing](https://github.com/astraform/samples/blob/v0.2.4/deploy/marketing-starter/README.md).
Retail returns is available from source. Verify each download against its
matching `.sha256` file and follow the guide inside that archive.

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
