import pytest, database, uuid

@pytest.fixture()
def preparar_db():
  database.inicializar_db_postgres()
  id_usuario = str(uuid.uuid4())
  database.registrar_usuario_postgres(id_usuario)
  yield id_usuario

  with database.conectar_postgres() as conexion:
    conexion.execute("DELETE FROM solicitudes WHERE usuario = %s", (id_usuario,))
    conexion.execute("DELETE FROM api_keys WHERE usuario = %s", (id_usuario,))
    conexion.execute("DELETE FROM usuarios WHERE usuario = %s", (id_usuario,))
