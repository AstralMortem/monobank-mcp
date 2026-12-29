"""Turn text into vectors with a local model, so that passages can be found by meaning."""

import asyncio
import os
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import cache

import numpy as np
from fastembed import TextEmbedding
from fastembed.common.model_description import ModelSource, PoolingType

from monobank_mcp.config import DATA_DIR

# Changing the model makes the stored vectors useless: rename the `vectors` table in database.py as well.
MODEL = "Snowflake/snowflake-arctic-embed-m-v2.0"
QUERY_PREFIX = "query: "  # the model was trained with it; passages have no prefix

# One thread: the model is loaded once, and a search waits for at most one batch of the indexing.
worker = ThreadPoolExecutor(max_workers=1)


@cache
def model() -> TextEmbedding:
    # The 8-bit version is a quarter of the size. fastembed does not list this model, so describe it here.
    TextEmbedding.add_custom_model(
        MODEL,
        pooling=PoolingType.CLS,
        normalization=True,
        sources=ModelSource(hf=MODEL),
        dim=768,
        model_file="onnx/model_int8.onnx",
    )
    # Half of the cores, so that indexing does not freeze the computer.
    return TextEmbedding(MODEL, cache_dir=str(DATA_DIR / "models"), threads=max(1, (os.cpu_count() or 1) // 2))


def compute(texts: Sequence[str]) -> np.ndarray:
    return np.array(list(model().embed(texts)), dtype=np.float32)


async def embed(texts: Sequence[str]) -> np.ndarray:
    """Return one unit-length vector per text. The first call downloads the model."""
    return await asyncio.get_running_loop().run_in_executor(worker, compute, texts)
