# Examples

Each is one short file, and says at its top how to start it. Start a server first: `build/bloodkv`. For the pages `board.html` and `chat.html`, which you open from the disk, it has to be `build/bloodkv --http-origins null`: otherwise it turns away pages from elsewhere. Most examples need no packages at all: they speak HTTP, or the protocol itself.

Where it says `bloodkv` without a folder, the program has to be [where your shell finds it](../README.md#start).

<table>
<tr>
<td width="50%" valign="top">

**[`board.html`](board.html)** · a page without a backend

A board for several people at once. With the slider, everyone can see it as it was, and bring that back.

</td>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/board-dark.gif">
  <img src="../docs/images/board-light.gif" alt="Cards move in both of two windows. Then the slider in one goes back in time, and the board as it was is brought back.">
</picture>
</td>
</tr>
<tr>
<td valign="top">

**[`coffee.sql`](coffee.sql)** · SQL, no server

A notebook in a plain `.sql` file, which makes up its own data. `bloodkv open examples/coffee.sql` shows it in the browser, `bloodkv sql < examples/coffee.sql` in the terminal. More: [SQL](../docs/sql.md).

</td>
<td valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/notebook-dark.png">
  <img src="../docs/images/notebook-light.png" alt="A text, a number, and a question in SQL with a chart of what sells month by month">
</picture>
</td>
</tr>
<tr>
<td valign="top">

**[`failover.sh`](failover.sh)** · a shell

Three servers, three Sentinels, somebody who writes all the time, and a `kill -9`. How it works: [when a server fails](../docs/failover.md).

</td>
<td valign="top"><img src="../docs/images/failover.svg" alt="The first server is killed. After three seconds writing goes on with another one, and nothing that was confirmed is lost."></td>
</tr>
<tr>
<td valign="top">

**[`moving.sh`](moving.sh)** · a shell

From Redis or Valkey to BloodKV, while somebody writes all the time. How it works: [moving](../docs/moving.md).

</td>
<td valign="top"><img src="../docs/images/moving.svg" alt="BloodKV follows Redis, takes over, and writing goes on after a few milliseconds. No number is lost."></td>
</tr>
<tr>
<td valign="top">

**[`seats.php`](seats.php)** · PHP, no packages

Seats in a cinema. Nobody gets one twice, and one that somebody took but never paid for is free again by itself.

</td>
<td valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/seats-dark.png">
  <img src="../docs/images/seats-light.png" alt="A plan of the seats: free ones, sold ones, some that others are thinking about, and two that are yours">
</picture>
</td>
</tr>
<tr>
<td valign="top">

**[`leaderboard.go`](leaderboard.go)** · Go, no packages

Who leads, and who has been climbing? The same question, asked now and as of five seconds ago.

</td>
<td valign="top"><img src="../docs/images/leaderboard.svg" alt="Eight players with their scores, and how many places each has gone up or down"></td>
</tr>
<tr>
<td valign="top">

**[`search.py`](search.py)** · Python, no packages

A search that forgives typing errors, with filters. Plug in a language model, and it finds by meaning.

</td>
<td valign="top"><img src="../docs/images/search.svg" alt="A search for choclate cake finds the chocolate cake. One for spicy noodles finds those that take less than 20 minutes."></td>
</tr>
<tr>
<td valign="top">

**[`orders.rs`](orders.rs)** · Rust, no packages

Workers share orders, and none is lost when one of them dies. With a client of its own in thirty lines, for languages that have none.

</td>
<td valign="top"><img src="../docs/images/orders.svg" alt="Three workers make nine orders. Bob drops one and is gone, and somebody else makes it."></td>
</tr>
<tr>
<td valign="top">

**[`agent.py`](agent.py)** · Python, no packages

What an AI agent does with BloodKV as its memory. It spoils a note, and undoes that.

</td>
<td valign="top"><img src="../docs/images/agent.svg" alt="The calls of an agent: set, set, key_history, undo, get"></td>
</tr>
<tr>
<td valign="top">

**[`chat.html`](chat.html)** · a page without a backend

A chat that remembers the last hundred lines.

</td>
<td valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/chat-dark.png">
  <img src="../docs/images/chat-light.png" alt="Two people chat">
</picture>
</td>
</tr>
</table>

And without a picture:

| | |
|---|---|
| [`api.mjs`](api.mjs) | A web API with a rate limit and a cache that never stampedes. Node, no packages |
| [`worker.py`](worker.py) | A job queue: retries with growing pauses, jobs for later, dead ones. Python with `redis` |
| [`flags.rb`](flags.rb) | Switches for features, for some or for all, that take effect everywhere at once. Ruby, no packages |
| [`Visitors.java`](Visitors.java) | Counts the visitors of a website, in 12 KB a day however many there are. Java, no packages |
| [`deploy.sh`](deploy.sh) | Only one deployment at a time, whoever starts it and wherever. A shell |
| [`embed/`](embed) | The database inside a C or Python program |
| [`playground/`](playground) | The database inside a web page |

**Your language is missing?** An example in C#, Elixir, Kotlin, Swift, Zig or anything else is [very welcome](../CONTRIBUTING.md). One file, no packages if possible, something people really need, and a test in [`tests/behave/examples.py`](../tests/behave/examples.py).

The pictures come from the examples themselves: `python3 tools/pictures.py` makes them.
