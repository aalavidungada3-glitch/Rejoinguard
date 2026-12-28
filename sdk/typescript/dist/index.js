/** Signs operations and keeps them on the device until they are synced. No dependencies. */
// ---- the same bytes as the Python server (RFC 8785, limited to whole numbers)
export const MAX_DEPTH = 32, MAX_OPERATION = 20_000, MAX_BATCH = 300_000;
export function canonical(value, depth = 0) {
    if (depth > MAX_DEPTH)
        throw new Error("nested too deeply");
    if (value === null || typeof value === "boolean")
        return JSON.stringify(value);
    if (typeof value === "number") {
        if (!Number.isSafeInteger(value))
            throw new Error("only whole numbers are allowed");
        return JSON.stringify(value);
    }
    if (typeof value === "string") {
        if (/[\uD800-\uDFFF]/u.test(value))
            throw new Error("text is not valid Unicode");
        if (value.includes("\0"))
            throw new Error("the NUL character is not allowed");
        return JSON.stringify(value);
    }
    if (Array.isArray(value))
        return "[" + value.map(v => canonical(v, depth + 1)).join(",") + "]";
    if (typeof value !== "object")
        throw new Error(`cannot sign a value of type ${typeof value}`);
    return "{" + Object.keys(value).sort()
        .map(k => canonical(k) + ":" + canonical(value[k], depth + 1)).join(",") + "}";
}
const encoder = new TextEncoder();
const hex = (b) => Array.from(new Uint8Array(b), x => x.toString(16).padStart(2, "0")).join("");
const sha256 = async (text) => hex(await crypto.subtle.digest("SHA-256", encoder.encode(text)));
async function signedFields(env) {
    const { signature: _s, payload, ...rest } = env;
    const key = (d) => d.client_id + "\u0000" + d.operation_id;
    const deps = env.declared_dependencies.map(d => ({ client_id: d.client_id, operation_id: d.operation_id }))
        .sort((a, b) => key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0);
    return canonical({ ...rest, declared_dependencies: deps, payload_hash: await sha256(canonical(payload)) });
}
export const operationDigest = async (env) => sha256("rejoinguard/v1/digest\u0000" + await signedFields(env));
export const signingBytes = async (env) => encoder.encode("rejoinguard/v1/signature\u0000" + await signedFields(env));
export const genesisHash = (ids, epoch) => sha256("rejoinguard/v1/genesis\u0000" + canonical({
    tenant_id: ids.tenantId, application_id: ids.applicationId, client_id: ids.clientId, epoch
}));
/** WebKit on Linux fails about once in 120 times with an OperationError. A new attempt makes a new random key.
 *  Any other error, such as a browser without Ed25519, is reported at once. */
