/** What goes into a command. Numbers are sent as text, as every Redis client does. */
export type Word = string | number | bigint | Uint8Array;

/** What comes back. Strings are `Uint8Array`s where the bytes were asked for. */
export type Reply<S = string> = S | number | bigint | boolean | null | BloodError | Reply<S>[] | Set<Reply<S>> | Map<Reply<S>, Reply<S>>;

/** What the database objects to: `WRONGTYPE Operation against ...` */
export class BloodError extends Error {}

export interface BloodKV {
  /** Runs one command: `db("SET", "hello", "world", "EX", 60)`. Throws a `BloodError` when the database objects. */
  <T = any>(...command: [string, ...Word[]]): T;
  /** The same, but strings come back as the bytes they are. */
  bytes<T = any>(...command: [string, ...Word[]]): T;
  /** Several commands in one go. Errors come back in their place. */
  all(commands: readonly (readonly Word[])[]): Reply[];
  /** All of them as one transaction. Throws when it did not happen. */
  atomic(commands: readonly (readonly Word[])[]): Reply[];
  /** Bytes of the Redis protocol in, bytes of the Redis protocol out. */
  raw(request: string | Uint8Array): Uint8Array;
  /** Everything there is, to keep in a file, IndexedDB, or wherever you like. */
  save(): Uint8Array;
  /** Adds what `save` gave. */
  load(bytes: Uint8Array): BloodKV;
  /** Gives the memory back. */
  close(): void;
}

/**
 * Opens an empty database in memory. `source` is where the WebAssembly module comes from if it is not next to
 * this file: an address, bytes, or a `WebAssembly.Module`, which is what bundlers for the edge give you.
 */
export function open(source?: string | URL | BufferSource | WebAssembly.Module): Promise<BloodKV>;

/** Commands as the bytes a Redis client would send. */
export function write(commands: readonly (readonly Word[])[]): Uint8Array;

/** Answers a function that reads the replies in `d` one after another. */
export function reader(d: Uint8Array, text?: true): () => Reply;
export function reader(d: Uint8Array, text: false): () => Reply<Uint8Array>;
