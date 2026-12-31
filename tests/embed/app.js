// A file of SQLite and the log beside it, as an app leaves them while it runs: users in the first, and in the second another
// name for one of them, and orders.
const { inflateSync } = require("node:zlib");
module.exports = [
  "eNoLDvTJLElVSMsvyk0sUTBmYGJgYmJwUFBgYGBgBmImBgRgBGIWND4hwMygN3cGL0gx4xYGIBoFVABejGzi4uKMpSWJSTmppcWpRcVggsk5yNUxxFUhxNHJx1UBLKSRmaKQmVeSmp5apFBQlJmbWFSpkJ1aqZOXmJuqUJJaUaIJihsmxo8MjD+AxCgY/oCViZlB0CmfjZGZQdgxLw8AbSknAw==",
  "eNozr2drYtB9JMHAwMQAAj+aXjiEcR/ZLbq5jbszMJMNKMSILF5SF11sahG2OzjQJ7MkVSEtvyg3sUTBGKibiYnBQUEBqJQFiJkZEIAJKgYDjAyEAQuD3twZvCDNjEUMjFuAxIgHDkxs4pKSjLEliUk5qflFKalFxRCS2TnI1THEVSHE0cnHVQEiplFanFqkkJlXolOSX5KYo1CUmpij6cXIJi4uzlgKNgGkoBhMMKHoBwtpZKaANKemAw0pKMrMTSyqVMhOrdTJS8xNVShJrSjRhMYrPF38l5r+LGYXow8kzj4wMP4AEqNg2AM2JmYGYaf8JDZGIO2YlwfN+8ywdLFK/fRiwZPvN0HSxRMGxk9AYhQMS8DDxMzIzuTABOUxgnj2PyA8APh0ZLM=",
].map((t) => inflateSync(Buffer.from(t, "base64")));
