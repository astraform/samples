package banking.simulator.remote.domain;

import ai.astraform.remote.domain.openapi.models.RemoteDomainCustomerDecisionTrigger;
import ai.astraform.remote.domain.openapi.models.RemoteDomainCustomerDecisionTrigger.SchedulingPriorityEnum;
import java.math.BigDecimal;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/** Only statement notices can prompt the customer to reconsider the next action. */
record BankingCustomerDecisionTriggerPolicy(boolean enabled, SchedulingPriorityEnum priority, BigDecimal minimumAmount) {
    private static final String TYPE = "statement_close";
    private static final BankingCustomerDecisionTriggerPolicy DEFAULT =
            new BankingCustomerDecisionTriggerPolicy(true, SchedulingPriorityEnum.NORMAL, new BigDecimal("0.01"));

    static BankingCustomerDecisionTriggerPolicy from(Object raw) {
        if (raw == null || raw instanceof Map<?, ?> empty && empty.isEmpty()) return DEFAULT;
        if (!(raw instanceof Map<?, ?> policies) || !policies.keySet().equals(Set.of(TYPE))
                || !(policies.get(TYPE) instanceof Map<?, ?> settings) || settings.isEmpty()
                || !Set.of("enabled", "priority", "minimumAmount").containsAll(settings.keySet())) {
            throw new IllegalArgumentException("Only the statement_close decision trigger policy is supported");
        }
        Object enabled = settings.containsKey("enabled") ? settings.get("enabled") : DEFAULT.enabled();
        if (!(enabled instanceof Boolean flag)) throw new IllegalArgumentException("enabled must be boolean");
        String priority = settings.containsKey("priority")
                ? String.valueOf(settings.get("priority")).trim().toUpperCase(Locale.ROOT) : DEFAULT.priority().name();
        if (!Set.of("LOW", "NORMAL", "HIGH", "CRITICAL").contains(priority)) {
            throw new IllegalArgumentException("Invalid statement notification priority");
        }
        BigDecimal minimum = DEFAULT.minimumAmount();
        if (settings.containsKey("minimumAmount")) {
            try {
                minimum = new BigDecimal(String.valueOf(settings.get("minimumAmount")).trim());
            } catch (NumberFormatException invalid) {
                throw new IllegalArgumentException("minimumAmount must be numeric", invalid);
            }
            if (minimum.signum() < 0) throw new IllegalArgumentException("minimumAmount must not be negative");
        }
        return new BankingCustomerDecisionTriggerPolicy(flag, SchedulingPriorityEnum.valueOf(priority), minimum);
    }

    static Map<String, Object> notice(Map<String, Object> event) {
        return Map.of("eventType", event.get("eventType"), "accountId", event.get("accountId"),
                "billId", event.get("billId"), "statementStartDate", event.get("statementStartDate"),
                "statementEndDate", event.get("statementEndDate"));
    }

    List<RemoteDomainCustomerDecisionTrigger> evaluate(List<Map<String, Object>> events, long boundary) {
        if (!enabled) return List.of();
        return events.stream()
                .filter(event -> new BigDecimal(event.get("minimumAmountDue").toString()).compareTo(minimumAmount) >= 0)
                .map(event -> {
                    String ref = event.get("occurrenceKey") + "|account:" + event.get("accountId");
                    var trigger = new RemoteDomainCustomerDecisionTrigger(
                            RemoteDomainCustomerDecisionTrigger.SchemaVersionEnum.CUSTOMER_DECISION_TRIGGER_V1,
                            TYPE + ":" + ref, TYPE, ref, boundary, priority.name(),
                            "Credit card statement closed", notice(event));
                    trigger.setSchedulingPriority(priority);
                    trigger.setEvidenceRefs(List.of(ref));
                    return trigger;
                }).toList();
    }
}
