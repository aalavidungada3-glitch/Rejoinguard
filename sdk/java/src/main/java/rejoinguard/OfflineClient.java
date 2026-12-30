package rejoinguard;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/** Signs operations and keeps them on the device until they are synced. Needs Java 17 and nothing else. */
public final class OfflineClient {
    public static final int MAX_OPERATION = 20_000, MAX_BATCH = 300_000;

    public record Dep(String clientId, String operationId) {
        Map<String, Object> json() { return Map.of("client_id", clientId, "operation_id", operationId); }
    }
    public record Work(String action, String resourceType, String resourceId, Map<String, Object> payload,
                       List<Dep> dependsOn, Long preconditionVersion) {
        public Work(String action, String resourceType, String resourceId, Map<String, Object> payload) {
            this(action, resourceType, resourceId, payload, List.of(), null);
        }
    }
    public record Result(String operationId, String operationUid, boolean stored, String status, String reason) {}
    /** Gets the exact saved texts and returns one result for each, in the same order. */
    public interface Sender { List<Result> send(List<String> bodies) throws IOException, InterruptedException; }

    private final Store store;
    private final String tenantId, applicationId, clientId;
    private Signing.Key nextKey;

    public OfflineClient(Store store, String tenantId, String applicationId, String clientId) {
        this.store = store; this.tenantId = tenantId; this.applicationId = applicationId; this.clientId = clientId;
        if (store.load() == null)
            store.save(null, new Store.State(1, 0, genesis(1), "k1", Signing.newKey()), List.of(), Map.of());
    }

    private String genesis(int epoch) { return Signing.genesisHash(tenantId, applicationId, clientId, epoch); }
    private Store.Data data() {
        Store.Data d = store.load();
        if (d == null) throw new IllegalStateException("the device's saved data is gone");
        return d;
    }
    public String publicKey() { return data().state().key().publicKey(); }
    public List<Store.Row> rows() { return data().rows(); }
    public List<Store.Row> unsent() { return rows().stream().filter(r -> r.status().equals("UNSENT")).toList(); }

    /** Signs one operation and saves it. If another program saved first, it signs again. Returns the operation ID. */
    public String record(Work w) {
        Map<String, Object> fields = new LinkedHashMap<>();
        fields.put("action", w.action()); fields.put("resource_type", w.resourceType()); fields.put("resource_id", w.resourceId());
        fields.put("payload", w.payload()); fields.put("declared_dependencies", w.dependsOn().stream().map(Dep::json).toList());
        fields.put("supersedes_operation_id", null); fields.put("client_precondition_version", w.preconditionVersion());
        for (int i = 0; i < 50; i++) {
            Store.State before = data().state();
            Signed next = append(before, fields);
            if (store.save(before, next.state(), List.of(next.row()), Map.of())) return next.row().operationId();
        }
        throw new IllegalStateException("the device is too busy");
    }

    private record Signed(Store.Row row, Store.State state) {}
    private Signed append(Store.State s, Map<String, Object> fields) {
        String id = UUID.randomUUID().toString();
        int sequence = s.sequence() + 1;
        Map<String, Object> env = new LinkedHashMap<>(fields);
        env.put("protocol_version", "1"); env.put("payload_schema_version", 1); env.put("tenant_id", tenantId);
        env.put("application_id", applicationId); env.put("client_id", clientId); env.put("operation_id", id);
        env.put("epoch", s.epoch()); env.put("sequence", sequence);
        env.put("previous_operation_hash", s.lastHash()); env.put("key_id", s.keyId());
        env.put("signature", Signing.sign(s.key().secret(), Signing.signingBytes(env)));
        String body = Json.canonical(env);
        // the server would refuse it, and the chain would be stuck
        if (body.codePointCount(0, body.length()) > MAX_OPERATION) throw new IllegalArgumentException("operation too large");
        return new Signed(new Store.Row(s.epoch(), sequence, id, body, "UNSENT"),
            new Store.State(s.epoch(), sequence, Signing.operationDigest(env), s.keyId(), s.key()));
    }

