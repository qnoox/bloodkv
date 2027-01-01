# Commands

Made by `tools/gen_docs.py` from the tables the server itself is built from. `COMMAND DOCS name` says the same, and so do the hints in `bloodkv cli` and the dashboard.

428 commands. A drop 🩸 marks those that neither Redis nor Valkey has.

## Strings

| Command | What it does |
|---|---|
| **GET** key | Returns the string value of a key. |
| **SET** key value [NX \| XX \| IFEQ value \| IFNE value \| IFDEQ digest \| IFDNE digest] [GET] [EX seconds \| PX ms \| EXAT unix-seconds \| PXAT unix-ms \| KEEPTTL] | Sets the string value of a key, whatever it held before. IFEQ sets it only while it still holds a certain value, IFNE only when it does not, IFDEQ and IFDNE compare with what DIGEST answers. |
| **SETNX** key value | Set the string value of a key only when the key doesn't exist. |
| **SETEX** key seconds value | Sets the string value and expiration time of a key. Creates the key if it doesn't exist. |
| **PSETEX** key milliseconds value | Sets both string value and expiration time in milliseconds of a key. The key is created if it doesn't exist. |
| **GETSET** key value | Returns the previous string value of a key after setting it to a new value. |
| **GETDEL** key | Returns the string value of a key after deleting the key. |
| **GETEX** key [EX seconds \| PX ms \| EXAT unix-seconds \| PXAT unix-ms \| PERSIST] | Returns the string value of a key after setting its expiration time. |
| **DELIFEQ** key value | Deletes a key only while it still holds this value. |
| **DELEX** key [IFEQ value \| IFNE value \| IFDEQ digest \| IFDNE digest] | Deletes a key, or only if its value is or is not a certain one, given as it is or by its digest. |
| **DIGEST** key | Returns a hash of a string value (XXH3, 16 hexadecimal digits), to compare it without sending it. |
| **MGET** key [key ...] | Atomically returns the string values of one or more keys. |
| **MSET** key value [key value ...] | Atomically creates or modifies the string values of one or more keys. |
| **MSETNX** key value [key value ...] | Atomically modifies the string values of one or more keys only when all keys don't exist. |
| **MSETEX** numkeys key value [key value ...] [NX \| XX] [EX seconds \| PX ms \| EXAT unix-seconds \| PXAT unix-ms \| KEEPTTL] | Sets several keys at once, with one expiry for all of them. NX sets them only if none exists, XX only if all do. |
| **APPEND** key value | Appends a string to the value of a key. Creates the key if it doesn't exist. |
| **STRLEN** key | Returns the length of a string value. |
| **INCR** key | Increments the integer value of a key by one. Uses 0 as initial value if the key doesn't exist. |
| **DECR** key | Decrements the integer value of a key by one. Uses 0 as initial value if the key doesn't exist. |
| **INCRBY** key increment | Increments the integer value of a key by a number. Uses 0 as initial value if the key doesn't exist. |
| **DECRBY** key decrement | Decrements a number from the integer value of a key. Uses 0 as initial value if the key doesn't exist. |
| **INCRBYFLOAT** key increment | Increment the floating point value of a key by a number. Uses 0 as initial value if the key doesn't exist. |
| **INCREX** key [BYFLOAT number \| BYINT integer] [LBOUND number] [UBOUND number] [SATURATE] [EX seconds \| PX ms \| EXAT unix-seconds \| PXAT unix-ms \| PERSIST] [ENX] | Adds to the number at a key, within limits, and sets its expiry. Answers the new number and what was added: 0 when a limit is in the way, or less than asked for with SATURATE. ENX leaves an expiry alone that is there. |
| **GETRANGE** key start end | Returns a substring of the string stored at a key. |
| **SUBSTR** key start end | Returns a substring from a string value. |
| **SETRANGE** key offset value | Overwrites a part of a string value with another by an offset. Creates the key if it doesn't exist. |
| **LCS** key1 key2 [LEN] [IDX] [MINMATCHLEN min-match-len] [WITHMATCHLEN] | Finds the longest common substring. |

## Bitmaps

| Command | What it does |
|---|---|
| **SETBIT** key offset value | Sets or clears the bit at offset of the string value. Creates the key if it doesn't exist. |
| **GETBIT** key offset | Returns a bit value by offset. |
| **BITCOUNT** key [start [end [BYTE \| BIT]]] | Counts the number of set bits (population counting) in a string. |
| **BITPOS** key bit [start [end [BYTE \| BIT]]] | Finds the first set (1) or clear (0) bit in a string. |
| **BITRANGEINTARRAY** key start end [BYTE \| BIT] [LIMIT count] [ZEROS] | Lists the positions of the bits that are set, or not set, in a range. |
| **BITOP** &lt;AND \| OR \| XOR \| NOT \| DIFF \| DIFF1 \| ANDOR \| ONE&gt; destkey key [key ...] | Performs bitwise operations on multiple strings, and stores the result. |
| **BITFIELD** key [GET encoding offset \| [OVERFLOW WRAP \| SAT \| FAIL] &lt;SET encoding offset value \| INCRBY encoding offset increment&gt; ...] | Performs arbitrary bitfield integer operations on strings. |
| **BITFIELD_RO** key [GET encoding offset [GET encoding offset ...]] | Performs arbitrary read-only bitfield integer operations on strings. |

## Hashes

| Command | What it does |
|---|---|
| **HSET** key field value [field value ...] | Creates or modifies the value of a field in a hash. |
| **HSETNX** key field value | Sets the value of a field in a hash only when the field doesn't exist. |
| **HMSET** key field value [field value ...] | Sets the values of multiple fields. |
| **HGET** key field | Returns the value of a field in a hash. |
| **HMGET** key field [field ...] | Returns the values of all fields in a hash. |
| **HGETALL** key | Returns all fields and values in a hash. |
| **HKEYS** key | Returns all fields in a hash. |
| **HVALS** key | Returns all values in a hash. |
| **HDEL** key field [field ...] | Deletes one or more fields and their values from a hash. Deletes the hash if no fields remain. |
| **HEXISTS** key field | Determines whether a field exists in a hash. |
| **HLEN** key | Returns the number of fields in a hash. |
| **HSTRLEN** key field | Returns the length of the value of a field. |
| **HINCRBY** key field increment | Increments the integer value of a field in a hash by a number. Uses 0 as initial value if the field doesn't exist. |
| **HINCRBYFLOAT** key field increment | Increments the floating point value of a field by a number. Uses 0 as initial value if the field doesn't exist. |
| **HRANDFIELD** key [count [WITHVALUES]] | Returns one or more random fields from a hash. |
| **HSCAN** key cursor [MATCH pattern] [COUNT count] [NOVALUES] | Iterates over fields and values of a hash. |
| **HEXPIRE** key seconds [NX \| XX \| GT \| LT] FIELDS count field [field ...] | Gives single fields of a hash a time to live. |
| **HPEXPIRE** key ms [NX \| XX \| GT \| LT] FIELDS count field [field ...] | Gives single fields of a hash a time to live, in milliseconds. |
| **HEXPIREAT** key unix-seconds [NX \| XX \| GT \| LT] FIELDS count field [field ...] | Sets the moment at which fields of a hash expire. |
| **HPEXPIREAT** key unix-ms [NX \| XX \| GT \| LT] FIELDS count field [field ...] | Sets the moment at which fields of a hash expire, in milliseconds. |
| **HTTL** key FIELDS count field [field ...] | Returns how many seconds fields of a hash have left. |
| **HPTTL** key FIELDS count field [field ...] | Returns how many milliseconds fields of a hash have left. |
| **HEXPIRETIME** key FIELDS count field [field ...] | Returns when fields of a hash expire, as a Unix time. |
| **HPEXPIRETIME** key FIELDS count field [field ...] | Returns when fields of a hash expire, as a Unix time in milliseconds. |
| **HPERSIST** key FIELDS count field [field ...] | Lets fields of a hash live forever again. |
| **HGETDEL** key FIELDS count field [field ...] | Returns fields of a hash and removes them. |
| **HGETEX** key [EX seconds \| PX ms \| EXAT unix-seconds \| PXAT unix-ms \| PERSIST] FIELDS count field [field ...] | Returns fields of a hash and sets how long they live. |
| **HSETEX** key [NX \| XX] [FNX \| FXX] [EX seconds \| PX ms \| EXAT unix-seconds \| PXAT unix-ms \| KEEPTTL] FIELDS count field value [field value ...] | Sets fields of a hash together with how long they live. |

