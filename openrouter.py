import os, httpx
from provider_errors import ProviderError

class OpenRouterProviderError(ProviderError):
    def __init__(self, message: str, status_code: int | None = None, retryable: bool = False, retry_after: float | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable
        self.retry_after = retry_after

class OpenRouterProvider:
    def __init__(self, transport=None, timeout=10.0):
        self.transport = transport
        self.timeout = timeout

    async def generate(self, messages, temperature=None, max_tokens=None):
        api_key = os.getenv("OPENROUTER_API_KEY")
        model = os.getenv("OPENROUTER_MODEL")

        if not api_key or not model:
            raise OpenRouterProviderError("El proveedor OpenRouter no está configurado.")

        payload = {
            "model": model,
            "messages": [message.model_dump() for message in messages]
        }

        if temperature is not None:
            payload["temperature"] = temperature

        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout) as client:
                response = await client.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers=headers,
                    json=payload
                )

                response.raise_for_status()
                data = response.json()

            choice = data["choices"][0]
            content = choice["message"]["content"]
            usage = data.get("usage") or {}

            if not isinstance(content, str) or not content.strip():
                raise OpenRouterProviderError("OpenRouter devolvió una respuesta vacía")

            return {
                "content": content,
                "usage": {
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "total_tokens": usage.get("total_tokens")
                },
                "finish_reason": choice.get("finish_reason")
            }
        except OpenRouterProviderError:
            raise
        except httpx.TimeoutException as exception:
            raise OpenRouterProviderError("No fue posible generar una respuesta con OpenRouter.", retryable=True, retry_after=None) from exception
        except httpx.HTTPStatusError as exception:
            status_code = exception.response.status_code
            retry_after = exception.response.headers.get("Retry-After")

            if retry_after is not None:
                try:
                    retry_after = float(retry_after)
                except ValueError:
                    retry_after = None

            if status_code == 429:
                raise OpenRouterProviderError("Se excedio el límite de peticiones a OpenRouter.", retryable=True, status_code=status_code, retry_after=retry_after) from exception
            elif status_code in (500, 503):
                raise OpenRouterProviderError("OpenRouter devolvió un error interno.", retryable=True, status_code=status_code, retry_after=retry_after) from exception
            else:
                raise OpenRouterProviderError(f"Error: {status_code} {exception.response.text}", status_code=status_code, retry_after=retry_after, retryable=False) from exception
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as error:
            raise OpenRouterProviderError("No fue posible generar una respuesta con OpenRouter.") from error
            