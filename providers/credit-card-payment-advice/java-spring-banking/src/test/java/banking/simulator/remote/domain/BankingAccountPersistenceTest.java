package banking.simulator.remote.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Path;
import java.util.List;
import java.util.LinkedHashMap;
import java.time.LocalDate;
import java.time.YearMonth;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;
import tools.jackson.databind.ObjectMapper;
import java.util.Map;
import java.util.stream.IntStream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.json.JsonMapper;

class BankingAccountPersistenceTest {
    @TempDir Path directory;

    @Test
    void bankOwnsRecordsAcrossRestartAndSeedCannotReassignAnotherCustomersAccount() {
        var mapper = JsonMapper.builder().build();
        String url = "jdbc:h2:file:" + directory.resolve("bank");
        var first = new BankingAccountRepository(mapper, url, "sa", "", 2);
        Map<String, Object> expected;
        try {
            expected = first.seed("bank-trial", "customer-a", seed("a-account", "3000"));
            first.seed("bank-trial", "customer-b", seed("b-account", "4500"));
            assertThatThrownBy(() -> first.seed("bank-trial", "customer-b", seed("a-account", "4500")))
                    .isInstanceOf(ResponseStatusException.class);
            assertThatThrownBy(() -> first.seed("bank-trial", "customer-c", seed("a-account", "4500")))
                    .isInstanceOf(ResponseStatusException.class);
            assertThatThrownBy(() -> first.read("bank-trial", "customer-c"))
                    .isInstanceOfSatisfying(ResponseStatusException.class,
                            error -> assertThat(error.getStatusCode()).isEqualTo(HttpStatus.NOT_FOUND));
            assertThat(first.seed("other-trial", "customer-b", seed("a-account", "4500")).get("accounts"))
                    .isEqualTo(seed("a-account", "4500").get("accounts"));
        } finally { first.close(); }
        var restarted = new BankingAccountRepository(mapper, url, "sa", "", 2);
        try {
            assertThat(restarted.read("bank-trial", "customer-a")).isEqualTo(expected);
            assertThat(restarted.seed("bank-trial", "customer-a", seed("a-account", "3000"))).isEqualTo(expected);
            assertThat(restarted.read("bank-trial", "customer-b").get("accounts"))
                    .isEqualTo(seed("b-account", "4500").get("accounts"));
            assertThatThrownBy(() -> restarted.read("other-trial", "customer-a"))
                    .isInstanceOf(ResponseStatusException.class);
        } finally { restarted.close(); }
    }

    @Test
    void statementPeriodHttpContractRejectsMalformedValuesAndPreservesDefaultReads() throws Exception {
        var bank = new BankingAccountRepository(JsonMapper.builder().build(),
                "jdbc:h2:file:" + directory.resolve("http-periods"), "sa", "", 2);
        try {
            bank.seed("periods", "a", seed("a-account", "3000"));
            var mvc = MockMvcBuilders.standaloneSetup(new BankingAccountController(bank)).build();
            String route = "/api/banking/v1/contexts/periods/customers/a/accounts";
            mvc.perform(get(route)).andExpect(status().isOk())
                    .andExpect(jsonPath("$.statementPeriod").doesNotExist())
                    .andExpect(jsonPath("$.statements[0].statementEndDate").value("2026-01-31"));
            mvc.perform(get(route).queryParam("statementPeriod", "2026-01")).andExpect(status().isOk())
                    .andExpect(jsonPath("$.statementPeriod").value("2026-01"))
                    .andExpect(jsonPath("$.statements[0].statementEndDate").value("2026-01-31"));
            for (String validEmpty : List.of("0001-01", "2026-02", "9999-12")) {
                mvc.perform(get(route).queryParam("statementPeriod", validEmpty)).andExpect(status().isOk())
                        .andExpect(jsonPath("$.statementPeriod").value(validEmpty))
                        .andExpect(jsonPath("$.statements").isEmpty());
            }
            for (String invalid : List.of("", "0000-01", "10000-01", "2026-00", "2026-13", "2026-1", " 2026-01", "2026-01 ", "2026-01-31", "2026-01\n")) {
                mvc.perform(get(route).queryParam("statementPeriod", invalid)).andExpect(status().isBadRequest());
            }
            mvc.perform(get(route).queryParam("statementPeriod", "2026-01", "2026-02"))
                    .andExpect(status().isBadRequest());
            mvc.perform(get(route).queryParam("statementPeriod", "2026-01").queryParam("contextId", "incomplete"))
                    .andExpect(status().isBadRequest());
        } finally { bank.close(); }
    }

