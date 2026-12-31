"""Libraries that ask MODULE LIST for a search from some version on, and give up without one."""
import os, warnings
warnings.filterwarnings("ignore")
import numpy, redis, redisvl
from importlib.metadata import version
from langchain_community.vectorstores import Redis
from langchain_community.vectorstores.redis import RedisText
from langchain_core.embeddings import Embeddings
from llama_index.core.schema import TextNode
from llama_index.core.vector_stores.types import MetadataFilter, MetadataFilters, VectorStoreQuery
from llama_index.vector_stores.redis import RedisVectorStore
from redisvl.index import SearchIndex
from redisvl.query import VectorQuery
from redisvl.schema import IndexSchema
from words import WORDS, vector

port, n = int(os.environ["PORT"]), 0
url = "redis://localhost:%d" % port


def eq(got, want):
    global n
    n += 1
    assert got == want, (got, want)


class Counts(Embeddings):
    def embed_query(self, text): return vector(text)
    def embed_documents(self, texts): return [vector(t) for t in texts]


r = redis.Redis(port=port)
r.flushall()
texts = ["red apple", "green pear", "a boat at sea"]
s = Redis.from_texts(texts, Counts(), metadatas=[{"kind": "fruit"}, {"kind": "fruit"}, {"kind": "trip"}], redis_url=url, index_name="shelf")
eq([d.page_content for d in s.similarity_search("red apple", k=1)], ["red apple"])
eq([d.metadata["kind"] for d in s.similarity_search("a boat", k=1)], ["trip"])
eq({d.page_content for d in s.similarity_search("a boat", k=3, filter=RedisText("kind") == "fruit")}, {"red apple", "green pear"})
s.add_texts(["two boats"], metadatas=[{"kind": "trip"}])
again = Redis.from_existing_index(Counts(), index_name="shelf", schema=s.schema, redis_url=url)
eq(sorted(d.page_content for d in again.similarity_search("boat", k=2)), ["a boat at sea", "two boats"])
eq(Redis.drop_index("shelf", delete_documents=True, redis_url=url), True); eq(r.dbsize(), 0)

i = SearchIndex.from_dict({"index": {"name": "docs", "prefix": "docs"}, "fields": [
    {"name": "kind", "type": "tag"},
    {"name": "v", "type": "vector", "attrs": {"dims": len(WORDS), "algorithm": "hnsw", "distance_metric": "cosine"}}]}, redis_url=url)
i.create(overwrite=True)
i.load([{"id": t, "kind": k, "v": numpy.array(vector(t), "float32").tobytes()} for t, k in zip(texts, ["fruit", "fruit", "trip"])], id_field="id")
eq([d["id"] for d in SearchIndex.from_existing("docs", redis_url=url).query(VectorQuery(vector("pear"), "v", num_results=1))], ["docs:green pear"])

s = RedisVectorStore(IndexSchema.from_dict({"index": {"name": "notes", "prefix": "notes"}, "fields": [
    {"name": "id", "type": "tag"}, {"name": "doc_id", "type": "tag"}, {"name": "text", "type": "text"}, {"name": "kind", "type": "tag"},
    {"name": "vector", "type": "vector", "attrs": {"dims": len(WORDS), "algorithm": "hnsw", "distance_metric": "cosine"}}]}), redis_url=url)
s.add([TextNode(id_=t, text=t, embedding=vector(t), metadata={"kind": k}) for t, k in zip(texts, ["fruit", "fruit", "trip"])])
eq(s.query(VectorStoreQuery(vector("a boat"), 1)).ids, ["notes:a boat at sea"])
fruit = MetadataFilters(filters=[MetadataFilter(key="kind", value="fruit")])
eq(sorted(s.query(VectorStoreQuery(vector("a boat"), 3, filters=fruit)).ids), ["notes:green pear", "notes:red apple"])
print("langchain-community %s, llama-index-vector-stores-redis %s, redisvl %s: %d checks" % (version("langchain-community"), version("llama-index-vector-stores-redis"), redisvl.__version__, n))
