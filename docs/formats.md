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

Text files can be packed, too: `.csv.gz`, `.json.zst`. `folder/` is every file in it and below, patterns like `logs/2026-*.csv` or `logs/**/*.json` work as well, and all of it with `s3://bucket/…` in front. Where the name does not say it, or with options, call the format by its name: `read_csv('data.txt', header = false)`.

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
