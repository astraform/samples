package banking.simulator.remote.domain;

import static banking.simulator.remote.domain.BankingAccountPersistenceTest.guard;
import static banking.simulator.remote.domain.BankingAccountPersistenceTest.prepare;
import static banking.simulator.remote.domain.BankingAccountPersistenceTest.seed;
import static banking.simulator.remote.domain.BankingAccountPersistenceTest.window;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import ai.astraform.remote.domain.openapi.models.RemoteDomainOpaqueState;
import io.modelcontextprotocol.spec.McpSchema;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.json.JsonMapper;

class BankingRepaymentTest {
    private static final String SUBJECT = "customer-a";
    private static final String CUSTOMER = "/api/banking/v1/contexts/{context}/customers/" + SUBJECT;
    private static final long START = Instant.parse("2026-01-15T00:00:00Z").toEpochMilli();
    private static final long FEB = Instant.parse("2026-02-01T00:00:00Z").toEpochMilli();
    private static final long MAR = Instant.parse("2026-03-01T00:00:00Z").toEpochMilli();
    private static final long APR = Instant.parse("2026-04-01T00:00:00Z").toEpochMilli();
    private final JsonMapper mapper = JsonMapper.builder().build();
    private final String url = "jdbc:h2:mem:" + UUID.randomUUID();
    private final BankingAccountRepository bank = new BankingAccountRepository(mapper, url, "sa", "", 2);
    private final BankingRemoteDomainService service = new BankingRemoteDomainService(mapper, true,
            BankingRemoteDomainService.REFERENCE_PROFILE, bank);
    private final MockMvc mvc = MockMvcBuilders.standaloneSetup(new BankingAccountController(bank)).build();

    @AfterEach
    void close() { bank.close(); }

    private RemoteDomainOpaqueState open(String context) {
        bank.seed(context, SUBJECT, Map.of("logicalTimeEpochMs", START, "quarterActivity", true,
                "accounts", seed("card", "3000").get("accounts"), "statements", List.of()));
        return service.prepare(prepare(mapper, context, SUBJECT, context + "-native", START)).getNextState();
    }

    private RemoteDomainOpaqueState advance(RemoteDomainOpaqueState state, long through) {
        return service.executeDomainSystemWorkWindow(window(mapper, state, through)).getNextState();
    }

    private MockHttpServletRequestBuilder payment(String context, String period, String amount, RemoteDomainOpaqueState state) {
        return post(CUSTOMER + "/repayments", context).contentType("application/json")
                .content(mapper.writeValueAsString(Map.of("statementPeriod", period, "amount", amount, "readContext", guard(state))));
    }

