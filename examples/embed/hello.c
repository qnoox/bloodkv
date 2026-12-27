/* BloodKV inside a C program.
 *
 *     make lib
 *     cc examples/embed/hello.c -Ibuild build/libbloodkv.so -Wl,-rpath,$PWD/build -o hello && ./hello
 */
#include <stdio.h>
#include <string.h>
#include "bloodkv.h"

#define TEXT(s) (const uint8_t *)(s), strlen(s)

int main(void) {
    uint8_t out[1024];
    uint64_t rest;

    /* A folder keeps everything in files, with the past. An empty name would live in memory only. */
    uint64_t db = bkv_open(TEXT("hello-data"), 0, &rest);
    if (!db) {
        int64_t n = bkv_take(rest, out, sizeof out);
        fprintf(stderr, "%.*s\n", (int)n, out);
        return 1;
    }

    /* Commands can be plain lines. Values that may hold anything go in the Redis protocol's own form. */
    int64_t n = bkv_run(db, TEXT("SET greeting hello\r\nINCR visits\r\nGET greeting\r\n"), out, sizeof out, &rest);
    printf("%.*s", (int)n, out); /* +OK  :1  $5 hello */

    return bkv_close(db);
}
