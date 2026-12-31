# BloodKV for analytics: product requirements

Status: a plan. Nothing in here is promised until it has a ✓. [PRD.md](PRD.md) is the plan the key-value store was built from.

## 1. The one-line pitch

**One small binary for both halves of the work: keys while the application runs, SQL when somebody asks what happened.** Open a spreadsheet, a Parquet file, a bucket or the live data, put a question in SQL, and get an answer, a chart or a new file. Nothing to install next to it.

## 2. Problem

1. **Two tools for one question.** What is in the cache now, and what was sold last month, live in different programs. To put them together, somebody writes an export job.
2. **Analytics tools forget.** A table in DuckDB is what it is now. Nobody can ask it what it said yesterday.
3. **A server cannot be asked.** Redis has no `GROUP BY`. People scan millions of keys through the network to count them.
4. **Good tools for files are programs for one desk.** They cannot be reached from a browser, a script on another machine or an agent.

## 3. Who it is for

| User | Job to be done | What they get |
|---|---|---|
| Developer | "How many sessions have more than ten items in the cart?" | `SELECT` over live keys, without copying anything |
| Analyst | "Join this Excel sheet with that bucket" | Files, folders and `s3://` as tables, results as CSV, Excel or Parquet |
| Operator | "What did this look like before the deploy?" | `SELECT ... AS OF`, on tables as on keys |
| Small team | "A dashboard, without a stack" | A workbench in the browser, from the same port |
| AI agent author | "Let it answer from our data, and not break it" | SQL through MCP: read-only, with limits on time, rows and memory |

## 4. Principles

