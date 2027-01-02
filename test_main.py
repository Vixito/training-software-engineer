from fastapi.testclient import TestClient
from main import app, gemini, openrouter, GeminiProviderError, OpenRouterProviderError, retry_provider
import services, pytest, database, sqlite3, time, os, psycopg, httpx, json, asyncio, math
from openrouter import OpenRouterProvider, OpenRouterProviderError
from models import ChatMessage
from unittest.mock import AsyncMock, call
from provider_errors import ProviderError

client = TestClient(app)

@pytest.fixture(autouse=True)
def preparar_db(tmp_path, monkeypatch):
  backend = os.getenv("DATABASE_BACKEND")

  if backend == "sqlite":
    ruta_db = str(tmp_path / "test.db")
    monkeypatch.setattr(database, "DB_PATH", ruta_db)
  elif backend == "postgres":
    database_url_test = os.getenv("DATABASE_URL_TEST")
    
    if not database_url_test:
      pytest.fail("DATABASE_URL_TEST no está configurada")

    monkeypatch.setenv("DATABASE_URL", database_url_test)
  else:
    pytest.fail("DATABASE_BACKEND debe ser sqlite o postgres")

  database.inicializar_db()

  if backend == "postgres":
    with database.conectar() as conexion:
      conexion.execute("TRUNCATE TABLE solicitudes, api_keys, usuarios RESTART IDENTITY CASCADE")
    
  database.registrar_usuario("vixis")
  resultado = database.registrar_api_key("vixis", "Clave de pruebas")

  monkeypatch.setattr("test_main.HEADERS", {"X-API-Key": resultado["api_key"]})

def marcador_sql():
  if os.getenv("DATABASE_BACKEND") == "sqlite":
    return "?"
  elif os.getenv("DATABASE_BACKEND") == "postgres":
    return "%s"
  else:
    raise ValueError("DATABASE_BACKEND no válido")

def excepcion_integridad():
  if os.getenv("DATABASE_BACKEND") == "sqlite":
    return sqlite3.IntegrityError
  elif os.getenv("DATABASE_BACKEND") == "postgres":
    return psycopg.IntegrityError
  else:
    raise ValueError("DATABASE_BACKEND no válido")

def excepcion_operacional():
  if os.getenv("DATABASE_BACKEND") == "sqlite":
    return sqlite3.OperationalError
  elif os.getenv("DATABASE_BACKEND") == "postgres":
    return psycopg.OperationalError
  else:
    raise ValueError("DATABASE_BACKEND no válido")

def handler(request):
  assert request.method == "POST"
  assert request.headers["Authorization"] == "Bearer test_api_key"

  datos = json.loads(request.content)
  assert datos["model"] == "ejemplo_modelo"

  return httpx.Response(200, json={
      "choices": [
          {
              "message": {
                  "content": "zzz"
              },
              "finish_reason": "stop"
          }
      ],
      "usage": {
          "prompt_tokens": 10,
          "completion_tokens": 20,
          "total_tokens": 30
      }
  })

def handler_timeout(request):
  assert request.method == "POST"
  assert request.headers["Authorization"] == "Bearer test_api_key"
  datos = json.loads(request.content)
  assert datos["model"] == "otro_ejemplo_de_modelo"
  raise httpx.ReadTimeout("Respuesta después de timeout")

def handler_error(request):
  assert request.method == "POST"
  assert request.headers["Authorization"] == "Bearer test_api_key"
  datos = json.loads(request.content)
  if datos["model"] == "modelo_con_error":
    return httpx.Response(429, json={}, headers={"retry-after": "60"})
  else:
    return httpx.Response(400, json={})

def test_estado_servicio():
  respuesta = client.get("/")

  assert respuesta.status_code == 200
  assert respuesta.json() == {
    "servicio": "AI Gateway",
    "estado": "activo"
  }

def test_solicitud_usuario_registrado():
  respuesta = client.post(
    "/solicitudes", 
    json={"usuario": "vixis", "solicitud": "Hola, AI Gateway"},
    headers=HEADERS
  )

  assert respuesta.status_code == 200
  datos = respuesta.json()
  assert isinstance(datos["id"], int)
  assert datos["usuario"] == "vixis"
  assert datos["solicitud"] == "Hola, AI Gateway"
  assert isinstance(datos["creado_en"], (int, float))
  assert datos["estado"] == "recibida"

