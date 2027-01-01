# Files as tables

A file is a table. Its name in quotes is enough:

```sql
SELECT * FROM 'sales.csv';
SELECT * FROM 'report.xlsx';
COPY (SELECT * FROM 'logs/**/*.json') TO 'logs.parquet';
```

| | Read | Write |
|---|---|---|
| `.csv` `.tsv` | ✓ | ✓ |
| `.json` `.ndjson` | ✓ | ✓ |
| `.parquet` | ✓ | ✓ |
| `.xlsx` `.xls` `.ods` | ✓, one table for each sheet | ✓ |
| `.duckdb` | ✓, as a database with its tables | ✓ |
| `.sqlite` `.sqlite3` `.db` `.db3` | ✓, as a database with its tables | |

Text files can be packed, too: `.csv.gz`, `.json.zst`. `folder/` is every file in it and below, but those of SQLite, patterns like `logs/2026-*.csv` or `logs/**/*.json` work as well, and all of it with `s3://bucket/…` in front. A file on the web is one, too: `SELECT * FROM 'https://example.com/sales.parquet'`. Of such files only the parts that a question needs are fetched, if the server on the other side can send parts. Where the name does not say it, or with options, call the format by its name: `read_csv('data.txt', header = false)`.

## CSV and TSV

How the file is written shows in its first rows: delimiter, quotes, header, line ends, comments, titles at the top, the form of dates, and the type of every column. If something is taken for the wrong thing, say it: `read_csv('f.csv', delim = '|', types = {'zip': 'VARCHAR'})`.

| Options for reading | |
|---|---|
| The form | `delim` (`sep`), `quote`, `escape`, `header`, `skip`, `comment`, `new_line`, `encoding` (`utf-8`, `utf-16`, `latin-1`), `compression`, `strict_mode`, `max_line_size` |
| Names and types | `columns`, `names`, `types` (`dtypes`), `all_varchar`, `auto_detect`, `auto_type_candidates`, `normalize_names`, `sample_size` (20480 rows, -1 for all) |
| Values | `nullstr` (one or a list), `allow_quoted_nulls`, `force_not_null`, `dateformat`, `timestampformat`, `decimal_separator`, `thousands` |
| Rows that do not fit | `ignore_errors` leaves them out, `null_padding` fills up short ones |

Options for writing: `header`, `delim`, `quote`, `escape`, `force_quote`, `nullstr`, `dateformat`, `timestampformat`, `prefix`, `suffix`, `new_line`, `compression`.

A type with others inside, such as `INTEGER[]`, cannot be given for a column yet. Whole numbers too long for `HUGEINT` stay text.

## JSON and NDJSON

One object per line, objects one after the other, or one large list: which it is shows in the file. Objects become columns, objects in them structs, and objects with many different names maps.

| Options for reading | |
|---|---|
| The form | `format` (`auto`, `newline_delimited`, `unstructured`, `array`), `records`, `compression`, `maximum_depth`, `maximum_object_size` (16 MB) |
| Types | `columns`, `sample_size` (20480 objects, -1 for all), `convert_strings_to_integers`, `map_inference_threshold` (200), `field_appearance_threshold` (0.1), `dateformat`, `timestampformat`, `case_insensitive_keys` |
| What does not fit | `ignore_errors` makes it `NULL` |

Options for writing: `array` (one list instead of a line for each row), `dateformat`, `timestampformat`, `compression`. Values can be nested 128 levels deep.

A value where the first 20480 objects had only `null` is an error here, so that nothing gets lost. DuckDB makes it `NULL` without a word. `sample_size = -1` finds its type.

## Parquet

Every type, encoding and codec in common use can be read, nested columns too. Only the columns that a query names are read, and parts of the file whose statistics or bloom filters rule them out are skipped.

Options for reading: `binary_as_string` (bytes without a type are text) and `file_row_number` (adds a column).

