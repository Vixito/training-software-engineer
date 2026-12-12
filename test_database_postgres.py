import pytest, database, uuid

@pytest.fixture()
def preparar_db():
  database.inicializar_db()
  id_usuario = str(uuid.uuid4())
  database.registrar_usuario(id_usuario)
  yield id_usuario

  with database.conectar() as conexion:
    conexion.execute("DELETE FROM solicitudes WHERE usuario = %s", (id_usuario,))
    conexion.execute("DELETE FROM api_keys WHERE usuario = %s", (id_usuario,))
    conexion.execute("DELETE FROM usuarios WHERE usuario = %s", (id_usuario,))

# Estado del servicio
# Solicitud de un usuario registrado
# Solicitud vacía
# Solicitud solo espacios
# Límite de solicitudes
# Límite se reinicia con el tiempo
# Registrar y consultar usuario
# Vista de base de datos
# Solicitudes de usuarios distintos
# Error base de datos
  # Historial falso
# Solicitud sin el campo solicitud
# Espacios en solicitud
# Página sin repeticiones
# Parámetros inválidos
# Orden esperado
# Consultar historial sin "desde"
# Orden estable con fechas iguales
# Solicitud sin api_key
# Registrar api_key
# Hash api_key guardado
# Registar api_key de un usuario inexistente
# Buscar api_key válida
# Buscar api_key inexistente
# Buscar api_key revocada
# Usuario determinado por api_key
# Usuario no puede consultar historial ajeno
# api_key revocada no puede consultar historial
# Revocar hash inexistente
# Regeneración api_key exitosa
# Regeneración api_key inexistente
# Regeneración api_key fallida
  # Devolver clave repetida
# Registro exitoso
# Registro duplicado
# Extraer fechas