## Lists

| Command | What it does |
|---|---|
| **LPUSH** key element [element ...] | Prepends one or more elements to a list. Creates the key if it doesn't exist. |
| **RPUSH** key element [element ...] | Appends one or more elements to a list. Creates the key if it doesn't exist. |
| **LPUSHX** key element [element ...] | Prepends one or more elements to a list only when the list exists. |
| **RPUSHX** key element [element ...] | Appends an element to a list only when the list exists. |
| **LPOP** key [count] | Returns the first elements in a list after removing it. Deletes the list if the last element was popped. |
| **RPOP** key [count] | Returns and removes the last elements of a list. Deletes the list if the last element was popped. |
| **LLEN** key | Returns the length of a list. |
| **LRANGE** key start stop | Returns a range of elements from a list. |
| **LINDEX** key index | Returns an element from a list by its index. |
| **LSET** key index element | Sets the value of an element in a list by its index. |
| **LINSERT** key &lt;BEFORE \| AFTER&gt; pivot element | Inserts an element before or after another element in a list. |
| **LREM** key count element | Removes elements from a list. Deletes the list if the last element was removed. |
| **LTRIM** key start stop | Removes elements from both ends a list. Deletes the list if all elements were trimmed. |
| **LPOS** key element [RANK rank] [COUNT num-matches] [MAXLEN len] | Returns the index of matching elements in a list. |
| **LMOVE** source destination &lt;LEFT \| RIGHT&gt; &lt;LEFT \| RIGHT&gt; | Returns an element after popping it from one list and pushing it to another. Deletes the list if the last element was moved. |
| **RPOPLPUSH** source destination | Returns the last element of a list after removing and pushing it to another list. Deletes the list if the last element was popped. |
| **LMPOP** numkeys key [key ...] &lt;LEFT \| RIGHT&gt; [COUNT count] | Returns multiple elements from a list after removing them. Deletes the list if the last element was popped. |
| **BLPOP** key [key ...] timeout | Removes and returns the first element in a list. Blocks until an element is available otherwise. Deletes the list if the last element was popped. |
| **BRPOP** key [key ...] timeout | Removes and returns the last element in a list. Blocks until an element is available otherwise. Deletes the list if the last element was popped. |
| **BLMOVE** source destination &lt;LEFT \| RIGHT&gt; &lt;LEFT \| RIGHT&gt; timeout | Pops an element from a list, pushes it to another list and returns it. Blocks until an element is available otherwise. Deletes the list if the last element was moved. |
| **LMOVEM** source destination &lt;LEFT \| RIGHT&gt; &lt;LEFT \| RIGHT&gt; [&lt;COUNT \| EXACTLY&gt; count &lt;OBO \| BULK&gt;] | Moves several elements from an end of one list to an end of another and returns them. |
| **BLMOVEM** source destination &lt;LEFT \| RIGHT&gt; &lt;LEFT \| RIGHT&gt; timeout [&lt;COUNT \| EXACTLY&gt; count &lt;OBO \| BULK&gt;] | Moves several elements from one list to another. Waits when there are none, or with EXACTLY fewer than asked for. |
| **BRPOPLPUSH** source destination timeout | Pops an element from a list, pushes it to another list and returns it. Block until an element is available otherwise. Deletes the list if the last element was popped. |
| **BLMPOP** timeout numkeys key [key ...] &lt;LEFT \| RIGHT&gt; [COUNT count] | Pops the first element from one of multiple lists. Blocks until an element is available otherwise. Deletes the list if the last element was popped. |

## Sets

| Command | What it does |
|---|---|
| **SADD** key member [member ...] | Adds one or more members to a set. Creates the key if it doesn't exist. |
| **SREM** key member [member ...] | Removes one or more members from a set. Deletes the set if the last member was removed. |
| **SMEMBERS** key | Returns all members of a set. |
| **SISMEMBER** key member | Determines whether a member belongs to a set. |
| **SMISMEMBER** key member [member ...] | Determines whether multiple members belong to a set. |
| **SCARD** key | Returns the number of members in a set. |
| **SPOP** key [count] | Returns one or more random members from a set after removing them. Deletes the set if the last member was popped. |
| **SRANDMEMBER** key [count] | Get one or multiple random members from a set |
| **SSCAN** key cursor [MATCH pattern] [COUNT count] | Iterates over members of a set. |
| **SMOVE** source destination member | Moves a member from one set to another. |
| **SINTER** key [key ...] | Returns the intersect of multiple sets. |
| **SUNION** key [key ...] | Returns the union of multiple sets. |
| **SDIFF** key [key ...] | Returns the difference of multiple sets. |
| **SINTERSTORE** destination key [key ...] | Stores the intersect of multiple sets in a key. |
| **SUNIONSTORE** destination key [key ...] | Stores the union of multiple sets in a key. |
| **SDIFFSTORE** destination key [key ...] | Stores the difference of multiple sets in a key. |
| **SINTERCARD** numkeys key [key ...] [LIMIT limit] | Returns the number of members of the intersect of multiple sets. |
| **SDIFFCARD** numkeys key [key ...] [LIMIT limit] | Counts the members of the first set that are in none of the others. |
| **SUNIONCARD** numkeys key [key ...] [APPROX] [LIMIT limit] | Counts the members that are in at least one of the sets. |

## Sorted sets

