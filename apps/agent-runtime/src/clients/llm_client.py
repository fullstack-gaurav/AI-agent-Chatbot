import threading
from typing import Any, Dict
from openai import OpenAI
from config.config import model_mapper
from execution.retry import RetryPolicy, bounded_timeout, retry_sync


class LLMClient:
    def __init__(
        self,
        timeout: float = 30.0,
        retry_policy: RetryPolicy = RetryPolicy(),
    ):
        self.timeout = timeout
        self.retry_policy = retry_policy
        self._clients: Dict[str, OpenAI] = {}
        self._lock = threading.Lock()

    def _get_client(self, model_type: str) -> OpenAI:
        with self._lock:
            client = self._clients.get(model_type)
            if client is None:
                api_key = model_mapper.get(model_type)
                if not api_key:
                    raise ValueError(f"No API key configured for model type '{model_type}'")
                client = OpenAI(api_key=api_key, timeout=self.timeout, max_retries=0)
                self._clients[model_type] = client
            return client

    def create_response(
        self,
        input_items: str | list[Any],
        model_type: str,
        model_name: str,
        tools: list[dict[str, Any]] | None = None,
    ) -> Any:
        request: dict[str, Any] = {
            "model": model_name,
            "input": input_items,
        }
        if tools:
            request["tools"] = tools
        client = self._get_client(model_type)
        return retry_sync(
            lambda: client.responses.create(
                **request,
                timeout=bounded_timeout(self.timeout),
            ),
            self.retry_policy,
            "llm.create_response",
        )

    def run_model(self, context: str, model_type: str, model_name: str) -> str:
        response = self.create_response(context, model_type, model_name)
        return response.output_text