Those of [PRD.md](PRD.md#4-principles) hold, above all: no dependencies outside of the Blood toolchain, sealed powers for each package, and only claims that a script in the repository measures. In addition:

1. **DuckDB decides what is right.** Where SQL can be read in two ways, we do what DuckDB does. The tests ask it.
2. **Files stay where they are.** They are read in place, never copied or changed, unless somebody says `COPY`.
3. **What a client may read is never decided by the client.** A server opens files only below the folder its owner names, and buckets only if allowed. By default neither.
4. **Right, then fast.** A wrong sum is worse than a slow one.

## 5. Where we stand

What BloodKV has, and DuckDB or DuckLocal do not: a server with users and rights, replicas and takeover, history of every key, encryption, backups that make themselves, transactions and scripts for thousands of clients, change events, streams, queues, vectors, one port for Redis clients, HTTP, a dashboard and agents.

What they have, and where BloodKV is with it. A ✓ below marks what is done:

| | DuckDB 2.0 | DuckLocal 0.9 | BloodKV today | Plan |
|---|---|---|---|---|
| SQL | complete | DuckDB's | the parts in 6.2 ✓, checked against 1,647 of its own test files | phases 1, 2 and 4 |
| Tables with columns, compressed | yes | DuckDB's | in memory, in `.duckdb` files, and as keys ✓ | phase 2 |
| CSV, TSV, JSON, NDJSON, Parquet | read, write | read; writes CSV, Parquet | read, write ✓ | phase 1 |
| Excel `.xlsx` | read, write | read | read, write ✓ | phase 1 |
| `.xls`, `.ods` | no | read | read, write ✓ | phase 1, reading and writing |
| `.duckdb` files | its own | open, attach | open, attach, write new ones ✓; change them where they are: open | phase 1 |
| Folders and patterns | yes | yes | yes ✓ | phase 1 |
| `s3://`, `https://` | read, write | browse, read | read, write to `s3://` ✓ | phase 1 |
| More data than memory | yes | DuckDB's | history and backups only | phase 4 |
| Query plans, all cores for one query | yes | shows plans | plans ✓, several cores for some steps | phase 4 |
| SQL editor, results grid, charts, notebooks, dashboards | through an extension | yes | yes ✓ | phase 3 |
| Lakehouse formats, maps, other databases | extensions | through DuckDB | none | not planned, see 9 |

## 6. Requirements

Priority: **P0** must ship, **P1** should ship, **P2** later.

### 6.1 Files (phase 1)

| | Read | Write |
|---|---|---|
| `.csv`, `.tsv`, also `.txt` | P0 ✓. Delimiter, quotes, header and types are found out. Each can be given | P0 ✓ |
| `.parquet` | P0 ✓. All codecs, encodings and nested types in common use. Only the columns and row groups that a query needs | P0 ✓. Snappy or zstd, dictionaries, statistics |
| `.json`, `.ndjson`, `.jsonl` | P0 ✓. An array of documents, or one record per line. Types are found out, and documents become columns | P0 ✓. Both |
| `.xlsx`, `.ods` | P0 ✓. One table per sheet. Dates are dates, formulas their last value | P0 ✓. Several sheets in one file |
| `.xls` | P0 ✓. Excel 97 to 2003 | P1 ✓ |
| `.duckdb` | P0 ✓. Opens as the database, or is attached beside it. Files of DuckDB 1.0 to 2.0 | P0 ✓. In the oldest format that is still common, so every DuckDB since 1.0 can open it |
| `.gz`, `.zst` around text | P1 ✓ | P1 ✓ |
| `.db`, SQLite | P2 | P2 |

- P0 ✓ **A folder** is every data file inside, and a pattern like `data/*.csv` or `logs/**/*.parquet` is what fits. `filename = true` tells where a row is from, `union_by_name = true` puts together files that differ, and `year=2026/month=01/` become columns.
- P0 ✓ **`s3://`** and everything that speaks its protocol. Reads only the parts of a file that are needed. Keys come from the same places as for [backups](backup.md).
- P1 ✓ `https://` files. In parts where the other side can do that. A server only asks the hosts that its owner names.
- P0 ✓ Broken and hostile files end in an error with the place in the file, never in a crash, and never in endless memory. A zip bomb is one.

### 6.2 SQL (phases 1 and 2)

- P0 ✓ `SELECT` with expressions, `WHERE`, `GROUP BY`, `HAVING`, `ORDER BY`, `LIMIT`, `DISTINCT`, all joins, set operations, subqueries, `WITH`, window functions, `CASE`, casts, and the functions for text, numbers, dates, lists and JSON that people use.
- P0 ✓ `FROM 'file.parquet'` and `FROM` first, as in DuckDB. `COPY ... TO`, `DESCRIBE`, `SUMMARIZE`, `EXPLAIN`.
- P0 ✓ `CREATE TABLE`, `INSERT`, `UPDATE`, `DELETE`, `ATTACH`, `DETACH`, transactions.
- P1 ✓ The friendly parts: `GROUP BY ALL`, `ORDER BY ALL`, `EXCLUDE`, `REPLACE`, `COLUMNS()`, `UNION BY NAME`, aliases that can be used right away, `PIVOT`, `ASOF JOIN`, `QUALIFY`, `FILTER`, list comprehensions.
- P1 ✓ Nested types: lists, structs, maps.
- P0 ✓ Limits for each query: time, memory, rows. A query can be stopped, and one that runs does not keep commands waiting.

### 6.3 Live data as tables (phase 1). Only here

- P0 ✓ `FROM keys('user:*')`: name, type, size and expiry. `FROM hashes('user:*')`: one row per hash, one column per field. The same for `json()`, `zset()`, `stream()`, `series()`, `list()` and `set()`.
- P0 ✓ A query sees one moment of the data, and reading it stops nobody.
- P0 ✓ `AS OF '-1h'` asks for how it was, for as long as the history goes back.
- P1 ✓ `COPY 'users.csv' TO hashes('user:{id}')`: a file becomes keys, and the other way round.
- P0 ✓ The rights of the user hold: keys they may not read are not in the answer.

### 6.4 Tables are keys (phase 2) ✓. Only here

A table is a value like a list or a hash, under a key, stored in columns and compressed. So everything that keys can do, tables can do without anything new to learn: `EXPIRE sales 86400`, `ASOF -1d SQL ...`, `HISTORY`, `REVERT`, rights by name, change events, replicas, encryption, backups.

- P0 ✓ Rows go in one by one through `SQL INSERT` or thousands at once, and are in the log like every other change.
- P1 `CREATE MATERIALIZED VIEW` that is kept up to date while rows come in, as the rules of [time series](time-series.md) are.

### 6.5 Ways to ask (phase 1)

- P0 ✓ `bloodkv sql` in the terminal: `bloodkv sql "FROM 'sales.xlsx' LIMIT 5"`, `bloodkv sql my.duckdb`, or a prompt that remembers. Output as a table, CSV, JSON, Markdown, or to a file.
- P0 ✓ `SQL query [value ...]` for every Redis client, `POST /sql` for everything else. Values travel apart from the query, so nothing can be smuggled in.
- P1 ✓ A tool for agents through MCP. Read-only, unless the owner allows more.
- P1 The embedded library and the browser: `db.sql(...)`. In the browser, files are dropped onto the page and never leave it.

### 6.6 The workbench (phase 3)

What [DuckLocal](https://ducklocal.app) does well on one desk, in the dashboard that every BloodKV already has at `/`. Nothing to install, and a team can use the same one.

| | What it does | |
|---|---|---|
| Open | Drop files or folders onto the page, name a path, a pattern or a bucket, attach a database. Each becomes a table with the name of its file | P0 ✓ |
| Tree | Files, tables, keys, buckets, columns with their types, a search over all of it. A click makes a `SELECT` | P0 ✓ |
| Editor | Tabs that are still there tomorrow, completion that knows the tables, run one statement, the selection or all, stop, format, a preview while typing | P0 ✓ |
| Results | A grid for any number of rows: sorted and filtered by the engine, not only what is loaded. Copy as CSV, Markdown, `INSERT` or a list for `IN`. Sum and average of what is selected. Earlier results can be pinned | P0 ✓ |
| Export | Any result as any format that can be written, to a download or a bucket | P0 ✓ |
| Charts | Bar, line, area, scatter, pie, stacked, heatmap, histogram. A first one is chosen from the columns | P0 ✓ |
| Overview | For each column: empty values, distinct values, range, median and distribution | P0 ✓ |
| History | Every query that ran, with its time and rows. Searchable | P1 ✓ |
| Notebooks | Plain `.sql` files with `-- %%` between cells: SQL, text and charts. They can be compared and committed like code, and exported as HTML, Markdown or Jupyter | P1 ✓ |
| Dashboards | Plain text files, and live ones that change with the data. Charts that filter each other, and one range of time for all | P1 ✓ |
| Sharing | One HTML file without a server, or a link that only shows this | P1 ✓ |
| Metrics | A name and one definition for "revenue", for people and agents alike | P2 |
| Agents | Propose a query, a chart or a dashboard, which a person looks at first | P1 |
| Plans | Where the time of a query went | P1 ✓ |

Where it goes further: past states with one slider (`AS OF`), live data, several people at once with rights, and no limit of 100,000 rows. What a page in a browser cannot do is previews in the file manager and double clicks on files. `bloodkv open FILE` starts the server, and opens the page with that file.

### 6.7 Speed and size (phase 4)

- P1 All cores work on one query. Data that does not fit into memory goes to disk.
- P1 ✓ The order of joins is worked out from statistics, those in Parquet and DuckDB files, too. Parts of files and tables whose smallest and largest value rule them out are not read.
- P0 ✓ The binary stays below 20 MB, and commands on keys are as fast as before while nobody asks questions in SQL. (15 MB was the plan. The SQL engine is in there twice, once for the server and once, packed to 1.7 MB, for the browser.)

## 7. How it is built

```
   terminal    Redis clients    HTTP, workbench    agents      C, Python, browser
       └────────────┴─────────────────┴──────────────┴────────────────┘
                                    ▼
                    ┌────────── sql (caps: []) ──────────┐
                    │ text → tree → plan → batches       │
                    └───┬─────────────┬──────────────┬───┘
                        ▼             ▼              ▼
              ┌ tables (caps: []) ┐ ┌ engine ┐ ┌ keys as tables ┐
              │ csv json parquet  │ │ table  │ │ hashes, json,  │
              │ xlsx ods xls      │ │ values │ │ streams, ...   │
              │ duckdb            │ └────────┘ └────────────────┘
              └───────┬───────────┘
                      ▼ asks for bytes: "from here, this many"
              files · folders · s3:// · dropped into the page
```

- **Two new packages without any powers.** `tables` turns bytes into columns and back. `sql` turns text into answers. Neither can open a file or a connection, and the compiler checks that. The server and the command line hand them the bytes.
- **Batches.** Work is done on up to 2,048 rows at a time, one column after the other. This is what makes DuckDB fast, and it needs no machine code of our own.
- **From the toolchain:** deflate, gzip, zstd, brotli, zip, XML and JSON. **Written here:** the formats themselves, because Blood's `parquet` package can sum up columns but neither return nor write them.

## 8. Test plan: the definition of done

| Layer | How | Gate |
|---|---|---|
| Reading | Files made by DuckDB, pandas, Arrow, Excel's and LibreOffice's own writers | the same table that DuckDB sees |
| Writing | DuckDB, Arrow and LibreOffice read what we wrote | the same table comes back |
| SQL | The test files of DuckDB and SQLite, as far as they are about what we support | every chosen one passes, the others are listed with a reason |
| SQL | Random queries over random tables, to BloodKV and DuckDB | no difference outside of a documented list |
| Damage | Files with random changes, cut files, bombs | an error, no crash, no endless memory |
| Speed | TPC-H and the queries of ClickBench on the same machine as DuckDB | published as they are |
| Safety | A client that asks for `/etc/passwd`, `../`, links that lead outside, another user's keys | refused |

## 9. Out of scope

Iceberg, Delta, DuckLake, geography, SAS and SPSS files, connections to other databases, graphics processors, loading extensions of DuckDB, and its C++ interface. Each is a project of its own.

## 10. Risks

| Risk | Mitigation |
|---|---|
| SQL is endless | DuckDB's tests decide what is supported. What is not says so in the error, by name |
| DuckDB's file format changes with every version and is described nowhere completely | Write the old, stable one. Read all since 1.0, checked with real files of each. A newer one is refused by its number, never guessed at |
| We are slower than DuckDB, with twelve years of work in it | Say by how much. For live data there is nothing to compare with |
| A long question makes everybody wait | Queries run on threads of their own, on one moment of the data, with limits |
| More code that reads files from strangers | No powers for these packages, limits everywhere, tests with damaged files |

## 11. Phases

| | What | Done when |
|---|---|---|
| **1** | Files, `s3://`, folders, `SELECT` over files and live keys, `COPY`, `bloodkv sql`, `SQL`, `POST /sql` | the rows Reading, Writing, Damage and Safety above, and SQL for what 6.2 has as P0 for reading |
| **2** | Tables as keys, changing them, transactions, history | they survive the crash tests, and replicas have the same |
| **3** | The workbench | each P0 in 6.6 has a test in a real browser |
| **4** | All cores, more data than memory, better plans, the friendly rest | the speed table is published |
