# Backups

BloodKV copies itself to another place all the time: to S3 or anything that speaks its language, or to a folder on another disk. One setting switches it on.

```sh
export AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... AWS_REGION=eu-central-1
bloodkv --backup s3://my-bucket/kv
```

```sh
bloodkv --backup /mnt/other-disk/kv         # the folder has to be there
```

And when the machine is gone:

```sh
bloodkv restore s3://my-bucket/kv ./bloodkv-data
bloodkv
```

It is not only the last state that comes back, but any moment since the first copy, to the split second:

```
$ bloodkv backup --list s3://my-bucket/kv
s3://my-bucket/kv can bring back
  any moment from 2026-01-02T08:11:40.120387Z to 2026-01-31T12:00:07.551029Z
1204 files, 3.11G

$ bloodkv restore s3://my-bucket/kv ./as-it-was --at 2026-01-31T09:41:00Z
```

A time is written as everywhere: `-5m`, `-2h`, `-1d`, `2026-01-31T12:00:00Z`, or seconds or milliseconds since 1970.

## What can be lost

**Everything up to `backup-interval` seconds before the crash is there**, plus the time it takes to send what is new. The default is 60, and 1 is possible. If only the server dies and the disk is still there, nothing is lost: start it again, and the copies go on where they were.

A server that is stopped in an orderly way copies the rest before it goes, for up to `shutdown-timeout` seconds. `SHUTDOWN NOW` does not wait for that.

## What it does while the server works

The log grows at its end, and what is in it never changes. So each piece is sent once, by a thread of its own that reads the files. Nobody who writes or reads has to wait for it. Now and then a whole snapshot goes along, so that a restore does not have to read everything since the beginning. The history that is there when you switch it on goes along as well, unless it is more than 1 GB.

**When the destination cannot be reached**, the server goes on as if nothing had happened. It says so once, tries again after 1, 2, 4 seconds and so on up to 5 minutes, and says when it works again. Meanwhile it keeps the files that have not been copied, even if `history-hours` is over, up to 4 GB or four times the size of the last snapshot, whichever is more. After that, or if files get lost otherwise, copies go on with a new snapshot, and the time in between is missing. `restore` then names the last moment before and the first one after, and leaves it to you which one you want.

`INFO backup` tells how it stands, and `/metrics` has the same as `bloodkv_backup_...`:

| | |
|---|---|
| `backup_status` | `ok`, `copying`, `failing`, or `waiting for a snapshot` |
| `backup_lag_seconds` | How old the newest change is that is not in the backup yet, or 0. **This is what to watch**: something is wrong if it is much more than `backup-interval` |
| `backup_failing` | 1 while it does not work |
| `backup_last_error` | Why it did not, the last time |
| `backup_covers_until` | Everything before this moment is there. Unix seconds |
| `backup_last_file`, `backup_last_file_time` | What was copied last, and when |
| `backup_files_copied`, `backup_bytes_copied`, `backup_failures`, `backup_snapshot_bytes_left` | Since the start of the server |

## Settings

| Setting | Default | |
|---|---|---|
| `backup` | none | `s3://bucket/path`, or a folder. The server refuses to start if it makes no sense. If it only cannot be reached, it starts |
| `backup-interval` | `60` | Copy what is new after so many seconds |
| `backup-keep` | `0` | Delete what is older than so many days. 0 keeps everything |
| `s3-endpoint` | Amazon | For everybody else: `https://s3.example.com`. Only with `http://` in front it is not encrypted |
| `s3-region` | `us-east-1` | If it is wrong and the other side says what is right, that is taken |
| `s3-access-key-id`, `s3-secret-access-key`, `s3-session-token` | none | Can be changed while the server runs, and it tries again at once. `CONFIG GET` does not show them |
| `s3-path-style` | `auto` | `yes` for `endpoint/bucket/file`, `no` for `bucket.endpoint/file`. By itself it is the first with an endpoint of your own, and the second with Amazon |
| `s3-ca-cert-file` | the system's | Who signs the certificate of the endpoint, if it is not a public authority |

What the settings leave open is taken from `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_REGION` or `AWS_DEFAULT_REGION`, and `AWS_ENDPOINT_URL_S3` or `AWS_ENDPOINT_URL`. Do not write keys on the command line: everybody on the machine can read them there, in the list of programs.

