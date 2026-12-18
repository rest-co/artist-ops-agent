from sqlalchemy import create_engine, inspect

from app.database import Base
from app.models import ChatMessage, WikiChunk, WikiDocumentLink


def test_rag_and_chat_tables_are_registered():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    tables = set(inspect(engine).get_table_names())

    assert "wiki_chunks" in tables
    assert "chat_messages" in tables
    assert "wiki_document_links" in tables


def test_wiki_document_link_stores_depth_one_relationship():
    link = WikiDocumentLink(parent_document_id=1, child_document_id=2, depth=1)

    assert link.parent_document_id == 1
    assert link.child_document_id == 2
    assert link.depth == 1


def test_wiki_chunk_and_chat_message_defaults():
    chunk = WikiChunk(
        document_id=1,
        snapshot_id=2,
        section="군 복무",
        content="군에서 복무했다.",
        chunk_index=0,
        embedding_json="[0.1, 0.2]",
        embedding_model="qwen3-embedding:0.6b",
    )
    message = ChatMessage(
        conversation_id="conversation-1",
        document_id=1,
        role="user",
        content="군 복무 내용 있어?",
    )

    assert chunk.section == "군 복무"
    assert message.conversation_id == "conversation-1"
