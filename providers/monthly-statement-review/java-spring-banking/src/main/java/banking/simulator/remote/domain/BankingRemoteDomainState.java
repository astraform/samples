package banking.simulator.remote.domain;

import ai.astraform.remote.domain.openapi.models.RemoteDomainSystemWorkResult;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** Bank records loaded inside one customer transaction. Only references leave in the SDK checkpoint. */
record BankingRemoteDomainState(
        List<Map<String, Object>> accounts,
        List<Map<String, Object>> statements,
        List<Map<String, Object>> events) {

    static final String SCHEMA_VERSION = "banking.remote-state.v1";
    static final String WORK_KIND = "credit_card_statement_close";
    private static final String WORK_ID = "auto-credit-card-statements";
    private static final BigDecimal MINIMUM_RATE = new BigDecimal("0.04");

    List<Map<String, Object>> customerAccounts() {
        return accounts.stream().map(account -> {
            Map<String, Object> view = new LinkedHashMap<>();
            for (String field : List.of("accountId", "name", "productCode", "balance", "currency", "currentMinPayment", "limit")) {
                if (account.get(field) != null) view.put(field, account.get(field));
            }
            return view;
        }).toList();
    }

    List<Map<String, Object>> creditCardBills(int limit) {
        return statements.subList(Math.max(0, statements.size() - limit), statements.size());
    }

    boolean hasCardDebt() {
        return accounts.stream().anyMatch(account -> cardDebt(account).signum() > 0);
    }

    /** Schedule and issue a statement only when the card owes at least one cent. */
    private static BigDecimal cardDebt(Map<String, Object> account) {
        if (!account.get("productCode").toString().trim().toUpperCase(Locale.ROOT).startsWith("CC")) {
            return BigDecimal.ZERO;
        }
        return new BigDecimal(account.get("balance").toString()).negate().max(BigDecimal.ZERO)
                .setScale(2, RoundingMode.HALF_UP);
    }

    private static String occurrenceKey(long boundary) {
        return "banking|domain-system|" + WORK_ID + "|" + utcDate(boundary);
    }

    private static LocalDate utcDate(long instant) {
        return Instant.ofEpochMilli(instant).atZone(ZoneOffset.UTC).toLocalDate();
    }

    static long nextBoundary(long through) {
        return utcDate(through).withDayOfMonth(1).plusMonths(1).atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli();
    }

    /** One work item per billing period, even when the customer has several cards. */
    RemoteDomainSystemWorkResult workResult(long boundary) {
        var result = new RemoteDomainSystemWorkResult(WORK_ID, WORK_KIND, events.isEmpty()
                ? RemoteDomainSystemWorkResult.OutcomeEnum.SKIPPED : RemoteDomainSystemWorkResult.OutcomeEnum.APPLIED);
        result.setOccurrenceKey(occurrenceKey(boundary));
        result.setScheduledForEpochMs(boundary);
        result.setDetails(Map.of("description", "Monthly credit card statement close", "evidenceEventCount", events.size()));
        return result;
    }

    BankingRemoteDomainState closeStatements(long boundary) {
        LocalDate end = utcDate(boundary).minusDays(1);
        String occurrence = occurrenceKey(boundary);
        var updated = new ArrayList<Map<String, Object>>();
        var issued = new ArrayList<Map<String, Object>>();
        for (var account : accounts) {
            BigDecimal debt = cardDebt(account);
            if (debt.signum() == 0) {
                updated.add(account);
                continue;
            }
            String minimum = debt.multiply(MINIMUM_RATE).setScale(2, RoundingMode.HALF_UP)
                    .stripTrailingZeros().toPlainString();
            var bill = new LinkedHashMap<String, Object>();
            bill.put("eventType", "remote_domain_credit_card_statement_closed");
            bill.put("outcome", "SUCCESS");
            bill.put("severity", "INFO");
            bill.put("billId", occurrence.replace('|', '-') + "-" + account.get("id"));
            bill.put("workId", WORK_ID);
            bill.put("occurrenceKey", occurrence);
            bill.put("scheduledForEpochMs", boundary);
            bill.put("accountId", account.get("accountId"));
            bill.put("runtimeAccountId", account.get("id"));
            bill.put("accountName", account.get("name"));
            bill.put("productCode", account.get("productCode"));
            bill.put("closingAmount", debt.negate().stripTrailingZeros().toPlainString());
            bill.put("minimumAmountDue", minimum);
            bill.put("currency", account.get("currency"));
            bill.put("statementStartDate", end.withDayOfMonth(1).toString());
            bill.put("statementEndDate", end.toString());
            bill.put("dueDate", end.plusDays(14).toString());
            bill.put("closedAt", Instant.ofEpochMilli(boundary).atOffset(ZoneOffset.UTC).toString());
            issued.add(bill);

            var next = new LinkedHashMap<>(account);
            next.put("currentMinPayment", minimum);
            updated.add(next);
        }
        return new BankingRemoteDomainState(updated, statements, issued);
    }
}
