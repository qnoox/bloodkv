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
  /** Resolves when everything so far is kept, and throws if that does not work. */
  sync(): Promise<void>;
  /** Everything there is, to put wherever you like. */
  save(): Uint8Array;
  /** Adds what `save` gave. */
  load(bytes: Uint8Array): BloodKV;
  /** Gives the memory back. Resolves when everything is kept and somebody else may open it. */
  close(): Promise<void>;
}

/** Where the WebAssembly comes from: an address, bytes, or a module, which is what bundlers for the edge give you. */
export type Source = string | URL | BufferSource | WebAssembly.Module;

/** A part of a file. Without the offset and the bytes: the file is gone. */
export type Piece = [file: string, offset: number, bytes: Uint8Array] | [file: string];

/** Keeps the files of a database somewhere. */
export interface Keeper {
  /** All the pieces, those of one file in order. */
  read(): Iterable<Piece> | Promise<Iterable<Piece>>;
  /**
   * Puts each piece under its file and offset, in place of what is there. With `all`, whatever is not among them goes.
   * All of it happens or nothing.
   */
  write(pieces: Piece[], all: boolean): void | Promise<void>;
  close?(): void | Promise<void>;
}

export interface Options {
  /** Keep it in this browser under this name, in IndexedDB. Without one it is in memory only. */
  name?: string;
  /** How much of the past to keep, for HISTORY, ASOF and REVERT. On with a name; `true` is 24 hours and 16 MB. */
  history?: boolean | { hours?: number; bytes?: number };
  /** Something else that keeps the files. */
  keeper?: Keeper;
  /** Called when something could not be kept. It is tried again with the next change. */
  onerror?: (e: unknown) => void;
  /** The WebAssembly, if it is not next to this file. */
  module?: Source;
}

/** Opens a database. */
export function open(options?: Options | Source): Promise<BloodKV>;

/** Commands as the bytes a Redis client would send. */
export function write(commands: readonly (readonly Word[])[]): Uint8Array;

/** Answers a function that reads the replies in `d` one after another. */
export function reader(d: Uint8Array, text?: true): () => Reply;
export function reader(d: Uint8Array, text: false): () => Reply<Uint8Array>;
