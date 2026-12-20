package banking.simulator.remote.domain;

import static banking.simulator.remote.domain.BankingRemoteDomainState.WORK_KIND;

import ai.astraform.remote.domain.openapi.models.RemoteDomainExecuteWorkRequest;
import ai.astraform.remote.domain.openapi.models.RemoteDomainExecuteWorkResponse;
import ai.astraform.remote.domain.openapi.models.RemoteDomainInspectionRequest;
import ai.astraform.remote.domain.openapi.models.RemoteDomainInspectionResponse;
import ai.astraform.remote.domain.openapi.models.RemoteDomainManifest;
import ai.astraform.remote.domain.openapi.models.RemoteDomainOpaqueState;
import ai.astraform.remote.domain.openapi.models.RemoteDomainPrepareRequest;
import ai.astraform.remote.domain.openapi.models.RemoteDomainPrepareResponse;
import ai.astraform.remote.domain.openapi.models.RemoteDomainProjection;
import ai.astraform.remote.domain.openapi.models.RemoteDomainScheduledWorkKind;
import ai.astraform.remote.domain.openapi.models.RemoteDomainShutdownRequest;
import ai.astraform.remote.domain.openapi.models.RemoteDomainShutdownResponse;
import ai.astraform.remote.domain.openapi.models.RemoteDomainStatusRequest;
import ai.astraform.remote.domain.openapi.models.RemoteDomainStatusResponse;
import ai.astraform.remote.domain.openapi.models.RemoteDomainSystemWorkWindowPayload;
import ai.astraform.remote.domain.openapi.models.RemoteDomainSystemWorkWindowRequest;
import ai.astraform.remote.domain.openapi.models.RemoteDomainSystemWorkWindowResponse;
import ai.astraform.remote.domain.openapi.models.RemoteDomainSystemWorkWindowResult;
import ai.astraform.remote.domain.sdk.RemoteDomainEnvelopeBuilder;
import ai.astraform.remote.domain.sdk.RemoteDomainManifestBuilder;
import ai.astraform.remote.domain.sdk.RemoteDomainProtocolException;
import ai.astraform.remote.domain.sdk.RemoteDomainRequestValidator;
import ai.astraform.remote.domain.sdk.RemoteDomainService;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.function.Supplier;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.ObjectMapper;

@Service
public class BankingRemoteDomainService implements RemoteDomainService {
    static final String DOMAIN_ID = "banking";
    static final String REFERENCE_PROFILE = "remote-domain.native-reference-state.v1";
    static final String NATIVE_PROVIDER_REVISION = BankingProviderIdentity.revision();
    private static final long MAX_NATIVE_TIME = 253402300799998L;

    private final ObjectMapper objectMapper;
    private final BankingAccountRepository accountRepository;
    private final boolean enabled;

    @Autowired
    public BankingRemoteDomainService(ObjectMapper mapper,
            @Value("${astraform.native-simulation.enabled:false}") boolean enabled,
            @Value("${astraform.native-simulation.profile}") String profile,
            ObjectProvider<BankingAccountRepository> repository) {
        this(mapper, enabled, profile, repository.getIfAvailable());
    }

    BankingRemoteDomainService(ObjectMapper mapper, boolean enabled, String profile, BankingAccountRepository repository) {
        if (!REFERENCE_PROFILE.equals(profile) || enabled && repository == null) {
            throw new IllegalArgumentException("Monthly statements require the reference profile and a bank database");
        }
        this.objectMapper = mapper;
        this.accountRepository = repository;
        this.enabled = enabled;
    }

