"""Shared transport settings for the local Ollama service."""
import ollama


def local_client(timeout):
    return ollama.Client(host="http://127.0.0.1:11434", timeout=timeout,
                         trust_env=False, follow_redirects=False)


def close_client(client):
    # The pinned SDK exposes close() only on its underlying HTTP client.
    close = getattr(client, "close", None) or getattr(getattr(client, "_client", None), "close", None)
    if close:
        close()
