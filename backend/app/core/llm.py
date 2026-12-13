"""LangChain model factory: the only place that creates chat and embedding models.

Azure OpenAI is used when AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY are set; otherwise OpenAI
(OPENAI_API_KEY). Same models either way: gpt-6-luna for chat, text-embedding-3-small for embeddings.
"""
from functools import lru_cache

from langchain_openai import AzureChatOpenAI, AzureOpenAIEmbeddings, ChatOpenAI, OpenAIEmbeddings

from app.core.config import get_settings

DEFAULT_AZURE_API_VERSION = "2025-04-01-preview"


def _has(secret) -> bool:
    return secret is not None and bool(secret.get_secret_value())


def provider() -> str | None:
    """'azure', 'openai', or None when no key is configured."""
    s = get_settings()
    if s.azure_openai_endpoint.strip() and _has(s.azure_openai_api_key):
        return "azure"
    if _has(s.openai_api_key):
        return "openai"
    return None


def _azure_args() -> dict:
    s = get_settings()
    return {"azure_endpoint": s.azure_openai_endpoint.strip(), "api_key": s.azure_openai_api_key,
            "api_version": s.azure_openai_api_version.strip() or DEFAULT_AZURE_API_VERSION}


def _require() -> str:
    name = provider()
    if name is None:
        raise RuntimeError("No AI key set: add AZURE_OPENAI_ENDPOINT + AZURE_OPENAI_API_KEY to backend/.env")
    return name


@lru_cache
def get_chat_model() -> ChatOpenAI:
    """The one chat model (gpt-6-luna) used by every LLM step."""
    s = get_settings()
    if _require() == "azure":
        return AzureChatOpenAI(azure_deployment=s.azure_openai_chat_deployment, **_azure_args(),
                               timeout=120, max_retries=2)
    return ChatOpenAI(model=s.openai_model, api_key=s.openai_api_key, timeout=120, max_retries=2)


@lru_cache
def get_embeddings() -> OpenAIEmbeddings:
    s = get_settings()
    if _require() == "azure":
        return AzureOpenAIEmbeddings(azure_deployment=s.azure_openai_embedding_deployment,
                                     model=s.openai_embedding_model, **_azure_args())
    return OpenAIEmbeddings(model=s.openai_embedding_model, api_key=s.openai_api_key)


def llm_available() -> bool:
    """True when an AI key is configured (LLM steps run); False → no-LLM fallbacks are used."""
    return provider() is not None


def load_prompt(name: str, with_system: bool = True) -> str:
    """Prompt text from backend/prompts/<name>.txt, prefixed with the shared system rules."""
    folder = get_settings().prompts_dir
    task = (folder / f"{name}.txt").read_text(encoding="utf-8").strip()
    if not with_system:
        return task
    return (folder / "system.txt").read_text(encoding="utf-8").strip() + "\n\n" + task