def test_solicitud_vacia():
  respuesta = client.post(
    "/solicitudes",
    json={"usuario": "vixis", "solicitud": ""},
    headers=HEADERS
  )

  assert respuesta.status_code == 422
  assert respuesta.json()["detail"][0]["type"] == "string_too_short"

def test_solicitud_solo_espacios():
  respuesta = client.post(
    "/solicitudes",
    json={"usuario": "vixis", "solicitud": "   "},
    headers=HEADERS
  )

  assert respuesta.status_code == 422
  assert respuesta.json()["detail"][0]["type"] == "value_error"

def test_limite_solicitudes():
  respuestas = []
  for r in range(4):
    respuestas.append(client.post("/solicitudes", json={"usuario": "vixis", "solicitud": "zzz"}, headers=HEADERS))
    
  assert all(respuesta.status_code == 200 for respuesta in respuestas[:3])
  assert respuestas[-1].status_code == 429
  assert respuestas[-1].json() == {
    "detail": "Demasiadas solicitudes en un lapso de 60 segundos."
  }

def test_limite_se_reinicia_con_el_tiempo(monkeypatch):
  tiempos = iter([100, 100, 100, 100, 161])
  monkeypatch.setattr(services, "obtener_tiempo", lambda: next(tiempos))
  
  respuestas = []
  for r in range(5):
    respuestas.append(client.post("/solicitudes", json={"usuario": "vixis", "solicitud": "tezzzt"}, headers=HEADERS))

  assert all(respuesta.status_code == 200 for respuesta in respuestas[:3])
  assert respuestas[3].status_code == 429
  assert respuestas[4].status_code == 200

def test_registrar_y_consultar_usuario():
  assert database.usuario_existe("vixis") is True
  assert database.usuario_existe("desconocido") is False

def test_vista_de_base_de_datos():
  resultado = database.registrar_solicitud_si_permitida("vixis", "Aprendiendo SQLite", 1000)
  assert isinstance(resultado["id"], int)
  assert resultado["usuario"] == "vixis"
  assert resultado["solicitud"] == "Aprendiendo SQLite"
  assert resultado["creado_en"] == 1000
  assert database.historial("vixis", "DESC", 1, 0)["count"] == 1

def test_solicitudes_usuarios_distintos():
  database.registrar_usuario("ana")
  database.registrar_solicitud_si_permitida("vixis", "zzz", 1000)
  database.registrar_solicitud_si_permitida("ana", "test", 1000)

  solicitud_vixis = database.historial("vixis", "DESC", 1, 0)["solicitudes"][0][2]
  solicitud_ana = database.historial("ana", "DESC", 10, 0)["solicitudes"][0][2]

  assert solicitud_vixis == "zzz"
  assert solicitud_ana == "test"

def test_error_base_datos(monkeypatch):
  def historial_falso(usuario, order, limite, desplazamiento, desde):
    raise excepcion_operacional()

  monkeypatch.setattr(database, "historial", historial_falso)
  respuesta = client.get("/usuarios/vixis/solicitudes", headers=HEADERS)

  assert respuesta.status_code == 500
  assert respuesta.json() == {
    "detail": "Problemas con el servidor, inténtelo más tarde."
  }

def test_solicitud_sin_campo_solicitud():
  respuesta = client.post("/solicitudes", json={}, headers=HEADERS)

  assert respuesta.status_code == 422

def test_espacios_en_solicitud():
  respuesta = client.post("/solicitudes", json={"usuario": "  vixis  ", "solicitud": "  Hola, AI Gateway  "}, headers=HEADERS)

  assert respuesta.status_code == 200
  assert respuesta.json()["usuario"] == "vixis"
  assert respuesta.json()["solicitud"] == "Hola, AI Gateway"

