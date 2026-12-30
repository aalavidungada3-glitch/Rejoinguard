package rejoinguard;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import javax.crypto.Cipher;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;

/** One encrypted file. Survives a crash or a restart: a new file replaces the old one in a single step.
 *  Several programs may use the same file. The whole file is written each time, so it suits some thousand requests. */
public final class FileStore implements Store {
    private static final byte[] HEAD = "RGJ1".getBytes(StandardCharsets.US_ASCII);
    private static final int ROUNDS = 600_000, SALT = 16, NONCE = 12;
    private static final Object IN_THIS_PROGRAM = new Object();     // a file lock works only between programs
    private final Path file, lock;
    private final char[] password;
    private byte[] salt;
    private SecretKeySpec secret;                                   // slow to compute, so it is kept

    public FileStore(Path file, String password) {
        if (password == null || password.isEmpty()) throw new IllegalArgumentException("a password is required");
        this.file = file.toAbsolutePath();
        this.lock = this.file.resolveSibling(file.getFileName() + ".lock");
        this.password = password.toCharArray();
    }

    public Data load() { return locked(this::read); }

    public boolean save(State before, State state, List<Row> added, Map<String, String> marks) {
        return locked(() -> {
            Data now = read();
            if (!Store.same(before, now)) return false;
            write(Store.changed(now, state, added, marks));
            return true;
        });
    }

    private interface Work<T> { T run() throws IOException, GeneralSecurityException; }
    private <T> T locked(Work<T> work) {
        synchronized (IN_THIS_PROGRAM) {
            try (FileChannel c = FileChannel.open(lock, StandardOpenOption.CREATE, StandardOpenOption.WRITE)) {
                c.lock();                                           // closing the channel ends the lock
                return work.run();
            } catch (javax.crypto.AEADBadTagException e) {
                throw new IllegalArgumentException("wrong password, or the file was changed", e);
            } catch (IOException e) { throw new UncheckedIOException(e);
            } catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
        }
    }

    private SecretKeySpec secret(byte[] with) throws GeneralSecurityException {
        if (secret == null || !Arrays.equals(with, salt)) {
            byte[] raw = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(new PBEKeySpec(password, with, ROUNDS, 256)).getEncoded();
            secret = new SecretKeySpec(raw, "AES");
            salt = with;
        }
        return secret;
    }

    private Cipher cipher(int mode, byte[] with, byte[] nonce) throws GeneralSecurityException {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(mode, secret(with), new GCMParameterSpec(128, nonce));
        c.updateAAD(HEAD);
        return c;
    }

    private Data read() throws IOException, GeneralSecurityException {
        if (!Files.exists(file)) return null;
        byte[] all = Files.readAllBytes(file);
        int body = HEAD.length + SALT + NONCE;
        if (all.length < body || !Arrays.equals(HEAD, Arrays.copyOf(all, HEAD.length))) throw new IOException("not a RejoinGuard file: " + file);
        byte[] with = Arrays.copyOfRange(all, HEAD.length, HEAD.length + SALT), nonce = Arrays.copyOfRange(all, HEAD.length + SALT, body);
        Map<String, Object> m = Json.object(new String(cipher(Cipher.DECRYPT_MODE, with, nonce).doFinal(all, body, all.length - body), StandardCharsets.UTF_8));
        List<Row> rows = new ArrayList<>();
        for (Object o : (List<?>) m.get("rows")) {
            List<?> r = (List<?>) o;
            rows.add(new Row(number(r.get(0)), number(r.get(1)), (String) r.get(2), (String) r.get(3), (String) r.get(4)));
        }
        return new Data(new State(number(m.get("epoch")), number(m.get("sequence")), (String) m.get("last_hash"), (String) m.get("key_id"),
            new Signing.Key(Signing.HEX.parseHex((String) m.get("secret")), (String) m.get("public_key"))), List.copyOf(rows));
    }
    private static int number(Object o) { return Math.toIntExact((Long) o); }

    private void write(Data d) throws IOException, GeneralSecurityException {
        State s = d.state();
        String text = Json.canonical(Map.of("epoch", s.epoch(), "sequence", s.sequence(), "last_hash", s.lastHash(), "key_id", s.keyId(),
            "secret", Signing.HEX.formatHex(s.key().secret()), "public_key", s.key().publicKey(),
            "rows", d.rows().stream().map(r -> List.of(r.epoch(), r.sequence(), r.operationId(), r.body(), r.status())).toList()));
        SecureRandom random = new SecureRandom();
        byte[] with = salt, nonce = new byte[NONCE];
        if (with == null) random.nextBytes(with = new byte[SALT]);
        random.nextBytes(nonce);
        byte[] body = cipher(Cipher.ENCRYPT_MODE, with, nonce).doFinal(Signing.utf8(text));
        ByteBuffer all = ByteBuffer.allocate(HEAD.length + SALT + NONCE + body.length).put(HEAD).put(with).put(nonce).put(body).flip();
        Path next = file.resolveSibling(file.getFileName() + ".new");
        try (FileChannel c = FileChannel.open(next, StandardOpenOption.CREATE, StandardOpenOption.TRUNCATE_EXISTING, StandardOpenOption.WRITE)) {
            while (all.hasRemaining()) c.write(all);
            c.force(true);
        }
        Files.move(next, file, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    }
}
