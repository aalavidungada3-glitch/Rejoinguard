package rejoinguard;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.Signature;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/** Digests and signatures. They must equal those of the Python and TypeScript SDKs: see tests/vectors/signing.json. */
public final class Signing {
    private Signing() {}
    static final HexFormat HEX = HexFormat.of();

    /** The private key in PKCS8 form, and the public key as 64 hexadecimal digits. */
    public record Key(byte[] secret, String publicKey) {}

    public static Key newKey() {
        try {
            KeyPair pair = KeyPairGenerator.getInstance("Ed25519").generateKeyPair();
            byte[] x509 = pair.getPublic().getEncoded();        // the last 32 bytes are the key itself
            return new Key(pair.getPrivate().getEncoded(), HEX.formatHex(Arrays.copyOfRange(x509, x509.length - 32, x509.length)));
        } catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
    }

    public static String sign(byte[] pkcs8, byte[] message) {
        try {
            Signature s = Signature.getInstance("Ed25519");
            s.initSign(KeyFactory.getInstance("Ed25519").generatePrivate(new PKCS8EncodedKeySpec(pkcs8)));
            s.update(message);
            return HEX.formatHex(s.sign());
        } catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
    }

    static String sha256(String text) {
        try { return HEX.formatHex(MessageDigest.getInstance("SHA-256").digest(utf8(text))); }
        catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
    }
    static byte[] utf8(String s) { return s.getBytes(StandardCharsets.UTF_8); }

    @SuppressWarnings("unchecked")
    private static String signedFields(Map<String, Object> env) {
        Map<String, Object> fields = new TreeMap<>(env);
        fields.remove("signature");
        fields.put("payload_hash", sha256(Json.canonical(fields.remove("payload"))));
        List<Map<String, Object>> deps = (List<Map<String, Object>>) env.get("declared_dependencies");
        fields.put("declared_dependencies", deps.stream().sorted(Comparator.comparing(
            (Map<String, Object> d) -> d.get("client_id") + "\0" + d.get("operation_id"))).toList());
        return Json.canonical(fields);
    }
    public static String operationDigest(Map<String, Object> env) { return sha256("rejoinguard/v1/digest\0" + signedFields(env)); }
    public static byte[] signingBytes(Map<String, Object> env) { return utf8("rejoinguard/v1/signature\0" + signedFields(env)); }
    public static String genesisHash(String tenantId, String applicationId, String clientId, int epoch) {
        return sha256("rejoinguard/v1/genesis\0" + Json.canonical(Map.of(
            "tenant_id", tenantId, "application_id", applicationId, "client_id", clientId, "epoch", epoch)));
    }
}