def test_pagina_sin_repeticiones():
  database.registrar_solicitud_si_permitida("vixis", "xd", 1000)
  database.registrar_solicitud_si_permitida("vixis", "xdd", 1000)
  database.registrar_solicitud_si_permitida("vixis", "xddd", 1000)
  database.registrar_solicitud_si_permitida("vixis", "xdddd", 1060)
  
  pagina_1 = client.get("/usuarios/vixis/solicitudes?limite=2&desplazamiento=0", headers=HEADERS)
  pagina_2 = client.get("/usuarios/vixis/solicitudes?limite=2&desplazamiento=2", headers=HEADERS)

  respuesta_1 = pagina_1.json()
  respuesta_2 = pagina_2.json()

  ids_1 = [registro["id"] for registro in respuesta_1["solicitudes"]]
  ids_2 = [registro["id"] for registro in respuesta_2["solicitudes"]]

  assert client.get("/usuarios/vixis/solicitudes", headers=HEADERS).json()["count"] == 4
  assert len(respuesta_1["solicitudes"]) == 2
  assert len(respuesta_2["solicitudes"]) == 2
  assert not set(ids_1) & set(ids_2)

def test_parametros_invalidos():
  assert client.get("/usuarios/vixis/solicitudes?limite=0", headers=HEADERS).status_code == 422
  assert client.get("/usuarios/vixis/solicitudes?limite=101", headers=HEADERS).status_code == 422
  assert client.get("/usuarios/vixis/solicitudes?desplazamiento=-1", headers=HEADERS).status_code == 422

def test_orden_esperado():
  fechas = [1000, 1020, 1040]
  for fecha in fechas:
    database.registrar_solicitud_si_permitida("vixis", "zzz", fecha)
    
  fechas_reales_asc = extraer_fechas(client.get("/usuarios/vixis/solicitudes?order=ASC", headers=HEADERS).json()["solicitudes"])
  fechas_reales_desc = extraer_fechas(client.get("/usuarios/vixis/solicitudes?order=DESC", headers=HEADERS).json()["solicitudes"])

  assert fechas_reales_asc == sorted(fechas)
  assert fechas_reales_desc == sorted(fechas, reverse=True)

def test_consultar_historial_sin_desde():
  fechas = [1000, 1020, 1040]
  for fecha in fechas:
    database.registrar_solicitud_si_permitida("vixis", "probanding", fecha)

  fechas_reales = extraer_fechas(client.get("/usuarios/vixis/solicitudes/?order=ASC", headers=HEADERS).json()["solicitudes"])
  fechas_reales_2 = extraer_fechas(client.get("/usuarios/vixis/solicitudes/?desde=1020&order=ASC", headers=HEADERS).json()["solicitudes"])
  
  assert fechas == fechas_reales
  assert fechas[1:] == fechas_reales_2

def test_orden_estable_con_fechas_iguales():
  database.registrar_solicitud_si_permitida("vixis", "misma fecha", 1000)
  database.registrar_solicitud_si_permitida("vixis", "misma fecha", 1000)
  database.registrar_solicitud_si_permitida("vixis", "misma fecha", 1000)

  ids_asc = [registro[0] for registro in database.historial("vixis", "ASC", 3, 0)["solicitudes"]]
  ids_desc = [registro[0] for registro in database.historial("vixis", "DESC", 3, 0)["solicitudes"]]

  assert ids_asc == sorted(ids_asc)
  assert ids_desc == sorted(ids_desc, reverse=True)

def test_solicitud_sin_api_key():
  respuesta = client.post("/solicitudes", json={"usuario": "vixis", "solicitud": "probanding"})

  assert respuesta.status_code == 401
  assert respuesta.json() == {"detail": "Credenciales inválidas."}

def test_registrar_api_key():
  resultado = database.registrar_api_key("vixis", "Mi aplicación")

  assert resultado["id"] is not None
  assert resultado["usuario"] == "vixis"
  assert resultado["nombre"] == "Mi aplicación"
  assert resultado["api_key"].startswith("vgw_")
  assert resultado["creado_en"] > 0

def test_hash_api_key_guardado():
  resultado = database.registrar_api_key("vixis", "Mi aplicación")
  conexion = database.conectar()
  marcador = marcador_sql()

  try:
    cursor = conexion.execute(f"SELECT key_hash FROM api_keys WHERE id = {marcador}", (resultado["id"],))
    hash_guardado = cursor.fetchone()[0]

    assert hash_guardado == database.calcular_hash(resultado["api_key"])
    assert hash_guardado != resultado["api_key"]

  finally:
    conexion.close()

