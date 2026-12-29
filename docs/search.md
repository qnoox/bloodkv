# Search

Find documents by what is in them. An index says which fields of which hashes or JSON documents can be searched; from then on it follows them by itself, whatever changes them. The commands are those of RediSearch, so its client libraries work: `ft()` in redis-py, `client.ft` in node-redis, `FTSearch` in go-redis, `ftSearch` in Jedis.

```
FT.CREATE articles ON HASH PREFIX 1 article: SCHEMA name TEXT WEIGHT 3 about TEXT price NUMERIC SORTABLE tags TAG

HSET article:1 name "Desk lamp"  about "A small lamp with a warm light" price 30  tags "light,small"
HSET article:2 name "Floor lamp" about "Stands next to your desk"       price 90  tags "light"
HSET article:3 name "Oak desk"   about "Room for two screens"           price 250 tags "wood,big"

FT.SEARCH articles lamps RETURN 1 name
  → 2 article:1 [name "Desk lamp"] article:2 [name "Floor lamp"]
FT.SEARCH articles "desk @price:[0 100]" NOCONTENT
  → 2 article:1 article:2
FT.SEARCH articles "@tags:{light | wood} -small" SORTBY price DESC LIMIT 0 10 NOCONTENT
  → 2 article:3 article:2
```

Take `PARAMS` for whatever a user typed, then no sign in it has a meaning:

```
FT.SEARCH articles "@name:$word @price:[-inf $most]" PARAMS 4 word lamp most 50
```

## What a query can say

| | |
|---|---|
| `desk lamp` | Both words, in any text field, in any form: `lamps`, `Lamp` |
| `"desk lamp"` | These words, one after the other |
| `desk \| lamp`, `-lamp`, `~lamp` | Either; without; better with |
| `la*`, `*amp`, `*am*`, `w'l?mp'`, `%lamb%` | Beginnings, ends, parts, patterns, and one letter off |
| `@name:lamp`, `@name\|about:lamp` | Only in these fields |
| `@tags:{light \| wood}` | One of these tags. Unlike a word, a tag is a whole: `{warm\ white}` |
| `@price:[10 50]`, `@price:[10 (50]`, `@price>=10` | Numbers; `(` leaves the border out |
| `@place:[13.4 52.5 5 km]` | A GEO field within 5 km of there |
| `(desk \| table) => { $weight: 2 }` | Counts twice |
| `*` | Everything |

The best ones come first (BM25, with the weights of the fields), or in the order of `SORTBY`. For JSON documents, a field is a path: `SCHEMA $.name AS name TEXT $.tags[*] AS tags TAG`.

## Good to know

- **It is always up to date.** When `HSET` has answered, the next search knows. A document that is found matches at the moment it is handed over, also while others write, and what has run out is not found.
- **Making one stops nobody.** `FT.CREATE` answers at once and takes in what is there in the background, some 100,000 small documents a second. `FT.INFO` says how far it is.
- **It costs memory and some speed of writing.** About SIZE_NUMBER bytes for a document with a short text, a tag and a number, on top of the document. It counts towards `maxmemory`.
- **After a restart it is made again** from the documents; only its definition is on the disk. Replicas have it as well.
- **A search ends.** After 500 ms, or `TIMEOUT`, it hands over what it has by then.
- **Rights.** Who may not read all of an index's prefixes cannot search it.

[What is different from RediSearch](compatibility.md#search)
