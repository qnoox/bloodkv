#include <hiredis.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

static int n;
static void ok(int x, const char *what) { n++; if (!x) { fprintf(stderr, "failed: %s\n", what); exit(1); } }
#define DO(...) (r = redisCommand(c, __VA_ARGS__), ok(r != NULL, "an answer"), r)

int main(void) {
    int port = atoi(getenv("PORT"));
    redisContext *c = redisConnect("127.0.0.1", port), *w = redisConnect("127.0.0.1", port);
    redisReply *r;
    ok(c && !c->err, "connect");
    DO("FLUSHALL");
    ok(!strcmp(DO("SET k %s", "two words")->str, "OK"), "set");
    ok(!strcmp(DO("GET k")->str, "two words"), "get");
    DO("SET b %b", "\0\r\n\xff", (size_t)4);
    ok(DO("GET b")->len == 4 && !memcmp(r->str, "\0\r\n\xff", 4), "any bytes");
    ok(DO("GET nothing")->type == REDIS_REPLY_NIL, "nil");
    for (int i = 0; i < 1000; i++) redisAppendCommand(c, "INCR n");
    for (int i = 0; i < 1000; i++) { ok(redisGetReply(c, (void **)&r) == REDIS_OK && r->integer == i + 1, "pipeline"); freeReplyObject(r); }
    n -= 999;
    DO("RPUSH l 1 2 3");
    ok(DO("LRANGE l 0 -1")->elements == 3 && !strcmp(r->element[2]->str, "3"), "list");
    DO("MULTI"); DO("SET t 1"); DO("INCR t");
    ok(DO("EXEC")->elements == 2 && r->element[1]->integer == 2, "transaction");
    ok(DO("EVAL %s 1 k 41", "return ARGV[1] + 1")->integer == 42, "script");
    ok(DO("LPUSH k 1")->type == REDIS_REPLY_ERROR && !strncmp(r->str, "WRONGTYPE", 9), "error");
    r = redisCommand(w, "SUBSCRIBE news");
    ok(!strcmp(r->element[0]->str, "subscribe"), "subscribe");
    ok(DO("PUBLISH news hi")->integer == 1, "publish");
    ok(redisGetReply(w, (void **)&r) == REDIS_OK && !strcmp(r->element[2]->str, "hi"), "message");
    ok(DO("HELLO 3")->type == REDIS_REPLY_MAP, "RESP3");
    DO("HSET h a 1");
    ok(DO("HGETALL h")->type == REDIS_REPLY_MAP && !strcmp(r->element[1]->str, "1"), "map");
    ok(DO("ZADD z 1.5 a")->integer == 1 && DO("ZSCORE z a")->type == REDIS_REPLY_DOUBLE && r->dval == 1.5, "double");
    ok(DO("HISTORY k")->elements >= 1, "history");
    printf("hiredis %d.%d.%d: %d checks\n", HIREDIS_MAJOR, HIREDIS_MINOR, HIREDIS_PATCH, n);
    return 0;
}
