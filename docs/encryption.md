# Encrypted files

Whoever gets hold of the disk, of a copy of it, or of a backup can then read nothing in there, and cannot change anything unnoticed.

```sh
openssl rand -hex 32 > /etc/bloodkv/main.key       # the main key: keep a copy of it somewhere else
chmod 600 /etc/bloodkv/main.key && chown bloodkv /etc/bloodkv/main.key
bloodkv --encryption-key-file /etc/bloodkv/main.key
```

That is all there is to it, for new data as well as for a folder full of old data. **Without the main key nobody can read the files again, you included.** Keep a copy where neither the server nor its backups are.

Everything the server writes about the data is encrypted: the log, snapshots, [history](time-travel.md), what a replica gets from its primary, and therefore [backups](backup.md), too. It is AES-256-GCM from the OpenSSL of the system (1.1.1, 3 or 4), which is only loaded when you ask for it. The [static build](install.md) cannot load it, refuses the setting and says so.

## Where the main key comes from

| | |
|---|---|
| `encryption-key-file` | A file with the key in it: 64 hexadecimal digits, 44 characters of base64, or the 32 bytes themselves. If others than the owner and the group can get at it, the server does not take it |
| `encryption-key-command` | A command that prints the key, in the same ways. It runs once at the start, with `/bin/sh`, and has 30 seconds. So any vault will do: `vault kv get -field=key secret/bloodkv`, `aws secretsmanager get-secret-value ...`, `gpg -d main.key.gpg` |
| `BLOODKV_ENCRYPTION_KEY` | The same in the environment, if neither of the two is set |