    @Test
    void paymentsChangeOnlyTheNextStatementsAndReplayedWorkNeverChargesTwice() throws Exception {
        var jan = advance(open("paid"), FEB);
        var other = advance(open("control"), FEB);
        mvc.perform(payment("control", "2026-01", "400", jan)).andExpect(status().isConflict());
        assertThat(bank.partnerRead("control", SUBJECT, guard(other), null)).containsEntry("repayments", List.of());
        var snapshot = bank.read("paid", SUBJECT, guard(jan));
        for (int i = 0; i < 2; i++) {
            mvc.perform(payment("paid", "2026-01", "400", jan)).andExpect(status().isOk())
                    .andExpect(jsonPath("$.status").value("POSTED")).andExpect(jsonPath("$.amount").value("400"))
                    .andExpect(jsonPath("$.statementPeriod").value("2026-01"));
        }
        mvc.perform(payment("paid", "2026-01", "800", jan)).andExpect(status().isConflict());
        assertThat(bank.read("paid", SUBJECT, guard(jan))).isEqualTo(snapshot);
        var live = get(CUSTOMER + "/accounts", "paid").param("statementPeriod", "2026-01");
        guard(jan).forEach((k, v) -> live.param(k, v.toString()));
        mvc.perform(live).andExpect(status().isOk())
                .andExpect(jsonPath("$.accounts[0].balance").value("-800"))
                .andExpect(jsonPath("$.statements[0].closingAmount").value("-1200"))
                .andExpect(jsonPath("$.repayments.length()").value(1))
                .andExpect(jsonPath("$.repayments[0].amount").value("400"));
        var closeFebruary = window(mapper, jan, MAR);
        var feb = service.executeDomainSystemWorkWindow(closeFebruary).getNextState();
        mvc.perform(live).andExpect(status().isConflict());
        mvc.perform(payment("paid", "2026-01", "400", jan)).andExpect(status().isConflict());
        mvc.perform(payment("paid", "2026-01", "400", feb)).andExpect(status().isConflict());
        mvc.perform(payment("paid", "2026-02", "950", feb)).andExpect(status().isOk());
        mvc.perform(payment("paid", "2026-02", "950", feb)).andExpect(status().isOk());
        var current = mapper.valueToTree(bank.partnerRead("paid", SUBJECT, guard(feb), "2026-01"));
        assertThat(current.at("/accounts/0/balance").asText()).isEqualTo("0");
        assertThat(current.get("repayments").size()).isEqualTo(2);
        assertThat(current.get("statements")).isEqualTo(mapper.valueToTree(snapshot.get("statements")));
        var closeMarch = window(mapper, feb, APR);
        var mar = service.executeDomainSystemWorkWindow(closeMarch).getNextState();
        service.executeDomainSystemWorkWindow(closeFebruary);
        service.executeDomainSystemWorkWindow(closeMarch);
        var control = advance(advance(other, MAR), APR);
        check(bank.read("paid", SUBJECT, guard(mar)), List.of("-1200", "-950", "-250"), List.of("48", "38", "10"));
        check(bank.partnerRead("paid", SUBJECT, guard(mar), null), List.of("-1200", "-950", "-250"), List.of("48", "38", "10"));
        check(bank.read("control", SUBJECT, guard(control)), List.of("-1200", "-1350", "-1600"), List.of("48", "54", "64"));
    }

    private static void check(Map<String, Object> view, List<String> balances, List<String> minimums) {
        var statements = (List<Map<String, Object>>) view.get("statements");
        assertThat(statements).extracting(s -> s.get("closingAmount")).containsExactlyElementsOf(balances);
        assertThat(statements).extracting(s -> s.get("minimumAmountDue")).containsExactlyElementsOf(minimums);
        assertThat(statements).extracting(s -> s.get("dueDate")).containsExactly("2026-02-14", "2026-03-14", "2026-04-14");
        var account = ((List<Map<String, Object>>) view.get("accounts")).getFirst();
        assertThat(account).containsEntry("balance", balances.getLast()).containsEntry("limit", "3000");
    }

    @Test
    void aRetryKeepsTheOriginalPostingTimeEvenBetweenClosings() throws Exception {
        var jdbc = new JdbcTemplate(new DriverManagerDataSource(url, "sa", ""));
        long when = Instant.parse("2026-02-07T10:11:12.345Z").toEpochMilli();
        var mid = advance(advance(open("trial"), FEB), when);
        mvc.perform(payment("trial", "2026-01", "267", mid)).andExpect(status().isOk());
        var later = advance(mid, when + 50_000);
        mvc.perform(payment("trial", "2026-01", "267", later)).andExpect(status().isOk());
        assertThat(jdbc.queryForObject("SELECT posted_at_epoch_ms FROM banking_repayment", Long.class)).isEqualTo(when);
        assertThat(jdbc.queryForObject("SELECT included_at_epoch_ms FROM banking_repayment", Long.class)).isNull();
        var feb = advance(later, MAR);
        assertThat(jdbc.queryForObject("SELECT included_at_epoch_ms FROM banking_repayment", Long.class)).isEqualTo(MAR);
        var result = mapper.valueToTree(bank.read("trial", SUBJECT, guard(feb)));
        assertThat(result.at("/statements/1/closingAmount").asText()).isEqualTo("-1083");
        assertThat(result.at("/statements/1/minimumAmountDue").asText()).isEqualTo("43.32");
    }

