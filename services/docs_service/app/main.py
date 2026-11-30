import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import routes
from app.core.config import settings
from app.ingestion.embedder import initialize_embedding_model

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize resources on startup and cleanup on shutdown."""
    initialize_embedding_model()

    try:
        from pathlib import Path

        from app.ingestion.doc_sources import create_all_sample_docs
        from app.ingestion.embedder import VectorStore
        from app.ingestion.pipeline import DocumentIngestionPipeline

        vector_store = VectorStore()

        chunk_count = 0

        if vector_store.table_exists():
            stats = vector_store.get_table_stats()
            chunk_count = stats.get("count", 0)

        if chunk_count == 0:
            logger.info("Empty documentation corpus, starting auto-ingestion...")

            base_dir = Path(settings.docs_raw_path)
            docs_paths = create_all_sample_docs(base_dir)

            pipeline = DocumentIngestionPipeline()

            base_urls = {
                "kubernetes": "https://kubernetes.io/docs",
                "python": "https://docs.python.org/3",
                "docker": "https://docs.docker.com",
            }

            total_chunks = 0

            for doc_source, doc_path in docs_paths.items():
                response = pipeline.ingest_directory(
                    directory_path=doc_path,
                    base_url=base_urls[doc_source],
                    doc_version="latest",
                    recursive=True,
                    force_reindex=False,
                )

                total_chunks += response.chunks_created

                logger.info(
                    f"Auto-ingested {doc_source}: "
                    f"{response.chunks_created} chunks"
                )

            logger.info(
                f"Auto-ingestion complete: {total_chunks} total chunks"
            )

        else:
            logger.info(
                f"Existing corpus contains {chunk_count} chunks. "
                "Skipping auto-ingestion."
            )

    except Exception:
        logger.exception("Error during automatic documentation ingestion")
        raise

    yield
app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(routes.router)


@app.get("/")
async def root():
    return {
        "service": settings.app_name,
        "status": "running",
        "version": "0.1.0",
    }


@app.get("/health")
async def health():
    return {"status": "healthy"}