    @Test
    void defaultReadReturnsLatestTwelveWhileRequestedPeriodUsesFullHistory() throws Exception {
        var mapper = JsonMapper.builder().build();
        String url = "jdbc:h2:file:" + directory.resolve("history");
        var bank = new BankingAccountRepository(mapper, url, "sa", "", 2);
        try {
            var initial = new LinkedHashMap<>(seed("a-account", "3000"));
            LocalDate oldEnd = LocalDate.of(2010, 1, 31);
            var oldest = statement("a-account", "oldest", oldEnd.withDayOfMonth(1), oldEnd);
            initial.put("statements", List.of(oldest));
            bank.seed("history", "a", initial);
            var fixture = new JdbcTemplate(new DriverManagerDataSource(url, "sa", ""));
            for (int index = 1; index <= 100; index++) {
                YearMonth month = YearMonth.of(2010, 1).plusMonths(index);
                persistStatement(fixture, mapper, statement("a-account", "newer-" + index, month.atDay(1), month.atEndOfMonth()));
            }
            assertThat((List<Map<String, Object>>) bank.read("history", "a").get("statements"))
                    .extracting(item -> item.get("billId"))
                    .containsExactlyElementsOf(IntStream.rangeClosed(89, 100)
                            .mapToObj(index -> "newer-" + index).toList());
            var mvc = MockMvcBuilders.standaloneSetup(new BankingAccountController(bank)).build();
            mvc.perform(get("/api/banking/v1/contexts/history/customers/a/accounts"))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.statements.length()").value(12))
                    .andExpect(jsonPath("$.statements[0].billId").value("newer-89"))
                    .andExpect(jsonPath("$.statements[11].billId").value("newer-100"));
            assertThat(bank.read("history", "a", "2010-01").get("statements")).isEqualTo(List.of(oldest));
            // Distinct stored statement windows may share a closing month; never silently drop a matching row.
            for (int index = 0; index < 100; index++) {
                persistStatement(fixture, mapper, statement("a-account", "same-month-" + index,
                        LocalDate.of(2009, 9, 1).plusDays(index), oldEnd));
                if (index == 98) {
                    assertThat((List<?>) bank.read("history", "a", "2010-01").get("statements")).hasSize(100);
                }
            }
            assertThatThrownBy(() -> bank.read("history", "a", "2010-01"))
                    .isInstanceOfSatisfying(ResponseStatusException.class,
                            error -> assertThat(error.getStatusCode()).isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY));
            assertThat((List<?>) bank.read("history", "a").get("statements")).hasSize(12);
        } finally { bank.close(); }
    }

    @Test
    void rejectsUnissuedStatementsAndMixedAccountRecordsBeforeSaving() {
        var bank = new BankingAccountRepository(JsonMapper.builder().build(),
                "jdbc:h2:file:" + directory.resolve("invalid"), "sa", "", 2);
        try {
            var request = new LinkedHashMap<>(seed("card", "3000"));
            for (var bad : List.of(
                    statement("other", "wrong-account", LocalDate.of(2026, 1, 1), LocalDate.of(2026, 1, 31)),
                    statement("card", "future", LocalDate.of(2026, 2, 1), LocalDate.of(2026, 2, 28)))) {
                request.put("statements", List.of(bad));
                assertThatThrownBy(() -> bank.seed("new", "a", request)).isInstanceOf(IllegalArgumentException.class);
            }
            assertThat(bank.seed("new", "a", seed("card", "3000")).get("statements"))
                    .isEqualTo(seed("card", "3000").get("statements"));
        } finally { bank.close(); }
    }

    private static Map<String, Object> statement(String accountId, String billId, LocalDate start, LocalDate end) {
        return Map.of("billId", billId, "accountId", accountId, "closingAmount", "-1200", "minimumAmountDue", "48",
                "currency", "AUD", "statementStartDate", start.toString(), "statementEndDate", end.toString(),
                "dueDate", end.plusDays(14).toString());
    }

    private static void persistStatement(JdbcTemplate jdbc, ObjectMapper mapper, Map<String, Object> statement) {
        jdbc.update("INSERT INTO payment_statement(context_ref,subject_ref,bill_id,account_id,statement_data,statement_start_date,statement_end_date) VALUES(?,?,?,?,?,?,?)",
                "history", "a", statement.get("billId"), statement.get("accountId"), mapper.writeValueAsString(statement),
                statement.get("statementStartDate"), statement.get("statementEndDate"));
    }

    static Map<String, Object> seed(String accountId, String limit) {
        return Map.of("logicalTimeEpochMs", 1769904000000L, "accounts", List.of(Map.of(
                "accountId", accountId, "name", "Everyday credit", "productCode", "CC001",
                "balance", "-1200", "currency", "AUD", "limit", limit, "currentMinPayment", "48")),
                "statements", List.of(Map.of("billId", accountId + "-2026-01", "accountId", accountId,
                        "closingAmount", "-1200", "minimumAmountDue", "48", "currency", "AUD",
                        "statementStartDate", "2026-01-01", "statementEndDate", "2026-01-31", "dueDate", "2026-02-14")));
    }
}
