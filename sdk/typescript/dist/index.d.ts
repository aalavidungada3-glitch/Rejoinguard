/** Signs operations and keeps them on the device until they are synced. No dependencies. */
export type Json = null | boolean | number | string | Json[] | {
    [key: string]: Json;
};
export interface Dep {
    client_id: string;
    operation_id: string;
}
export interface Envelope {
    protocol_version: "1";
    payload_schema_version: number;
    tenant_id: string;
    application_id: string;
    client_id: string;
    operation_id: string;
    epoch: number;
    sequence: number;
    action: string;
    resource_type: string;
    resource_id: string;
    payload: {
        [key: string]: Json;
    };
    previous_operation_hash: string;
    key_id: string;
    declared_dependencies: Dep[];
    supersedes_operation_id: string | null;
    client_precondition_version: number | null;
    signature: string;
}
export interface Ids {
    tenantId: string;
    applicationId: string;
    clientId: string;
}
export interface State {
    epoch: number;
    sequence: number;
    lastHash: string;
    keyId: string;
    privateKey: CryptoKey;
    publicKey: string;
}
export interface Row {
    epoch: number;
    sequence: number;
    operationId: string;
    body: string;
    status: string;
}
export interface SyncResult {
    operation_id: string | null;
    operation_uid: string | null;
    stored: boolean;
    status: string;
    reason: string | null;
}
export interface Store {
    load(): Promise<State | undefined>;
    /** Saves everything together, but only if the saved epoch and sequence are still `before`. */
    save(before: {
        epoch: number;
        sequence: number;
    } | null, state: State, rows: Row[], marks: Record<string, string>): Promise<boolean>;
    rows(): Promise<Row[]>;
}
export declare const MAX_DEPTH = 32, MAX_OPERATION = 20000, MAX_BATCH = 300000;
export declare function canonical(value: Json, depth?: number): string;
export declare const operationDigest: (env: Envelope) => Promise<string>;
export declare const signingBytes: (env: Envelope) => Promise<Uint8Array<ArrayBuffer>>;
export declare const genesisHash: (ids: Ids, epoch: number) => Promise<string>;
/** WebKit on Linux fails about once in 120 times with an OperationError. A new attempt makes a new random key.
 *  Any other error, such as a browser without Ed25519, is reported at once. */
export declare function generateKeyPair(): Promise<CryptoKeyPair>;
export interface Work {
    action: string;
    resourceType: string;
    resourceId: string;
    payload: {
        [key: string]: Json;
    };
    dependsOn?: Dep[];
    preconditionVersion?: number;
}
export declare class OfflineClient {
    private store;
    private ids;
    private nextKey?;
    private constructor();
    static open(store: Store, ids: Ids): Promise<OfflineClient>;
    private state;
    publicKey(): Promise<string>;
    rows(): Promise<Row[]>;
    /** Signs one operation and saves it. If another tab saved first, it signs again. */
    record(work: Work): Promise<Envelope>;
    private append;
    unsent(): Promise<Row[]>;
    /** send() gets the exact saved texts and returns one result for each, in the same order. */
    sync(send: (bodies: string[]) => Promise<SyncResult[]>): Promise<SyncResult[]>;
    private mark;
    /** Makes a replacement key. Give the result to the administrator who opens the new epoch. */
    prepareKey(): Promise<string>;
    /** Signs unfinished work again in the new chain. Returns { old operation ID: new ID }. */
    startEpoch(epoch: number, replaceable: string[], newKeyId?: string): Promise<Record<string, string>>;
}
/** baseUrl "" means the server that this page came from. */
export declare function httpSender(baseUrl: string, token: string): (bodies: string[]) => Promise<SyncResult[]>;
/** For tests. Everything is lost when the program ends. */
export declare class MemoryStore implements Store {
    private current?;
    private all;
    load(): Promise<State | undefined>;
    rows(): Promise<Row[]>;
    save(before: {
        epoch: number;
        sequence: number;
    } | null, state: State, rows: Row[], marks: Record<string, string>): Promise<boolean>;
}
/** For browsers. Survives a closed tab or a restart. */
export declare class IndexedDbStore implements Store {
    private db;
    constructor(name: string);
    private read;
    load(): Promise<State | undefined>;
    rows(): Promise<Row[]>;
    save(before: {
        epoch: number;
        sequence: number;
    } | null, state: State, rows: Row[], marks: Record<string, string>): Promise<boolean>;
}
