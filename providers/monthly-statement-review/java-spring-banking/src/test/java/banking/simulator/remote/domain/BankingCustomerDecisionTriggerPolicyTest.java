package banking.simulator.remote.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class BankingCustomerDecisionTriggerPolicyTest {
    private static final long FEBRUARY = 1769904000000L;

    @Test
    void aSingleWindowClosesBothCardsAndCorrelatesEachNoticeWithoutAccountBalances() {
        var state = new BankingRemoteDomainState(List.of(
                account("first", "CC001", "-1000"), account("second", "CC002", "-750"),
                account("savings", "TS001", "-1000")), List.of(), List.of());
        var closed = state.closeStatements(FEBRUARY);
        assertThat(closed.events()).hasSize(2);
        assertThat(closed.workResult(FEBRUARY).getDetails()).containsEntry("evidenceEventCount", 2);
        var defaults = BankingCustomerDecisionTriggerPolicy.from(null).evaluate(closed.events(), FEBRUARY);
        assertThat(defaults).hasSize(2).allSatisfy(trigger -> {
            assertThat(trigger.getPriority()).isEqualTo("NORMAL");
            assertThat(trigger.getScheduledForEpochMs()).isEqualTo(FEBRUARY);
            assertThat(trigger.getEvidenceRefs()).containsExactly(trigger.getTriggerRef());
            assertThat(trigger.getPayload()).containsOnlyKeys(
                    "eventType", "accountId", "billId", "statementStartDate", "statementEndDate");
        });
        assertThat(defaults.getFirst().getTriggerId()).isNotEqualTo(defaults.getLast().getTriggerId());

        var overrides = BankingCustomerDecisionTriggerPolicy.from(Map.of(
                "statement_close", Map.of("priority", "HIGH", "minimumAmount", 40)));
        assertThat(overrides.evaluate(closed.events(), FEBRUARY)).singleElement().satisfies(trigger -> {
            assertThat(trigger.getPayload()).containsEntry("accountId", "first");
            assertThat(trigger.getSchedulingPriority().getValue()).isEqualTo("HIGH");
        });
        var disabled = BankingCustomerDecisionTriggerPolicy.from(Map.of("statement_close", Map.of("enabled", false)));
        assertThat(disabled.evaluate(closed.events(), FEBRUARY)).isEmpty();
    }

    @Test
    void onlyIndebtedCreditCardsScheduleFutureStatements() {
        var state = new BankingRemoteDomainState(List.of(account("credit", "CC001", "100"),
                account("zero", "CC002", "0"), account("savings", "TS001", "-1000"),
                account("fraction", "CC003", "-0.0049999999")), List.of(), List.of());
        assertThat(state.hasCardDebt()).isFalse();
        assertThat(state.closeStatements(FEBRUARY).events()).isEmpty();
        var cent = new BankingRemoteDomainState(List.of(account("cent", "CC001", "-0.01")), List.of(), List.of());
        assertThat(cent.hasCardDebt()).isTrue();
        assertThat(cent.closeStatements(FEBRUARY).events()).hasSize(1);
    }

    @Test
    void onlyKnownStatementNotificationOptionsAreAccepted() {
        for (Object invalid : List.of("statement_close", Map.of("other", Map.of()),
                Map.of("statement_close", Map.of("enabled", 1)),
                Map.of("statement_close", Map.of("priority", "urgent")),
                Map.of("statement_close", Map.of("minimumAmount", -1)),
                Map.of("statement_close", Map.of("minimumAmount", "not-a-number")),
                Map.of("statement_close", Map.of("extra", "option")))) {
            assertThatThrownBy(() -> BankingCustomerDecisionTriggerPolicy.from(invalid))
                    .isInstanceOf(IllegalArgumentException.class);
        }
    }

    private static Map<String, Object> account(String id, String product, String balance) {
        return Map.of("id", id, "accountId", id, "name", id, "currency", "AUD",
                "productCode", product, "balance", balance);
    }
}