| Command | What it does |
|---|---|
| **ZADD** key [NX \| XX] [GT \| LT] [CH] [INCR] score member [score member ...] | Adds one or more members to a sorted set, or updates their scores. Creates the key if it doesn't exist. |
| **ZINCRBY** key increment member | Increments the score of a member in a sorted set. |
| **ZREM** key member [member ...] | Removes one or more members from a sorted set. Deletes the sorted set if all members were removed. |
| **ZSCORE** key member | Returns the score of a member in a sorted set. |
| **ZMSCORE** key member [member ...] | Returns the score of one or more members in a sorted set. |
| **ZCARD** key | Returns the number of members in a sorted set. |
| **ZCOUNT** key min max | Returns the count of members in a sorted set that have scores within a range. |
| **ZLEXCOUNT** key min max | Returns the number of members in a sorted set within a lexicographical range. |
| **ZRANK** key member [WITHSCORE] | Returns the index of a member in a sorted set ordered by ascending scores. |
| **ZREVRANK** key member [WITHSCORE] | Returns the index of a member in a sorted set ordered by descending scores. |
| **ZRANGE** key start stop [BYSCORE \| BYLEX] [REV] [LIMIT offset count] [WITHSCORES] | Returns members in a sorted set within a range of indexes. |
| **ZREVRANGE** key start stop [WITHSCORES] | Returns members in a sorted set within a range of indexes in reverse order. |
| **ZRANGEBYSCORE** key min max [WITHSCORES] [LIMIT offset count] | Returns members in a sorted set within a range of scores. |
| **ZREVRANGEBYSCORE** key max min [WITHSCORES] [LIMIT offset count] | Returns members in a sorted set within a range of scores in reverse order. |
| **ZRANGEBYLEX** key min max [LIMIT offset count] | Returns members in a sorted set within a lexicographical range. |
| **ZREVRANGEBYLEX** key max min [LIMIT offset count] | Returns members in a sorted set within a lexicographical range in reverse order. |
| **ZRANGESTORE** dst src min max [BYSCORE \| BYLEX] [REV] [LIMIT offset count] | Stores a range of members from sorted set in a key. |
| **ZREMRANGEBYRANK** key start stop | Removes members in a sorted set within a range of indexes. Deletes the sorted set if all members were removed. |
| **ZREMRANGEBYSCORE** key min max | Removes members in a sorted set within a range of scores. Deletes the sorted set if all members were removed. |
| **ZREMRANGEBYLEX** key min max | Removes members in a sorted set within a lexicographical range. Deletes the sorted set if all members were removed. |
| **ZPOPMIN** key [count] | Returns the lowest-scoring members from a sorted set after removing them. Deletes the sorted set if the last member was popped. |
| **ZPOPMAX** key [count] | Returns the highest-scoring members from a sorted set after removing them. Deletes the sorted set if the last member was popped. |
| **BZPOPMIN** key [key ...] timeout | Removes and returns the member with the lowest score from one or more sorted sets. Blocks until a member is available otherwise. Deletes the sorted set if the last element was popped. |
| **BZPOPMAX** key [key ...] timeout | Removes and returns the member with the highest score from one or more sorted sets. Blocks until a member available otherwise. Deletes the sorted set if the last element was popped. |
| **ZMPOP** numkeys key [key ...] &lt;MIN \| MAX&gt; [COUNT count] | Returns the highest- or lowest-scoring members from one or more sorted sets after removing them. Deletes the sorted set if the last member was popped. |
| **BZMPOP** timeout numkeys key [key ...] &lt;MIN \| MAX&gt; [COUNT count] | Removes and returns a member by score from one or more sorted sets. Blocks until a member is available otherwise. Deletes the sorted set if the last element was popped. |
| **ZRANDMEMBER** key [count [WITHSCORES]] | Returns one or more random members from a sorted set. |
| **ZSCAN** key cursor [MATCH pattern] [COUNT count] [NOSCORES] | Iterates over members and scores of a sorted set. |
| **ZUNION** numkeys key [key ...] [WEIGHTS weight [weight ...]] [AGGREGATE &lt;SUM \| MIN \| MAX \| COUNT&gt;] [WITHSCORES] | Returns the union of multiple sorted sets. |
| **ZINTER** numkeys key [key ...] [WEIGHTS weight [weight ...]] [AGGREGATE &lt;SUM \| MIN \| MAX \| COUNT&gt;] [WITHSCORES] | Returns the intersect of multiple sorted sets. |
| **ZDIFF** numkeys key [key ...] [WITHSCORES] | Returns the difference between multiple sorted sets. |
| **ZUNIONSTORE** destination numkeys key [key ...] [WEIGHTS weight [weight ...]] [AGGREGATE &lt;SUM \| MIN \| MAX \| COUNT&gt;] | Stores the union of multiple sorted sets in a key. |
| **ZINTERSTORE** destination numkeys key [key ...] [WEIGHTS weight [weight ...]] [AGGREGATE &lt;SUM \| MIN \| MAX \| COUNT&gt;] | Stores the intersect of multiple sorted sets in a key. |
| **ZDIFFSTORE** destination numkeys key [key ...] | Stores the difference of multiple sorted sets in a key. |
| **ZINTERCARD** numkeys key [key ...] [LIMIT limit] | Returns the number of members of the intersect of multiple sorted sets. |
| **ZMOVE** source destination &lt;MIN \| MAX \| BYSCORE min max&gt; [COUNT count] | Moves members with the lowest or highest scores, or with scores in a range, to another sorted set. |
| **BZMOVE** source destination &lt;MIN \| MAX&gt; timeout [COUNT count] | Moves members with the lowest or highest scores to another sorted set. Waits when there are none. |
| **ZMOVEMEMBER** source destination [NX \| XX] MEMBERS num-members member [member ...] | Moves the named members to another sorted set with their scores. |

## Streams

| Command | What it does |
|---|---|
| **XADD** key [NOMKSTREAM] [KEEPREF \| DELREF \| ACKED] [IDMPAUTO producer \| IDMP producer name] [&lt;MAXLEN \| MINID&gt; [= \| ~] threshold [LIMIT count]] &lt;&#42; \| id&gt; field value [field value ...] | Appends a new message to a stream. Creates the key if it doesn't exist. With IDMP a message that its producer sends a second time is not added again: the answer is the ID it already has. |
| **XLEN** key | Return the number of messages in a stream. |
| **XRANGE** key start end [COUNT count] | Returns the messages from a stream within a range of IDs. |
| **XREVRANGE** key end start [COUNT count] | Returns the messages from a stream within a range of IDs in reverse order. |
| **XREAD** [COUNT count] [MAXCOUNT count] [MAXSIZE bytes] [BLOCK ms] STREAMS key [key ...] ID [ID ...] | Returns messages from multiple streams with IDs greater than the ones requested. Blocks until a message is available otherwise. |
| **XREADGROUP** GROUP group consumer [COUNT count] [MAXCOUNT count] [MAXSIZE bytes] [BLOCK ms] [CLAIM min-idle-time] [NOACK] STREAMS key [key ...] ID [ID ...] | Returns new or historical messages from a stream for a consumer in a group. Blocks until a message is available otherwise. |
| **XGROUP** | A container for consumer groups commands. |
| **XACK** key group ID [ID ...] | Returns the number of messages that were successfully acknowledged by the consumer group member of a stream. |
| **XPENDING** key group [[IDLE min-idle-time] start end count [consumer]] | Returns the information and entries from a stream consumer group's pending entries list. |
| **XCLAIM** key group consumer min-idle-time ID [ID ...] [IDLE ms] [TIME unix-ms] [RETRYCOUNT count] [FORCE] [JUSTID] [LASTID lastid] | Changes, or acquires, ownership of a message in a consumer group, as if the message was delivered a consumer group member. |
| **XAUTOCLAIM** key group consumer min-idle-time start [COUNT count] [JUSTID] | Changes, or acquires, ownership of messages in a consumer group, as if the messages were delivered to as consumer group member. |
| **XINFO** | A container for stream introspection commands. |
| **XDEL** key ID [ID ...] | Returns the number of messages after removing them from a stream. |
| **XDELEX** key [KEEPREF \| DELREF \| ACKED] IDS count ID [ID ...] | Deletes messages and says for each what came of it: 1 deleted, -1 not there, 2 kept because a group still needs it. DELREF makes all groups forget the messages, ACKED deletes only what every group has read and acknowledged. |
| **XACKDEL** key group [KEEPREF \| DELREF \| ACKED] IDS count ID [ID ...] | Acknowledges messages in a group and deletes them, as XDELEX does. |
| **XNACK** key group &lt;SILENT \| FAIL \| FATAL&gt; IDS count ID [ID ...] [RETRYCOUNT count] [FORCE] | Gives pending messages back, so that any consumer can claim them at once. SILENT takes back the delivery, FAIL counts it, FATAL marks the message as one that never works. |
| **XCFGSET** key [IDMP-DURATION seconds] [IDMP-MAXSIZE count] | Sets for how long, and for how many messages of each producer, a stream knows what was sent with IDMP. Forgets what it knew. |
| **XIDMPRECORD** key producer name ID | Notes that a message in the stream is one that a producer sent under a name, as XADD with IDMP does. |
| **XTRIM** key &lt;MAXLEN \| MINID&gt; [= \| ~] threshold [LIMIT count] [KEEPREF \| DELREF \| ACKED] | Deletes messages from the beginning of a stream. |
| **XSETID** key last-id [ENTRIESADDED entries-added] [MAXDELETEDID max-deleted-id] | An internal command for replicating stream values. |

## JSON documents

