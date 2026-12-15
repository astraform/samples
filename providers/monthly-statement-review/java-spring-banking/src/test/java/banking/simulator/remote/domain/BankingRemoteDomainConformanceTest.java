package banking.simulator.remote.domain;

import static banking.simulator.remote.domain.BankingAccountPersistenceTest.envelope;
import static banking.simulator.remote.domain.BankingAccountPersistenceTest.prepare;
import static banking.simulator.remote.domain.BankingAccountPersistenceTest.seed;
import static banking.simulator.remote.domain.BankingAccountPersistenceTest.window;
import static banking.simulator.remote.domain.BankingRemoteDomainService.REFERENCE_PROFILE;
import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import ai.astraform.remote.domain.conformance.RemoteDomainContractValidator;
import ai.astraform.remote.domain.openapi.models.RemoteDomainOpaqueState;
import ai.astraform.remote.domain.sdk.RemoteDomainProtocol;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.test.web.servlet.MockMvc;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

@SpringBootTest(properties = {
        "banking.backend.enabled=true", "banking.backend.jdbc-url=jdbc:h2:mem:banking-conformance",
        "banking.backend.username=sa", "banking.backend.password=", "astraform.native-simulation.enabled=true"
})
@AutoConfigureMockMvc
class BankingRemoteDomainConformanceTest {
    private static final String REVISION = BankingRemoteDomainService.NATIVE_PROVIDER_REVISION;
    private static final String PIN = "X-Astraform-Expected-Provider-Revision";

    @Autowired MockMvc mockMvc;
    @Autowired ObjectMapper mapper;
    @Autowired BankingAccountRepository bank;

    @Test
    void manifestOffersOnlyMonthlyWindowsAndRejectsStaleProviderRevisions() throws Exception {
        assertThat(REVISION).matches("^(build|oci)-sha256:[0-9a-f]{64}$");
        var response = mockMvc.perform(get(RemoteDomainProtocol.MANIFEST_PATH).accept(RemoteDomainProtocol.MEDIA_TYPE))
                .andExpect(status().isOk()).andExpect(header().string("X-Astraform-Provider-Revision", REVISION))
                .andReturn().getResponse();
        var manifest = mapper.readTree(response.getContentAsByteArray());
        var validator = new RemoteDomainContractValidator(mapper);
        validator.assertValid("manifest", manifest);
        var capabilities = manifest.get("capabilities");
        var nativeProfile = capabilities.get("nativeSimulation");
        assertThat(validator.validateNative(REFERENCE_PROFILE, "manifest", nativeProfile)).isEmpty();
        assertThat(nativeProfile.get("providerRevision").asText()).isEqualTo(REVISION);
        assertThat(nativeProfile.get("workKinds")).isEqualTo(mapper.valueToTree(List.of("credit_card_statement_close")));
        assertThat(capabilities.get("domainSystemWorkKinds").size()).isOne();
        assertThat(capabilities.get("tools").size()).isZero();
        assertThat(capabilities.get("supportsScheduledWork").asBoolean()).isFalse();
        assertThat(capabilities.get("supportsControlActions").asBoolean()).isFalse();
        mockMvc.perform(post(RemoteDomainProtocol.PREPARE_PATH).header(PIN, "different-revision"))
                .andExpect(status().isPreconditionFailed())
                .andExpect(header().string("X-Astraform-Provider-Revision", REVISION));
    }

    @Test
    void monthlyBankDoesNotExposeProductsOrPolicyExperiments() throws Exception {
        mockMvc.perform(get("/api/products")).andExpect(status().isNotFound());
        mockMvc.perform(get("/policy-wind-tunnel/pack")).andExpect(status().isNotFound());
    }