def test_registrar_api_key_usuario_inexistente():
  with pytest.raises(excepcion_integridad()):
    database.registrar_api_key("usuario_inexistente", "Mi aplicación")

def test_buscar_api_key_valida():
  resultado = database.registrar_api_key("vixis", "Mi aplicación")
  key_hash = database.calcular_hash(resultado["api_key"])
  encontrada = database.buscar_api_key(key_hash)

  assert encontrada is not None
  assert encontrada["usuario"] == "vixis"
  assert encontrada["nombre"] == "Mi aplicación"

def test_buscar_api_key_inexistente():
  key_hash = database.calcular_hash("vgw_clave_inexistente")
  encontrada = database.buscar_api_key(key_hash)

  assert encontrada is None

def test_buscar_api_key_revocada():
  resultado = database.registrar_api_key("vixis", "Mi aplicación")
  key_hash = database.calcular_hash(resultado["api_key"])
  conexion = database.conectar()
  marcador = marcador_sql()

  try:
    conexion.execute(f"UPDATE api_keys SET revocado_en = {marcador} WHERE id = {marcador}", (time.time(), resultado["id"]))
    conexion.commit()
  finally:
    conexion.close()

  encontrada = database.buscar_api_key(key_hash)
  
  assert encontrada is None

def test_usuario_determinado_por_api_key():
  respuesta = client.post("/solicitudes", json={"usuario": "ana", "solicitud": "Probando autenticación"}, headers=HEADERS)

  assert respuesta.status_code == 200
  assert respuesta.json()["usuario"] == "vixis"

def test_usuario_no_puede_consultar_historial_ajeno():
  respuesta = client.get("/usuarios/ana/solicitudes", headers=HEADERS)

  assert respuesta.status_code == 403

def test_api_key_revocada_no_puede_consultar_historial():
  resultado = database.registrar_api_key("vixis", "Mi aplicación")
  key_hash = database.calcular_hash(resultado["api_key"])
  database.revocar_api_key(key_hash)
  respuesta = client.get("/usuarios/vixis/solicitudes", headers={"X-API-Key": resultado["api_key"]})

  assert respuesta.status_code == 401

def test_revocar_hash_inexistente():
  key_hash = "zzz"
  assert database.revocar_api_key(key_hash) is False

def test_regeneracion_api_exitosa():
  resultado = database.registrar_api_key("vixis", "Mi aplicación")
  key_hash = database.calcular_hash(resultado["api_key"])
  regeneracion = database.regeneracion_api_key(key_hash)

  assert regeneracion["api_key"] != resultado["api_key"]
  assert database.buscar_api_key(key_hash) is None
  assert database.calcular_hash(regeneracion["api_key"]) != key_hash

def test_regeneracion_api_inexistente():
  assert database.regeneracion_api_key("zzz") is False

def test_regeneracion_api_fallida(monkeypatch):
  api_antigua = database.registrar_api_key("vixis", "Mi aplicación")
  key_hash = database.calcular_hash(api_antigua["api_key"])
  
  def devolver_clave_repetida():
    return api_antigua["api_key"]
  
  monkeypatch.setattr(database, "generar_api_key", devolver_clave_repetida)
  with pytest.raises(excepcion_integridad()):
    database.regeneracion_api_key(key_hash)

  clave_activa = database.buscar_api_key(key_hash)

  assert clave_activa is not None
  assert clave_activa["nombre"] == "Mi aplicación"

def test_registro_exitoso():
  respuesta = client.post(
    "/registro",
    json={"usuario": "nuevo_usuario", "nombre": "Mi aplicación"}
  )

  assert respuesta.status_code == 200
  assert respuesta.json()["usuario"] == "nuevo_usuario"
  assert respuesta.json()["nombre"] == "Mi aplicación"
  assert respuesta.json()["api_key"].startswith("vgw_")

