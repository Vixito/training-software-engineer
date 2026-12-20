import os, httpx2
from google import genai
from google.genai import types, errors
from provider_errors import ProviderError

class GeminiProviderError(ProviderError):
  def __init__(self, message: str, status_code: int | None = None, retryable: bool = False, retry_after: float | None = None):
    super().__init__(message, status_code, retryable, retry_after)

class GeminiProvider:
  async def generate(self, model, messages, temperature=None, max_tokens=None):
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
      raise GeminiProviderError("El proveedor de IA no está configurado.")

    # Gemini maneja las instrucciones del sistema por separado.
    system_instruction = None
    contents = []

    for message in messages:
      role = message.role
      content = message.content

      if role == "system":
        system_instruction = content
      else:
        gemini_role = "model" if role == "assistant" else "user"
        contents.append(
          types.Content(role=gemini_role, parts=[types.Part.from_text(text=content)])
        )

    config = types.GenerateContentConfig(
      system_instruction=system_instruction,
      temperature=temperature,
      max_output_tokens=max_tokens
    )

    try:
      async with genai.Client(api_key=api_key).aio as client:
        http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1))
        response = await client.models.generate_content(
          model=model,
          contents=contents,
          config=config,
          http_options=http_options
        )

      usage = response.usage_metadata

      return {
        "content": response.text,
        "usage": {
            "prompt_tokens": (
                usage.prompt_token_count + (usage.tool_use_prompt_token_count or 0)
                if usage else None
            ),
            "completion_tokens": (
                usage.candidates_token_count + (usage.thoughts_token_count or 0)
                if usage else None
            ),
            "total_tokens": usage.total_token_count if usage else None
        },
        "finish_reason": (
            str(response.candidates[0].finish_reason).split(".")[-1].lower()
            if response.candidates else None
        )
      }

    except errors.APIError as error:
      retry_after = None

      if error.response:
        if error.response.headers.get("Retry-After") is not None:
          try:
            retry_after = float(error.response.headers.get("Retry-After"))
          except ValueError:
            retry_after = None

      if error.code == 429:
        raise GeminiProviderError("Se excedio el límite de peticiones a Gemini.", retryable=True, status_code=error.code, retry_after=retry_after) from error
      elif error.code in [500, 503]:
        raise GeminiProviderError("Gemini devolvió un error interno.", retryable=True, status_code=error.code, retry_after=retry_after) from error
      else:
        raise GeminiProviderError(f"Error: {error.code if error.code else 'Unknown code'} {error.response.text if error.response else 'Unknown message'}", retryable=False, status_code=error.code, retry_after=None) from error
    except httpx2.TimeoutException as error:
      raise GeminiProviderError("El proveedor de IA no respondió a tiempo.", retryable=True, status_code=None, retry_after=None) from error
    except Exception as error:
      raise GeminiProviderError("No fue posible generar una respuesta con Gemini.") from error