    public List<Result> sync(Sender sender) throws IOException, InterruptedException {
        List<Store.Row> rows = new ArrayList<>();
        int size = 0;
        for (Store.Row r : unsent()) {
            size += r.body().length();
            if (rows.size() == 100 || size > MAX_BATCH) break;
            rows.add(r);
        }
        if (rows.isEmpty()) return List.of();
        List<Result> results = sender.send(rows.stream().map(Store.Row::body).toList());
        if (results.size() != rows.size()) throw new IOException("the server did not answer every request");
        Map<String, String> marks = new LinkedHashMap<>();
        for (int i = 0; i < rows.size(); i++) if (results.get(i).stored()) marks.put(rows.get(i).operationId(), "SENT");
        for (int i = 0; i < 50; i++) {
            Store.State s = data().state();
            if (store.save(s, s, List.of(), marks)) return results;
        }
        throw new IllegalStateException("the device is too busy");
    }

    /** Makes a replacement key. Give the result to the administrator who opens the new epoch. */
    public String prepareKey() { return (nextKey = Signing.newKey()).publicKey(); }

    /** Signs unfinished work again in the new chain. newKeyId is null to keep the key. Returns { old operation ID: new ID }. */
    public Map<String, String> startEpoch(int epoch, Collection<String> replaceable, String newKeyId) {
        Store.Data d = data();
        if (newKeyId != null && nextKey == null) throw new IllegalStateException("call prepareKey() first");
        Store.State s = new Store.State(epoch, 0, genesis(epoch), newKeyId == null ? d.state().keyId() : newKeyId,
            newKeyId == null ? d.state().key() : nextKey);
        Map<String, String> renamed = new LinkedHashMap<>(), marks = new LinkedHashMap<>();
        List<Store.Row> rows = new ArrayList<>();
        for (Store.Row old : d.rows()) {
            boolean known = replaceable.contains(old.operationId());
            if (old.epoch() >= epoch || old.status().equals("REPLACED") || (!old.status().equals("UNSENT") && !known)) continue;
            Map<String, Object> e = Json.object(old.body()), fields = new LinkedHashMap<>();
            for (String k : List.of("action", "resource_type", "resource_id", "payload", "client_precondition_version")) fields.put(k, e.get(k));
            List<Object> deps = new ArrayList<>();
            for (Object o : (List<?>) e.get("declared_dependencies")) {
                String client = (String) ((Map<?, ?>) o).get("client_id"), op = (String) ((Map<?, ?>) o).get("operation_id");
                deps.add(new Dep(client, client.equals(clientId) ? renamed.getOrDefault(op, op) : op).json());
            }
            fields.put("declared_dependencies", deps);
            fields.put("supersedes_operation_id", known ? old.operationId() : null);
            Signed next = append(s, fields);
            renamed.put(old.operationId(), next.row().operationId());
            marks.put(old.operationId(), "REPLACED");
            rows.add(next.row());
            s = next.state();
        }
        if (!store.save(d.state(), s, rows, marks)) throw new IllegalStateException("new work was saved, try again");
        return renamed;
    }

    /** Sends over HTTPS. Plain HTTP works only for this computer. */
    public static Sender http(String baseUrl, String token) {
        if (!baseUrl.matches("https://.+|http://(localhost|127\\.0\\.0\\.1)([:/].*)?"))
            throw new IllegalArgumentException("use https, so the login token cannot be read on the way");
        HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();
        return bodies -> {
            HttpResponse<String> r = http.send(HttpRequest.newBuilder(URI.create(baseUrl + "/api/v1/operations/sync")).timeout(Duration.ofSeconds(60))
                .header("Content-Type", "application/json").header("Authorization", "Bearer " + token)
                .POST(HttpRequest.BodyPublishers.ofString(Json.canonical(Map.of("operations", bodies)))).build(), HttpResponse.BodyHandlers.ofString());
            if (r.statusCode() != 200) throw new IOException("the server answered " + r.statusCode());
            List<Result> results = new ArrayList<>();
            for (Object o : (List<?>) Json.object(r.body()).get("results")) {
                Map<?, ?> m = (Map<?, ?>) o;
                results.add(new Result((String) m.get("operation_id"), (String) m.get("operation_uid"), (Boolean) m.get("stored"),
                    (String) m.get("status"), (String) m.get("reason")));
            }
            return results;
        };
    }
}
