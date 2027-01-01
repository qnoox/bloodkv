/* The C library as C sees it: embed FOLDER */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "bloodkv.h"

#define TEXT(s) (const uint8_t *)(s), strlen(s)
static int checks;
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } checks++; } while (0)

static uint64_t db;

static const char *ask(const char *cmds) {
    static _Thread_local uint8_t out[4096];
    uint64_t rest;
    int64_t n = bkv_run(db, TEXT(cmds), out, sizeof out - 1, &rest);
    CHECK(n >= 0 && rest == 0 && bkv_last_trap_code() == 0);
    out[n] = 0;
    return (const char *)out;
}

static void *count(void *arg) {
    uint8_t out[64];
    uint64_t rest;
    (void)arg;
    for (int i = 0; i < 5000; i++) if (bkv_run(db, TEXT("INCR n\r\n"), out, sizeof out, &rest) < 4) return (void *)1;
    return NULL;
}

int main(int argc, char **argv) {
    uint64_t rest, other;
    uint8_t out[256];
    if (argc < 2) return 2;

    /* memory only */
    db = bkv_open(NULL, 0, 0, &rest);
    CHECK(db && !rest);
    CHECK(!strcmp(ask("SET a 1\r\nINCR a\r\nGET a\r\n"), "+OK\r\n:2\r\n$1\r\n2\r\n"));
    CHECK(!strcmp(ask(""), ""));
    CHECK(!strncmp(ask("*1\r\n$4\r\nPI"), "-ERR", 4));
    CHECK(!strcmp(ask("PING\r\n"), "+PONG\r\n"));
    CHECK(!strncmp(ask("SAVE\r\n"), "-ERR this database lives in memory only", 39));
    CHECK(!strncmp(ask("NOSUCH\r\n"), "-ERR unknown command", 20));

    /* a reply that does not fit waits for whoever fetches it */
    ask("SETRANGE big 999999 x\r\n");
    int64_t n = bkv_run(db, TEXT("GET big\r\n"), out, sizeof out, &rest);
    CHECK(n == 1000000 + 12 && rest);
    CHECK(bkv_take(rest, out, sizeof out) == n);
    uint8_t *big = malloc(n);
    CHECK(bkv_take(rest, big, n) == n && !memcmp(big, "$1000000\r\n", 10) && big[n - 3] == 'x');
    CHECK(bkv_take(rest, big, n) == -1);
    free(big);

    /* threads take turns */
    pthread_t t[8];
    for (int i = 0; i < 8; i++) pthread_create(&t[i], NULL, count, NULL);
    for (int i = 0; i < 8; i++) { void *bad; pthread_join(t[i], &bad); CHECK(!bad); }
    CHECK(!strcmp(ask("GET n\r\n"), "$5\r\n40000\r\n"));
    CHECK(bkv_close(db) == 0 && bkv_close(db) == -1);
    CHECK(bkv_run(db, TEXT("PING\r\n"), out, sizeof out, &rest) == -1);
    CHECK(bkv_run(12345, TEXT("PING\r\n"), out, sizeof out, &rest) == -1);

    /* files */
    db = bkv_open(TEXT(argv[1]), 0, &rest);
    CHECK(db);
    CHECK(!strcmp(ask("SET kept yes\r\n"), "+OK\r\n"));
    other = bkv_open(TEXT(argv[1]), 0, &rest);
    CHECK(!other && rest);
    n = bkv_take(rest, out, sizeof out);
    CHECK(n > 0 && !strncmp((char *)out, "another program uses", 20));
    CHECK(bkv_sync(db) == 0 && bkv_close(db) == 0);
    db = bkv_open(TEXT(argv[1]), 1, &rest);
    CHECK(db && !strcmp(ask("GET kept\r\n"), "$3\r\nyes\r\n") && bkv_close(db) == 0);
    /* a key whose time is over comes back without an end, and the answer says so */
    snprintf((char *)out, sizeof out, "%s/late", argv[1]);
    db = bkv_open(TEXT((char *)out), 0, &rest);
    CHECK(db && !strcmp(ask("SET a x PX 30\r\n"), "+OK\r\n"));
    usleep(60000);
    CHECK(!strcmp(ask("EXISTS a\r\n"), ":0\r\n"));
    const char *id = strchr(strchr(ask("HISTORY a WITHIDS\r\n"), '$') + 1, '\n') + 1;
    snprintf((char *)out, sizeof out, "REVERT a %.*s\r\nPTTL a\r\nGET a\r\n", (int)strcspn(id, "\r"), id);
    CHECK(!strcmp(ask((char *)out), "+OK, without an expiry: the old one has passed\r\n:-1\r\n$1\r\nx\r\n") && bkv_close(db) == 0);
    /* a folder in a file */
    snprintf((char *)out, sizeof out, "%s/lock/folder", argv[1]);
    CHECK(!bkv_open(TEXT((char *)out), 0, &rest) && bkv_take(rest, out, sizeof out) > 0);
    printf("%d checks\n", checks);
    return 0;
}