    @Override
    public RemoteDomainManifest manifest() {
        var manifest = RemoteDomainManifestBuilder.remoteDomain()
                .domain(DOMAIN_ID, "Monthly statement bank", "Credit card statement review", BankingRemoteDomainState.SCHEMA_VERSION)
                .supportedAgentTypes(List.of("Customer"))
                .supportedInteractionModes(List.of("SIMULATION"));
        if (enabled) {
            manifest.supportsDomainSystemWorkWindow(true, List.of(
                            new RemoteDomainScheduledWorkKind(WORK_KIND, "Credit card statement close")))
                    .nativeReferenceState(NATIVE_PROVIDER_REVISION, Set.of(WORK_KIND), 1);
        }
        var result = manifest.build();
        result.getOperations().setControlAction(null);
        if (!enabled) result.getOperations().setDomainSystemWorkWindow(null);
        return result;
    }

    @Override
    public RemoteDomainPrepareResponse prepare(RemoteDomainPrepareRequest request) {
        RemoteDomainRequestValidator.validatePrepare(request, DOMAIN_ID);
        return referenceCall(request.getRequestId(), "prepare", () -> prepareReference(request));
    }

    @Override
    public RemoteDomainSystemWorkWindowResponse executeDomainSystemWorkWindow(RemoteDomainSystemWorkWindowRequest request) {
        RemoteDomainRequestValidator.validateDomainSystemWorkWindow(request, DOMAIN_ID);
        return referenceCall(request.getRequestId(), "domain-system-work-window", () -> executeReferenceWindow(request));
    }

    private RemoteDomainPrepareResponse prepareReference(RemoteDomainPrepareRequest request) {
        Map<String, Object> hints = nativeHints(request.getPayload().getInitialProjectionHints());
        Map<String, Object> customer = referenceCustomer(hints);
        return accountRepository.transact((String) customer.get("contextRef"), (String) customer.get("subjectRef"),
                request.getIdempotencyKey(), request, request.getDeadlineEpochMs(), RemoteDomainPrepareResponse.class, resource -> {
            requireReferenceFields(hints, Set.of("profile", "contextId", "expectedStateVersion", "logicalTimeEpochMs", "logicalHorizonEpochMs", "customerContext"));
            String contextId = referenceContextId(hints);
            long start = nativeLong(hints, "logicalTimeEpochMs");
            long horizon = nativeLong(hints, "logicalHorizonEpochMs");
            requireNativeTimes(start, horizon);
            if (nativeLong(hints, "expectedStateVersion") != 0 || request.getState() != null
                    || !resource.metadata().isEmpty() || resource.logicalTime() != start) {
                throw new IllegalArgumentException("Reference prepare must attach an unowned prepopulated customer at its inclusive logical time");
            }
            Map<String, Object> configuration = request.getPayload().getPersonaConfiguration() == null
                    ? Map.of() : request.getPayload().getPersonaConfiguration();
            if (!Set.of("decisionTriggerPolicy").containsAll(configuration.keySet())) {
                throw new IllegalArgumentException("Reference preparation accepts notification policy only; banking records must already be populated");
            }
            BankingCustomerDecisionTriggerPolicy.from(configuration.get("decisionTriggerPolicy"));
            var metadata = referenceMetadata(contextId, customer, 1, resource.version(), start, horizon, resource.state());
            var response = RemoteDomainEnvelopeBuilder.prepareResponse(request.getRequestId(), resource.subjectRef(),
                    referenceProjection(metadata, List.of()), referenceCheckpoint(metadata));
            response.getResult().setEvidenceEvents(List.of());
            response.getResult().setDomainSystemWork(new RemoteDomainSystemWorkWindowResult(start, start, 0, 0));
            return new BankingAccountRepository.Transition<>(response, resource.state(), metadata,
                    Map.of("agentId", request.getAgent().getAgentId(), "personaConfiguration", configuration));
        });
    }