| Option for writing | Default | |
|---|---|---|
| `compression` (`codec`) | `snappy` | `uncompressed`, `snappy`, `gzip`, `zstd`, `brotli`, `lz4`, `lz4_raw` |
| `compression_level` | 3 | for `zstd` |
| `row_group_size` | 122880 | rows |
| `row_group_size_bytes` | 512 MB | a group also ends at about this much memory |
| `parquet_version` | `v1` | `v2` also uses delta and split-byte encodings |
| `dictionary_size_limit` | a fifth of the rows | the most different values in a dictionary, 0 for none |
| `write_bloom_filter` | true | for columns with a dictionary |
| `kv_metadata` | | names and texts |

Types that Parquet does not have: `HUGEINT` becomes `DOUBLE`, `ENUM` and `BIT` become text, `UNION` a struct, `TIMETZ` is turned to UTC. Intervals lose what is below a millisecond, and negative ones are refused. Encrypted files cannot be read.

What a file says about itself: `parquet_schema('f.parquet')`, `parquet_metadata()`, `parquet_file_metadata()` and `parquet_kv_metadata()`.

## Spreadsheets

`.xlsx`, `.xlsm`, `.xls` and `.ods` can be read, all but `.xlsm` written. Every sheet is a table, hidden ones too: `read_xlsx('report.xlsx', sheet = 'March')`, and `sheets('report.xlsx')` lists them.

**Where the table is.** Empty rows and columns in front are skipped, and so are titles. The table ends at the first empty row.

**Names.** The first row holds the names if all its cells are text and the rows below look different from it. Without names, columns are called after their first cell: `A1`, `B1`.

**Types** come from the first 10,000 rows. A column with only whole numbers is `BIGINT`, with any other numbers `DOUBLE`. Cells formatted as days, times or lengths of time are `DATE`, `TIMESTAMP`, `TIME` or `INTERVAL`. Anything mixed is text. A later cell that does not fit is an error that names the cell.

| Option for reading | Default | |
|---|---|---|
| `sheet` | the first | |
| `range` | all | `A1:C10`, `A:C`, `1:10`, or `B2` for everything from there on |
| `header` | found out | |
| `all_varchar` | false | everything is text |
| `ignore_errors` | false | what does not fit is `NULL` |
| `stop_at_empty` | true, false with `range` | |
| `normalize_names` | false | names that need no quotes |
| `sample_size` | 10000 | -1 for all rows |

| Option for writing | Default | |
|---|---|---|
| `sheet` | the name of the file | |
| `header` | true | |
| `split` | false | go on in a further sheet when one is full, instead of an error |

Formulas are not calculated: what the program that wrote the file has stored counts. Of merged cells only the first has the value. Files with a password and `.xlsb` cannot be read.

What a cell cannot hold exactly is written as text: whole numbers from 2^53 on, days before 1900, intervals, lists and structs. Text that begins with `=` stays text.

## DuckDB

Files of DuckDB 0.9 to 2.0 can be read, and written files can be opened by all of these versions (tried with 0.9.2, 0.10.3, 1.0.0, 1.1.3, 1.2.2, 1.3.2, 1.4.4, 1.5.0 and 2.0.1). There are no options.

```sql
ATTACH 'shop.duckdb' AS shop;
SELECT * FROM shop.orders;
```

- Every table of every schema is there, and the views.
- Changes that DuckDB has not moved from `shop.duckdb.wal` into the file yet are not read. You are told so: close the file in DuckDB, or run `CHECKPOINT` there.
- Encrypted files cannot be read. `VARIANT` columns cannot either, but the others of the same table can. `BIGNUM` and `GEOMETRY` become text, and generated columns are left out.
- A written file has the tables with their columns, types and rows, and the views, but no keys, `NOT NULL`, defaults, indexes or comments.
- It can be up to twice as large as one from DuckDB if there are many different texts or decimals. `COPY FROM DATABASE a TO b` in DuckDB packs it anew.

### Changing one where it is

With `READ_WRITE`, the tables of a file can be changed. Only what is new is written, however large the file is.

```sql
ATTACH 'shop.duckdb' AS shop (READ_WRITE);
INSERT INTO shop.orders BY NAME SELECT * FROM 'more/*.csv';
UPDATE shop.orders SET amount = amount * 1.1 WHERE land = 'de';
CREATE TABLE shop.lands AS SELECT land, sum(amount) AS amount FROM shop.orders GROUP BY land;
SELECT * FROM shop.lands;
```

