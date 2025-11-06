import chromadb, os, json
from chromadb.config import Settings
from .embeddings import embed_texts

DB_PATH = os.getenv("VECTOR_DB_PATH", "./data/vectordb")

# Use PersistentClient to actually save data to disk
client = chromadb.PersistentClient(path=DB_PATH)
COLL = client.get_or_create_collection(name="faq", embedding_function=None)

def load_faq(path="./data/clinic_info.json"):
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        items = json.load(f)
    if not items:
        return
    texts = [f"{x['category']} :: {x['q']} :: {x['a']}" for x in items]
    embs = embed_texts(texts)
    ids = [f"faq-{i}" for i in range(len(items))]
    COLL.upsert(ids=ids, embeddings=embs, metadatas=items, documents=texts)

def search_faq(query, k=3):
    q_emb = embed_texts([query])[0]
    res = COLL.query(query_embeddings=[q_emb], n_results=k)
    docs = []
    for meta in res.get("metadatas", [[]])[0]:
        docs.append(meta)
    return docs
