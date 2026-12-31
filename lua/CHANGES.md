# Changes to Blood's `pkg/lua`

This is `pkg/lua` of [Blood](https://github.com/anomalyco/blood) v0.0.23 with a few additions, in the files that were there and in a few new ones:

- **`Host.tick`** is asked every 50,000 steps whether to go on, so that a script that never ends can be stopped, and others be served meanwhile.
- **Errors say where.** They carry the name of the source and the line, and name the variable that was nil, in the words of Lua 5.1: programs look for them.
- **`Vm.define`** loads a script as a function to be called again and again. Tables can be frozen, so that one script cannot change what the next one finds.
- **Tables that contain themselves** can be turned into replies, with an error in the place where they would repeat.
- **A running script frees what it no longer uses.** Before, that happened only between two scripts, and a loop that made two million tables hit the memory limit. `collect_running` in `vm.blood` does it between two instructions, once there is twice as much as the last time. It waits while a built-in function such as `table.sort` calls back, since that may hold values in variables of its own.
- **Coroutines**, in `coro.blood`: a piece of the machine's own stack is put aside while one waits. `loadstring` and `load` take text only.
- **`Chunk.sites`**, in `reach.blood`, finds out before a program runs which commands it calls and with which keys, if that can be proven.
- **The code names the places of values.** The parser still writes for a stack; `place.blood` turns that into instructions like `add s, i` when a script is loaded, and `run.blood` runs them in two halves: a small loop for what is simple, and `step` for everything. Loops take a tenth to a fifth of the time they took. The parser's code stays for messages and for `reach.blood`.
- **`Host.brief`** hands the arguments of a call over as one text, if they are all texts and numbers, instead of a value for each.

`README.md` is the original's.