- `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `COPY ... FROM`, `CREATE TABLE`, `CREATE OR REPLACE TABLE` and `DROP TABLE` work. Each statement is one change: whatever happens meanwhile, the file is as it was before or as it is to be after it. What is new goes to places that nobody uses, and is valid when a header of the file says so, as in DuckDB.
- `NOT NULL`, `CHECK` and `DEFAULT` of a table hold. Everything else in the file stays as it is: views, macros, sequences, types, other tables with their keys.
- A table with a `PRIMARY KEY`, `UNIQUE`, a foreign key or an index can only be read, as can one with columns of the types `BIGNUM`, `GEOMETRY`, `VARIANT` or with a `COLLATE`, and every table of a file with triggers. A new table can have `NOT NULL`, but no other rule and no `DEFAULT`. There is no `ALTER TABLE`: `CREATE OR REPLACE TABLE shop.orders AS SELECT ...` writes a table anew.
- While a statement changes a file it is locked, and DuckDB cannot open it. As long as DuckDB has it open, or has left changes in `shop.duckdb.wal`, it cannot be changed here. You are told so after a second.
- Links, permissions and the owner of the file stay. It does not get smaller when rows go, but uses the room again.

## SQLite

The database of an app, a browser or a phone can be read, never written:

```sql
SELECT * FROM 'notes.sqlite';                                  -- if there is one table in it
SELECT * FROM read_sqlite('app.sqlite', sheet = 'orders');
ATTACH 'app.db' AS app;
SELECT u.name, sum(o.total) FROM app.orders o JOIN app.users u ON u.id = o.user GROUP BY ALL;
```

A file counts as one of SQLite by its first bytes, so `.db` works as well, and with `ATTACH` any other name. (`.db` can also be a file of DuckDB.)

**Types.** In SQLite, any value can be in any column, and the declared type is only a hint. Here a column has one type, by the rules of DuckDB:

| Declared as something with | Type | What fits |
|---|---|---|
| `INT`, `BOOL` | `BIGINT` | whole numbers; true is 1 |
| `CHAR`, `CLOB`, `TEXT` | `VARCHAR` | text that is UTF-8 or UTF-16, and numbers, as text |
| `BLOB`, or nothing | `BLOB` | bytes; also text and numbers, as the bytes of the text |
| `REAL`, `FLOA`, `DOUB`, `DEC`, `NUM` | `DOUBLE` | numbers, infinity too, and whole ones that a `DOUBLE` holds exactly |
| `DATE` alone | `DATE` | text such as `2026-01-31`, or seconds since 1970 that are midnight |
| `TIME` alone | `TIME` | text such as `10:20:30`, also with 2000-01-01 in front, which is that for SQLite |
| `TIME`, as in `DATETIME` and `TIMESTAMP` | `TIMESTAMP` | text such as `2026-01-31 10:20:30`, or seconds since 1970; a zone is turned to UTC |
| anything else | `VARCHAR` | |

The first line that matches counts. A value that does not fit is an error that names the table, the column and the row, for example milliseconds in a `TIMESTAMP`. Then `read_sqlite('app.db', sheet = 'orders', all_varchar = true)` reads every column as text, and `ignore_errors = true` makes such values `NULL`. Both work with `ATTACH 'app.db' (all_varchar true)`, too.

**While another program uses the file.** What is only in the log `app.db-wal` yet is read along with the file: every change that is complete, and none that is not. A question sees one state of the file, and the next one sees what has changed since, also when the file is attached. If the file changes while a question reads it, that is an error, not a mixture. After a crash there can be half a change in a file, which `app.db-journal` undoes. That is left to SQLite: you are told to open the file with it once. In the browser, drop `app.db-wal` along with `app.db` if it is there. On the web and in buckets, the log has to lie beside the file, too.

**What is left out.** Views are kept by SQLite as text in its own SQL, so they are not there; whoever asks for one is told its text. Virtual tables (full text search, R*Tree) have no rows in the file, only programs with the extension can answer for them. Computed columns that are not stored are left out. Encrypted files (SQLCipher) look like noise and are refused.
