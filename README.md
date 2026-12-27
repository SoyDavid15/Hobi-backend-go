# Hobi · API de retos diarios

Servicio independiente para Hobi. Genera retos en español con NVIDIA NIM al recibir la primera petición del día. Go 1.26 y net/http. En producción utiliza Google Cloud Run, Firebase Authentication y Firestore.

## Desarrollo local

1. Instala Go 1.26 o posterior y ejecuta `go mod download`.
2. Si acabas de clonar el repositorio, ejecuta `cp -n .env.example .env` y `chmod 600 .env`. Genera un valor para `LOCAL_TOKEN` con el comando de la plantilla.
3. En `.env`, asigna a `NVIDIA_API_KEYS` una clave de [NVIDIA](https://build.nvidia.com/) o varias separadas por comas. El modelo se elige con `NVIDIA_MODEL`. Usa un modelo de chat habilitado para tu cuenta que siga instrucciones JSON.
4. Ejecuta `go run ./cmd/api`. Desde otra terminal, `./scripts/check-local.sh` prueba la salud y solicita un reto. Con claves configuradas puede consumir cuota. Reinicia tras cambiar el archivo.

El servidor local escucha en 127.0.0.1:8787 y simula un único usuario. Guarda los retos en memoria hasta el reinicio. `go test ./...` y `go vet ./...` funcionan sin claves ni conexión a Google.

## Contrato HTTP

| Método y ruta | Autorización | Función |
|---|---|---|
| GET /health | Pública | Confirma que el proceso responde, sin consumir IA |
| POST /v1/challenges/daily | Bearer | Genera o recupera el reto del usuario para la fecha local |
| POST /v1/challenges/swap | Bearer | Sustituye el reto una vez al día y requiere previousId |

Para los POST envía `Content-Type: application/json` y `Authorization: Bearer <token>`. En desarrollo usa LOCAL_TOKEN y en producción un ID token de Firebase del usuario. Mantén las claves NIM y LOCAL_TOKEN fuera de Expo. La API rechaza campos extra, incluidas claves, fotos e identificadores de usuario.

Ejemplo para daily (sustituye la fecha por el día local actual):

```json
{"day":"2026-02-14","interests":["Fotografía","Dibujo","Cocina"],"recent":["luz"]}
```

Incluye 3 a 8 pasatiempos distintos del catálogo de Hobi. El servidor admite fechas posibles en UTC−12 a UTC+14. `recent` es opcional y admite hasta 100 IDs. La respuesta HTTP 200 es directamente un Challenge.

```json
{
  "id":"fb0483040616ea238431529f",
  "hobby":"Dibujo",
  "title":"Contorno de una taza",
  "description":"Dibuja una taza con una sola línea.",
  "minutes":10,
  "place":"En casa",
  "steps":["Elige una taza.","Traza el contorno sin levantar el lápiz.","Fotografía tu dibujo."]
}
```

Para swap añade `"previousId":"fb0483040616ea238431529f"` usando el ID real devuelto por daily. Repetir el mismo cambio devuelve el resultado guardado. El servidor elige un pasatiempo diferente al sustituirlo. Si Hobi aún tiene un reto local de ejemplo, pide daily antes de intentar sustituirlo.

Los errores tienen la forma `{"error":"código"}`. HTTP 400 indica datos o fecha inválidos, 401 credenciales ausentes o inválidas, 409 conflicto (in_progress permite reintentar tras Retry-After, challenge_mismatch requiere recuperar daily, already_swapped indica que se agotó el cambio), 429 límite por usuario (20 por minuto por instancia), 502 fallo de NIM o respuesta descartada y 503 falta de configuración local. Las claves de respaldo se usan si NVIDIA rechaza la autorización de la anterior. El servicio no reintenta automáticamente las cuotas agotadas.

## Conexión futura de Hobi

La app actual usa perfil local. Antes de conectar producción, habilita Firebase Authentication y conserva la sesión del usuario entre arranques. Puedes empezar con autenticación anónima. El adaptador de React Native para el contrato RequestChallenge puede usar este patrón:

```ts
const requestChallenge: RequestChallenge = async input => {
  const token = await getFirebaseIdToken() // sesión de Firebase del usuario
  const action = input.previousId ? 'swap' : 'daily'
  const res = await fetch(apiUrl + '/v1/challenges/' + action, {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...input, recent: input.recent.slice(0, 100) }),
  })
  if (!res.ok) throw new Error('Reto no disponible (' + res.status + ')')
  return res.json()
}
```

Define apiUrl como URL HTTPS del servicio y getFirebaseIdToken con el SDK de tu cliente. Para web usa un proxy del mismo origen o configura CORS para el dominio de la app antes de conectar. La evidencia y la regla de no cambiar después de completar siguen gestionadas en el dispositivo.

## Arquitectura Clean

- `internal/domain` contiene el catálogo, las entidades y las reglas de fecha, sustitución y reintentos.
- `internal/application` coordina el caso de uso y define los contratos de persistencia, autenticación y generación.
- `internal/adapters` implementa HTTP, NIM, Firebase y almacenamiento local. Solo se envían la fecha y pasatiempos permitidos a NIM.
- `cmd/api/main.go` conecta las implementaciones según el entorno.

Cada documento de dailyChallenges corresponde a un usuario y día. Una reserva transaccional de 60 segundos evita llamadas simultáneas. NIM tiene un plazo de 25 segundos. Si una instancia cae, otra puede recuperar la reserva expirada. Los documentos se conservan hasta su eliminación. Configura retención según tu política.

Consulta [el despliegue en Google Cloud](GOOGLE_CLOUD.md) cuando dispongas del proyecto.
