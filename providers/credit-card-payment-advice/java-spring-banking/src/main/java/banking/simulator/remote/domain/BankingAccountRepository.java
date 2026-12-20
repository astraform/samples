package banking.simulator.remote.domain;

import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import jakarta.annotation.PreDestroy;
import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.YearMonth;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.support.JdbcTransactionManager;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

/** Immutable issued records. Customer and account identities are scoped to one simulation. */
@Repository
@ConditionalOnProperty(name = "banking.backend.enabled", havingValue = "true")
public class BankingAccountRepository {
    private static final int DEFAULT_STATEMENT_LIMIT = 12;
    private static final TypeReference<Map<String, Object>> MAP = new TypeReference<>() {};
    private final HikariDataSource dataSource;
    private final JdbcTemplate jdbc;
    private final TransactionTemplate transactions;
    private final ObjectMapper mapper;

    public BankingAccountRepository(ObjectMapper mapper,
            @Value("${banking.backend.jdbc-url}") String url,
            @Value("${banking.backend.username}") String username,
            @Value("${banking.backend.password}") String password,
            @Value("${banking.backend.maximum-pool-size:8}") int poolSize) {
        this.mapper = mapper;
        HikariConfig config = new HikariConfig();
        config.setJdbcUrl(url);
        config.setUsername(username);
        config.setPassword(password);
        config.setMaximumPoolSize(poolSize);
        config.setPoolName("banking-account-db");
        dataSource = new HikariDataSource(config);
        jdbc = new JdbcTemplate(dataSource);
        transactions = new TransactionTemplate(new JdbcTransactionManager(dataSource));
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS payment_customer (
                  context_ref VARCHAR(128) NOT NULL, subject_ref VARCHAR(128) NOT NULL,
                  version BIGINT NOT NULL, logical_time_epoch_ms BIGINT NOT NULL,
                  seed_request TEXT NOT NULL, PRIMARY KEY(context_ref, subject_ref))
                """);
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS payment_account (
                  context_ref VARCHAR(128) NOT NULL, subject_ref VARCHAR(128) NOT NULL,
                  account_id VARCHAR(128) NOT NULL, account_data TEXT NOT NULL,
                  PRIMARY KEY(context_ref, account_id),
                  FOREIGN KEY(context_ref, subject_ref) REFERENCES payment_customer(context_ref, subject_ref))
                """);
        jdbc.execute("""
                CREATE TABLE IF NOT EXISTS payment_statement (
                  context_ref VARCHAR(128) NOT NULL, subject_ref VARCHAR(128) NOT NULL,
                  bill_id VARCHAR(128) NOT NULL, account_id VARCHAR(128) NOT NULL, statement_data TEXT NOT NULL,
                  statement_start_date VARCHAR(10) NOT NULL, statement_end_date VARCHAR(10) NOT NULL,
                  PRIMARY KEY(context_ref, bill_id),
                  FOREIGN KEY(context_ref, subject_ref) REFERENCES payment_customer(context_ref, subject_ref),
                  FOREIGN KEY(context_ref, account_id) REFERENCES payment_account(context_ref, account_id))
                """);
        jdbc.execute("CREATE UNIQUE INDEX IF NOT EXISTS payment_statement_period_idx ON payment_statement(context_ref,account_id,statement_start_date,statement_end_date)");
        jdbc.execute("CREATE INDEX IF NOT EXISTS payment_account_customer_idx ON payment_account(context_ref, subject_ref)");
        jdbc.execute("CREATE INDEX IF NOT EXISTS payment_statement_customer_idx ON payment_statement(context_ref, subject_ref)");
        jdbc.execute("CREATE INDEX IF NOT EXISTS payment_statement_customer_period_idx ON payment_statement(context_ref,subject_ref,statement_end_date DESC,bill_id DESC)");
    }

    public Map<String, Object> seed(String contextRef, String subjectRef, Map<String, Object> request) {
        reference(contextRef); reference(subjectRef);
        Map<String, Object> normalized = validateSeed(request);
        try {
            return transactions.execute(status -> {
                var existing = jdbc.queryForList("SELECT seed_request FROM payment_customer WHERE context_ref=? AND subject_ref=?",
                        String.class, contextRef, subjectRef);
                if (!existing.isEmpty()) {
                    if (!validateSeed(mapper.readValue(existing.getFirst(), MAP)).equals(normalized)) {
                        throw new ResponseStatusException(HttpStatus.CONFLICT, "Customer is already populated with different banking data");
                    }
                    return read(contextRef, subjectRef);
                }
                jdbc.update("INSERT INTO payment_customer(context_ref,subject_ref,version,logical_time_epoch_ms,seed_request) VALUES(?,?,1,?,?)",
                        contextRef, subjectRef, normalized.get("logicalTimeEpochMs"), mapper.writeValueAsString(normalized));
                for (Map<String, Object> account : maps(normalized.get("accounts"))) {
                    jdbc.update("INSERT INTO payment_account(context_ref,subject_ref,account_id,account_data) VALUES(?,?,?,?)",
                            contextRef, subjectRef, account.get("accountId"), mapper.writeValueAsString(account));
                }
                for (Map<String, Object> statement : maps(normalized.get("statements"))) {
                    insertStatement(contextRef, subjectRef, statement);
                }
                return read(contextRef, subjectRef);
            });
        } catch (DuplicateKeyException conflict) {
            // Concurrent seeding cannot overwrite another customer's account or mutate an existing seed.
            var existing = jdbc.queryForList("SELECT seed_request FROM payment_customer WHERE context_ref=? AND subject_ref=?",
                    String.class, contextRef, subjectRef);
            if (!existing.isEmpty() && validateSeed(mapper.readValue(existing.getFirst(), MAP)).equals(normalized)) {
                return read(contextRef, subjectRef);
            }
            throw new ResponseStatusException(HttpStatus.CONFLICT, "Banking customer/account identity is already populated");
        }
    }

    public Map<String, Object> read(String contextRef, String subjectRef) {
        return read(contextRef, subjectRef, null);
    }

    public Map<String, Object> read(String contextRef, String subjectRef, String statementPeriod) {
        reference(contextRef);
        reference(subjectRef);
        if (statementPeriod != null && !statementPeriod.matches("(?!0000)[0-9]{4}-(0[1-9]|1[0-2])")) {
            throw new IllegalArgumentException("statementPeriod must be YYYY-MM with a year from 0001 to 9999");
        }
        var rows = jdbc.queryForList("SELECT version,logical_time_epoch_ms FROM payment_customer WHERE context_ref=? AND subject_ref=?",
                contextRef, subjectRef);
        if (rows.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Banking customer context not found");
        var accounts = jdbc.query("SELECT account_data FROM payment_account WHERE context_ref=? AND subject_ref=? ORDER BY account_id",
                (rs, row) -> mapper.readValue(rs.getString(1), MAP), contextRef, subjectRef);
        // Filter by closing month before applying a limit so earlier periods remain accessible.
        YearMonth period = statementPeriod == null ? null : YearMonth.parse(statementPeriod);
        String history = "SELECT statement_data FROM payment_statement WHERE context_ref=? AND subject_ref=?";
        String latest = " ORDER BY statement_end_date DESC,bill_id DESC LIMIT ?";
        var statements = period == null
                ? jdbc.query(history + latest, (rs, row) -> mapper.readValue(rs.getString(1), MAP),
                        contextRef, subjectRef, DEFAULT_STATEMENT_LIMIT)
                : jdbc.query(history + " AND statement_end_date>=? AND statement_end_date<=?" + latest,
                        (rs, row) -> mapper.readValue(rs.getString(1), MAP), contextRef, subjectRef,
                        period.atDay(1).toString(), period.atEndOfMonth().toString(), 101);
        if (statements.size() > 100) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "More than 100 statements match this month");
        }
        Collections.reverse(statements);
        var view = new LinkedHashMap<String, Object>();
        view.put("contextRef", contextRef);
        view.put("subjectRef", subjectRef);
        view.put("version", rows.getFirst().get("version"));
        view.put("logicalTimeEpochMs", rows.getFirst().get("logical_time_epoch_ms"));
        view.put("accounts", accounts);
        view.put("statements", statements);
        if (period != null) view.put("statementPeriod", statementPeriod);
        return view;
    }

    private void insertStatement(String contextRef, String subjectRef, Map<String, Object> statement) {
        jdbc.update("INSERT INTO payment_statement(context_ref,subject_ref,bill_id,account_id,statement_data,statement_start_date,statement_end_date) VALUES(?,?,?,?,?,?,?)",
                contextRef, subjectRef, statement.get("billId"), statement.get("accountId"), mapper.writeValueAsString(statement),
                statement.get("statementStartDate"), statement.get("statementEndDate"));
    }

    static String reference(Object value) {
        if (!(value instanceof String text) || !text.matches("[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")) {
            throw new IllegalArgumentException("Banking references must be 1-128 letters, digits or _.:-");
        }
        return text;
    }

    private static Map<String, Object> validateSeed(Map<String, Object> request) {
        requireFields(request, Set.of("logicalTimeEpochMs", "accounts", "statements"), Set.of("logicalTimeEpochMs", "accounts", "statements"));
        Object rawTime = request.get("logicalTimeEpochMs");
        if (!(rawTime instanceof Number number) || !number.toString().matches("[0-9]+")) {
            throw new IllegalArgumentException("logicalTimeEpochMs must be an integer");
        }
        long time = Long.parseLong(number.toString());
        if (time > 253402300799998L) throw new IllegalArgumentException("logicalTimeEpochMs is outside the supported simulation range");
        List<Map<String, Object>> accounts = maps(request.get("accounts"));
        List<Map<String, Object>> statements = maps(request.get("statements"));
        if (accounts.isEmpty() || accounts.size() > 100 || statements.size() > 100) {
            throw new IllegalArgumentException("A customer requires 1-100 accounts and at most 100 initial statements");
        }
        Map<String, String> accountCurrencies = new LinkedHashMap<>();
        List<Map<String, Object>> normalizedAccounts = new ArrayList<>();
        for (var account : accounts) {
            requireFields(account, Set.of("accountId", "name", "productCode", "balance", "currency", "limit", "currentMinPayment"),
                    Set.of("accountId", "name", "productCode", "balance", "currency"));
            var normalized = new LinkedHashMap<>(account);
            String id = reference(account.get("accountId"));
            String currency = currency(account.get("currency"));
            if (accountCurrencies.putIfAbsent(id, currency) != null) throw new IllegalArgumentException("Duplicate accountId");
            for (String field : List.of("name", "productCode")) {
                if (!(account.get(field) instanceof String text) || text.isBlank() || text.length() > 256) {
                    throw new IllegalArgumentException("Invalid account " + field);
                }
            }
            normalized.put("balance", decimal(account.get("balance"), false));
            for (String field : List.of("limit", "currentMinPayment")) {
                if (account.containsKey(field)) normalized.put(field, decimal(account.get(field), true));
            }
            normalizedAccounts.add(normalized);
        }
        record Period(String account, LocalDate start, LocalDate end) {}
        Set<Period> periods = new HashSet<>();
        Set<String> billIds = new HashSet<>();
        List<Map<String, Object>> normalizedStatements = new ArrayList<>();
        for (var statement : statements) {
            Set<String> fields = Set.of("billId", "accountId", "closingAmount", "minimumAmountDue", "currency", "statementStartDate", "statementEndDate", "dueDate");
            requireFields(statement, fields, fields);
            if (!billIds.add(reference(statement.get("billId")))) throw new IllegalArgumentException("Duplicate billId");
            String account = reference(statement.get("accountId"));
            if (!currency(statement.get("currency")).equals(accountCurrencies.get(account))) {
                throw new IllegalArgumentException("Statement must belong to this customer's account and currency");
            }
            var normalized = new LinkedHashMap<>(statement);
            normalized.put("closingAmount", decimal(statement.get("closingAmount"), false));
            normalized.put("minimumAmountDue", decimal(statement.get("minimumAmountDue"), true));
            LocalDate start = date(statement.get("statementStartDate"));
            LocalDate end = date(statement.get("statementEndDate"));
            LocalDate due = date(statement.get("dueDate"));
            if (start.isAfter(end) || end.isAfter(due)
                    || end.isAfter(Instant.ofEpochMilli(time).atZone(ZoneOffset.UTC).toLocalDate())) {
                throw new IllegalArgumentException("Statement dates must be ordered and already closed at the seeded logical time");
            }
            if (!periods.add(new Period(account, start, end))) {
                throw new IllegalArgumentException("Duplicate account statement period");
            }
            normalizedStatements.add(normalized);
        }
        return Map.of("logicalTimeEpochMs", time, "accounts", normalizedAccounts, "statements", normalizedStatements);
    }

    private static LocalDate date(Object value) {
        if (!(value instanceof String text) || !text.matches("(?!0000)[0-9]{4}-[0-9]{2}-[0-9]{2}")) {
            throw new IllegalArgumentException("Statement dates must be YYYY-MM-DD");
        }
        return LocalDate.parse(text);
    }

    private static String decimal(Object value, boolean nonnegative) {
        if (!(value instanceof String text) || !text.matches("-?(0|[1-9][0-9]*)(\\.[0-9]+)?") || text.length() > 40) {
            throw new IllegalArgumentException("Amounts must be bounded decimal strings");
        }
        BigDecimal number = new BigDecimal(text);
        if (number.precision() > 28 || number.scale() > 10 || (nonnegative && number.signum() < 0)) {
            throw new IllegalArgumentException("Amount outside supported precision or range");
        }
        return number.stripTrailingZeros().toPlainString();
    }

    private static String currency(Object value) {
        if (!(value instanceof String text) || !text.matches("[A-Z]{3}")) throw new IllegalArgumentException("Invalid currency");
        return text;
    }

    private static void requireFields(Map<String, Object> value, Set<String> allowed, Set<String> required) {
        if (value == null || !allowed.containsAll(value.keySet()) || !value.keySet().containsAll(required)) {
            throw new IllegalArgumentException("Invalid banking fields; allowed=" + allowed + ", required=" + required);
        }
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> maps(Object raw) {
        if (!(raw instanceof List<?> values) || values.stream().anyMatch(value -> !(value instanceof Map<?, ?>))) {
            throw new IllegalArgumentException("Expected an array of banking records");
        }
        return (List<Map<String, Object>>) raw;
    }

    @PreDestroy
    public void close() { dataSource.close(); }
}
