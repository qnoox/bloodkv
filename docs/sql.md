# SQL

One question over files, buckets and the keys of a running server:

```sql
SELECT u.plan, sum(s.amount) AS sold
FROM 'sales/2026-*.parquet' s
JOIN hashes('user:*') u ON u.key = 'user:' || s.customer
GROUP BY ALL
ORDER BY sold DESC;
```

The language is that of [DuckDB](https://duckdb.org/docs/2.0/sql/introduction), and the tests ask DuckDB what is right. Which files can be read and written, and how, is in [Files as tables](formats.md).

## Four ways to ask

**On the command line.** `bloodkv sql` reads the files where you are. It needs a server only when a question is about keys, and finds one with the same options as `bloodkv cli`.

```sh
bloodkv sql "SELECT * FROM 'sales.csv' LIMIT 10"
bloodkv sql "COPY (SELECT * FROM 'logs/**/*.json') TO 'all.parquet'"
bloodkv sql --csv "SELECT * FROM hashes('user:*') WHERE age > \$1" 30 > grown-up.csv
bloodkv sql --open shop.duckdb          # asks for one question after the other
bloodkv sql < questions.sql
```

Answers come as a table for people, or as `--csv`, `--tsv`, `--json`, `--ndjson`, `--markdown` or `--line`.

**In the browser.** Open `http://localhost:6379/#sql` and drop files on the page. They are read there and never leave your computer. See [below](#the-workbench).

**From a program.** The command `SQL` answers over any Redis client, `POST /sql` over [HTTP](http.md#sql):

```sh
bloodkv cli SQL "SELECT type, count(*) FROM keys() GROUP BY ALL"
curl localhost:6379/sql -d '{"query": "SELECT * FROM hashes($1)", "params": ["user:*"]}'
```

Without a server, `db.sql(...)` does it [inside your program](embedding.md#sql), in Python, JavaScript and C.

**By an agent.** The [MCP server](http.md#for-ai-agents) has a tool `sql`, which can only read.

## Keys as tables

| | One row for each | Columns |
|---|---|---|
| `keys('user:*')` | key | `key`, `type`, `expires`, `bytes`, `items` |
| `hashes('user:*')` | hash | `key`, and one for each field, with the type its values have |
| `fields('user:*')` | field of a hash | `key`, `field`, `value` |
| `json('order:*')` | document | `key`, and one for each name at the top |
| `strings('page:*')` | string | `key`, `value` |
| `zset('scores')` | member | `key`, `member`, `score` |
| `list('jobs')` | element | `key`, `index`, `value` |
| `set('tags')` | member | `key`, `member` |
| `stream('events')` | entry | `key`, `id`, `time`, and one for each field |
| `series('temp:*')` | sample | `key`, `time`, `value` |

Without a pattern they show all keys of their type. Further options: `db = 3`, `all_varchar = true` when the types should not be found out, and `as_of`.

**One moment.** Whatever a statement asks about keys is looked at once, before it runs. Two tables in one question belong to the same moment, however long the question takes.

**The past.** With `appendonly yes`, keys can be asked as they were:

```sql
SELECT now.key, was.plan AS before, now.plan
FROM hashes('user:*') now
JOIN hashes('user:*', as_of = '-1h') was USING (key)
WHERE now.plan <> was.plan;
```

`as_of` takes `'-10m'`, `'-1h'` or `'2026-01-31T12:00:00Z'`. The server builds the old state next to the current one, which takes a moment and as much memory as the keys need. `ASOF -1h SQL "..."` shows a whole question that time. How far back it goes depends on [how much history is kept](time-travel.md). About a time that it does not know, like that before a replica copied the data or before an import, it says so, and from when on it does.

## Rows that become keys

The other way round, a file or an answer becomes keys in one line:

```sql
COPY 'users.csv' TO hashes('user:{id}');
COPY (SELECT id, name, city FROM 'users.csv' WHERE city = 'Paris') TO json('paris:{id}') (EX 3600);
```

`{id}` is the column whose value goes there, and there may be several; `{{` stands for a `{`. The other columns become the fields. What is empty is left out.

| | A row becomes | Columns |
|---|---|---|
| `hashes('user:{id}')` | the fields of a hash | any |
| `json('order:{id}')` | a document | any, with lists and structs inside |
| `strings('page:{id}')` | a string | one |
| `zset('scores')` | a member | `score` and `member` |
| `list('jobs')` | an element at the end | one |
| `set('tags')` | a member | one |
| `stream('events')` | an entry | `id` if you like, and any others |
| `series('temp:{room}')` | a sample | `time` if you like, and `value` |

`EX` lets the keys run out after so many seconds. A hash that is there already keeps its other fields, as with `HSET`.

The rows are written once all of them have been read, as commands of whoever asks: with their rights, in the log and on every replica. It is no transaction: others see the first keys before the last ones are there. When a command is refused, for instance because the key is a list, it ends there, and what was written before stays.

## Tables

On a server, a table is a key. `CREATE TABLE` makes it, and it stays until somebody deletes it:

```sql
CREATE TABLE sales (day DATE, land TEXT, amount DOUBLE);
INSERT INTO sales VALUES ('2026-01-01', 'de', 12.5);
COPY sales FROM 'january.csv';
UPDATE sales SET land = upper(land) WHERE day < '2026-02-01';
SELECT land, sum(amount) FROM sales GROUP BY land;
```

`CREATE TABLE ... AS SELECT`, `INSERT`, `COPY ... FROM`, `UPDATE`, `DELETE`, `MERGE INTO`, `TRUNCATE`, `ALTER TABLE`, `COMMENT ON` and `DROP TABLE` work as in DuckDB, `NOT NULL`, `DEFAULT`, `CHECK` and computed columns included, with all types.

**It is a key like any other.** `TYPE sales` says `table`. `EXPIRE`, `RENAME`, `COPY`, `DEL`, `DUMP`, `MEMORY USAGE` and `SCAN ... TYPE table` know it, and so do the log, snapshots, replicas, backups, encryption, users with their rights, and events. `HISTORY sales` shows how it became what it is, `REVERT sales -1h` takes the last hour back, and `tables()` shows how it was:

```sql
SELECT * FROM tables('sales', as_of = '-1h') EXCEPT SELECT * FROM sales;
```

`db = 3` as a second option shows a table in another database. The name of a key is exact: `Sales` and `sales` are two tables. `main.sales` and `server.sales` mean the same key, and are of use where a file or another table has that name.

**In memory it is small.** Rows lie packed by columns, as in a Parquet file, in parts of 122,880. A million rows with a date, a country and an amount take 3.7 MB, and 21 MB as CSV. A few rows that are added make a small part, and small parts are put together when there are many of them, so that it does not matter whether rows come one by one. Still, a thousand rows in one `INSERT` are forty times as fast as a thousand statements.

**One statement is one change.** Everybody sees all of it or nothing, and a `SELECT` sees the table as it was when it began, whoever writes in the meantime. Many can add rows at the same time. `UPDATE`, `DELETE` and `MERGE` write only those parts anew that have rows to change. When somebody else changes the same parts, the statement begins again, and gives up after thirty times. Several statements cannot be one change: between `BEGIN` and `COMMIT` such a table can only be read.

**What it cannot have** is a `PRIMARY KEY`, `UNIQUE`, a foreign key or an index. `CREATE TABLE` says so. A table can have 2 GB, packed as it is, and `sql-memory` limits what one statement can add. When `maxmemory` is reached, a table can still get smaller (`DELETE`, `TRUNCATE`), but not larger.

**Tables that do not stay.** `CREATE TEMP TABLE` makes one that only this question sees. On the command line and in the browser, that is what `CREATE TABLE` does without a place in front: it lasts as long as the program or the page. The tables of the server are there by their names, together with files:

```sql
CREATE TABLE server.orders AS SELECT * FROM 'orders.xlsx';
INSERT INTO orders SELECT * FROM 'more/*.csv';
SELECT o.land, o.amount, p.amount AS planned FROM orders o JOIN 'plan.csv' p USING (day, land);
```

What only needs the server is done there. For the rest its table travels, packed, so a large one takes a while.

`COPY orders TO 'shop.duckdb'` keeps a table in a file that DuckDB can open as well, and `ATTACH 'shop.duckdb'` brings its tables back. A database that is attached is only read, unless you [ask for more](formats.md#changing-one-where-it-is): `ATTACH 'shop.duckdb' (READ_WRITE)` lets `INSERT`, `UPDATE`, `DELETE` and others change the file where it is. The database of an app can only be read: `ATTACH 'app.sqlite'` shows its tables beside files and keys, [with its newest changes](formats.md#sqlite).

## What a server allows

By default a server answers questions about keys, and nothing else: no files, no buckets, nothing on the web. Its owner decides.

| Setting | Default | |
|---|---|---|
| `sql-dir` | none | The folder whose files can be read. Nothing outside of it, not through links either |
| `sql-buckets` | `no` | Whether `s3://` can be read, with the keys of the [backup settings](backup.md) |
| `sql-web` | none | The hosts whose files can be read with `https://`, like `data.example.com *.example.org`. `*` is every host on the web, but none in the network of the server: those have to be named |
| `sql-write` | `no` | Whether `COPY ... TO` can write to that folder and those buckets, and `ATTACH ... (READ_WRITE)` change the DuckDB files in that folder |
| `sql-timeout` | 30000 | Milliseconds until a question is stopped |
| `sql-memory` | 1 GB | What a question may take: the keys that it looks at, and what it has to hold at once for joins, sorts, groups and tables. A client can choose less with `SET memory_limit`, not more |
| `sql-temp-size` | 4 GB | What a question may put into temporary files when its memory is not enough. 0 is off. At most four questions run at once |
| `sql-rows` | 1000000 | The longest answer |

A user sees the keys that their [ACL](https://valkey.io/topics/acl/) lets them read, and a question about others is refused. Without the right to run `SQL` there are no answers at all.

To change a table, a user needs the right to read and to write its key, and to run `@write` commands. Agents, dashboards and questions with `"readonly": true` only read.

### More than fits into the memory

Sorts, groups, `DISTINCT`, joins and window functions with `PARTITION BY` that need more memory go on with files on the disk. The answer is the same, it only takes longer. Everything in the files is encrypted with a key that is only in the memory, and they are gone when the question ends, however it ends.

- **A server** has them in the folder `sql-temp` of its data, up to `sql-temp-size` for a question.
- **On the command line** a question may take four fifths of the memory that there is, and the files are where the system wants temporary files. `SET temp_directory = '/mnt/big'` chooses another folder, `''` none, and `SET max_temp_directory_size = '50GB'` sets a limit.
- **In the browser and in the [embedded library](embedding.md)** there are no such files: a question that needs more than its memory, 2 GB in the browser, ends with `Out of Memory Error`.

The same error comes when the limit for the files is reached, and for what has to be in the memory in one piece: a single list or text that is too large, a window function without `PARTITION BY` or with nearly all rows in one part, an `ASOF` join with nearly all rows under one key, recursion, and the tables that a question creates.

## Why a question takes long

`EXPLAIN` in front of a question shows the steps it will take, `EXPLAIN ANALYZE` answers it and shows how many rows each step handed on, and how long it took. In the workbench this is the view *Plan*.

In which order tables are joined makes much of the difference. Nobody has to write them down in a good one: with up to ten tables all orders are weighed against each other, and with more the smallest next step is taken each time. (An outer join stays where it is.) How many rows a step leaves is guessed from what the files say of their columns, which is the number `~` in `EXPLAIN`:

| | Rows | Smallest and largest value, NULLs | How many different values |
|---|---|---|---|
| DuckDB files | yes | yes | yes |
| Parquet | yes | where the program that wrote it kept them | from the size of the dictionaries, where all pages use one |
| Tables of the database itself | yes | of whole numbers and dates, but not how many NULLs | from these, and in a primary key |
| Excel | yes | | |
| CSV, JSON | | | |

Nothing is read for this but what the file has written down. What is not known is guessed from the number of rows, and where that is not known, from 100,000 of them. Numbers that are wrong can make a question slow, but not its answer wrong.

## The workbench

The page is part of the binary, and so is the SQL that runs in it. It fetches nothing from anywhere else. It can also show [what is in a Redis or Valkey](open.md) that you have.

- **Files.** Drop files or a folder, or press *Open*. A file of any size is read piece by piece. The files of the server show up as well if it [may show them](#what-a-server-allows): `bloodkv open sales.csv` shows a file or a folder without a server that runs already, only to you, and keeps nothing.
- **Kinds of keys.** Under *Keys* are the patterns that the names of the keys follow, like `user:*` and `user:*:cart`. They are found by looking at 10,000 names; then all keys are counted. *All kinds* lists them with their number, what they take in memory and how many of them run out. A click asks for the first 1,000 of a kind. The question leaves out what belongs to a longer pattern. ✎ changes a pattern that is wrong, which this browser remembers.
- **Editor.** Ctrl or ⌘ and Enter runs the statement at the cursor, with Shift all of them. The first rows show up while you type. *Format* lays the text out.
- **Rows.** Any number of them. Click a name to sort, type below it to filter (`>5`, `=x`, `null`), pull over cells and copy them for a spreadsheet, as CSV, Markdown or `INSERT`.
- **Chart.** Bars, lines, areas, points, parts, heat maps and distributions, chosen by what the answer looks like. *Save as SVG* keeps one.
- **Overview.** What is in each column: how many are empty, how many different, from where to where, and which are the most frequent.
- **Plan.** What the engine does for the question, step by step, with the rows and the time of each.
- **Boards.** *Pin* puts an answer or a chart on a board, which asks again every few seconds if you like. *Save as a file* keeps it for somebody else, who drops it on the page. A board only holds questions, and only such that read. Its charts [filter each other](#boards-that-filter).
- **Notebooks.** Text, questions and charts one below the other, each with its answer. Shift and Enter runs a cell and goes on to the next. A notebook is a plain `.sql` file, so it can be compared and committed like code, and still runs as a whole anywhere else:

  ```sql
  -- %% [markdown]
  -- # Sales in January
  -- What **sells** best.

  -- %% By country {"chart":"bar","x":"land","y":["sold"]}
  SELECT land, sum(amount) AS sold FROM 'sales.csv' GROUP BY land
  ```

  Drop such a file on the page to go on with it. It asks nothing before you press *Run*.
- **Show it around.** A notebook or a board can be saved as one page that shows the answers as they are now, without a server and without a script. Notebooks also as Markdown or for Jupyter. *A link* carries the question itself: who follows it sees the question, and an answer only if the server lets them.
- **Save.** The whole answer as CSV, Excel, Parquet or any other format that can be written.
- **Keys as of.** The same question, about the keys as they were.
- **Without a server.** The [page that has the whole engine in it](../examples/playground) asks its own keys the same way, as they are and as they were. There, SQL only reads them.

### Boards that filter

Click a bar, a point, a slice or a name in a legend, and all other tiles show only that. The chart itself keeps all of its parts, with the others pale, so that the next one is a click away. A second click takes the filter away, and so does its button at the top. With the keyboard, Tab goes from chart to chart, the arrow keys from part to part, and Enter chooses.

- **Which tiles follow.** Those that read a file, a table or keys with a column of that name, whether they show it or not: they are asked as if only these rows were there, so that a sum is the sum of what is left. Otherwise those whose answer has such a column. A tile that knows neither stays as it is. It gets a dashed edge, and says by what it is not filtered.
- **Months and days.** A bar for `date_trunc('month', day) AS month` or `strftime(day, '%Y-%m') AS month` stands for all days of that month, also where there is only a `day`. What was worked out in another way, like `upper(land) AS land`, is only looked for in answers.
- **Time.** One control sets the range for the whole board: the last hour, the last 7 days, from day to day. Each question goes by the column of time that it speaks of, or else by the first one that it could. Where there are several to choose from, `by` chooses one for all. Days begin at midnight, UTC.

Filters and the range are part of the board: they are there after a reload, in *Save as a file*, and in words in *Save as a page*. In the file they look like this, and can be written by hand:

```json
{
  "bloodkv": "board",
  "name": "Sales",
  "every": 0,
  "only": [{ "column": "land", "is": "de" }, { "column": "amount", "from": 10, "until": 20 }],
  "time": { "last": "7 days" },
  "tiles": [{ "title": "Sold", "query": "SELECT sum(amount) AS sold FROM 'sales.csv'", "look": "rows" }]
}
```

`until` is the first value that does not belong to it, and `"is": null` means empty. `time` can also be `{ "from": "2026-01-01", "to": "2026-01-31" }`, with both days, and `"column"` in it names the column. `"tile": 0` in a filter names the chart that it was chosen in, which goes on to show everything.

## Differences from DuckDB

- An expression can be nested 500 deep, in DuckDB 1000. Queries in queries, and views of views, go 89 deep, and macros that use other macros 60. A `WITH` can have some hundred queries that each read the one before. What is deeper is an error, `Max expression depth limit`, and `SET max_expression_depth` does not change that.
- `0xFF` and `0b101` are numbers.
- Both ways to write a lambda work: `lambda x: x + 1` and `x -> x + 1`.
- Time zones are UTC and fixed offsets (`+02:00`, `Etc/GMT-2`), and names such as `Europe/Berlin` if the system knows them.
- `hash(x)` gives other numbers, `version()` says BloodKV, and `current_setting` always gives text. `random()` and `uuid()` are not for secrets.
- The format of `strftime` and `strptime` and separators may be columns, not only constants.
- `avg` of intervals spreads the last microseconds, too. Which of several equal rows `arg_max(x, y, n)` takes can differ, and so can the order that `list_distinct` gives.
- `EXPLAIN ANALYZE` works for questions only, not for `INSERT`, `UPDATE`, `DELETE` and `MERGE`.
- A `TIMESTAMPTZ` in an answer is in UTC. As a text it is in the zone of `SET TimeZone`.
- Collations are `NOCASE` and `NOACCENT`. What has to be unique is compared without them.
- `UPDATE ... FROM ... RETURNING` gives one row for each row that was changed. The order of rows after an `UPDATE` can differ, as long as nobody asks for one.
- There are no `VARIANT`, `GEOMETRY` and `BIGNUM`, no triggers, no secrets, and no extensions. Scripts may say `INSTALL` and `LOAD` all the same for what is built in, as a whole or in good part: `json`, `parquet`, `icu`, `httpfs`, `excel`, `sqlite`, `encodings` and `vss`. For every other extension that is an error.
- `damerau_levenshtein` refuses texts whose lengths multiply to more than 100 million.
- Also not there: `VARIANT`, `GEOMETRY`, collations by language, and `pg_sleep`, with which a question could hold a thread for nothing.
- Not there, and said so: triggers, secure views, extensions, `PARTITIONED BY` and `SORTED BY` for tables, `ALTER SEQUENCE`, `ALTER SCHEMA`, `DROP CONSTRAINT`, `ASOF SEMI` and `ASOF ANTI` joins.
