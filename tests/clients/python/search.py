"""Libraries for vectors, caches, states of agents and documents, which send FT.* and JSON.* themselves."""
import os, warnings

port, n = int(os.environ["PORT"]), 0
url = os.environ["REDIS_OM_URL"] = "redis://localhost:%d" % port  # redis-om reads it when it is loaded
warnings.filterwarnings("ignore")
from importlib.metadata import version
import redis, redis_om, redisvl
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import Generation
from langchain_redis import RedisCache, RedisChatMessageHistory, RedisConfig, RedisSemanticCache, RedisVectorStore
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.redis import RedisSaver
from langgraph.store.redis import RedisStore
from redisvl.extensions.cache.llm import SemanticCache
from redisvl.extensions.router import Route, SemanticRouter
from redisvl.index import SearchIndex
from redisvl.query import CountQuery, FilterQuery, HybridQuery, TextQuery, VectorQuery, VectorRangeQuery
from redisvl.query.filter import Num, Tag
from redisvl.redis.connection import supports_svs
from redisvl.utils.vectorize import CustomTextVectorizer
from words import WORDS, vector

r = redis.Redis(port=port)


def eq(got, want):
    global n
    n += 1
    assert got == want, (got, want)


class Counts(Embeddings):
    def embed_query(self, text): return vector(text)
    def embed_documents(self, texts): return [vector(t) for t in texts]


def with_redisvl():
    turn = CustomTextVectorizer(vector, embed_many=lambda ts, **_: [vector(t) for t in ts])
    i = SearchIndex.from_dict({"index": {"name": "docs", "prefix": "docs", "storage_type": "json"}, "fields": [
        {"name": "kind", "type": "tag"}, {"name": "price", "type": "numeric"}, {"name": "text", "type": "text"},
        {"name": "v", "type": "vector", "attrs": {"dims": len(WORDS), "algorithm": "hnsw", "distance_metric": "cosine", "datatype": "float32"}}]}, redis_url=url)
    i.create(overwrite=True)
    texts = [("red apple", "fruit", 1), ("green pear", "fruit", 2), ("a boat at sea", "trip", 90)]
    i.load([{"text": t, "kind": k, "price": p, "v": vector(t)} for t, k, p in texts])
    eq([d["text"] for d in i.query(VectorQuery(vector("pear"), "v", ["text"], num_results=1))], ["green pear"])
    eq([d["text"] for d in i.query(VectorQuery(vector("boat"), "v", ["text"], Tag("kind") == "fruit", num_results=5))].count("a boat at sea"), 0)
    eq(len(i.query(VectorRangeQuery(vector("red apple"), "v", ["text"], distance_threshold=0.1))), 1)
    eq([d["text"] for d in i.query(FilterQuery((Num("price") > 1) & (Tag("kind") == "fruit"), ["text"]))], ["green pear"])
    eq([d["text"] for d in i.query(TextQuery("boat", "text", return_fields=["text"]))], ["a boat at sea"])
    eq(i.query(CountQuery(Tag("kind") == "fruit")), 2)
    # Words and a vector in one question: the apple has the word and is as far as the pear, the boat is near.
    both = lambda **more: i.query(HybridQuery("a red one", "text", vector("boat sea"), "v", return_fields=["text"], yield_combined_score_as="best", **more))
    eq([(d["text"], round(float(d["best"]), 4)) for d in both()], [("red apple", 0.0325), ("a boat at sea", 0.0323), ("green pear", 0.032)])
    got = both(combination_method="LINEAR", linear_alpha=0.1, yield_text_score_as="words", yield_vsim_score_as="near", num_results=2)
    eq([d["text"] for d in got], ["a boat at sea", "red apple"])
    for d in got: eq(round(float(d["best"]), 4), round(0.1 * float(d["words"]) + 0.9 * float(d["near"]), 4))
    eq([d["text"] for d in both(vector_search_method="RANGE", range_radius=0.1, range_epsilon=0.1, combination_method="RRF")], ["a boat at sea", "red apple", "green pear"])
    eq([d["text"] for d in both(vector_search_method="KNN", knn_ef_runtime=50, filter_expression=Tag("kind") == "fruit")], ["red apple", "green pear"])
    eq(SearchIndex.from_existing("docs", redis_url=url).schema.field_names, i.schema.field_names)
    # SVS-VAMANA is not there, and it does not take it.
    eq(supports_svs(r), False)
    c = SemanticCache(name="answers", vectorizer=turn, distance_threshold=0.1, redis_url=url)
    c.store("red apple", "one a day")
    eq([a["response"] for a in c.check("a red apple")], ["one a day"]); eq(c.check("boat at sea"), [])
    s = SemanticRouter("ways", [Route(name="fruit", references=["apple", "pear"], distance_threshold=0.6), Route(name="trip", references=["boat", "sea"], distance_threshold=0.6)], turn, redis_url=url, overwrite=True)
    eq([s("a boat").name, s("green pear").name], ["trip", "fruit"])