def test_registro_duplicado():
  primera_respuesta = client.post("/registro", json={"usuario": "ana", "nombre": "Prueba de aplicación"})
  segunda_respuesta = client.post("/registro", json={"usuario": "ana", "nombre": "Prueba de aplicación"})

  assert primera_respuesta.status_code == 200
  assert segunda_respuesta.status_code == 409

def test_gemini_falla_y_openrouter_funciona(monkeypatch):
  async def gemini_falla(model, messages, temperature, max_tokens):
    raise GeminiProviderError("No fue posible generar una respuesta con Gemini.")
  
  monkeypatch.setenv("OPENROUTER_API_KEY", "test_api_key")
  monkeypatch.setenv("OPENROUTER_MODEL", "ejemplo_modelo")
  transport = httpx.MockTransport(handler)
  monkeypatch.setattr(gemini, "generate", gemini_falla)
  monkeypatch.setattr(openrouter, "transport", transport)
  respuesta = client.post("/v1/chat/completions", json={"model": "gemini-3.8-flash", "messages": [{"role": "user", "content": "Hola, AI Gateway"}], "temperature": 0.2, "max_tokens": 256, "stream": False}, headers=HEADERS)
  assert respuesta.status_code == 200
  datos = respuesta.json()
  assert datos["choices"][0]["message"]["content"] == "zzz"
  assert datos["choices"][0]["finish_reason"] == "stop"
  assert datos["usage"] == {
    "prompt_tokens": 10,
    "completion_tokens": 20,
    "total_tokens": 30
  }

def test_gemini_y_openrouter_falla(monkeypatch):
  async def gemini_falla(model, messages, temperature, max_tokens):
    raise GeminiProviderError("No fue posible generar una respuesta con Gemini.")

  async def openrouter_falla(messages, temperature, max_tokens):
    raise OpenRouterProviderError("OpenRouter también falló")
    
  monkeypatch.setattr(gemini, "generate", gemini_falla)
  monkeypatch.setattr(openrouter, "generate", openrouter_falla)
  respuesta = client.post("/v1/chat/completions", json={"model": "gemini-3.8-flash", "messages": [{"role": "user", "content": "Hola, AI Gateway"}], "temperature": 0.2, "max_tokens": 256}, headers=HEADERS)
  assert respuesta.status_code == 502
  assert respuesta.json() == {
    "detail": "Los proveedores de IA no pudieron procesar la solicitud."
  }

@pytest.mark.anyio
async def test_openrouter_responde_correctamente(monkeypatch):
  monkeypatch.setenv("OPENROUTER_API_KEY", "test_api_key")
  monkeypatch.setenv("OPENROUTER_MODEL", "ejemplo_modelo")
  transport = httpx.MockTransport(handler)
  provider = OpenRouterProvider(transport=transport)
  resultado = await provider.generate(messages=[ChatMessage(role="user", content="zzz")], temperature=0.2, max_tokens=256)
  assert resultado["usage"]["prompt_tokens"] == 10
  assert resultado["usage"]["completion_tokens"] == 20
  assert resultado["usage"]["total_tokens"] == 30

@pytest.mark.anyio
async def test_openrouter_timeout(monkeypatch):
  monkeypatch.setenv("OPENROUTER_API_KEY", "test_api_key")
  monkeypatch.setenv("OPENROUTER_MODEL", "otro_ejemplo_de_modelo")
  transport = httpx.MockTransport(handler_timeout)
  provider = OpenRouterProvider(transport=transport, timeout=20.0)
  with pytest.raises(OpenRouterProviderError) as excepcion:
    await provider.generate(messages=[ChatMessage(role="user", content="zzz")], temperature=0.2, max_tokens=256)
  assert str(excepcion.value) == "No fue posible generar una respuesta con OpenRouter."

