/* SQL as C sees it, with nothing but the two headers: sql FOLDER */
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include "bloodkv-sql.h"

static int checks;
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } checks++; } while (0)
#define SAYS(q, r) do { char *a = sql(db, q); if (strcmp(a, r)) { fprintf(stderr, "line %d: %s\n", __LINE__, a); exit(1); } free(a); checks++; } while (0)

static uint64_t db;

static char *sql(uint64_t db, const char *q) {
    size_t n = 0;
    char *a = (char *)bkv_sql(db, q, strlen(q), &n);
    CHECK(a && strlen(a) == n && !bkv_last_trap_code() && !bks_last_trap_code());
    return a;
}

static void run(const char *cmds) {
    uint8_t out[4096];
    uint64_t rest;
    CHECK(bkv_run(db, (const uint8_t *)cmds, strlen(cmds), out, sizeof out, &rest) > 0 && !rest && out[0] != '-');
}

/* Each asks and writes, and 64 KB of stack are few. */
static void *work(void *arg) {
    char q[200];
    size_t n;
    for (int i = 0; i < 20; i++) {
        snprintf(q, sizeof q, "{\"query\": \"INSERT INTO t VALUES (?, ?)\", \"params\": [%d, %d]}", (int)(size_t)arg, i);
        uint8_t *a = bkv_sql(db, q, strlen(q), &n);
        if (!a || a[0] == '!') return a;
        free(a);
    }
    return NULL;
}

int main(int argc, char **argv) {
    if (argc < 2) return 2;
    uint64_t rest;
    db = bkv_open((const uint8_t *)argv[1], strlen(argv[1]), 0, &rest);
    CHECK(db);
    run("HSET user:1 name Ana age 31\r\nHSET user:2 name Bo age 25\r\n");
    SAYS("SELECT name, age FROM hashes('user:*') WHERE age > 30", "%3\r\n$7\r\ncolumns\r\n*2\r\n$4\r\nname\r\n$3\r\nage\r\n$5\r\ntypes\r\n*2\r\n$7\r\nVARCHAR\r\n$6\r\nBIGINT\r\n$4\r\nrows\r\n*1\r\n*2\r\n$3\r\nAna\r\n:31\r\n");
    SAYS("{\"query\": \"SELECT count(*) AS n FROM keys() WHERE type = $t\", \"params\": {\"t\": \"hash\"}}", "%3\r\n$7\r\ncolumns\r\n*1\r\n$1\r\nn\r\n$5\r\ntypes\r\n*1\r\n$6\r\nBIGINT\r\n$4\r\nrows\r\n*1\r\n*1\r\n:2\r\n");
    char *a = sql(db, "SELECT nope\nFROM hashes('user:*')");
    CHECK(a[0] == '!' && strstr(a, "ERR Binder Error") && strstr(a, "LINE 1: SELECT nope\n               ^"));
    free(a);
    free(sql(db, "CREATE TABLE t (who INT, i INT)"));

    pthread_t t[8];
    pthread_attr_t small;
    pthread_attr_init(&small);
    pthread_attr_setstacksize(&small, 512 << 10);
    for (size_t i = 0; i < 8; i++) CHECK(!pthread_create(&t[i], &small, work, (void *)i));
    for (int i = 0; i < 8; i++) { void *bad; pthread_join(t[i], &bad); if (bad) fprintf(stderr, "%s\n", (char *)bad); CHECK(!bad); }
    a = sql(db, "SELECT count(*), count(DISTINCT who * 100 + i) FROM t");
    CHECK(strstr(a, "*2\r\n:160\r\n:160\r\n"));
    free(a);

    /* step by step, wrong numbers, and a question that nobody wants to hear the end of */
    uint64_t brake, n;
    uint64_t ask = bks_ask((const uint8_t *)"SELECT 1", 8, &brake);
    CHECK(ask && brake && bks_step(ask, NULL, 0, &n) == 2 && n > 10);
    uint8_t out[8];
    CHECK(bks_take(ask, out, sizeof out) == (int64_t)n);
    CHECK(bks_stop(brake) == 0 && bks_end(ask) == 0 && bks_end(ask) == -1 && bks_stop(brake) == -1 && bks_step(ask, NULL, 0, &n) == 0 && bks_take(ask, out, 8) == -1);
    ask = bks_ask((const uint8_t *)"FROM keys()", 11, &brake);
    CHECK(bks_step(ask, NULL, 0, &n) == 1 && bks_end(ask) == 0);
    CHECK(bkv_serve(12345, out, 8, NULL, 0, &rest) == -1);
    CHECK(bkv_serve(db, (const uint8_t *)"nonsense", 8, out, sizeof out, &rest) > 8 && rest && bkv_take(rest, out, 0) > 8);
    CHECK(!bkv_close(db) && !bkv_sql(db, "FROM keys()", 11, &n));
    printf("%d checks\n", checks);
    return 0;
}
