package rejoinguard;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.IntStream;

/** Used by tests/test_java_sdk.py:  Check unit VECTORS FOLDER | Check produce | Check sign VECTORS SEED | Check http URL TOKEN FILE */
public final class Check {
    public static void main(String[] a) throws Exception {
        switch (a[0]) {
            case "unit" -> unit(Json.object(Files.readString(Path.of(a[1]))), Path.of(a[2]));
            case "produce" -> produce();
            case "sign" -> sign(Json.object(Files.readString(Path.of(a[1]))), Signing.HEX.parseHex(a[2]));
            case "http" -> {
                OfflineClient c = client(new FileStore(Path.of(a[3]), "only-for-tests"));
                if (a[2].isEmpty()) { sale(c, 10); System.out.print(c.publicKey()); }
                else System.out.print(c.sync(OfflineClient.http(a[1], a[2])).get(0).status() + " " + c.unsent().size());
            }
            default -> throw new IllegalArgumentException(a[0]);
        }
    }
    static OfflineClient client(Store s) { return new OfflineClient(s, "t1", "textile-wms", "java"); }
    static String sale(OfflineClient c, int n) { return c.record(new OfflineClient.Work("sale", "sku_stock", "SKU-A", Map.of("quantity", n))); }
    static List<OfflineClient.Result> answers(List<String> bodies, int firstStored) {
        return IntStream.range(0, bodies.size()).mapToObj(i -> new OfflineClient.Result(null, null, i >= firstStored, "VALIDATED", null)).toList();
    }
    static void same(Object found, Object wanted) { if (!wanted.equals(found)) throw new AssertionError("found " + found + ", not " + wanted); }
    static void fails(Runnable r) {
        try { r.run(); } catch (RuntimeException e) { return; }
        throw new AssertionError("this must fail");
    }
    @SuppressWarnings("unchecked") static List<Map<String, Object>> examples(Map<String, Object> v) { return (List<Map<String, Object>>) v.get("operations"); }
    @SuppressWarnings("unchecked") static Map<String, Object> envelope(Map<String, Object> x) { return (Map<String, Object>) x.get("envelope"); }

    static void sign(Map<String, Object> vectors, byte[] seed) {
        byte[] pkcs8 = Signing.HEX.parseHex("302e020100300506032b657004220420" + Signing.HEX.formatHex(seed));
        for (Map<String, Object> x : examples(vectors)) System.out.println(Signing.sign(pkcs8, Signing.signingBytes(envelope(x))));
    }

    static void unit(Map<String, Object> vectors, Path folder) throws Exception {
        for (Map<String, Object> x : examples(vectors)) {
            same(Signing.operationDigest(envelope(x)), x.get("operation_digest"));
            same(Signing.HEX.formatHex(Signing.signingBytes(envelope(x))), x.get("signing_bytes_hex"));
            same(Json.parse(Json.canonical(envelope(x))), envelope(x));
        }
        Map<?, ?> g = (Map<?, ?>) vectors.get("genesis");
        same(Signing.genesisHash((String) g.get("tenant_id"), (String) g.get("application_id"), (String) g.get("client_id"), ((Long) g.get("epoch")).intValue()), g.get("hash"));

        for (Object bad : new Object[]{1.5, 9007199254740992L, "\ud800", "a\0b", Map.of(1, 2), new Object()}) fails(() -> Json.canonical(bad));
        Object deep = 1; for (int i = 0; i < 40; i++) deep = List.of(deep);
        Object tooDeep = deep; fails(() -> Json.canonical(tooDeep));
        for (String bad : List.of("", "{", "[1,]", "01", "1.5", "1e3", "\"a", "{\"a\":1,\"a\":2}", "nul", "1 2", "\"\\u12g4\"", "-")) fails(() -> Json.parse(bad));
        for (String bad : List.of("http://example.com", "http://localhost.evil.com", "http://127.0.0.1.evil.com", "ftp://x")) fails(() -> OfflineClient.http(bad, "t"));
        for (String ok : List.of("https://example.com", "http://localhost:8000", "http://127.0.0.1")) OfflineClient.http(ok, "t");

        // the file: survives a restart, hides its content, refuses a wrong password and a changed byte
        Path file = folder.resolve("device.rg");
        OfflineClient one = client(new FileStore(file, "secret"));
        String id = sale(one, 5);
        OfflineClient again = client(new FileStore(file, "secret"));
        same(again.publicKey(), one.publicKey());
        same(again.unsent().get(0).operationId(), id);
        if (new String(Files.readAllBytes(file), "ISO-8859-1").contains("SKU-A")) throw new AssertionError("the file is not encrypted");
        fails(() -> client(new FileStore(file, "wrong")));
        fails(() -> new FileStore(file, ""));
        byte[] bytes = Files.readAllBytes(file); bytes[bytes.length - 1] ^= 1;
        Path changed = Files.write(folder.resolve("changed.rg"), bytes);
        fails(() -> client(new FileStore(changed, "secret")));

        // two programs, or two threads, with the same file keep one chain without holes
        List<Thread> threads = new ArrayList<>();
        for (OfflineClient c : List.of(one, again)) { Thread t = new Thread(() -> { for (int i = 0; i < 10; i++) sale(c, 1); }); t.start(); threads.add(t); }
        for (Thread t : threads) t.join();
        same(one.rows().stream().map(Store.Row::sequence).toList(), IntStream.rangeClosed(1, 21).boxed().toList());
        String last = Signing.genesisHash("t1", "textile-wms", "java", 1);
        for (Store.Row r : one.rows()) {
            Map<String, Object> env = Json.object(r.body());
            same(env.get("previous_operation_hash"), last);
            last = Signing.operationDigest(env);
        }

        // only what the server has stored is marked, and large work goes in parts
        OfflineClient c = client(new Store.Memory());
        for (int i = 0; i < 120; i++) sale(c, 1);
        same(c.sync(b -> answers(b, 1)).size(), 100);
        same(c.unsent().size(), 21);
        fails(() -> c.record(new OfflineClient.Work("sale", "sku_stock", "x".repeat(20_001), Map.of())));
        fails(() -> c.startEpoch(2, List.of(), "k2"));          // no prepareKey()
        System.out.print("ok");
    }

    /** The same story as sdk/typescript/test/produce.mjs. */
    static void produce() throws Exception {
        OfflineClient c = client(new Store.Memory());
        Map<String, Object> first = new LinkedHashMap<>(), second = new LinkedHashMap<>();
        first.put("publicKey", c.publicKey());
        sale(c, 10);
        String receipt = c.record(new OfflineClient.Work("receipt", "sku_stock", "SKU-A", Map.of("quantity", 50)));
        c.record(new OfflineClient.Work("sale", "sku_stock", "SKU-A", Map.of("quantity", 120), List.of(new OfflineClient.Dep("java", receipt)), null));
        first.put("bodies", c.unsent().stream().map(Store.Row::body).toList());
        List<String> stored = c.unsent().stream().skip(1).map(Store.Row::operationId).toList();     // the first one is lost for good
        c.sync(b -> answers(b, 1));
        second.put("publicKey", c.prepareKey());
        c.startEpoch(2, stored, "k2");
        second.put("bodies", c.unsent().stream().map(Store.Row::body).toList());
        System.out.print(Json.canonical(Map.of("first", first, "second", second)));
    }
}
