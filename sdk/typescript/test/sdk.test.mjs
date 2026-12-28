import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { MemoryStore, OfflineClient, canonical, generateKeyPair, httpSender, genesisHash, operationDigest, signingBytes } from "../dist/index.js";

const vectors = JSON.parse(readFileSync(new URL("../../../tests/vectors/signing.json", import.meta.url), "utf8"));
const ids = { tenantId: "t1", applicationId: "textile-wms", clientId: "web" };
const sale = q => ({ action: "sale", resourceType: "sku_stock", resourceId: "SKU-A", payload: { quantity: q } });

test("produces the same bytes as Python", async () => {
  for (const v of vectors.operations) {
    assert.equal(Buffer.from(await signingBytes(v.envelope)).toString("hex"), v.signing_bytes_hex);
    assert.equal(await operationDigest(v.envelope), v.operation_digest);
  }
  const g = vectors.genesis;
  assert.equal(await genesisHash({ tenantId: g.tenant_id, applicationId: g.application_id, clientId: g.client_id }, g.epoch), g.hash);
});
test("refuses values that could be signed differently elsewhere", () => {
  for (const bad of [1.5, NaN, 2 ** 53, undefined, "\ud800", "a\0b", { a: undefined }]) assert.throws(() => canonical(bad));
});
test("ten operations recorded at once form one chain", async () => {
  const c = await OfflineClient.open(new MemoryStore(), ids);
  await Promise.all(Array.from({ length: 10 }, (_, i) => c.record(sale(i + 1))));
  let last = await genesisHash(ids, 1);
  for (const [i, row] of (await c.unsent()).entries()) {
    const env = JSON.parse(row.body);
    assert.equal(env.sequence, i + 1);
    assert.equal(env.previous_operation_hash, last);
    last = await operationDigest(env);
  }
});
test("keeps work when the reply is lost, and resends the same text", async () => {
  const c = await OfflineClient.open(new MemoryStore(), ids);
  await c.record(sale(1));
  let first;
  await assert.rejects(c.sync(async b => { first = b; throw new Error("lost"); }));
  let second;
  await c.sync(async b => { second = b; return [{ stored: true }]; });
  assert.deepEqual(first, second);
  assert.equal((await c.unsent()).length, 0);
});
test("deferred work stays on the device", async () => {
  const c = await OfflineClient.open(new MemoryStore(), ids);
  await c.record(sale(1));
  await c.sync(async () => [{ stored: false }]);
  assert.equal((await c.unsent()).length, 1);
});
test("refuses work that the server would refuse, and keeps the chain usable", async () => {
  const c = await OfflineClient.open(new MemoryStore(), ids);
  let deep = 1; for (let i = 0; i < 40; i++) deep = [deep];
  for (const payload of [{ x: deep }, { x: "a".repeat(20_001) }])
    await assert.rejects(c.record({ ...sale(1), payload }));
  assert.equal((await c.record(sale(1))).sequence, 1);
});
test("sends large work in several requests", async () => {
  const c = await OfflineClient.open(new MemoryStore(), ids);
  for (let i = 0; i < 20; i++) await c.record({ ...sale(1), payload: { x: "a".repeat(19_000) } });
  const sizes = [], send = async b => { sizes.push(b.length); return b.map(() => ({ stored: true })); };
  await c.sync(send); await c.sync(send);
  assert.deepEqual(sizes, [15, 5]);
});
test("never sends the token over plain HTTP", () => {
  assert.throws(() => httpSender("http://example.com", "t"));
  for (const ok of ["", "https://example.com", "http://localhost:8000"]) httpSender(ok, "t");
});

/** The next `times` attempts to make a key fail with this error. Returns how often it was tried. */
function failingKeys(t, name, times) {
  const real = crypto.subtle.generateKey.bind(crypto.subtle);
  return t.mock.method(crypto.subtle, "generateKey", async (...a) => {
    if (times-- > 0) throw new DOMException("no key", name);
    return real(...a);
  }).mock;
}
test("a key that could not be made is tried again, and then works", async t => {
  const tries = failingKeys(t, "OperationError", 2);
  const c = await OfflineClient.open(new MemoryStore(), ids);
  assert.equal(tries.callCount(), 3);
  assert.match(await c.publicKey(), /^[0-9a-f]{64}$/);
  assert.equal((await c.record(sale(1))).signature.length, 128);
});
test("gives up after five attempts, and at once without Ed25519", async t => {
  const tries = failingKeys(t, "OperationError", 99);
  await assert.rejects(generateKeyPair(), { name: "OperationError" });
  assert.equal(tries.callCount(), 5);
  t.mock.restoreAll();
  const once = failingKeys(t, "NotSupportedError", 99);
  await assert.rejects(generateKeyPair(), { name: "NotSupportedError" });
  assert.equal(once.callCount(), 1);
});