@pytest.mark.anyio
async def test_openrouter_error_genera_provider_error(monkeypatch):
  monkeypatch.setenv("OPENROUTER_API_KEY", "test_api_key")
  monkeypatch.setenv("OPENROUTER_MODEL", "modelo_con_error")
  transport = httpx.MockTransport(handler_error)
  provider = OpenRouterProvider(transport=transport, timeout=10.0)

  with pytest.raises(OpenRouterProviderError) as exception:
    await provider.generate(messages=[ChatMessage(role="user", content="zzz")], temperature=0.2, max_tokens=256)
  assert str(exception.value) == "Se excedio el límite de peticiones a OpenRouter."
  assert exception.value.status_code == 429
  assert exception.value.retry_after == 60.0

  monkeypatch.setenv("OPENROUTER_MODEL", "otro_modelo_con_error")
  with pytest.raises(OpenRouterProviderError) as exception:
    await provider.generate(messages=[ChatMessage(role="user", content="zzz...")], temperature=0.2, max_tokens=256)
  assert str(exception.value) == "Error: 400 {}"
  assert exception.value.status_code == 400
  assert exception.value.retry_after is None
    
@pytest.mark.anyio
async def test_retry_provider_success_on_first_attempt():
  mock = AsyncMock(return_value="Éxito")
  resultado = await retry_provider(mock, max_intentos=3)

  assert resultado == "Éxito"
  assert mock.call_count == 1

@pytest.mark.anyio
async def test_retry_provider_success_after_retries():
  mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True), ProviderError("Error Retryable", retryable=True), "Éxito"])
  resultado = await retry_provider(mock, max_intentos=3)

  assert resultado == "Éxito"
  assert mock.call_count == 3

@pytest.mark.anyio
async def test_retry_provider_raises_after_max_attempts():
  with pytest.raises(ProviderError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True), ProviderError("Error Retryable", retryable=True), ProviderError("Error No-Retryable", retryable=True)])
    resultado = await retry_provider(mock, max_intentos=3)

  assert str(exception.value) == "Error No-Retryable"
  assert mock.call_count == 3

@pytest.mark.anyio
async def test_retry_provider_does_not_retry_non_retryable_error():
  with pytest.raises(ProviderError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error No-retryable", retryable=False)])
    resultado = await retry_provider(mock, max_intentos=3)

  assert str(exception.value) == "Error No-retryable"
  assert mock.call_count == 1

@pytest.mark.anyio
async def test_retry_provider_uses_exponential_backoff(monkeypatch):
  mock_sleep = AsyncMock()
  monkeypatch.setattr(asyncio, "sleep", mock_sleep)
  mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True), ProviderError("Error Retryable", retryable=True), "Éxito"])
  resultado =  await retry_provider(mock, max_intentos=3)

  assert mock_sleep.call_count == 2
  assert mock_sleep.await_args_list == [call(1), call(2)]
  assert resultado == "Éxito"

@pytest.mark.anyio
async def test_retry_provider_respects_retry_after(monkeypatch):
  mock_sleep = AsyncMock()
  monkeypatch.setattr(asyncio, "sleep", mock_sleep)
  mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True, retry_after=5), "Éxito"])
  resultado =  await retry_provider(mock, max_intentos=3)

  assert mock_sleep.call_count == 1
  assert mock_sleep.await_args_list == [call(5)]
  assert resultado == "Éxito"

@pytest.mark.anyio
async def test_retry_provider_raises_when_retry_after_exceeds_limit(monkeypatch):
  mock_sleep = AsyncMock()
  monkeypatch.setattr(asyncio, "sleep", mock_sleep)
  with pytest.raises(ProviderError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Timeout", retryable=True, retry_after=33), "Éxito"])
    resultado = await retry_provider(mock, max_intentos=3)

  assert str(exception.value) == "Error Timeout"
  assert mock.call_count == 1
  assert mock_sleep.call_count == 0

@pytest.mark.anyio
async def test_retry_provider_raises_value_error_when_max_intentos_is_not_positive(monkeypatch):
  with pytest.raises(ValueError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True)])
    resultado = await retry_provider(mock, max_intentos=0)

  assert str(exception.value) == "max_intentos debe ser mayor a 0"
  assert mock.call_count == 0

  with pytest.raises(ValueError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True)])
    resultado = await retry_provider(mock, max_intentos=-1)

  assert str(exception.value) == "max_intentos debe ser mayor a 0"
  assert mock.call_count == 0

