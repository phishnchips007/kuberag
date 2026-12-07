"""SQL paths against a fake connection: checks which statements run, not Postgres itself."""

import pytest

from kuberag import embeddings, ingest, store


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.conn.statements.append((" ".join(sql.split()), params))

    def executemany(self, sql, rows):
        for params in rows:
            self.execute(sql, params)

    def fetchone(self):
        return self.conn.fetchone_result

    def fetchall(self):
        return self.conn.fetchall_result


class FakeConnection:
    def __init__(self, fetchall_result=(), fetchone_result=(False,)):
        self.statements = []
        self.fetchall_result = list(fetchall_result)
        self.fetchone_result = fetchone_result

    def cursor(self):
        return FakeCursor(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


LEGACY = {"id": "bigint", "filename": "text", "content": "text", "embedding": "vector(1536)"}
ENHANCED = {
    "source_key": "text",
    "source_etag": "text",
    "chunk_index": "integer",
    "content": "text",
    "embedding": "vector(1536)",
    "metadata": "jsonb",
}


def test_schema_variant_detection():
    assert store.schema_variant(LEGACY) == "legacy"
    assert store.schema_variant(ENHANCED) == "enhanced"
    assert store.schema_variant({"content": "text"}) == "unsupported"


def test_unsafe_table_name_is_rejected(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(store, "settings", lambda: SimpleNamespace(table="x; DROP TABLE y"))
    with pytest.raises(ValueError):
        store.table_name()


def test_legacy_replace_deletes_then_inserts():
    conn = FakeConnection()
    store.replace_chunks(
        conn,
        "legacy",
        bucket="b",
        key="runbooks/a.md",
        etag="e",
        chunks=["one", "two"],
        vectors=["[1]", "[2]"],
    )
    sql = [s for s, _ in conn.statements]
    assert sql[0].startswith("DELETE FROM runbook_chunks WHERE filename")
    assert len(sql) == 3 and all(s.startswith("INSERT") for s in sql[1:])


def test_enhanced_replace_records_etag_and_index():
    conn = FakeConnection()
    store.replace_chunks(
        conn,
        "enhanced",
        bucket="b",
        key="runbooks/a.md",
        etag="e1",
        chunks=["one"],
        vectors=["[1]"],
    )
    _, params = conn.statements[1]
    assert params[:4] == ("runbooks/a.md", "e1", 0, "one")


def test_unsupported_schema_raises():
    with pytest.raises(RuntimeError):
        store.replace_chunks(
            FakeConnection(), "unsupported", bucket="b", key="k", etag="e", chunks=[], vectors=[]
        )


def test_has_version_only_on_enhanced():
    assert store.has_version(FakeConnection(fetchone_result=(True,)), "legacy", "k", "e") is False
    assert store.has_version(FakeConnection(fetchone_result=(True,)), "enhanced", "k", "e") is True


def test_nearest_chunks_uses_cosine_distance_and_maps_rows():
    conn = FakeConnection(fetchall_result=[("runbooks/oomkilled.md", 7, "text", 0.81)])
    rows = store.nearest_chunks(conn, "legacy", "[0.1]", 4)
    sql, params = conn.statements[0]
    assert "1 - (embedding <=> %s::vector) AS similarity" in sql
    assert "ORDER BY embedding <=> %s::vector" in sql
    assert params == ("[0.1]", "[0.1]", 4)
    assert rows == [
        {
            "source_key": "runbooks/oomkilled.md",
            "chunk_index": 7,
            "content": "text",
            "similarity": 0.81,
        }
    ]


def test_to_pgvector_literal():
    assert embeddings.to_pgvector([1, 0.5]) == "[1.0,0.5]"


class FakeBody:
    def read(self):
        return b"# Title\n\nBody text."


class FakeS3:
    def get_object(self, Bucket, Key):
        return {"Body": FakeBody(), "ETag": '"etag-from-s3"'}


def test_ingest_object_end_to_end_with_fakes(monkeypatch):
    conn = FakeConnection(fetchall_result=list(LEGACY.items()))
    monkeypatch.setattr(ingest, "_s3_client", lambda: FakeS3())
    monkeypatch.setattr(store, "connect", lambda: conn)
    monkeypatch.setattr(embeddings, "embed", lambda texts: [[0.0, 1.0] for _ in texts])

    result = ingest.ingest_object("kuberag-runbooks-01", "runbooks/a.md")

    assert result == {"key": "runbooks/a.md", "status": "ingested", "chunks": 1}
    inserts = [p for s, p in conn.statements if s.startswith("INSERT")]
    assert inserts == [("runbooks/a.md", "# Title\n\nBody text.", "[0.0,1.0]")]


def test_unchanged_file_is_not_re_embedded_on_enhanced_schema(monkeypatch):
    conn = FakeConnection(fetchall_result=list(ENHANCED.items()), fetchone_result=(True,))
    monkeypatch.setattr(ingest, "_s3_client", lambda: FakeS3())
    monkeypatch.setattr(store, "connect", lambda: conn)

    def must_not_embed(texts):
        raise AssertionError("embedding is a paid call and should be skipped")

    monkeypatch.setattr(embeddings, "embed", must_not_embed)
    assert ingest.ingest_object("kuberag-runbooks-01", "runbooks/a.md")["status"] == "unchanged"