**On Windows**, OpenSSL is [two files](install.md#windows), and the command runs with `cmd.exe`. Who else can read the file with the key is not looked at there, so see to it yourself: `icacls main.key /inheritance:r /grant:r "${env:USERNAME}:R"` in PowerShell leaves it to you alone.

There is no setting for the key itself, because the command line and the config file are read by too many. The server never writes the key anywhere, and does not show it: not in `CONFIG GET`, the slow log, `MONITOR`, `INFO` or an error. The command of `encryption-key-command` is hidden as well, as there may be a password in it. For that reason, too, it can only be set at the start.

| `encryption` | |
|---|---|
| `auto`, the default | New files are encrypted if there is a main key |
| `yes` | The same, and without a main key the server does not start |
| `no` | New files are in the clear. The main key is still needed as long as there are encrypted ones |

## Old data, and how to see when it is done

A server that finds files in the clear at the start encrypts everything that is there now with its first snapshot, right away. **History is not written anew:** it stays in the clear until `history-hours` is over. So do files that BloodKV has put aside and never touches again: `aside-...` and the folder `aside`, from when a server became a replica. Delete those yourself.

```
$ bloodkv cli info encryption
encryption_enabled:1
encryption_complete:0
encryption_clear_files:7
encryption_clear_bytes:104857600
encryption_encrypted_files:2
...
```

**`encryption_complete:1` means that nothing in the folder is in the clear any more**, history and what was put aside included. The server prints a line then. From that moment on it refuses files in the clear, so nobody can slip it one. If you do not want to wait and can do without the past:

```sh
bloodkv cli config set history-hours 0
bloodkv cli bgrewriteaof
```

What was deleted may still be somewhere on the disk, as with every deleted file. Backups from before stay as they are, until `backup-keep` deletes them.

`CONFIG SET encryption no` goes the other way: a snapshot in the clear, and the main key is needed until `encryption_complete` says 1. Then the file `keys` is gone, too.

## Another main key

```sh
openssl rand -hex 32 > /etc/bloodkv/new.key         # a new file, the old one stays for now
bloodkv cli config set encryption-key-file /etc/bloodkv/new.key
bloodkv cli rekey
bloodkv cli config rewrite                          # if there is a config file
```

After the first command both keys open the files, and the server starts with either. Once `REKEY` has said `OK`, only the new one does, and the old one can go. No file is written anew, so this takes milliseconds however much data there is, and if the server dies in between nothing is lost.

- **With `encryption-key-command`**, or if you exchange what is in the file: `REKEY` alone fetches the key again and takes it over. Then keep the old one until the `OK`, because until then a start may still need it.
- **With the environment**, put the new key into a file, do as above, then change the environment for the next start and delete the file.
- **If the old key has become known**, change it, and do away with what it could open: `BGREWRITEAOF` writes all data with new keys, and history goes as described above. A copy of the disk from before is lost to whoever has it and the old key. No program can change that.
- **Backups:** copies that are still being added to get the change with the next pass, a minute later at most. What was copied before the encryption was off for a while, or by another server, keeps the main key it had.

## Replicas and backups

Each server has keys of its own. A replica may be encrypted while its primary is not, and the other way round, or both have different main keys. On the way between them the data is in the clear unless you use [TLS](tls.md).

Backups are the same files, so whoever reads the bucket learns nothing. The wrapped keys go along. `bloodkv restore`, `check`, `rewind` and `export` take the main key from the same settings, `--encryption-key-file` and `--encryption-key-command`, from `--config`, or from the environment:

```sh
bloodkv restore s3://my-bucket/kv ./bloodkv-data --encryption-key-file main.key
```

`restore` tries the main key before it fetches the data. `backup --list` and `backup` itself work without one.

**`bloodkv export` writes an `.rdb` file, and that is in the clear**, because Redis and Valkey have to be able to read it.

**Temporary files of [SQL](sql.md#more-than-fits-into-the-memory)** are encrypted on every server, also without these settings, with a key that is new for every question and only in the memory.

## What it does not protect from

- **Somebody who is on the machine while the server runs**, as its user or as root. They can read its memory, ask the same vault, or just ask the server.
- **Being seen from outside.** The number of files, their names, sizes and times, and how much changed when, are there for everybody to see. So are the numbers of the changes and the time of each frame.
- **Going back in time.** Whoever can write to the disk can replace the whole folder with an older copy of it, or cut the end off the newest log. The first looks like what it is, an older state; the second like a power cut, and the server says that a write was cut short, unless the cut is exactly between two writes. A [replica](replication.md) or a backup would know better.
- **Being replaced as a whole.** A folder in the clear, without the file `keys`, is old data to be encrypted for a server with a key. It says at the start how many files are in the clear: if you did not expect any, stop it and look.
- **Being deleted.** That needs no key.
- **What is not data:** the config file, the file with the users (`aclfile`, where passwords are hashes), the server's messages, exports.
- **A lost main key.** The file `keys` is needed as well. There is a second one next to it, `keys-copy`, and every backup has it.

Everything else is noticed: a flipped bit, a frame that is missing, repeated, in another place or from another file or server. The server then does not start and names the file, and so does `bloodkv check`. Only when a whole file or the beginning of a log is gone, it starts with what is left and says what is missing, as it does [without encryption](internals.md#on-the-disk): the log may have been off at the time.

## What it costs

Little, as processors have instructions for AES. Measured with `redis-benchmark`, 64 connections, two threads for the server, on a machine with four shared cores on which other things were running too. For that reason the table shows the processor time that one `SET` takes, which varies less than the commands per second:

| Processor time for one `SET` | In the clear | Encrypted |
|---|---|---|
| 100 bytes, one at a time | 3.9 µs | 4.1 µs |
| 100 bytes, 32 at a time | 1.3 µs | 1.4 µs |
| 1000 bytes, 32 at a time | 3.8 µs | 4.3 µs |
| 100 bytes, 32 at a time, `appendfsync always` | 1.6 µs | 1.8 µs |

In commands per second, 100,000 to 550,000 depending on the row, the difference was smaller than that between one run and the next. Reading costs nothing more, as the data in memory is as it always was.

| 1 GB in a million keys | In the clear | Encrypted |
|---|---|---|
| Start, from a snapshot | 1.5 s | 2.0 s |
| Start after a crash, from a snapshot and a log | 3.0 s | 4.2 s |
| Writing a snapshot, processor time | 1.1 s | 1.3 s |

These are medians of five runs for the first table and six for the starts; a snapshot was written once. The files get 48 bytes longer for each frame, and one frame holds everything that was written in one go. Without a main key the server is as fast as the version before this one, which was measured along with it.

## How it is done

The main key encrypts only one thing: the *folder key*, in the file `keys`. That one encrypts the *data keys*, in the same file, and these encrypt the data. So changing the main key means writing that small file anew. All of these keys are 32 random bytes from the system.

Every write to the log is a frame, and so is every piece of a snapshot. An encrypted one begins with 64 bytes in the clear:

| Bytes | |
|---|---|
| 0 to 3 | `BKE1` in a log, `BKT1` in a snapshot |
| 4 to 7 | CRC-32C of everything after it. It finds bad disks without any key |
| 8 to 15 | How many bytes come after the 32nd |
| 16 to 31 | The number of the frame, and its time in microseconds |
| 32 to 39 | Which data key |
| 40 to 47 | How many frames this data key has encrypted, with this one |
| 48 to 63 | The last 16 bytes of the frame before this one |

Then comes the data, encrypted, and the 16 bytes of the authentication tag. All of the head except for the checksum is authenticated along with the data. The nonce is four zero bytes and the count. As each frame names the end of the one before, in the log across files as well, none can be left out, moved or repeated. Numbers are little-endian.

**No nonce comes twice**, which GCM depends on: a data key belongs to one run of one process, which only counts upwards, and a new start makes a new key before the first write. A data key encrypts at most 2^32 frames and 2^38 bytes (256 GB); then the next one begins by itself. That is well within the limits of NIST SP 800-38D, which allows 2^32 uses of a key with *random* nonces, where a repetition is a matter of luck, and frames of up to 2^36 - 32 bytes. With 2^38 bytes, which are 2^34 blocks, the chance to tell the output of AES from chance is below 2^-60 (the square of the number of blocks, divided by 2^129). The main key and the folder key do use random nonces, but only once for each change of the file.

The file `keys` is `BKK1`, a CRC-32C, the length, the number of main keys, and a random number that names the family of keys, 32 bytes together. For each main key follow its number, its time, a nonce, and the folder key encrypted with it, 76 bytes; what is authenticated is `BKK1`, number and time. Then a nonce and the list of the data keys, encrypted with the folder key, with all that comes before as authenticated data. A test reads the files with nothing but this description and another program's AES.
