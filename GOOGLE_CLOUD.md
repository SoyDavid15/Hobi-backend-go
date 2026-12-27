# Despliegue futuro en Google Cloud Run

Estos pasos crean recursos facturables. Ejecuta los comandos desde la raíz del backend cuando tengas un proyecto con facturación y permisos de administración inicial. Elige una región cercana a tus usuarios. El servidor usa la identidad de Cloud Run sin archivos JSON de credenciales.

## Preparación

En la consola de Firebase asocia tu proyecto de Google Cloud, activa Authentication y habilita el proveedor de inicio de sesión que usará Hobi. Crea Firestore en modo nativo con base `(default)` y reglas que denieguen el acceso directo de los clientes a `dailyChallenges`. El SDK Admin usará IAM. Elige con cuidado la ubicación permanente de Firestore.

Con Google Cloud CLI actualizado, inicia sesión y configura el proyecto, la región y la identidad de ejecución. Sustituye los dos valores iniciales.

```bash
export PROJECT_ID='tu-proyecto'
export REGION='us-central1'
gcloud auth login
gcloud config set project "$PROJECT_ID"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com firestore.googleapis.com secretmanager.googleapis.com iam.googleapis.com
gcloud iam service-accounts create hobi-api --display-name="Hobi API"
account="hobi-api@${PROJECT_ID}.iam.gserviceaccount.com"
gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$account" --role=roles/datastore.user
```

La cuenta que despliega necesita permiso para usar la cuenta hobi-api y desplegar desde código fuente. La identidad de compilación de Cloud Build necesita el rol `roles/run.builder` en el proyecto. Consulta [los requisitos de Cloud Run](https://cloud.google.com/run/docs/deploying-source-code) para la identidad de compilación de tu proyecto.

## Secretos

Crea en Secret Manager el secreto `hobi-nim-keys` con el valor de NVIDIA_API_KEYS, sin el nombre de la variable ni comillas. Usa la consola o estos comandos. Los comandos leen únicamente las claves desde el archivo local y las pasan por entrada estándar. No imprimas las claves ni las incluyas en los argumentos.

```bash
set -o pipefail
gcloud secrets create hobi-nim-keys --replication-policy=automatic
keys=$(sed -n 's/^NVIDIA_API_KEYS=//p' .env)
test -n "$keys" && printf '%s' "$keys" | gcloud secrets versions add hobi-nim-keys --data-file=-
unset keys
gcloud secrets add-iam-policy-binding hobi-nim-keys --member="serviceAccount:$account" --role=roles/secretmanager.secretAccessor
```

Para rotar claves, crea una versión nueva del secreto y vuelve a desplegar con ese número. Desactiva la versión anterior después de verificar la nueva revisión.

## Publicar una revisión

```bash
python -m pip install -r requirements-dev.txt
python -m ruff check hobi tests
python -m unittest discover -s tests
export SECRET_VERSION=1
export NVIDIA_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b
./scripts/deploy.sh
```

Usa el número real de versión y un modelo habilitado en tu cuenta NVIDIA. El script despliega desde el Dockerfile y excluye los archivos .env del contexto de subida y de la imagen. Cloud Run acepta conexiones HTTPS públicas para que la aplicación pueda enviar su propio ID token de Firebase. Solo /health responde sin autenticación. El modo de producción exige proyecto y claves, ignora LOCAL_TOKEN y utiliza Firestore.

Comprueba GET /health, luego POST /v1/challenges/daily con un ID token de prueba. Una segunda llamada del mismo usuario y día debe devolver el mismo ID. Verifica el cambio único con /v1/challenges/swap. Configura alertas de gasto y cuotas en Google y NVIDIA antes de abrir el acceso a más usuarios. El límite HTTP es por instancia y no sustituye una cuota global.