| Command | What it does |
|---|---|
| **JSON.SET** key path value [NX \| XX] [FORMAT &lt;STRING \| JSON&gt;] | Sets the value at a path of a JSON document. |
| **JSON.GET** key [INDENT text] [NEWLINE text] [SPACE text] [path [path ...]] | Returns the values at one or more paths of a JSON document. |
| **JSON.MGET** key [key ...] path | Returns the values at a path of several JSON documents. |
| **JSON.MSET** key path value [key path value ...] | Sets values in several JSON documents at once. |
| **JSON.MERGE** key path value [FORMAT &lt;STRING \| JSON&gt;] | Merges a JSON value into a document, as RFC 7396 says. |
| **JSON.DEL** key [path] | Deletes what is at a path of a JSON document. |
| **JSON.FORGET** key [path] | Deletes what is at a path of a JSON document. |
| **JSON.TYPE** key [path] | Returns the type of what is at a path of a JSON document. |
| **JSON.NUMINCRBY** key path number | Adds to a number inside a JSON document. |
| **JSON.NUMMULTBY** key path number | Multiplies a number inside a JSON document. |
| **JSON.NUMPOWBY** key path number | Raises a number inside a JSON document to a power. |
| **JSON.STRAPPEND** key [path] value | Appends to a string inside a JSON document. |
| **JSON.STRLEN** key [path] | Returns the length of a string inside a JSON document. |
| **JSON.ARRAPPEND** key path value [value ...] | Appends to an array inside a JSON document. |
| **JSON.ARRINDEX** key path value [start [stop]] | Returns where a value first is in an array inside a JSON document. |
| **JSON.ARRINSERT** key path index value [value ...] | Inserts into an array inside a JSON document. |
| **JSON.ARRLEN** key [path] | Returns the length of an array inside a JSON document. |
| **JSON.ARRPOP** key [path [index]] | Removes and returns an element of an array inside a JSON document. |
| **JSON.ARRTRIM** key path start stop | Keeps only a range of an array inside a JSON document. |
| **JSON.OBJKEYS** key [path] | Returns the names in an object inside a JSON document. |
| **JSON.OBJLEN** key [path] | Returns how many names an object inside a JSON document has. |
| **JSON.TOGGLE** key path | Turns true into false and back. |
| **JSON.CLEAR** key [path] | Empties arrays and objects and sets numbers to 0. |
| **JSON.RESP** key [path] | Returns a JSON document in the types of the protocol. |
| **JSON.DEBUG** &lt;MEMORY key [path] \| HELP&gt; | Tells how many bytes a value in a JSON document takes. |

## Vectors

| Command | What it does |
|---|---|
| **VADD** key &lt;FP32 bytes \| VALUES count number ...&gt; element [NOQUANT \| Q8 \| BIN] [CAS] [EF n] [SETATTR json] [M n] | Adds an element with its vector to a vector set. |
| **VSIM** key &lt;ELE element \| FP32 bytes \| VALUES count number ...&gt; [WITHSCORES] [WITHATTRIBS] [COUNT n] [EPSILON d] [EF n] [FILTER expression] [FILTER-EF n] [TRUTH] [NOTHREAD] | Returns the elements whose vectors are most alike. |
| **VREM** key element | Removes an element from a vector set. |
| **VCARD** key | Returns how many elements a vector set has. |
| **VDIM** key | Returns how many numbers a vector of this set has. |
| **VEMB** key element [RAW] | Returns the vector of an element. |
| **VINFO** key | Describes a vector set. |
| **VISMEMBER** key element | Returns whether a vector set has an element. |
| **VRANDMEMBER** key [count] | Returns random elements of a vector set. |
| **VSETATTR** key element json | Attaches attributes to an element, for FILTER to look at. |
| **VGETATTR** key element | Returns the attributes of an element. |
| **VLINKS** key element [WITHSCORES] | Returns the neighbours of an element in the search graph. |
| **VRANGE** key start end [count] | Returns elements in alphabetical order. |

## Places on a map

| Command | What it does |
|---|---|
| **GEOADD** key [NX \| XX] [CH] longitude latitude member [longitude latitude member ...] | Adds one or more members to a geospatial index. The key is created if it doesn't exist. |
| **GEOPOS** key [member [member ...]] | Returns the longitude and latitude of members from a geospatial index. |
| **GEODIST** key member1 member2 [m \| km \| ft \| mi] | Returns the distance between two members of a geospatial index. |
| **GEOHASH** key [member [member ...]] | Returns members from a geospatial index as geohash strings. |
| **GEOSEARCH** key [&lt;FROMMEMBER member \| FROMLONLAT longitude latitude&gt;] &lt;BYRADIUS radius &lt;m \| km \| ft \| mi&gt; \| BYBOX width height &lt;m \| km \| ft \| mi&gt; \| BYPOLYGON num-vertices longitude latitude [longitude latitude ...]&gt; [ASC \| DESC] [COUNT count [ANY]] [WITHCOORD] [WITHDIST] [WITHHASH] | Queries a geospatial index for members inside an area of a box, a circle or a polygon. |
| **GEOSEARCHSTORE** destination source [&lt;FROMMEMBER member \| FROMLONLAT longitude latitude&gt;] &lt;BYRADIUS radius &lt;m \| km \| ft \| mi&gt; \| BYBOX width height &lt;m \| km \| ft \| mi&gt; \| BYPOLYGON num-vertices longitude latitude [longitude latitude ...]&gt; [ASC \| DESC] [COUNT count [ANY]] [STOREDIST] | Queries a geospatial index for members inside an area of a box, a circle or a polygon, optionally stores the result. |
| **GEORADIUS** key longitude latitude radius &lt;m \| km \| ft \| mi&gt; [WITHCOORD] [WITHDIST] [WITHHASH] [COUNT count [ANY]] [ASC \| DESC] [STORE key \| STOREDIST key] | Queries a geospatial index for members within a distance from a coordinate, optionally stores the result. |
| **GEORADIUS_RO** key longitude latitude radius &lt;m \| km \| ft \| mi&gt; [WITHCOORD] [WITHDIST] [WITHHASH] [COUNT count [ANY]] [ASC \| DESC] | Returns members from a geospatial index that are within a distance from a coordinate. |
| **GEORADIUSBYMEMBER** key member radius &lt;m \| km \| ft \| mi&gt; [WITHCOORD] [WITHDIST] [WITHHASH] [COUNT count [ANY]] [ASC \| DESC] [STORE key \| STOREDIST key] | Queries a geospatial index for members within a distance from a member, optionally stores the result. |
| **GEORADIUSBYMEMBER_RO** key member radius &lt;m \| km \| ft \| mi&gt; [WITHCOORD] [WITHDIST] [WITHHASH] [COUNT count [ANY]] [ASC \| DESC] | Returns members from a geospatial index that are within a distance from a member. |

## Counting without keeping

| Command | What it does |
|---|---|
| **PFADD** key [element [element ...]] | Adds elements to a HyperLogLog key. Creates the key if it doesn't exist. |
| **PFCOUNT** key [key ...] | Returns the approximated cardinality of the set(s) observed by the HyperLogLog key(s). |
| **PFMERGE** destkey [sourcekey [sourcekey ...]] | Merges one or more HyperLogLog values into a single key. |
| **PFDEBUG** subcommand key | Internal commands for debugging HyperLogLog values. |
| **PFSELFTEST** | An internal command for testing HyperLogLog values. |

## Bloom filters