    @Test
    void defaultSeedDoesNotEnableSpendingOrPostingAndCannotBeReconfigured() throws Exception {
        var original = seed("customer-a-credit", "3000");
        bank.seed("trial", SUBJECT, original);
        var changed = new LinkedHashMap<>(original);
        changed.put("quarterActivity", false);
        bank.seed("trial", SUBJECT, changed);
        changed.put("quarterActivity", true);
        assertThatThrownBy(() -> bank.seed("trial", SUBJECT, changed)).isInstanceOf(ResponseStatusException.class);
        var jan = service.prepare(prepare(mapper, "trial", SUBJECT, "native", FEB)).getNextState();
        mvc.perform(payment("trial", "2026-01", "400", jan)).andExpect(status().isConflict());
        var feb = advance(jan, MAR);
        var view = bank.partnerRead("trial", SUBJECT, guard(feb), null);
        assertThat(view).doesNotContainKey("repayments");
        assertThat(mapper.valueToTree(view).at("/accounts/0/balance").asText()).isEqualTo("-1200");
    }

    @Test
    void customerToolRejectsPaymentArgumentsAndKeepsTheSnapshotAfterPartnerPosting() throws Exception {
        var jan = advance(open("trial"), FEB);
        var tool = BankingMcpConfiguration.customerAccountsTool(bank, mapper);
        var meta = Map.<String, Object>of("astraform.customerContext",
                Map.of("contextRef", "trial", "subjectRef", SUBJECT, "readContext", guard(jan)));
        var instruction = new McpSchema.CallToolRequest("get_customer_accounts", Map.of("amount", "400"), meta);
        assertThat(tool.tool().annotations().readOnlyHint()).isTrue();
        assertThat(tool.callHandler().apply(null, instruction).isError()).isTrue();
        assertThat(bank.partnerRead("trial", SUBJECT, guard(jan), null)).containsEntry("repayments", List.of());
        var request = new McpSchema.CallToolRequest("get_customer_accounts", Map.of(), meta);
        var before = tool.callHandler().apply(null, request).structuredContent();
        assertThat(before).isEqualTo(bank.read("trial", SUBJECT, guard(jan)));
        mvc.perform(payment("trial", "2026-01", "400", jan)).andExpect(status().isOk());
        assertThat(tool.callHandler().apply(null, request).structuredContent()).isEqualTo(before);
    }

    @Test
    void paymentCannotExceedEitherBalanceWhenCurrentAndIssuedDebtDiffer() throws Exception {
        for (var balance : List.of("-300", "-1800")) {
            var trial = new LinkedHashMap<>(seed("card", "3000"));
            trial.put("quarterActivity", true);
            trial.put("accounts", List.of(Map.of("accountId", "card", "currency", "AUD", "productCode", "CC001",
                    "name", "Credit", "balance", balance)));
            String context = "trial" + balance;
            bank.seed(context, SUBJECT, trial);
            var jan = service.prepare(prepare(mapper, context, SUBJECT, context + "-native", FEB)).getNextState();
            String excessive = balance.equals("-300") ? "301" : "1201";
            mvc.perform(payment(context, "2026-01", excessive, jan)).andExpect(status().isBadRequest());
            mvc.perform(payment(context, "2026-01", "300", jan)).andExpect(status().isOk());
        }
    }

    @Test
    void onlyTheIssuedBillAndOutstandingDebtCanBePaid() throws Exception {
        var start = open("trial");
        mvc.perform(payment("trial", "2026-01", "400", start)).andExpect(status().isConflict());
        var jan = advance(start, FEB);
        mvc.perform(payment("trial", "2026-02", "400", jan)).andExpect(status().isConflict());
        for (var amount : List.of("0", "-1", "1201", "400.2")) {
            mvc.perform(payment("trial", "2026-01", amount, jan)).andExpect(status().isBadRequest());
        }
        mvc.perform(post(CUSTOMER + "/repayments", "trial").contentType("application/json")
                .content("{\"amount\":\"400\",\"statementPeriod\":\"2026-01\"}")).andExpect(status().isBadRequest());
        assertThat(bank.partnerRead("trial", SUBJECT, guard(jan), null)).containsEntry("repayments", List.of());
    }
}
