"""Embedded Qdrant saves points in WAL mode, and they are all there after reopening."""


def test_embedded_storage_uses_wal_and_keeps_points(config, docs):
    from citefind.indexer import run_complete_index
    from citefind.storage import close_storage, create_storage

    run_complete_index([str(docs)], config)
    qdrant, catalog = create_storage(config)
    st = qdrant.client._client.collections[qdrant.collection_name].storage.storage
    assert st.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    count = qdrant.client.count(qdrant.collection_name).count
    assert count > 0
    close_storage()
    qdrant, _ = create_storage(config)
    assert qdrant.client.count(qdrant.collection_name).count == count