| Command | What it does |
|---|---|
| **BF.RESERVE** key error_rate capacity [EXPANSION n] [NONSCALING] | Creates an empty Bloom filter for so many items, of which so large a share may be taken for known when they are not. |
| **BF.ADD** key item | Adds an item to a Bloom filter, creating it if it isn't there. Returns 0 when the item may have been added before. |
| **BF.MADD** key item [item ...] | Adds items to a Bloom filter, creating it if it isn't there. |
| **BF.INSERT** key [CAPACITY n] [ERROR rate] [EXPANSION n] [NOCREATE] [NONSCALING] ITEMS item [item ...] | Adds items to a Bloom filter, and says how to create it if it isn't there. |
| **BF.EXISTS** key item | Tells whether an item may have been added to a Bloom filter. A no is certain. |
| **BF.MEXISTS** key item [item ...] | Tells for each item whether it may have been added to a Bloom filter. |
| **BF.INFO** key [CAPACITY \| SIZE \| FILTERS \| ITEMS \| EXPANSION] | Returns what is known about a Bloom filter. |
| **BF.CARD** key | Returns how many items were added to a Bloom filter that it didn't know. |
| **BF.SCANDUMP** key iterator | Returns a Bloom filter piece by piece, for BF.LOADCHUNK. |
| **BF.LOADCHUNK** key iterator data | Restores a piece of a Bloom filter that BF.SCANDUMP gave. |
| **BF.DEBUG** key | Shows how a Bloom filter is laid out. |

## Cuckoo filters

| Command | What it does |
|---|---|
| **CF.RESERVE** key capacity [BUCKETSIZE n] [MAXITERATIONS n] [EXPANSION n] | Creates an empty cuckoo filter for so many items. |
| **CF.ADD** key item | Adds an item to a cuckoo filter, creating it if it isn't there. The same item can be added more than once. |
| **CF.ADDNX** key item | Adds an item to a cuckoo filter unless it may be in it already. |
| **CF.INSERT** key [CAPACITY n] [NOCREATE] ITEMS item [item ...] | Adds items to a cuckoo filter, and says how to create it if it isn't there. |
| **CF.INSERTNX** key [CAPACITY n] [NOCREATE] ITEMS item [item ...] | Adds those items to a cuckoo filter that are not in it, and says how to create it if it isn't there. |
| **CF.EXISTS** key item | Tells whether an item may be in a cuckoo filter. A no is certain. |
| **CF.MEXISTS** key item [item ...] | Tells for each item whether it may be in a cuckoo filter. |
| **CF.DEL** key item | Deletes an item once from a cuckoo filter. Delete only what was added. |
| **CF.COUNT** key item | Tells how often an item may be in a cuckoo filter. |
| **CF.COMPACT** key | Moves the items of a cuckoo filter into its first parts, where there is room again after deletes. |
| **CF.INFO** key | Returns what is known about a cuckoo filter. |
| **CF.SCANDUMP** key iterator | Returns a cuckoo filter piece by piece, for CF.LOADCHUNK. |
| **CF.LOADCHUNK** key iterator data | Restores a piece of a cuckoo filter that CF.SCANDUMP gave. |
| **CF.DEBUG** key | Shows how a cuckoo filter is laid out. |

## How often, about

| Command | What it does |
|---|---|
| **CMS.INITBYDIM** key width depth | Creates a count-min sketch with so many counters in each of so many rows. |
| **CMS.INITBYPROB** key error probability | Creates a count-min sketch whose counts are too high by at most a share of everything counted, except with a small probability. |
| **CMS.INCRBY** key item increment [item increment ...] | Counts items in a count-min sketch, and returns what it now takes their counts for. |
| **CMS.QUERY** key item [item ...] | Returns how often items were counted, or a little more, but never less. |
| **CMS.MERGE** destination numkeys source [source ...] [WEIGHTS weight [weight ...]] | Writes the sum of several count-min sketches of one shape over another one. |
| **CMS.INFO** key | Returns the shape of a count-min sketch and how much was counted in all. |

## The most frequent

| Command | What it does |
|---|---|
| **TOPK.RESERVE** key k [width depth decay] | Creates an empty list of the k most frequent items. |
| **TOPK.ADD** key item [item ...] | Counts items once each, and returns what each of them pushed off the list. |
| **TOPK.INCRBY** key item increment [item increment ...] | Counts items more than once, and returns what each of them pushed off the list. |
| **TOPK.QUERY** key item [item ...] | Tells which items are on the list of the most frequent ones. |
| **TOPK.COUNT** key item [item ...] | Returns about how often items were counted. Out of date: use TOPK.LIST with WITHCOUNT. |
| **TOPK.LIST** key [WITHCOUNT] | Returns the most frequent items, the most frequent first. |
| **TOPK.INFO** key | Returns the shape of a top-k list. |

## Quantiles and ranks

| Command | What it does |
|---|---|
| **TDIGEST.CREATE** key [COMPRESSION n] | Creates an empty t-digest, which estimates quantiles and ranks of many numbers. |
| **TDIGEST.RESET** key | Empties a t-digest. |
| **TDIGEST.ADD** key value [value ...] | Adds numbers to a t-digest. |
| **TDIGEST.MERGE** destination numkeys source [source ...] [COMPRESSION n] [OVERRIDE] | Merges several t-digests into one. |
| **TDIGEST.MIN** key | Returns the smallest number that was added to a t-digest. |
| **TDIGEST.MAX** key | Returns the largest number that was added to a t-digest. |
| **TDIGEST.QUANTILE** key quantile [quantile ...] | Returns the numbers below which these shares of all numbers lie, about. |
| **TDIGEST.CDF** key value [value ...] | Returns which share of all numbers is less than or equal to each value, about. |
| **TDIGEST.RANK** key value [value ...] | Returns how many numbers are less than each value, about. |
| **TDIGEST.REVRANK** key value [value ...] | Returns how many numbers are greater than each value, about. |
| **TDIGEST.BYRANK** key rank [rank ...] | Returns the numbers at these places, counted from the smallest, about. |
| **TDIGEST.BYREVRANK** key rank [rank ...] | Returns the numbers at these places, counted from the largest, about. |
| **TDIGEST.TRIMMED_MEAN** key low_cut_quantile high_cut_quantile | Returns the mean of the numbers between two quantiles, about. |
| **TDIGEST.INFO** key | Returns what is known about a t-digest. |

## Time series