    private RemoteDomainSystemWorkWindowResponse executeReferenceWindow(RemoteDomainSystemWorkWindowRequest request) {
        Map<String, Object> hints = nativeHints(request.getPayload().getContext());
        Map<String, Object> customer = referenceCustomer(hints);
        return accountRepository.transact((String) customer.get("contextRef"), (String) customer.get("subjectRef"),
                request.getIdempotencyKey(), request, request.getDeadlineEpochMs(), RemoteDomainSystemWorkWindowResponse.class, resource -> {
            requireReferenceFields(hints, Set.of("profile", "contextId", "expectedStateVersion", "logicalHorizonEpochMs", "customerContext", "resourceVersion"));
            Map<String, Object> previous = resource.metadata();
            if (request.getPayload().getTimeWindow().getPreviousTimeEpochMs() == null
                    || request.getPayload().getTimeWindow().getCurrentTimeEpochMs() == null) {
                throw new IllegalArgumentException("A complete monthly statement window is required");
            }
            long from = request.getPayload().getTimeWindow().getPreviousTimeEpochMs();
            long through = request.getPayload().getTimeWindow().getCurrentTimeEpochMs();
            if (previous.isEmpty() || !referenceContextId(hints).equals(previous.get("contextId"))
                    || !customer.equals(previous.get("customerContext"))
                    || !matchesCheckpoint(resource, request.getState(), request.getAgent().getAgentId())
                    || nativeLong(hints, "expectedStateVersion") != nativeLong(previous, "stateVersion")
                    || nativeLong(hints, "resourceVersion") != resource.version()
                    || nativeLong(hints, "logicalHorizonEpochMs") != nativeLong(previous, "logicalHorizonEpochMs")
                    || from != resource.logicalTime() || through <= from
                    || through > nativeLong(previous, "logicalHorizonEpochMs")
                    || through > nativeLong(previous, previous.containsKey("nextDueEpochMs") ? "nextDueEpochMs" : "noWorkBeforeEpochMs")
                    || !List.of(WORK_KIND).equals(request.getPayload().getWorkKinds())
                    || !Integer.valueOf(1).equals(request.getPayload().getMaxWorkItems())
                    || request.getPayload().getExecutionMode() != RemoteDomainSystemWorkWindowPayload.ExecutionModeEnum.EVALUATE_AND_EXECUTE) {
                throw new IllegalArgumentException("Reference window must match its authoritative customer, owner, versions and earliest logical boundary");
            }
            boolean due = previous.containsKey("nextDueEpochMs") && through == nativeLong(previous, "nextDueEpochMs");
            var next = due ? accountRepository.closeStatements(resource, through) : resource.state();
            var events = next.events();
            var metadata = referenceMetadata((String) previous.get("contextId"), customer,
                    Math.addExact(nativeLong(previous, "stateVersion"), 1), Math.addExact(resource.version(), 1),
                    through, nativeLong(previous, "logicalHorizonEpochMs"), next);
            var work = new RemoteDomainSystemWorkWindowResult(from, through, due ? 1 : 0, events.isEmpty() ? 0 : 1);
            work.setWorkResults(due ? List.of(next.workResult(through)) : List.of());
            work.setStateDeltas(events);
            work.setNextDueHints(List.of(metadata.containsKey("nextDueEpochMs")
                    ? Map.of("nextDueEpochMs", metadata.get("nextDueEpochMs"), "workKinds", List.of(WORK_KIND))
                    : Map.of("noWorkBeforeEpochMs", metadata.get("noWorkBeforeEpochMs"))));
            var configuration = mapValue(resource.configuration().get("personaConfiguration"));
            var policy = BankingCustomerDecisionTriggerPolicy.from(configuration.get("decisionTriggerPolicy"));
            work.setDecisionTriggers(policy.evaluate(events, through));
            var response = RemoteDomainEnvelopeBuilder.domainSystemWorkWindowResponse(request.getRequestId(), resource.subjectRef(),
                    referenceProjection(metadata, events), referenceCheckpoint(metadata), work, events);
            return new BankingAccountRepository.Transition<>(response, next, metadata, resource.configuration());
        });
    }

