
/* ---- all of it in one call ---- */
#ifndef BLOODKV_SQL
#define BLOODKV_SQL

#include <stdlib.h>
#include "bloodkv.h"

/* Asks a question about the keys of `db` and about files: SQL, or {"query": "SELECT ... ?", "params": [5]}. The answer is
   what the command SQL of the server says in RESP3, a map with "columns", "types" and "rows". If it begins with '!' it is
   an error: how long, and in the next line what is wrong. Give it to free(). NULL: no memory, or no such database. */
static inline uint8_t *bkv_sql(uint64_t db, const char *question, size_t size, size_t *length) {
    uint64_t brake, rest, n = 0, ask = bks_ask((const uint8_t *)question, size, &brake);
    uint8_t *brought = NULL, *answer = NULL;
    int64_t got = 0;
    int32_t step;
    while ((step = bks_step(ask, brought, (size_t)got, &n)) == 1) {
        uint8_t *errand = (uint8_t *)malloc(n);
        free(brought);
        brought = NULL;
        got = errand && bks_take(ask, errand, n) > 0 ? bkv_serve(db, errand, n, NULL, 0, &rest) : -1;
        free(errand);
        if (got < 0 || !(brought = (uint8_t *)malloc((size_t)got))) break;
        bkv_take(rest, brought, (size_t)got);
    }
    if (step == 2 && (answer = (uint8_t *)malloc(n + 1))) {
        bks_take(ask, answer, n);
        answer[n] = 0;
        *length = n;
    }
    free(brought);
    bks_end(ask);
    return answer;
}

#endif /* BLOODKV_SQL */
