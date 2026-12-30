package rejoinguard;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/** JSON with whole numbers only. Values are Map, List, String, Long or Integer, Boolean and null. */
public final class Json {
    private Json() {}
    static final int MAX_DEPTH = 32;
    static final long MAX_NUMBER = 9007199254740991L;

    /** The same bytes as the Python server (RFC 8785, limited to whole numbers). */
    public static String canonical(Object value) {
        StringBuilder out = new StringBuilder();
        write(value, 0, out);
        return out.toString();
    }

    private static void write(Object v, int depth, StringBuilder out) {
        if (depth > MAX_DEPTH) throw new IllegalArgumentException("nested too deeply");
        if (v == null || v instanceof Boolean) out.append(v);
        else if (v instanceof Long || v instanceof Integer) {
            long n = ((Number) v).longValue();
            if (n > MAX_NUMBER || n < -MAX_NUMBER) throw new IllegalArgumentException("the number is too large");
            out.append(n);
        } else if (v instanceof String s) text(s, out);
        else if (v instanceof List<?> list) {
            out.append('[');
            for (int i = 0; i < list.size(); i++) { if (i > 0) out.append(','); write(list.get(i), depth + 1, out); }
            out.append(']');
        } else if (v instanceof Map<?, ?> map) {
            TreeMap<String, Object> sorted = new TreeMap<>();       // String compares UTF-16 units, as the standard says
            map.forEach((k, x) -> {
                if (!(k instanceof String s)) throw new IllegalArgumentException("a key must be text");
                sorted.put(s, x);
            });
            String comma = "{";
            if (sorted.isEmpty()) out.append(comma);
            for (Map.Entry<String, Object> e : sorted.entrySet()) {
                out.append(comma); comma = ",";
                text(e.getKey(), out);
                out.append(':');
                write(e.getValue(), depth + 1, out);
            }
            out.append('}');
        } else throw new IllegalArgumentException("cannot sign a value of type " + v.getClass().getSimpleName());
    }

    private static void text(String s, StringBuilder out) {
        out.append('"');
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == 0) throw new IllegalArgumentException("the NUL character is not allowed");
            if (Character.isHighSurrogate(c) && i + 1 < s.length() && Character.isLowSurrogate(s.charAt(i + 1))) {
                out.append(c).append(s.charAt(++i));
                continue;
            }
            if (Character.isSurrogate(c)) throw new IllegalArgumentException("text is not valid Unicode");
            switch (c) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                case '\b' -> out.append("\\b");
                case '\t' -> out.append("\\t");
                case '\n' -> out.append("\\n");
                case '\f' -> out.append("\\f");
                case '\r' -> out.append("\\r");
                default -> { if (c < 32) out.append(String.format("\\u%04x", (int) c)); else out.append(c); }
            }
        }
        out.append('"');
    }

    public static Object parse(String text) {
        Reader r = new Reader(text);
        Object v = r.value(0);
        r.space();
        if (r.at != text.length()) throw r.bad();
        return v;
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> object(String text) { return (Map<String, Object>) parse(text); }

    private static final class Reader {
        final String s; int at;
        Reader(String s) { this.s = s; }
        IllegalArgumentException bad() { return new IllegalArgumentException("not valid JSON at position " + at); }
        void space() { while (at < s.length() && " \t\r\n".indexOf(s.charAt(at)) >= 0) at++; }
        char next() { if (at >= s.length()) throw bad(); return s.charAt(at++); }
        boolean take(char c) { space(); if (at < s.length() && s.charAt(at) == c) { at++; return true; } return false; }
        void need(char c) { if (!take(c)) throw bad(); }
        Object word(String w, Object v) { if (!s.startsWith(w, at)) throw bad(); at += w.length(); return v; }

        Object value(int depth) {
            if (depth > 2 * MAX_DEPTH) throw bad();
            space();
            if (at >= s.length()) throw bad();
            switch (s.charAt(at)) {
                case '{' -> {
                    at++;
                    Map<String, Object> map = new LinkedHashMap<>();
                    if (take('}')) return map;
                    do { space(); String k = string(); need(':'); if (map.containsKey(k)) throw bad(); map.put(k, value(depth + 1)); } while (take(','));
                    need('}');
                    return map;
                }
                case '[' -> {
                    at++;
                    List<Object> list = new ArrayList<>();
                    if (take(']')) return list;
                    do list.add(value(depth + 1)); while (take(','));
                    need(']');
                    return list;
                }
                case '"' -> { return string(); }
                case 't' -> { return word("true", true); }
                case 'f' -> { return word("false", false); }
                case 'n' -> { return word("null", null); }
                default -> {
                    int from = at;
                    if (s.charAt(at) == '-') at++;
                    int digits = at;
                    while (at < s.length() && s.charAt(at) >= '0' && s.charAt(at) <= '9') at++;
                    if (at == digits || (s.charAt(digits) == '0' && at > digits + 1)) throw bad();
                    if (at < s.length() && ".eE".indexOf(s.charAt(at)) >= 0) throw bad();      // whole numbers only
                    return Long.parseLong(s.substring(from, at));
                }
            }
        }

        String string() {
            if (next() != '"') throw bad();
            StringBuilder b = new StringBuilder();
            for (char c; (c = next()) != '"'; ) {
                if (c < 32) throw bad();
                if (c != '\\') { b.append(c); continue; }
                switch (c = next()) {
                    case '"', '\\', '/' -> b.append(c);
                    case 'b' -> b.append('\b');
                    case 't' -> b.append('\t');
                    case 'n' -> b.append('\n');
                    case 'f' -> b.append('\f');
                    case 'r' -> b.append('\r');
                    case 'u' -> {
                        if (at + 4 > s.length() || !s.substring(at, at + 4).matches("[0-9a-fA-F]{4}")) throw bad();
                        b.append((char) Integer.parseInt(s.substring(at, at + 4), 16));
                        at += 4;
                    }
                    default -> throw bad();
                }
            }
            return b.toString();
        }
    }
}
