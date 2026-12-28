# Despliegue de Hobi: Azure App Service + Supabase

No se crea una base de datos adicional en Azure. Supabase hospeda PostgreSQL, Auth y Storage. Azure ejecuta FastAPI y mantiene las claves de NVIDIA en el servidor.

## 1. Supabase

1. Crea el proyecto Hobi en https://supabase.com/dashboard (región cercana a la de Azure). Guarda la contraseña de la base de datos de manera privada.
2. En SQL Editor ejecuta una sola vez el contenido de `supabase/migrations/202612280001_hobi.sql` en ese proyecto. Si ya se aplicó mediante migraciones, no la vuelvas a ejecutar.
3. En Authentication habilita Email/Password, confirmación de correo y ajusta los límites de solicitudes. Configura las URLs de confirmación/recuperación con el esquema de enlace de la app cuando esté implementado. Antes de producción configura SMTP propio y revisa los límites de Auth.
4. En Project Settings → API Keys copia la URL del proyecto, una clave publishable y **una clave secret** para Azure. No uses el valor secret en Expo ni en GitHub.
5. Verifica RLS activo para las tres tablas y el bucket privado `hobi-photos`. Los clientes solo pueden leer/escribir su perfil, leer su historial y subir/leer sus propios objetos. Solo el servidor registra completados o modifica retos asignados.

## 2. Azure Web App (publicar código, no Docker)

- Crea Web App Linux, publicar **Code**, runtime **Python 3.13**. No actives autenticación de App Service que intercepte los tokens Supabase.
- En Configuration → General settings configura Startup Command: `python -m hobi`.
- En Settings → Environment variables agrega estas App settings (valores reales únicamente en Azure; preferiblemente referencias a Azure Key Vault para claves secretas):

| Nombre | Valor |
|---|---|
| APP_ENV | production |
| PORT | 8000 |
| SCM_DO_BUILD_DURING_DEPLOYMENT | true |
| SUPABASE_URL | https://TU-REF.supabase.co |
| SUPABASE_PUBLISHABLE_KEY | sb_publishable_… |
| SUPABASE_SECRET_KEY | sb_secret_… |
| NVIDIA_API_KEYS | claves de NVIDIA separadas por comas |
| NVIDIA_MODEL | opcional; ver README |
| NVIDIA_FALLBACK_MODELS | opcional; ver README |

- Habilita HTTPS Only. Configura Health Check en `/health`, Always On si el plan lo permite, y revisa límites de tráfico/gasto. El límite de la API es por proceso; no es un límite global. Evita registrar tokens, fotos o identificadores privados.
- Publica la raíz del backend vía Deployment Center o ZIP con Oryx. Incluye `requirements.txt` y `hobi/`; no incluyas `.env`, `.venv` o credenciales. No se incluye ninguna configuración de despliegue automático para no crear recursos sin tu intervención.
- Si prefieres contenedor Linux, usa el Dockerfile y configura el puerto del contenedor (8787 por defecto); no mezcles las dos modalidades.

## 3. Verificar desde tu PC

Abre `https://TU-APP.azurewebsites.net/health`: debe devolver `{"status":"ok"}`. Esto valida el proceso, no la conexión DB.
Prueba un POST a `/v1/challenges/daily` sin sesión: debe devolver 401. Con una sesión real de un usuario Supabase, usa `Authorization: Bearer <access_token>` y el JSON descrito en README. Repite para verificar que el mismo reto persiste; reinicia la Web App y repite. Esta prueba sí puede consumir cuota NVIDIA.
Prueba con dos usuarios y comprueba que cada uno recibe su estado y no puede acceder a las fotos/perfil ajenos.

## 4. Contrato móvil (pendiente de conectar en Expo)

La app actual usa datos de ejemplo y login simulado. Para conectar su versión de producción:
- `EXPO_PUBLIC_SUPABASE_URL`, `EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY` y `EXPO_PUBLIC_HOBI_API_URL` son las únicas variables públicas necesarias. No incluyas claves de servidor.
- Supabase Auth inicia/cierra sesión. Almacena la sesión de manera segura en Android. Envía su access token como Bearer en cada POST a Azure.
- Usa el perfil en `profiles`, y el historial en `challenge_entries`. La API de retos recibe la fecha local, intereses y recientes. El backend mantiene el límite de un cambio diario.
- Sube la foto a `hobi-photos` con ruta `<uid>/<YYYY-MM-DD>/<challengeId>/<nombre>.jpg` sin sobreescritura. Luego POST a `/v1/challenges/complete` con JSON `{"day":"YYYY-MM-DD","challengeId":"...","photoPath":"uid/YYYY-MM-DD/challengeId/nombre.jpg"}`. Repetir el POST devuelve el registro existente. No se puede cambiar el reto tras completarlo. El servidor verifica la existencia del objeto; no verifica su contenido visual ni que se haya tomado realmente con la cámara.
- Obtén URLs firmadas de corta duración para mostrar fotos; guarda las rutas, no las URLs temporales. Configura limpieza de objetos huérfanos y eliminación de cuenta antes de publicar al público. Para web, configura CORS explícitamente antes de habilitar Expo web en producción.

Documentación oficial: [Azure Python](https://learn.microsoft.com/en-us/azure/app-service/quickstart-python), [Supabase API keys](https://supabase.com/docs/guides/getting-started/api-keys), [Storage RLS](https://supabase.com/docs/guides/storage/security/access-control).
