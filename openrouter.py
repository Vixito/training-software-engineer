import os, httpx

class OpenRouterProviderError(Exception):
    pass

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
        except httpx.HTTPStatusError as exception:
            if exception.response.status_code == 429:
                raise OpenRouterProviderError("Se excedio el límite de peticiones a OpenRouter.") from exception
            if exception.response.status_code in (500, 503):
                raise OpenRouterProviderError("OpenRouter devolvió un error interno.") from exception
            else:
                raise OpenRouterProviderError(f"Error: {exception.response.status_code} {exception.response.text}") from exception
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as error:
            raise OpenRouterProviderError("No fue posible generar una respuesta con OpenRouter.") from error
            