package banking.simulator.remote.domain;

import static banking.simulator.remote.domain.BankingAccountPersistenceTest.guard;
import static banking.simulator.remote.domain.BankingAccountPersistenceTest.prepare;
import static banking.simulator.remote.domain.BankingAccountPersistenceTest.seed;
import static banking.simulator.remote.domain.BankingAccountPersistenceTest.window;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import ai.astraform.remote.domain.sdk.RemoteDomainProtocolException;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

class BankingRemoteDomainServicePayloadTest {
    private static final long FEBRUARY = 1769904000000L;
    private static final long MARCH = 1772323200000L;
    private final JsonMapper mapper = JsonMapper.builder().build();

    @Test
    void disabledBankDoesNotAdvertiseSimulationOrAcceptWorkWithoutTheDatabase() {
        var disabled = new BankingRemoteDomainService(mapper, false,
                BankingRemoteDomainService.REFERENCE_PROFILE, (BankingAccountRepository) null);
        assertThat(disabled.manifest().getCapabilities().getNativeSimulation()).isNull();
        assertThatThrownBy(() -> disabled.prepare(prepare(mapper, "trial", "a", "run", FEBRUARY)))
                .isInstanceOf(RemoteDomainProtocolException.class);
        assertThatThrownBy(() -> new BankingRemoteDomainService(mapper, true,
                BankingRemoteDomainService.REFERENCE_PROFILE, (BankingAccountRepository) null))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new BankingRemoteDomainService(mapper, false,
                "other", (BankingAccountRepository) null)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void attachmentCannotReplaceSeededDataOrIssueAnExistingStatementAgain() {
        var bank = new BankingAccountRepository(mapper, "jdbc:h2:mem:attachment", "sa", "", 2);
        try {
            var service = new BankingRemoteDomainService(mapper, true, BankingRemoteDomainService.REFERENCE_PROFILE, bank);
            var initial = bank.seed("trial", "a", seed("card", "3000"));
            var untrusted = prepare(mapper, "trial", "a", "run", FEBRUARY);
            untrusted.getPayload().setPersonaConfiguration(Map.of("initialAccounts", List.of()));
            assertThatThrownBy(() -> service.prepare(untrusted)).isInstanceOf(RemoteDomainProtocolException.class);
            assertThatThrownBy(() -> service.prepare(prepare(mapper, "trial", "a", "run", FEBRUARY + 1)))
                    .isInstanceOf(RemoteDomainProtocolException.class);
            assertThat(bank.read("trial", "a")).isEqualTo(initial);

            var valid = prepare(mapper, "trial", "a", "run", FEBRUARY);
            var prepared = service.prepare(valid);
            assertThat(mapper.writeValueAsString(service.prepare(valid))).isEqualTo(mapper.writeValueAsString(prepared));
            assertThat(prepared.getResult().getEvidenceEvents()).isEmpty();
            var state = prepared.getNextState();
            assertThat(bank.read("trial", "a", guard(state))).isEqualTo(initial);
            var wrongKind = window(mapper, state, MARCH);
            wrongKind.getPayload().setWorkKinds(List.of("transaction"));
            assertThatThrownBy(() -> service.executeDomainSystemWorkWindow(wrongKind))
                    .isInstanceOf(RemoteDomainProtocolException.class);
            var wrongOwner = window(mapper, state, MARCH);
            wrongOwner.getAgent().setAgentId("other");
            assertThatThrownBy(() -> service.executeDomainSystemWorkWindow(wrongOwner))
                    .isInstanceOf(RemoteDomainProtocolException.class);
            assertThatThrownBy(() -> service.executeDomainSystemWorkWindow(window(mapper, state, MARCH + 1)))
                    .isInstanceOf(RemoteDomainProtocolException.class);
            assertThat(bank.read("trial", "a", guard(state))).isEqualTo(initial);

            var early = service.executeDomainSystemWorkWindow(window(mapper, state, MARCH - 1));
            assertThat(early.getResult().getEvidenceEvents()).isEmpty();
            assertThat(early.getResult().getDomainSystemWork().getExecutedWorkCount()).isZero();
            var stale = window(mapper, state, MARCH);
            assertThatThrownBy(() -> service.executeDomainSystemWorkWindow(stale))
                    .isInstanceOf(RemoteDomainProtocolException.class);
            var close = service.executeDomainSystemWorkWindow(window(mapper, early.getNextState(), MARCH));
            assertThat(close.getResult().getDomainSystemWork().getExecutedWorkCount()).isOne();
            assertThat((List<?>) bank.read("trial", "a", guard(close.getNextState())).get("statements")).hasSize(2);
        } finally {
            bank.close();
        }
    }

    @Test
    void conflictingStatementRollsBackTheEntireBillingWindow() {
        var bank = new BankingAccountRepository(mapper, "jdbc:h2:mem:roll-back", "sa", "", 2);
        try {
            long start = FEBRUARY - 1;
            var seed = new LinkedHashMap<>(seed("card", "3000"));
            seed.put("logicalTimeEpochMs", start);
            var initial = bank.seed("trial", "a", seed);
            var service = new BankingRemoteDomainService(mapper, true, BankingRemoteDomainService.REFERENCE_PROFILE, bank);
            var state = service.prepare(prepare(mapper, "trial", "a", "run", start)).getNextState();
            var request = window(mapper, state, FEBRUARY);
            for (int attempt = 0; attempt < 2; attempt++) {
                assertThatThrownBy(() -> service.executeDomainSystemWorkWindow(request))
                        .isInstanceOf(RemoteDomainProtocolException.class);
                assertThat(bank.read("trial", "a", guard(state))).isEqualTo(initial);
            }
        } finally {
            bank.close();
        }
    }

    @Test
    void leapFebruaryClosesOnceAtTheHorizonAndDoesNotScheduleMarch() {
        var bank = new BankingAccountRepository(mapper, "jdbc:h2:mem:leap", "sa", "", 2);
        try {
            long start = Instant.parse("2024-02-14T00:00:00Z").toEpochMilli();
            long horizon = Instant.parse("2024-03-01T00:00:00Z").toEpochMilli();
            var seed = new LinkedHashMap<>(seed("card", "3000"));
            seed.put("logicalTimeEpochMs", start);
            seed.put("statements", List.of());
            bank.seed("trial", "a", seed);
            var service = new BankingRemoteDomainService(mapper, true, BankingRemoteDomainService.REFERENCE_PROFILE, bank);
            var attach = prepare(mapper, "trial", "a", "run", start);
            var hints = (Map<?, ?>) attach.getPayload().getInitialProjectionHints().get("nativeSimulation");
            var updated = new LinkedHashMap<Object, Object>(hints);
            updated.put("logicalHorizonEpochMs", horizon);
            attach.getPayload().setInitialProjectionHints(Map.of("nativeSimulation", updated));
            var state = service.prepare(attach).getNextState();
            var result = service.executeDomainSystemWorkWindow(window(mapper, state, horizon));
            assertThat(result.getResult().getEvidenceEvents()).singleElement().satisfies(event ->
                    assertThat(event).containsEntry("statementStartDate", "2024-02-01")
                            .containsEntry("statementEndDate", "2024-02-29")
                            .containsEntry("dueDate", "2024-03-14"));
            var metadata = mapper.valueToTree(result.getNextState()).at("/data/nativeSimulation");
            assertThat(metadata.has("nextDueEpochMs")).isFalse();
            assertThat(metadata.path("noWorkBeforeEpochMs").asLong()).isEqualTo(horizon + 1);
        } finally {
            bank.close();
        }
    }
}