    @Test
    void referenceAttachmentAndBillingWindowConformToSdkContracts() throws Exception {
        long february = 1769904000000L;
        long march = 1772323200000L;
        bank.seed("http", "a", seed("card", "3000"));
        var validator = new RemoteDomainContractValidator(mapper);
        var attach = prepare(mapper, "http", "a", "http-a", february);
        assertThat(validator.validateNative(REFERENCE_PROFILE, "prepareHints",
                mapper.valueToTree(attach).at("/payload/initialProjectionHints/nativeSimulation"))).isEmpty();
        var prepared = call(validator, "prepare", RemoteDomainProtocol.PREPARE_PATH, attach);
        var prior = mapper.treeToValue(prepared.get("nextState"), RemoteDomainOpaqueState.class);
        var request = window(mapper, prior, march);
        assertThat(validator.validateNative(REFERENCE_PROFILE, "windowContext",
                mapper.valueToTree(request).at("/payload/context/nativeSimulation"))).isEmpty();
        var result = call(validator, "domainSystemWorkWindow", RemoteDomainProtocol.DOMAIN_SYSTEM_WORK_WINDOW_PATH, request);
        assertThat(call(validator, "domainSystemWorkWindow", RemoteDomainProtocol.DOMAIN_SYSTEM_WORK_WINDOW_PATH, request))
                .isEqualTo(result);
        assertThat(result.at("/result/evidenceEvents/0/statementEndDate").asText()).isEqualTo("2026-02-28");
        assertThat(result.at("/result/domainSystemWork/decisionTriggers/0/schedulingPriority").asText()).isEqualTo("NORMAL");
        for (var receipt : List.of(prepared, result)) {
            assertThat(validator.validateNative(REFERENCE_PROFILE, "checkpoint", receipt.get("nextState"))).isEmpty();
            assertThat(validator.validateNative(REFERENCE_PROFILE, "resultMetadata",
                    receipt.at("/result/projection/runtimeMetadata/nativeSimulation"))).isEmpty();
        }

        for (var operation : Map.of("status", RemoteDomainProtocol.STATUS_PATH, "inspection",
                RemoteDomainProtocol.INSPECTION_PATH, "shutdown", RemoteDomainProtocol.SHUTDOWN_PATH).entrySet()) {
            var read = envelope(operation.getKey());
            read.remove("idempotencyKey");
            read.put("state", result.get("nextState"));
            call(validator, operation.getKey(), operation.getValue(), read);
        }
        var unsupported = envelope("execute-work");
        unsupported.put("state", result.get("nextState"));
        unsupported.put("payload", Map.of("turnContext", Map.of("dueWork", List.of(),
                "timeWindow", Map.of("previousTimeEpochMs", february, "currentTimeEpochMs", march))));
        var rejected = mockMvc.perform(post(RemoteDomainProtocol.EXECUTE_WORK_PATH).header(PIN, REVISION)
                        .contentType(RemoteDomainProtocol.MEDIA_TYPE).accept(RemoteDomainProtocol.MEDIA_TYPE)
                        .content(mapper.writeValueAsBytes(unsupported)))
                .andExpect(status().isBadRequest()).andReturn().getResponse();
        var error = mapper.readTree(rejected.getContentAsByteArray());
        validator.assertValid("errorEnvelope", error);
        assertThat(error.at("/error/code").asText()).isEqualTo("unsupported_work");
    }

    private JsonNode call(RemoteDomainContractValidator validator, String operation, String path, Object request)
            throws Exception {
        byte[] encoded = mapper.writeValueAsBytes(request);
        validator.assertValid(operation + "Request", mapper.readTree(encoded));
        var response = mockMvc.perform(post(path).header(PIN, REVISION)
                        .contentType(RemoteDomainProtocol.MEDIA_TYPE).accept(RemoteDomainProtocol.MEDIA_TYPE).content(encoded))
                .andExpect(status().isOk()).andExpect(header().string("X-Astraform-Provider-Revision", REVISION))
                .andReturn().getResponse();
        var body = mapper.readTree(response.getContentAsByteArray());
        validator.assertValid(operation + "Response", body);
        assertThat(body.get("requestId")).isEqualTo(mapper.readTree(encoded).get("requestId"));
        return body;
    }
}