| Command | What it does |
|---|---|
| **TS.CREATE** key [RETENTION ms] [ENCODING &lt;COMPRESSED \| UNCOMPRESSED&gt;] [CHUNK_SIZE bytes] [DUPLICATE_POLICY &lt;BLOCK \| FIRST \| LAST \| MIN \| MAX \| SUM&gt;] [IGNORE max-ms max-difference] [LABELS label value [label value ...]] | Creates an empty time series. |
| **TS.ALTER** key [RETENTION ms] [CHUNK_SIZE bytes] [DUPLICATE_POLICY &lt;BLOCK \| FIRST \| LAST \| MIN \| MAX \| SUM&gt;] [IGNORE max-ms max-difference] [LABELS label value [label value ...]] | Changes the settings or labels of a time series. |
| **TS.ADD** key &lt;timestamp \| &#42;&gt; value [RETENTION ms] [ENCODING &lt;COMPRESSED \| UNCOMPRESSED&gt;] [CHUNK_SIZE bytes] [ON_DUPLICATE &lt;BLOCK \| FIRST \| LAST \| MIN \| MAX \| SUM&gt;] [DUPLICATE_POLICY &lt;BLOCK \| FIRST \| LAST \| MIN \| MAX \| SUM&gt;] [IGNORE max-ms max-difference] [LABELS label value [label value ...]] | Adds a sample to a time series, which is created if it doesn't exist. Series that it is summed up in follow. |
| **TS.MADD** key &lt;timestamp \| &#42;&gt; value [key &lt;timestamp \| &#42;&gt; value ...] | Adds samples to one or more time series. |
| **TS.INCRBY** key addend [TIMESTAMP &lt;timestamp \| &#42;&gt;] [RETENTION ms] [ENCODING &lt;COMPRESSED \| UNCOMPRESSED&gt;] [CHUNK_SIZE bytes] [DUPLICATE_POLICY &lt;BLOCK \| FIRST \| LAST \| MIN \| MAX \| SUM&gt;] [IGNORE max-ms max-difference] [LABELS label value [label value ...]] | Adds a sample that is the last value and so much more. Creates the time series if it doesn't exist. |
| **TS.DECRBY** key subtrahend [TIMESTAMP &lt;timestamp \| &#42;&gt;] [RETENTION ms] [ENCODING &lt;COMPRESSED \| UNCOMPRESSED&gt;] [CHUNK_SIZE bytes] [DUPLICATE_POLICY &lt;BLOCK \| FIRST \| LAST \| MIN \| MAX \| SUM&gt;] [IGNORE max-ms max-difference] [LABELS label value [label value ...]] | Adds a sample that is the last value and so much less. Creates the time series if it doesn't exist. |
| **TS.DEL** key from to | Deletes the samples of a stretch of time. |
| **TS.CREATERULE** source destination AGGREGATION aggregator bucket-ms [align-timestamp] | Has a time series summed up in another one from now on. |
| **TS.DELETERULE** source destination | Ends what TS.CREATERULE began. |
| **TS.GET** key [LATEST] | Returns the last sample. |
| **TS.RANGE** key from to [LATEST] [FILTER_BY_TS timestamp ...] [FILTER_BY_VALUE min max] [COUNT n] [[ALIGN &lt;start \| end \| timestamp&gt;] AGGREGATION aggregator[,aggregator ...] bucket-ms [BUCKETTIMESTAMP &lt;start \| mid \| end&gt;] [EMPTY]] | Returns the samples of a stretch of time, or what they come to for each bucket of time. |
| **TS.REVRANGE** key from to [LATEST] [FILTER_BY_TS timestamp ...] [FILTER_BY_VALUE min max] [COUNT n] [[ALIGN &lt;start \| end \| timestamp&gt;] AGGREGATION aggregator[,aggregator ...] bucket-ms [BUCKETTIMESTAMP &lt;start \| mid \| end&gt;] [EMPTY]] | The same as TS.RANGE, the newest first. |
| **TS.NRANGE** numkeys key [key ...] from to [LATEST] [FILTER_BY_TS timestamp ...] [FILTER_BY_VALUE min max] [COUNT n] [[ALIGN &lt;start \| end \| timestamp&gt;] AGGREGATION aggregator[,aggregator ...] [aggregator ...] bucket-ms [BUCKETTIMESTAMP &lt;start \| mid \| end&gt;] [EMPTY]] | Returns several time series side by side, in one row for each time. |
| **TS.NREVRANGE** numkeys key [key ...] from to [LATEST] [FILTER_BY_TS timestamp ...] [FILTER_BY_VALUE min max] [COUNT n] [[ALIGN &lt;start \| end \| timestamp&gt;] AGGREGATION aggregator[,aggregator ...] [aggregator ...] bucket-ms [BUCKETTIMESTAMP &lt;start \| mid \| end&gt;] [EMPTY]] | The same as TS.NRANGE, the newest first. |
| **TS.READ** key &lt;timestamp \| - \| + \| $&gt; [BLOCK ms min-count] [MAX_COUNT n] | Returns the samples from a time on. Can wait until there are enough. |
| **TS.INFO** key [DEBUG] | Returns what is known about a time series. |
| **TS.MGET** [LATEST] [WITHLABELS \| SELECTED_LABELS label ...] FILTER condition [condition ...] | Returns the last sample of every time series whose labels fit. |
| **TS.MRANGE** from to [LATEST] [FILTER_BY_TS timestamp ...] [FILTER_BY_VALUE min max] [WITHLABELS \| SELECTED_LABELS label ...] [EXCLUDEEMPTY] [COUNT n] [[ALIGN &lt;start \| end \| timestamp&gt;] AGGREGATION aggregator[,aggregator ...] bucket-ms [BUCKETTIMESTAMP &lt;start \| mid \| end&gt;] [EMPTY]] FILTER condition [condition ...] [GROUPBY label REDUCE reducer] | Returns the samples of every time series whose labels fit, each on its own or put together by the value of a label. |
| **TS.MREVRANGE** from to [LATEST] [FILTER_BY_TS timestamp ...] [FILTER_BY_VALUE min max] [WITHLABELS \| SELECTED_LABELS label ...] [EXCLUDEEMPTY] [COUNT n] [[ALIGN &lt;start \| end \| timestamp&gt;] AGGREGATION aggregator[,aggregator ...] bucket-ms [BUCKETTIMESTAMP &lt;start \| mid \| end&gt;] [EMPTY]] FILTER condition [condition ...] [GROUPBY label REDUCE reducer] | The same as TS.MRANGE, the newest first. |
| **TS.QUERYINDEX** condition [condition ...] | Returns the names of all time series whose labels fit. |
| **TS.QUERYLABELS** &lt;LABELS \| VALUES label&gt; [FILTER condition [condition ...]] | Returns the labels that time series have, or the values of one. |

## Search

| Command | What it does |
|---|---|
| **FT.CREATE** index [ON &lt;HASH \| JSON&gt;] [PREFIX count prefix [prefix ...]] [LANGUAGE language] [LANGUAGE_FIELD field] [SCORE score] [SCORE_FIELD field] [PAYLOAD_FIELD field] [STOPWORDS count [word ...]] [NOOFFSETS] [NOHL] [NOFIELDS] [NOFREQS] [SKIPINITIALSCAN] SCHEMA field [AS name] &lt;TEXT \| TAG \| NUMERIC \| GEO&gt; [WEIGHT weight] [NOSTEM] [SEPARATOR char] [CASESENSITIVE] [WITHSUFFIXTRIE] [INDEXEMPTY] [INDEXMISSING] [SORTABLE [UNF]] [NOINDEX] [field ...] | Makes a search index over hashes or JSON documents. What is there already is taken in in the background. |
| **FT._CREATEIFNX** index ... | The same, and nothing at all when there is an index of that name. |
| **FT.ALTER** index [SKIPINITIALSCAN] SCHEMA ADD field options [field options ...] | Adds fields to a search index. |
| **FT._ALTERIFNX** index [SKIPINITIALSCAN] SCHEMA ADD field options [field options ...] | The same, and nothing at all when the field is there. |
| **FT.DROPINDEX** index [DD] | Removes a search index, and with DD the documents in it. |
| **FT._DROPINDEXIFX** index [DD] | The same, if there is such an index. |
| **FT.ALIASADD** alias index | Gives a search index another name. |
| **FT._ALIASADDIFNX** alias index | The same, and nothing at all when it has that name. |
| **FT.ALIASUPDATE** alias index | Gives a search index another name, and takes that name from the one that had it. |
| **FT.ALIASDEL** alias | Removes another name of a search index. |
| **FT._ALIASDELIFX** alias | The same, if there is such a name. |
| **FT.SEARCH** index query [NOCONTENT] [VERBATIM] [NOSTOPWORDS] [WITHSCORES] [WITHPAYLOADS] [WITHSORTKEYS] [FILTER field min max [FILTER field min max ...]] [GEOFILTER field lon lat radius &lt;m \| km \| mi \| ft&gt;] [INKEYS count key [key ...]] [INFIELDS count field [field ...]] [RETURN count field [AS name] [field ...]] [SLOP slop] [INORDER] [TIMEOUT ms] [LANGUAGE language] [SCORER scorer] [SORTBY field [ASC \| DESC]] [LIMIT offset num] [PARAMS count name value [name value ...]] [DIALECT dialect] | Finds the documents that fit a query, the best ones first. |
| **FT.TAGVALS** index field | Returns all tags in a TAG field. |
| **FT.ALIASLIST** index | Returns the other names of a search index. |
| **FT.EXPLAIN** index query [DIALECT dialect] | Shows how a query is understood. |
| **FT.EXPLAINCLI** index query [DIALECT dialect] | The same, a line at a time. |
| **FT.INFO** index | Returns how a search index is made and how far it is. |
| **FT._LIST** | Returns the names of all search indexes. |
| **FT.CONFIG** &lt;GET &lt;option \| &#42;&gt; \| SET option value&gt; | Returns settings of the search, which are fixed. |
| **FT.AGGREGATE** index query [VERBATIM] [ADDSCORES] [LOAD &lt;count field [AS name] [field ...] \| &#42;&gt;] [GROUPBY count @name [@name ...] [REDUCE function count [arg ...] [AS name] ...]] [SORTBY count @name [ASC \| DESC] ... [MAX num]] [APPLY expression [AS name]] [FILTER expression] [LIMIT offset num] [WITHCURSOR [COUNT count] [MAXIDLE ms]] [TIMEOUT ms] [PARAMS count name value [name value ...]] [DIALECT dialect] | Takes the documents that fit a query through steps: groups, sums, sorts and computes. |
| **FT.HYBRID** index [2] SEARCH query [SCORER scorer] [YIELD_SCORE_AS name] VSIM @field $vector [KNN count K k [EF_RUNTIME ef] \| RANGE count RADIUS radius [EPSILON epsilon]] [FILTER query \| FILTER count query [POLICY &lt;ADHOC \| BATCHES&gt;] [BATCH_SIZE size]] [YIELD_SCORE_AS name] [COMBINE &lt;RRF count [CONSTANT constant] [WINDOW window] \| LINEAR count [ALPHA alpha BETA beta] [WINDOW window]&gt; [YIELD_SCORE_AS name]] [LOAD &lt;count field [AS name] [field ...] \| &#42;&gt;] [GROUPBY count @name [@name ...] [REDUCE function count [arg ...] [AS name] ...]] [APPLY expression [AS name]] [SORTBY count @name [ASC \| DESC] ... \| NOSORT] [FILTER expression] [LIMIT offset num] [PARAMS count name value [name value ...]] [TIMEOUT ms] | Finds by words and by the nearest vectors at once and puts both in one order. |
| **FT.CURSOR** &lt;READ index cursor [COUNT count] \| DEL index cursor&gt; | Returns more rows of an aggregate, or gives up the rest. |
| **FT.SUGADD** key text score [INCR] [PAYLOAD payload] | Adds a text to suggest while somebody types, or gives it another score. With INCR it is added to the one it has. |
| **FT.SUGGET** key prefix [FUZZY] [WITHSCORES] [WITHPAYLOADS] [MAX max] | Returns the best of the texts that begin with a prefix, with FUZZY also those that nearly do. |
| **FT.SUGDEL** key text | Removes a text from those to suggest. |
| **FT.SUGLEN** key | Returns how many texts there are to suggest. |

## Job queues

| Command | What it does |
|---|---|
| **QPUSH** queue body [DELAY ms] [PRIORITY n] [ID id] [RETRIES n] 🩸 | Adds a job to a queue and returns its id, or nil when a job with that id is there already. |
| **QPOP** queue [COUNT n] [VISIBILITY ms] [BLOCK ms] 🩸 | Takes jobs from a queue. A job that is not acknowledged in time goes back in line. |
| **QACK** queue id [id ...] 🩸 | Marks jobs as done and forgets them. |
| **QNACK** queue id [DELAY ms] 🩸 | Says that an attempt failed: the job runs again, or joins the dead ones once it is out of retries. |
| **QEXTEND** queue id ms 🩸 | Asks for more time to finish a job. |
| **QRETRY** queue &lt;id [id ...] \| ALL&gt; 🩸 | Puts dead jobs back in line with all their retries. |
| **QINFO** queue 🩸 | Counts the jobs of a queue by state. |
| **QLIST** queue READY \| DELAYED \| ACTIVE \| DEAD [COUNT n] 🩸 | Shows jobs without taking them. |

## Locks, limits and caches

| Command | What it does |
|---|---|
| **LOCK** key owner ttl-ms [WAIT ms] 🩸 | Takes a lock and returns a fencing token that grows with every grant, or nil when somebody else has it. |
| **UNLOCK** key owner 🩸 | Gives a lock back, if it is still ours. |
| **RENEW** key owner ttl-ms 🩸 | Keeps a lock for longer, if it is still ours. |
| **LOCKINFO** key 🩸 | Tells who holds a lock, its fencing token, and for how many more milliseconds. Nil when nobody does. |
| **THROTTLE** key limit window-ms [COST n] 🩸 | Asks a rate limit for permission. Returns whether it is granted, what remains, and when to try again. |
| **CL.THROTTLE** key max-burst count period-seconds [quantity] | The same, called like the redis-cell module. |
| **FETCH** key [LEASE ms] [EARLY ms] [NOWAIT] 🩸 | Reads through a cache: hit, or miss with a lease for the one caller that should compute the value while the rest wait. |
| **FILL** key token value ttl-ms 🩸 | Stores the value a FETCH lease was given for. |

## The past

| Command | What it does |
|---|---|
| **HISTORY** key [COUNT n] [SINCE time] [WITHIDS] [PREVIEW bytes] 🩸 | Returns the changes made to a key, newest first, each with its time or, WITHIDS, its id. PREVIEW shortens long values and tells how long they are. |
| **ASOF** time command key [argument ...] 🩸 | Answers a reading command as it would have been answered back then. A time is -5m, -2h, 2026-01-31T12:00:00Z, Unix seconds or the id of a change. |
| **REVERT** key time 🩸 | Puts a key back to what it was at a time or right after a change. The change is part of its history like any other. |

## Questions in SQL

| Command | What it does |
|---|---|
| **SQL** query [value ...] 🩸 | Answers a question in SQL about keys, like SELECT * FROM hashes('user:*') WHERE age &gt; $1, and about files that the owner of the server allows. |

## Keys

| Command | What it does |
|---|---|
| **DEL** key [key ...] | Deletes one or more keys. |
| **UNLINK** key [key ...] | Asynchronously deletes one or more keys. |
| **EXISTS** key [key ...] | Determines whether one or more keys exist. |
| **TOUCH** key [key ...] | Returns the number of existing keys out of those specified after updating the time they were last accessed. |
| **TYPE** key | Determines the type of value stored at a key. |
| **EXPIRE** key seconds [NX \| XX \| GT \| LT] | Sets the expiration time of a key in seconds. |
| **PEXPIRE** key milliseconds [NX \| XX \| GT \| LT] | Sets the expiration time of a key in milliseconds. |
| **EXPIREAT** key unix-seconds [NX \| XX \| GT \| LT] | Sets the expiration time of a key to a Unix timestamp. |
| **PEXPIREAT** key unix-ms [NX \| XX \| GT \| LT] | Sets the expiration time of a key to a Unix milliseconds timestamp. |
| **TTL** key | Returns the expiration time in seconds of a key. |
| **PTTL** key | Returns the expiration time in milliseconds of a key. |
| **EXPIRETIME** key | Returns the expiration time of a key as a Unix timestamp. |
| **PEXPIRETIME** key | Returns the expiration time of a key as a Unix milliseconds timestamp. |
| **PERSIST** key | Removes the expiration time of a key. |
| **RENAME** key newkey | Renames a key and overwrites the destination. |
| **RENAMENX** key newkey | Renames a key only when the target key name doesn't exist. |
| **COPY** source destination [DB destination-db] [REPLACE] | Copies the value of a key to a new key. |
| **MOVE** key db | Moves a key to another database. |
| **KEYS** pattern | Returns all key names that match a pattern. |
| **RANDOMKEY** | Returns a random key name from the database. |
| **SCAN** cursor [MATCH pattern] [COUNT count] [TYPE type] | Iterates over the key names in the database. |
| **OBJECT** | A container for object introspection commands. |
| **DUMP** key | Returns a serialized representation of the value stored at a key. |
| **RESTORE** key ttl serialized-value [REPLACE] [ABSTTL] [IDLETIME seconds] [FREQ frequency] | Creates a key from the serialized representation of a value. |
| **RESTORE-ASKING** key ttl serialized-value [REPLACE] [ABSTTL] [IDLETIME seconds] [FREQ frequency] | The same for a key whose hash slot is moving here. Servers send it to each other. |
| **MIGRATE** host port &lt;key \| ""&gt; destination-db timeout [COPY] [REPLACE] [AUTH password \| AUTH2 username password] [KEYS key [key ...]] | Moves keys to another server. |
| **SORT** key [BY pattern] [LIMIT offset count] [GET pattern [GET pattern ...]] [ASC \| DESC] [ALPHA] [STORE destination] | Sorts the elements in a list, a set, or a sorted set, optionally storing the result. |
| **SORT_RO** key [BY pattern] [LIMIT offset count] [GET pattern [GET pattern ...]] [ASC \| DESC] [ALPHA] | Returns the sorted elements of a list, a set, or a sorted set. |
| **WAIT** numreplicas timeout | Blocks until the asynchronous replication of all preceding write commands sent by the connection is completed. |
| **WAITAOF** numlocal numreplicas timeout | Blocks until all of the preceding write commands sent by the connection are written to the append-only file of the primary and/or replicas. |

## Messages

| Command | What it does |
|---|---|
| **SUBSCRIBE** channel [channel ...] | Listens for messages published to channels. |
| **UNSUBSCRIBE** [channel [channel ...]] | Stops listening to messages posted to channels. |
| **PSUBSCRIBE** pattern [pattern ...] | Listens for messages published to channels that match one or more patterns. |
| **PUNSUBSCRIBE** [pattern [pattern ...]] | Stops listening to messages published to channels that match one or more patterns. |
| **SSUBSCRIBE** shardchannel [shardchannel ...] | Listens for messages published to shard channels. |
| **SUNSUBSCRIBE** [shardchannel [shardchannel ...]] | Stops listening to messages posted to shard channels. |
| **PUBLISH** channel message | Posts a message to a channel. |
| **SPUBLISH** shardchannel message | Post a message to a shard channel |
| **PUBSUB** | A container for Pub/Sub commands. |

## Transactions

| Command | What it does |
|---|---|
| **MULTI** | Starts a transaction. |
| **EXEC** | Executes all commands in a transaction. |
| **DISCARD** | Discards a transaction. |
| **WATCH** key [key ...] | Monitors changes to keys to determine the execution of a transaction. |
| **UNWATCH** | Forgets about watched keys of a transaction. |

## Scripts

| Command | What it does |
|---|---|
| **EVAL** script numkeys [key [key ...]] [arg [arg ...]] | Executes a server-side Lua script. |
| **EVALSHA** sha1 numkeys [key [key ...]] [arg [arg ...]] | Executes a server-side Lua script by SHA1 digest. |
| **EVAL_RO** script numkeys [key [key ...]] [arg [arg ...]] | Executes a read-only server-side Lua script. |
| **EVALSHA_RO** sha1 numkeys [key [key ...]] [arg [arg ...]] | Executes a read-only server-side Lua script by SHA1 digest. |
| **SCRIPT** | A container for Lua scripts management commands. |
| **FCALL** function numkeys [key [key ...]] [arg [arg ...]] | Invokes a function. |
| **FCALL_RO** function numkeys [key [key ...]] [arg [arg ...]] | Invokes a read-only function. |
| **FUNCTION** | A container for function commands. |

## Connections

| Command | What it does |
|---|---|
| **PING** [message] | Returns the server's liveliness response. |
| **ECHO** message | Returns the given string. |
| **HELLO** [protover [AUTH username password] [SETNAME clientname]] | Handshakes with the server. |
| **AUTH** [username] password | Authenticates the connection. |
| **QUIT** | Closes the connection. |
| **RESET** | Resets the connection. |
| **SELECT** index | Changes the selected database. |
| **CLIENT** | A container for client connection commands. |
| **READONLY** | Enables read-only queries for a connection to a Valkey replica node. |
| **READWRITE** | Enables read-write queries for a connection to a Valkey replica node. |
| **ASKING** | Says that the next command is about a hash slot that is moving here. |

## The server

| Command | What it does |
|---|---|
| **DBSIZE** | Returns the number of keys in the database. |
| **FLUSHDB** [ASYNC \| SYNC] | Remove all keys from the current database. |
| **FLUSHALL** [ASYNC \| SYNC] | Removes all keys from all databases. |
| **SWAPDB** index1 index2 | Swaps two databases. |
| **MEMORY** | A container for memory diagnostics commands. |
| **COMMAND** | Returns detailed information about all commands. |
| **INFO** [section [section ...]] | Returns information and statistics about the server. |
| **CONFIG** | A container for server configuration commands. |
| **TIME** | Returns the server time. |
| **SAVE** | Synchronously saves the database(s) to disk. |
| **BGSAVE** [SCHEDULE] | Asynchronously saves the database(s) to disk. |
| **BGREWRITEAOF** | Asynchronously rewrites the append-only file to disk. |
| **REKEY** | Ends a change of the main key: from then on only the one that the settings name opens the encrypted files. |
| **LASTSAVE** | Returns the Unix timestamp of the last successful save to disk. |
| **SHUTDOWN** [[NOSAVE \| SAVE] [NOW] [FORCE] [SAFE] [FAILOVER] \| ABORT] | Synchronously saves the database(s) to disk and shuts down the server. |
| **DEBUG** | A container for debugging commands. |
| **SLOWLOG** | A container for slow log commands. |
| **COMMANDLOG** | The logs of commands that took long, asked for much or answered with much. |
| **LATENCY** | A container for latency diagnostics commands. |
| **MONITOR** | Listens for all requests received by the server in real-time. |
| **ROLE** | Returns the replication role. |
| **REPLICAOF** host port \| NO ONE | Makes this server a copy of another one, or lets it stand on its own again. |
| **SLAVEOF** host port \| NO ONE | The old name of REPLICAOF. |
| **FAILOVER** [TO host port [FORCE]] [TIMEOUT milliseconds] \| ABORT | Hands over to one of the replicas, once it has everything, and follows it from then on. |
| **SENTINEL** subcommand [argument ...] | Asks or tells a server that was started with --sentinel. Other servers do not have this command. |
| **FOLLOW** version port epoch us sum [address] | Used by a replica to get the log of this server. |
| **ACL** | A container for Access List Control commands. |
| **CLUSTER** | A container for Cluster commands. |
| **MODULE** | A container for module commands. |

## Only in the log

What some commands become in the log, and what `bloodkv sql` tells the server about tables. `HISTORY` and `MONITOR` may show them. `COMMAND LIST` leaves them out: for each of them there is one that people use.

| Command | What it does |
|---|---|
| **TOPK._ADD_SEEDED** key seed item [item ...] | TOPK.ADD with a given start of chance. This is how Redis tells its replicas what to do. |
| **TOPK._INCRBY_SEEDED** key seed item increment [item increment ...] | TOPK.INCRBY with a given start of chance. This is how Redis tells its replicas what to do. |
| **TDIGEST._READ_ADD** key value [value ...] 🩸 | TDIGEST.ADD to a t-digest that was read before. The log says it this way, as reading sorts the numbers. |
| **TS._WITH** settings numkeys key [key ...] command [argument ...] 🩸 | A command on time series together with all keys that it looked at. Only the log says it this way. |
| **TABLE._MAKE** key &lt;NX \| ANY&gt; head [rows part ...] 🩸 | A table with the parts that SQL has packed. Internal: this is what CREATE TABLE becomes in the log. |
| **TABLE._CHANGE** key mark [OF count mark] [HEAD head] [CUT from count mark n [rows part ...] ...] [ADD n [rows part ...]] 🩸 | Puts parts of a table in the place of others or behind them, unless somebody has changed those in the meantime. Internal: this is what INSERT, UPDATE and DELETE become in the log. |