def with_langchain():
    s = RedisVectorStore(Counts(), RedisConfig(index_name="shelf", redis_url=url, metadata_schema=[{"name": "kind", "type": "tag"}]))
    ids = s.add_documents([Document("red apple", metadata={"kind": "fruit"}), Document("a boat at sea", metadata={"kind": "trip"})])
    eq([d.page_content for d in s.similarity_search("apple", k=1)], ["red apple"])
    eq([d.page_content for d in s.similarity_search("apple", k=5, filter=Tag("kind") == "trip")], ["a boat at sea"])
    s.delete(ids[:1]); eq([d.page_content for d in s.similarity_search("apple", k=5)], ["a boat at sea"])
    for c in (RedisCache(url), RedisSemanticCache(Counts(), url, distance_threshold=0.1)):
        c.update("red apple", "llm", [Generation(text="one a day")])
        eq([g.text for g in c.lookup("red apple", "llm")], ["one a day"]); eq(c.lookup("boat", "llm"), None)
    h = RedisChatMessageHistory("talk", redis_url=url)
    h.add_messages([HumanMessage("hello"), AIMessage("red apple")])
    eq([m.content for m in h.messages], ["hello", "red apple"]); eq(len(h.search_messages("apple")), 1)
    h.clear(); eq(h.messages, [])


def with_langgraph():
    with RedisSaver.from_conn_string(url) as s:
        s.setup()
        at = {"configurable": {"thread_id": "1", "checkpoint_ns": ""}}
        for step in range(3):
            c = empty_checkpoint(); c["channel_values"] = {"step": step}
            at = s.put(at, c, {"source": "loop", "step": step, "writes": {}}, {})
        s.put_writes(at, [("step", 9)], "task")
        of = {"configurable": {"thread_id": "1", "checkpoint_ns": ""}}
        got = s.get_tuple(of)
        eq((got.metadata["step"], [w[2] for w in got.pending_writes]), (2, [9])); eq(len(list(s.list(of))), 3)
        s.delete_thread("1"); eq(s.get_tuple(of), None)
    with RedisStore.from_conn_string(url, index={"dims": len(WORDS), "embed": Counts(), "distance_type": "cosine"}) as s:
        s.setup()
        for k, t in ("a", "red apple"), ("b", "a boat at sea"): s.put(("notes", "joe"), k, {"text": t})
        eq(s.get(("notes", "joe"), "a").value, {"text": "red apple"})
        eq([x.key for x in s.search(("notes",), query="boat", limit=1)], ["b"]); eq(s.list_namespaces(prefix=("notes",)), [("notes", "joe")])


class Address(redis_om.EmbeddedJsonModel, index=True):
    city: str = redis_om.Field(index=True)


class Person(redis_om.JsonModel, index=True):
    name: str = redis_om.Field(index=True)
    age: int = redis_om.Field(index=True, sortable=True)
    about: str = redis_om.Field(index=True, full_text_search=True)
    home: Address


class Boat(redis_om.HashModel, index=True):
    name: str = redis_om.Field(index=True)
    length: int = redis_om.Field(index=True)


def with_redis_om():
    redis_om.Migrator().run()
    for name, age, about, city in ("Ann", 31, "likes red apples", "Rome"), ("Bob", 45, "has a boat", "Oslo"):
        Person(name=name, age=age, about=about, home=Address(city=city)).save()
    eq([p.name for p in Person.find(Person.age > 40).all()], ["Bob"])
    eq([p.name for p in Person.find((Person.home.city == "Rome") | (Person.about % "boat")).sort_by("age").all()], ["Ann", "Bob"])
    p = Person.find(Person.name == "Ann").first(); p.update(age=32); eq(Person.get(p.pk).age, 32)
    for name, length in ("Ida", 7), ("Sea", 12): Boat(name=name, length=length).save()
    eq([b.name for b in Boat.find(Boat.length < 10).all()], ["Ida"])


r.flushall()
with_redisvl(); with_langchain(); with_langgraph(); with_redis_om()
print("redisvl %s, langchain-redis %s, langgraph-checkpoint-redis %s, redis-om %s: %d checks" % (redisvl.__version__, *map(version, ("langchain-redis", "langgraph-checkpoint-redis", "redis-om")), n))
