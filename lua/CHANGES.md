# Changes to Blood's `pkg/lua`

This is `pkg/lua` of [Blood](https://github.com/anomalyco/blood) v0.0.23 with a few additions, all in `vm.blood`, `types.blood`, `stdlib.blood`, `parser.blood` and `format.blood`:

- **`Host.tick`** is asked every 50,000 steps whether to go on, so that a script that never ends can be stopped, and others be served meanwhile.
- **Errors say where.** They carry the name of the source and the line, and name the variable that was nil, in the words of Lua 5.1: programs look for them.
- **`Vm.define`** loads a script as a function to be called again and again. Tables can be frozen, so that one script cannot change what the next one finds.
- **Tables that contain themselves** can be turned into replies, with an error in the place where they would repeat.

`README.md` is the original's.
