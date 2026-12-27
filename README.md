# Hobi · API de retos diarios

Python 3.13 con FastAPI y Uvicorn. El nombre del repositorio se conserva para que Metro encuentre el archivo de configuración local.

## Desarrollo

Desde la raíz del backend en PowerShell, prepara el entorno una vez.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

En Linux y macOS usa `python3.13 -m venv .venv` y `.venv/bin/python` para los comandos siguientes.

1. Si todavía no existe `.env`, copia `.env.example` a `.env`. Mantén el archivo privado.
2. Genera un valor único para `LOCAL_TOKEN` con `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Usa al menos 32 caracteres.
3. Configura `NVIDIA_API_KEYS` en el backend. Nunca incluyas claves en el repositorio, la app ni variables públicas de Expo.
4. Arranca la API con `.\.venv\Scripts\python.exe -m hobi`. Reinicia tras modificar el archivo. Comprueba `http://127.0.0.1:8787/health`.
5. En la carpeta hermana Hobi ejecuta `npm start -- --go --lan --port 8083`. Usa una red de confianza. Metro comparte el mismo perfil de prueba entre dispositivos conectados.

El modo local escucha en loopback y utiliza memoria de un solo proceso. Al reiniciar, la API pierde las asignaciones locales. Las fotos y el progreso del teléfono permanecen en el dispositivo.

## Interfaz

| Método | Ruta | Respuesta |
|---|---|---|
| GET | /health | Estado del proceso sin consumir IA |
| POST | /v1/challenges/daily | Reto guardado o nuevo |
| POST | /v1/challenges/swap | Un cambio al día con otro pasatiempo |

Los POST requieren `Authorization: Bearer <token>` y `Content-Type: application/json`. En producción se verifica un ID token de Firebase. En desarrollo el proxy de Metro agrega el token de prueba.

```json
{"day":"2026-12-27","interests":["Cocina","Dibujo","Música"],"recent":[]}
```

Usa la fecha local actual, de 3 a 8 pasatiempos distintos del catálogo y hasta 100 identificadores recientes. El cambio añade `previousId` con el identificador original. Repetir la petición con ese identificador recupera el reemplazo. Las respuestas correctas incluyen solo `id`, `hobby`, `title`, `description`, `minutes`, `place` y tres elementos en `steps`. El modelo recibe la fecha y los pasatiempos permitidos. El dispositivo gestiona la foto y el bloqueo al completar el reto.

El cliente recibe códigos definidos por la API y muestra textos propios. Las respuestas de error omiten entradas, claves y excepciones. Los registros de acceso de Uvicorn y las vistas de documentación están desactivados. Evita registrar cabeceras, cuerpos o cadenas de consulta también en el proxy externo.

| Estado | Significado |
|---|---|
| 400, 415 | Datos, fecha o formato no válidos. Límite de 16 KiB por cuerpo |
| 401 | Credenciales ausentes o inválidas |
| 409 | `in_progress` permite reintentar en dos segundos. Con `challenge_mismatch` o `already_swapped` recupera el reto actual |
| 429 | Límite por usuario de 20 peticiones por minuto y proceso |
| 500, 502, 503 | Error interno, fallo de generación o servicio local sin configurar |

## Cuotas y tiempos

`NVIDIA_MODEL` tiene prioridad sobre los modelos separados por comas de `NVIDIA_FALLBACK_MODELS`. Un valor vacío desactiva los respaldos. Ante un 429 se respeta `Retry-After` en segundos o fecha HTTP, luego `X-RateLimit-Reset-Tokens` como duración, o un minuto en ausencia de plazo. Cada generación vuelve al primer modelo disponible. La pausa es por proceso. Una cuota compartida puede afectar a todos los modelos. Solo un 401 o 403 del proveedor prueba la siguiente clave.

El cliente HTTP reutiliza conexiones. La generación tiene un plazo total de 25 segundos. Firestore conserva el formato de los documentos Go en `dailyChallenges` y usa una reserva de 60 segundos por usuario y fecha. El dueño de la reserva confirma o libera el resultado. Una lectura basta para recuperar un reto existente. Las escrituras usan la versión del documento para evitar sobrescribir un cambio concurrente. Configura la retención de documentos en tu proyecto.

## Azure App Service

Selecciona publicación de código, Linux y Python 3.13. Publica la raíz del backend con `requirements.txt` y el directorio `hobi/`. Evita subir archivos locales, credenciales o el entorno virtual.

- Comando de inicio `python -m hobi`. Configura `PORT=8000`, `APP_ENV=production` y `SCM_DO_BUILD_DURING_DEPLOYMENT=true` si Azure instala las dependencias desde código.
- Define `GOOGLE_CLOUD_PROJECT` y `NVIDIA_API_KEYS` mediante la configuración del servicio y un almacén de secretos. Configura credenciales predeterminadas de Google con acceso a Firestore, preferiblemente mediante identidad federada. Nunca uses el token local en producción.
- Habilita Firebase Authentication, Firestore en modo nativo y HTTPS. Restringe el acceso directo de clientes a la colección. Habilita límites de tráfico y gasto en la infraestructura.
- Configura la comprobación de estado en `/health`. La aplicación móvil de desarrollo usa Metro. Para conectar la versión publicada necesita la URL HTTPS y la sesión de Firebase del usuario.

También se incluye un Dockerfile sin privilegios para Linux y una [guía de Cloud Run](GOOGLE_CLOUD.md). El contenedor usa el puerto 8787 por defecto y respeta `PORT`.

## Verificación

Con el entorno virtual activo en el directorio del backend, ejecuta las pruebas sin llamar a NVIDIA.

```bash
python -m unittest discover -s tests
python -m ruff check hobi tests
python -m pip check
python -m pip_audit --local
```

Las pruebas de integración de Firestore solo se ejecutan contra un emulador local con `FIRESTORE_EMULATOR_HOST=127.0.0.1:18791`, proyecto ficticio y credenciales anónimas. El modo de producción rechaza emuladores. El script `scripts/check-local.sh` sí solicita un reto real y puede usar cuota.
