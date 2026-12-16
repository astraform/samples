# Domain provider template for Java and Spring

Use this Spring Boot template to implement the `remote-domain.v1` lifecycle
and a population catalog with the [Astraform SDK for Java](https://central.sonatype.com/artifact/ai.astraform/sdk-java/0.4.6).
For a complete example, [choose a simulation](https://github.com/astraform/samples#choose-your-first-simulation).

Use Java 21+ and Maven 3.9+. The template uses Spring Boot 4.1.1 and
two Astraform packages.

- `ai.astraform:sdk-java:0.4.6` at runtime, including the generated platform client.
- `ai.astraform:conformance-java:0.4.6` in test scope.

Both packages are published on Maven Central and use contracts 1.2.6.
The template uses Spring Boot’s public Maven parent and builds without
a separate SDK or Platform checkout. See
[SDK setup](https://github.com/astraform/samples/blob/main/docs/PLATFORM_PACKAGING.md#sdk-development).

Copy the directory containing this README, `pom.xml` and `src/` into your
service repository. Keep the SDK and conformance versions in sync using
`astraform.sdk.version` in the POM.

## Build and run

From the Samples repository root, verify the provider and start it.

```bash
mvn -B -ntp -f templates/domain-provider/pom.xml verify
java -jar templates/domain-provider/target/starter-java-spring.jar
```

If you copied just the template, run `mvn -B -ntp verify` and
`java -jar target/starter-java-spring.jar` inside the copied directory.

The default port is `8093`. Inspect service health and the provider’s public
metadata in another terminal.

```text
GET http://localhost:8093/actuator/health
GET http://localhost:8093/api/remote-domain/v1/manifest
GET http://localhost:8093/api/remote-domain/v1/population/catalog
```

The SDK controller adapter hosts the provider lifecycle routes. The example
service owns preparation, work execution, status, inspection, shutdown and opaque
state. It does not start Astraform or launch a customer simulation. Configure a
separately installed platform to reach this provider before launching a domain
scenario. See [Connect endpoints](https://github.com/astraform/samples/blob/main/docs/PLATFORM_PACKAGING.md#connect-endpoints).

Use the platform client in the same SDK to configure and launch customers.
See the [Java customer example](https://github.com/astraform/samples/blob/main/starters/credit-card-payment-advice/README.md#use-the-java-customer-sdk)
for a complete banking scenario.

## Population catalog

The provider reads this file from its resources directory.

```text
src/main/resources/population-catalogs/acme-remote.population-catalog.json
```

`AcmeRemoteDomainService.populationCatalog()` loads it with
`PopulationCatalogs.fromClasspath(...)`. The SDK validates the JSON before the
provider publishes it. Invalid archetypes, segment templates, run-path
eligibility or numeric fields are rejected at the provider boundary.

From the Samples root, check the catalog without starting Spring.

```bash
mvn -B -ntp -f templates/domain-provider/pom.xml compile exec:java -DskipTests
```

Inside the copied template, use `mvn -B -ntp compile exec:java -DskipTests`.

To run just the catalog file test from the Samples root, use the following command.

```bash
mvn -B -ntp -f templates/domain-provider/pom.xml -Dtest=AcmePopulationCatalogFileTest test
```

## Adapt your provider

1. Replace `DOMAIN_ID` and manifest metadata with your domain identity.
2. Replace the catalog JSON with your archetypes, recipes, member templates,
   validation rules and run-path eligibility.
3. Replace `AcmeRemoteDomainService` lifecycle logic with your business logic.
   Keep state opaque and versioned, and keep platform hosting concerns outside
   the domain service.
4. Run `mvn verify` against your provider. Its service-local conformance test
   drives lifecycle operations and the catalog route through HTTP using MockMvc.

The example records work IDs with insertion-ordered set membership. New IDs
count once; repeats return replay evidence without applying another effect. A
replay-only batch preserves the supplied checkpoint. The example keeps all replay history.
For production, choose durable storage and a retention period that fit your
workload.

Add only the public-contract capabilities your service needs, such as system
work windows, Policy Wind Tunnel endpoints, outcome scorecards or evidence for
provider-owned external calls. The provider must not import Astraform runtime
modules. If a capability requires host internals, address the public contract or
SDK gap rather than coupling the service to the platform implementation.
