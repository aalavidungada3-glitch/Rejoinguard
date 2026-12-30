package rejoinguard;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;

/** Where the device keeps its key, its place in the chain and its signed work. */
public interface Store {
    record State(int epoch, int sequence, String lastHash, String keyId, Signing.Key key) {}
    record Row(int epoch, int sequence, String operationId, String body, String status) {}
    record Data(State state, List<Row> rows) {}

    /** Null if nothing was saved yet. Rows are in the order of the chain. */
    Data load();
    /** Saves everything together, but only if the saved epoch and sequence are still those of `before` (null: nothing saved). */
    boolean save(State before, State state, List<Row> added, Map<String, String> marks);

    static boolean same(State before, Data now) {
        return before == null ? now == null
            : now != null && before.epoch() == now.state().epoch() && before.sequence() == now.state().sequence();
    }
    static Data changed(Data old, State state, List<Row> added, Map<String, String> marks) {
        List<Row> rows = new ArrayList<>();
        if (old != null) for (Row r : old.rows())
            rows.add(new Row(r.epoch(), r.sequence(), r.operationId(), r.body(), marks.getOrDefault(r.operationId(), r.status())));
        rows.addAll(added);
        rows.sort(Comparator.comparingInt(Row::epoch).thenComparingInt(Row::sequence));
        return new Data(state, List.copyOf(rows));
    }

    /** For tests. Everything is lost when the program ends. */
    final class Memory implements Store {
        private Data data;
        public synchronized Data load() { return data; }
        public synchronized boolean save(State before, State state, List<Row> added, Map<String, String> marks) {
            if (!same(before, data)) return false;
            data = changed(data, state, added, marks);
            return true;
        }
    }
}
