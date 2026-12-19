from pgvector.sqlalchemy import Vector
from sqlalchemy import TIMESTAMP, Column, ForeignKey, Integer, String, Text, text

from database import Base

EMBED_DIM=768 # nomic-embed-text gives 768 numbers per text

class Document(Base):
    __tablename__="documents"

    id = Column(Integer, primary_key=True)
    filename = Column(String, nullable=False)
    owner = Column(String, nullable=False, server_default="demo")
    created_at = Column(TIMESTAMP(timezone=True), nullable=False,
                        server_default=text("now()"))


class Chunk(Base):
    __tablename__ = "chunks"

    id = Column(Integer, primary_key=True)
    document_id = Column(Integer,
                         ForeignKey("documents.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    position = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    embedding = Column(Vector(EMBED_DIM), nullable=False)