@pytest.mark.anyio
async def test_retry_provider_raises_type_error_when_max_intentos_is_not_integer(monkeypatch):
  with pytest.raises(TypeError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True)])
    resultado = await retry_provider(mock, max_intentos="3")

  assert str(exception.value) == "max_intentos debe ser del tipo entero"
  assert mock.call_count == 0

  with pytest.raises(TypeError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True)])
    resultado = await retry_provider(mock, max_intentos=True)

  assert str(exception.value) == "max_intentos debe ser del tipo entero"
  assert mock.call_count == 0

  with pytest.raises(TypeError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True)])
    resultado = await retry_provider(mock, max_intentos=False)

  assert str(exception.value) == "max_intentos debe ser del tipo entero"
  assert mock.call_count == 0

@pytest.mark.anyio
async def test_retry_provider_raises_value_error_when_retry_after_is_negative(monkeypatch):
  with pytest.raises(ValueError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True, retry_after=-1)])
    resultado = await retry_provider(mock, max_intentos=3)

  assert str(exception.value) == "retry_after debe ser un número finito y no negativo"
  assert mock.call_count == 1

@pytest.mark.anyio
async def test_retry_provider_raises_type_error_when_retry_after_is_not_numeric(monkeypatch):
  mock_sleep = AsyncMock()
  monkeypatch.setattr(asyncio, "sleep", mock_sleep)
  with pytest.raises(TypeError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True, retry_after="3")])
    resultado = await retry_provider(mock, max_intentos=3)

  assert str(exception.value) == "retry_after debe ser un valor numérico"
  assert mock.call_count == 1

  with pytest.raises(TypeError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True, retry_after=True)])
    resultado = await retry_provider(mock, max_intentos=3)

  assert str(exception.value) == "retry_after debe ser un valor numérico"
  assert mock.call_count == 1

  with pytest.raises(TypeError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True, retry_after=False)])
    resultado = await retry_provider(mock, max_intentos=3)

  assert str(exception.value) == "retry_after debe ser un valor numérico"
  assert mock.call_count == 1

  with pytest.raises(ValueError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True, retry_after=math.inf)])
    resultado = await retry_provider(mock, max_intentos=3)

  assert str(exception.value) == "retry_after debe ser un número finito y no negativo"
  assert mock.call_count == 1

  with pytest.raises(ValueError) as exception:
    mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True, retry_after=math.nan)])
    resultado = await retry_provider(mock, max_intentos=3)

  assert str(exception.value) == "retry_after debe ser un número finito y no negativo"
  assert mock.call_count == 1

  mock = AsyncMock(side_effect=[ProviderError("Error Retryable", retryable=True, retry_after=1.5), "Éxito"])
  resultado = await retry_provider(mock, max_intentos=3)
  
  assert mock.call_count == 2
  assert mock_sleep.await_args_list == [call(1.5)]
  assert resultado == "Éxito"

def test_verify_retries_and_fallback(monkeypatch):
  mock_sleep = AsyncMock()
  mock_gemini = AsyncMock(side_effect=[GeminiProviderError("Error", retryable=True), GeminiProviderError("Error", retryable=True), GeminiProviderError("Error", retryable=True)])
  mock_openrouter = AsyncMock(return_value={"content": "Éxito", "finish_reason": "stop", "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}})
  
  monkeypatch.setattr(asyncio, "sleep", mock_sleep)
  monkeypatch.setattr(gemini, "generate", mock_gemini)
  monkeypatch.setattr(openrouter, "generate", mock_openrouter)

  respuesta = client.post("/v1/chat/completions", json={"model": "gemini-3.8-flash", "messages": [{"role": "user", "content": "Tezzzt, hola Gateway AI!"}], "temperature": 0.2, "max_tokens": 256, "stream": False}, headers=HEADERS)
  resultado = respuesta.json()

  assert mock_gemini.await_count == 3
  assert mock_openrouter.await_count == 1
  assert respuesta.status_code == 200
  assert mock_sleep.await_args_list == [call(1), call(2)]
  assert resultado["choices"][0]["message"]["content"] == "Éxito"

# ==============================================  
API_KEY = "clave_de_prueba"
HEADERS = {"X-API-Key": API_KEY}
def extraer_fechas(respuesta):
  fechas = []
  for registro in respuesta:
    fechas.append(registro["creado_en"])
  return fechas