    private <T> T referenceCall(UUID requestId, String operation, Supplier<T> call) {
        try {
            if (!enabled) throw new IllegalArgumentException("Enable the bank database and native simulation first");
            return call.get();
        } catch (IllegalArgumentException | ResponseStatusException
                | DataIntegrityViolationException rejected) {
            String message = rejected instanceof ResponseStatusException status
                    ? status.getReason() : rejected instanceof DataIntegrityViolationException
                    ? "Banking context or statement identity conflicts with committed records" : rejected.getMessage();
            throw RemoteDomainProtocolException.domainRejected(requestId, operation,
                    "banking_reference_rejected", message, Map.of());
        }
    }

    private static Map<String, Object> nativeHints(Map<String, Object> context) {
        requireReferenceFields(context, Set.of("nativeSimulation"));
        return mapValue(context.get("nativeSimulation"));
    }

    private static Map<String, Object> referenceCustomer(Map<String, Object> hints) {
        Map<String, Object> customer = mapValue(hints.get("customerContext"));
        requireReferenceFields(customer, Set.of("contextRef", "subjectRef"));
        BankingAccountRepository.reference(customer.get("contextRef"));
        BankingAccountRepository.reference(customer.get("subjectRef"));
        return customer;
    }

    private static String referenceContextId(Map<String, Object> hints) {
        if (!REFERENCE_PROFILE.equals(hints.get("profile")) || !(hints.get("contextId") instanceof String value)
                || value.isBlank() || value.length() > 256) throw new IllegalArgumentException("Invalid native reference context identity");
        return value;
    }

    private static void requireReferenceFields(Map<String, Object> value, Set<String> fields) {
        if (value == null || !value.keySet().equals(fields)) throw new IllegalArgumentException("Invalid native reference fields: " + fields);
    }

    private static Map<String, Object> referenceMetadata(String contextId, Map<String, Object> customer,
            long stateVersion, long resourceVersion, long through, long horizon, BankingRemoteDomainState state) {
        if (stateVersion > 9_007_199_254_740_991L || resourceVersion > 9_007_199_254_740_991L) {
            throw new IllegalArgumentException("Native reference version exceeds the exact JSON integer range");
        }
        var metadata = new LinkedHashMap<String, Object>();
        metadata.put("contextId", contextId);
        metadata.put("stateVersion", stateVersion);
        metadata.put("processedThroughEpochMs", through);
        metadata.put("logicalHorizonEpochMs", horizon);
        long nextDue = BankingRemoteDomainState.nextBoundary(through);
        if (state.hasCardDebt() && nextDue <= horizon) metadata.put("nextDueEpochMs", nextDue);
        else metadata.put("noWorkBeforeEpochMs", Math.addExact(horizon, 1L));
        metadata.put("profile", REFERENCE_PROFILE);
        metadata.put("customerContext", customer);
        metadata.put("resourceVersion", resourceVersion);
        return metadata;
    }

    private static RemoteDomainOpaqueState referenceCheckpoint(Map<String, Object> metadata) {
        return new RemoteDomainOpaqueState(BankingRemoteDomainState.SCHEMA_VERSION, Map.of("nativeSimulation", metadata));
    }

    private static RemoteDomainProjection referenceProjection(Map<String, Object> metadata, List<Map<String, Object>> events) {
        Map<String, Object> observation = new LinkedHashMap<>();
        observation.put("domainId", DOMAIN_ID);
        observation.put("observedAtEpochMs", metadata.get("processedThroughEpochMs"));
        observation.put("observedAtUtc", Instant.ofEpochMilli(nativeLong(metadata, "processedThroughEpochMs")).toString());
        if (metadata.containsKey("nextDueEpochMs")) {
            observation.put("nextStatementAtEpochMs", metadata.get("nextDueEpochMs"));
            observation.put("nextStatementAtUtc", Instant.ofEpochMilli(nativeLong(metadata, "nextDueEpochMs")).toString());
        }
        observation.put("notifications", events.stream().map(BankingCustomerDecisionTriggerPolicy::notice).toList());
        var result = new LinkedHashMap<>(metadata);
        result.put("observation", observation);
        return RemoteDomainEnvelopeBuilder.projection(Map.of("nativeSimulation", result), List.of(), List.of(), Map.of(), Map.of());
    }

