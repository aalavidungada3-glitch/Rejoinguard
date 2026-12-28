// Used by tests/test_typescript_sdk.py. Prints work signed by the TypeScript SDK.
import { MemoryStore, OfflineClient } from "../dist/index.js";

const c = await OfflineClient.open(new MemoryStore(), { tenantId: "t1", applicationId: "textile-wms", clientId: "web" });
const work = (action, quantity, dependsOn) => c.record(
  { action, resourceType: "sku_stock", resourceId: "SKU-A", payload: { quantity }, dependsOn });
const first = { publicKey: await c.publicKey() };
await work("sale", 10);
const receipt = await work("receipt", 50);
await work("sale", 120, [{ client_id: "web", operation_id: receipt.operation_id }]);
first.bodies = (await c.unsent()).map(r => r.body);

// the first operation is lost for good; the other two were stored but never joined the chain
const stored = first.bodies.slice(1).map(b => JSON.parse(b).operation_id);
await c.sync(async b => b.map((_, i) => ({ stored: i > 0 })));
const second = { publicKey: await c.prepareKey() };
await c.startEpoch(2, stored, "k2");
second.bodies = (await c.unsent()).map(r => r.body);
console.log(JSON.stringify({ first, second }));