export async function generateKeyPair() {
    for (let left = 4;; left--) {
        try {
            // extractable = false: page scripts can use the private key but can never read it
            return await crypto.subtle.generateKey({ name: "Ed25519" }, false, ["sign", "verify"]);
        }
        catch (e) {
            if (left === 0 || e?.name !== "OperationError")
                throw e;
        }
    }
}
async function newKey() {
    const pair = await generateKeyPair();
    return { privateKey: pair.privateKey, publicKey: hex(await crypto.subtle.exportKey("raw", pair.publicKey)) };
}
export class OfflineClient {
    store;
    ids;
    nextKey;
    constructor(store, ids) {
        this.store = store;
        this.ids = ids;
    }
    static async open(store, ids) {
        if (!await store.load()) {
            await store.save(null, { epoch: 1, sequence: 0, lastHash: await genesisHash(ids, 1),
                keyId: "k1", ...await newKey() }, [], {});
        }
        return new OfflineClient(store, ids);
    }
    async state() {
        const s = await this.store.load();
        if (!s)
            throw new Error("the device's saved data is gone");
        return s;
    }
    async publicKey() { return (await this.state()).publicKey; }
    rows() { return this.store.rows(); }
    /** Signs one operation and saves it. If another tab saved first, it signs again. */
    async record(work) {
        for (let i = 0; i < 50; i++) {
            const before = await this.state();
            const next = await this.append(before, {
                action: work.action, resource_type: work.resourceType, resource_id: work.resourceId,
                payload: work.payload, declared_dependencies: work.dependsOn ?? [],
                supersedes_operation_id: null, client_precondition_version: work.preconditionVersion ?? null
            });
            if (await this.store.save(before, next.state, [next.row], {}))
                return next.env;
        }
        throw new Error("the device is too busy");
    }
    async append(s, fields) {
        const env = {
            protocol_version: "1", payload_schema_version: 1, tenant_id: this.ids.tenantId,
            application_id: this.ids.applicationId, client_id: this.ids.clientId,
            operation_id: crypto.randomUUID(), epoch: s.epoch, sequence: s.sequence + 1,
            previous_operation_hash: s.lastHash, key_id: s.keyId, signature: "", ...fields
        };
        env.signature = hex(await crypto.subtle.sign({ name: "Ed25519" }, s.privateKey, await signingBytes(env)));
        const row = { epoch: s.epoch, sequence: env.sequence, operationId: env.operation_id,
            body: canonical(env), status: "UNSENT" };
        // the server would refuse it, and the chain would be stuck
        if (Array.from(row.body).length > MAX_OPERATION)
            throw new Error("operation too large");
        return { env, row, state: { ...s, sequence: env.sequence, lastHash: await operationDigest(env) } };
    }
    async unsent() { return (await this.store.rows()).filter(r => r.status === "UNSENT"); }
    /** send() gets the exact saved texts and returns one result for each, in the same order. */
    async sync(send) {
        let size = 0;
        const rows = (await this.unsent()).slice(0, 100).filter(r => (size += r.body.length) <= MAX_BATCH);
        if (!rows.length)
            return [];
        const results = await send(rows.map(r => r.body));
        const marks = {};
        results.forEach((r, i) => { if (r.stored)
            marks[rows[i].operationId] = "SENT"; });
        await this.mark(marks);
        return results;
    }
    async mark(marks) {
        for (let i = 0; i < 50; i++) {
            const s = await this.state();
            if (await this.store.save(s, s, [], marks))
                return;
        }
        throw new Error("the device is too busy");
    }
    /** Makes a replacement key. Give the result to the administrator who opens the new epoch. */
    async prepareKey() { return (this.nextKey = await newKey()).publicKey; }
    /** Signs unfinished work again in the new chain. Returns { old operation ID: new ID }. */
    async startEpoch(epoch, replaceable, newKeyId) {
        const before = await this.state();
        let s = { ...before, epoch, sequence: 0, lastHash: await genesisHash(this.ids, epoch) };
        if (newKeyId) {
            if (!this.nextKey)
                throw new Error("call prepareKey() first");
            s = { ...s, keyId: newKeyId, ...this.nextKey };
        }
        const renamed = {}, marks = {}, rows = [];
        for (const old of await this.store.rows()) {
            const known = replaceable.includes(old.operationId);
            if (old.epoch >= epoch || old.status === "REPLACED" || (old.status !== "UNSENT" && !known))
                continue;
            const e = JSON.parse(old.body);
            const next = await this.append(s, {
                action: e.action, resource_type: e.resource_type, resource_id: e.resource_id, payload: e.payload,
                declared_dependencies: e.declared_dependencies.map(d => d.client_id !== e.client_id ? d :
                    { client_id: d.client_id, operation_id: renamed[d.operation_id] ?? d.operation_id }),
                supersedes_operation_id: known ? old.operationId : null,
                client_precondition_version: e.client_precondition_version
            });
            renamed[old.operationId] = next.env.operation_id;
            marks[old.operationId] = "REPLACED";
            rows.push(next.row);
            s = next.state;
        }
        if (!await this.store.save(before, s, rows, marks))
            throw new Error("new work was saved, try again");
        return renamed;
    }
}
/** baseUrl "" means the server that this page came from. */
export function httpSender(baseUrl, token) {
    if (baseUrl && !/^(https:\/\/|http:\/\/(localhost|127\.0\.0\.1)(:|\/|$))/.test(baseUrl))
        throw new Error("use https, so the login token cannot be read on the way");
    return async (bodies) => {
        const r = await fetch(`${baseUrl}/api/v1/operations/sync`, {
            method: "POST", body: JSON.stringify({ operations: bodies }),
            headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` }
        });
        if (!r.ok)
            throw new Error(`the server answered ${r.status}`);
        return (await r.json()).results;
    };
}
// ---- where the device keeps its data
const inOrder = (rows) => rows.sort((a, b) => a.epoch - b.epoch || a.sequence - b.sequence);
const same = (a, b) => a === null ? b === undefined : b !== undefined && a.epoch === b.epoch && a.sequence === b.sequence;
/** For tests. Everything is lost when the program ends. */
export class MemoryStore {
    current;
    all = new Map();
    async load() { return this.current; }
    async rows() { return inOrder([...this.all.values()].map(r => ({ ...r }))); }
    async save(before, state, rows, marks) {
        if (!same(before, this.current))
            return false;
        this.current = state;
        rows.forEach(r => this.all.set(r.operationId, { ...r }));
        for (const [id, status] of Object.entries(marks))
            this.all.get(id).status = status;
        return true;
    }
}
/** For browsers. Survives a closed tab or a restart. */
export class IndexedDbStore {
    db;
    constructor(name) {
        this.db = new Promise((ok, fail) => {
            const r = indexedDB.open(name, 1);
            r.onupgradeneeded = () => {
                r.result.createObjectStore("state");
                r.result.createObjectStore("queue", { keyPath: "operationId" });
            };
            r.onsuccess = () => ok(r.result);
            r.onerror = () => fail(r.error);
        });
    }
    async read(store, ask) {
        const db = await this.db;
        return new Promise((ok, fail) => {
            const r = ask(db.transaction(store).objectStore(store));
            r.onsuccess = () => ok(r.result);
            r.onerror = () => fail(r.error);
        });
    }
    load() { return this.read("state", s => s.get("one")); }
    async rows() { return inOrder(await this.read("queue", s => s.getAll())); }
    async save(before, state, rows, marks) {
        const db = await this.db;
        return new Promise((ok, fail) => {
            const tx = db.transaction(["state", "queue"], "readwrite", { durability: "strict" });
            const states = tx.objectStore("state"), queue = tx.objectStore("queue");
            let done = false;
            const now = states.get("one");
            now.onsuccess = () => {
                if (!same(before, now.result))
                    return;
                done = true;
                states.put(state, "one");
                rows.forEach(r => queue.add(r));
                for (const [id, status] of Object.entries(marks)) {
                    const old = queue.get(id);
                    old.onsuccess = () => { if (old.result)
                        queue.put({ ...old.result, status }); };
                }
            };
            tx.oncomplete = () => ok(done);
            tx.onerror = tx.onabort = () => fail(tx.error);
        });
    }
}