    @Override
    public RemoteDomainExecuteWorkResponse executeWork(RemoteDomainExecuteWorkRequest request) {
        RemoteDomainRequestValidator.validateExecuteWork(request, DOMAIN_ID);
        throw RemoteDomainProtocolException.invalidRequest(request.getRequestId(), "execute-work",
                "unsupported_work", "The bank accepts only monthly statement windows.", Map.of());
    }

    @Override
    public RemoteDomainStatusResponse status(RemoteDomainStatusRequest request) {
        RemoteDomainRequestValidator.validateStatus(request, DOMAIN_ID);
        return referenceCall(request.getRequestId(), "status", () -> {
            var resource = currentResource(request.getState(), request.getAgent().getAgentId());
            return RemoteDomainEnvelopeBuilder.statusResponse(request.getRequestId(), resource.subjectRef(),
                    referenceProjection(resource.metadata(), List.of()));
        });
    }

    @Override
    public RemoteDomainInspectionResponse inspection(RemoteDomainInspectionRequest request) {
        RemoteDomainRequestValidator.validateInspection(request, DOMAIN_ID);
        return referenceCall(request.getRequestId(), "inspection", () -> {
            var resource = currentResource(request.getState(), request.getAgent().getAgentId());
            return RemoteDomainEnvelopeBuilder.inspectionResponse(request.getRequestId(), resource.subjectRef(),
                    referenceProjection(resource.metadata(), List.of()));
        });
    }

    private BankingAccountRepository.Resource currentResource(RemoteDomainOpaqueState state, String agentId) {
        var customer = referenceCustomer(nativeHints(state.getData()));
        var resource = accountRepository.currentResource((String) customer.get("contextRef"), (String) customer.get("subjectRef"));
        if (!matchesCheckpoint(resource, state, agentId)) {
            throw new IllegalArgumentException("A current checkpoint for this customer is required");
        }
        return resource;
    }

    private boolean matchesCheckpoint(BankingAccountRepository.Resource resource, RemoteDomainOpaqueState state, String agentId) {
        return agentId != null && agentId.equals(resource.configuration().get("agentId"))
                && BankingRemoteDomainState.SCHEMA_VERSION.equals(state.getSchemaVersion())
                && objectMapper.readTree(objectMapper.writeValueAsString(Map.of("nativeSimulation", resource.metadata())))
                        .equals(objectMapper.readTree(objectMapper.writeValueAsString(state.getData())));
    }

    @Override
    public RemoteDomainShutdownResponse shutdown(RemoteDomainShutdownRequest request) {
        RemoteDomainRequestValidator.validateShutdown(request, DOMAIN_ID);

        return RemoteDomainEnvelopeBuilder.shutdownResponse(request.getRequestId(), true);
    }

    private static long nativeLong(Map<String, Object> metadata, String field) {
        return BankingAccountRepository.exactLong(metadata.get(field));
    }

    private static void requireNativeTimes(long start, long horizon) {
        if (start < 0 || horizon < start || horizon > MAX_NATIVE_TIME) {
            throw new IllegalArgumentException("Native logical time must be within epoch zero and year 9999, with horizon at or after start");
        }
    }

    private static Map<String, Object> mapValue(Object raw) {
        if (!(raw instanceof Map<?, ?> map)) {
            return Map.of();
        }
        LinkedHashMap<String, Object> value = new LinkedHashMap<>();
        map.forEach((key, entryValue) -> {
            if (key != null) {
                value.put(String.valueOf(key), entryValue);
            }
        });
        return value;
    }

}