```sh
bloodkv --backup s3://kv --s3-endpoint https://<account>.r2.cloudflarestorage.com --s3-region auto     # Cloudflare R2
bloodkv --backup s3://kv --s3-endpoint https://s3.eu-central-003.backblazeb2.com --s3-region eu-central-003   # Backblaze B2
bloodkv --backup s3://kv --s3-endpoint http://localhost:9000                                            # MinIO
```

HTTPS uses the system's OpenSSL, as [encrypted connections](tls.md) do, and checks the certificate and the name in it. The [static build](install.md) has no OpenSSL, so it copies to folders and to `http://` only. Keys that come from the role of an EC2 machine or a container are not fetched, and there is no way through an HTTP proxy.

The keys need these rights: list the bucket, read, write and delete files. Without the right to delete, everything works, but more small files stay, and `backup-keep` cannot do anything. That is a good choice if a break-in must not cost you the backup: let a rule in the bucket delete old files instead, but not younger ones than you want to be able to go back to. Mind that a file may be needed for longer than its age says: to bring back a moment it takes the last snapshot before it, and all of the log from there on. Two days more are enough.

```json
{ "Version": "2012-10-17", "Statement": [
  { "Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::my-bucket" },
  { "Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], "Resource": "arn:aws:s3:::my-bucket/kv/*" } ] }
```

## Old copies

`backup-keep 30` lets you go back to any moment of the last 30 days, and deletes what none of them needs. Files that BloodKV has not made are never touched, wherever they are.

## Bringing it back

`bloodkv restore DESTINATION DIR` wants a folder that is new or empty, and overwrites nothing. It checks every file, reads all of the data once, as a server would, and only then puts the folder together. The files in the backup have checksums. If one is damaged or missing, `restore` names it and looks for a way around it, as from an older snapshot along the log. If there is none, it says up to when the backup is good, and `--at` brings that back.

For a single key, restore into a folder next to the real one, and look at it with a second server:

```sh
bloodkv restore s3://my-bucket/kv /tmp/then --at -3d
bloodkv --dir /tmp/then --port 6380
bloodkv cli -p 6380 hgetall user:7
```

**Try it before you need it.** `bloodkv restore` into an empty folder once a month, as a job that somebody hears of when it fails, is worth more than any promise made here.

## Without the setting

`bloodkv backup` does the same from outside, next to a server or without one:

```sh
bloodkv backup s3://my-bucket/kv --dir ./bloodkv-data            # goes on until you stop it
bloodkv backup s3://my-bucket/kv --dir ./bloodkv-data --once     # copies what is new, for cron
bloodkv backup --config bloodkv.conf --once                      # takes all of it from the config file
```

`--interval`, `--keep` and the settings that begin with `s3-` work as above; `restore` and `backup --list` take them, too. With `--once` the exit code says whether everything is there. The server knows nothing of this, so with `--once` do it more often than `history-hours` says, or there will be gaps.

## Good to know

- **The service of the packages** may write to nothing but its own folder. For a backup to another folder, allow it with `systemctl edit bloodkv`: `[Service]`, and below it `ReadWritePaths=/mnt/other-disk/kv`. That folder has to belong to the user `bloodkv`. The keys for S3 fit into the same place, as `Environment=AWS_ACCESS_KEY_ID=...`, or into `/etc/bloodkv/bloodkv.conf`, which others cannot read.
- **It is as open as the data.** The copies are the server's files as they are. With [encrypted files](encryption.md) nobody can read them without the main key, which `restore` takes with `--encryption-key-file`, and which must not lie in the same bucket. Without, they are not encrypted where they lie. Buckets can do that by themselves, and should not be public. In a folder, only the user that runs the server can read them.
- **When you switch encryption on**, what has been copied before stays readable until `backup-keep` deletes it. `restore` says so when something it brings back is from that time.
- **Several servers** may use the same bucket, but give each a path of its own. If a data folder is copied and both servers write to the same place, nothing breaks, but `restore` takes whichever wrote last.
- **A replica** can make the backup as well as the primary, and has more time for it. The setting stays with the server, so after a takeover the replica goes on.
- **With `appendonly no`** there is no log, so only whole snapshots are copied, whenever one is made (`save 3600 1`), and only these moments can be brought back.
- **After `bloodkv rewind`**, or when the server begins with an empty folder, the old copies stay, and all of their moments can still be had.
- **What it looks like there:** a folder for each history, named after when it began, and in it `log-...` and `snap-...` with the first and the last change they hold and their times. Together, the files of a snapshot and the log after it are a data folder. If they are encrypted, `keys-...` belongs to them, and without it nothing there can be read, so there are two of the same.
