# Bootstrap GCP y GitHub (administrador, una sola vez)

No ejecutar hasta confirmar PROJECT_ID, titular de facturación y presupuesto.
Usar el proyecto de la cursada, no crear un segundo proyecto por defecto.

1. Desde Cloud Shell (sesión autenticada), verificar `gcloud config get-value project`,
   `gcloud projects describe "$PROJECT_ID"` y `gcloud billing projects describe "$PROJECT_ID"`.
2. En Billing > Budgets & alerts configurar una alerta para el proyecto y destinatarios (la alerta no bloquea cargos).
3. Confirmar que existe el bucket privado de Terraform `gs://${PROJECT_ID}-tfstate`.
   Si no existe, crearlo (región del curso, acceso uniforme, versionado). No borrar el estado previo:
   esta solución usa prefijo independiente `ztf-astroclass`.
4. Reutilizar la federación OIDC de la clase 4 o crear una cuyo mapping incluya
   `attribute.repository=assertion.repository` y cuya condición restrinja el repositorio real
   y, para despliegue, `assertion.ref == 'refs/heads/main'`.
5. Configurar una cuenta de servicio dedicada en GCP y el binding
   `roles/iam.workloadIdentityUser` para el principalSet del repositorio.
   El administrador debe revisar las autorizaciones que necesita Terraform para
   crear servicios, cuentas de servicio, IAM, VPC, bucket, Artifact Registry, Firestore y GKE.
   Como punto de partida para un entorno académico aislado, requiere permisos de
   Service Usage Admin, Compute Network Admin, Kubernetes Engine Admin,
   Artifact Registry Admin, IAM Service Account Admin y User, Project IAM Admin,
   Cloud Datastore Owner y Storage Admin (o roles personalizados equivalentes);
   acotar preferentemente al entorno de este trabajo. No otorgar Owner;
   no crear claves JSON. Si la política institucional no permite esos permisos,
   aplicar Terraform inicialmente mediante un administrador y asignar solamente
   permisos de despliegue y publicación a CI.
6. GitHub > Settings > Secrets and variables > Actions > Variables:
   GCP_PROJECT_ID, GCP_WORKLOAD_IDENTITY_PROVIDER (ruta completa),
   GCP_DEPLOY_SERVICE_ACCOUNT (email de cuenta dedicada), GCP_REGION y GCP_ZONE
   (opcionales, por defecto us-central1 y us-central1-a).
7. Crear environment `astroclass-production`. Si el plan lo permite, exigir
   aprobación antes de los jobs y limitarlo a main. Cada workflow cloud es manual.
8. Verificar que la cuenta de deploy puede acceder al bucket de estado y al cluster.
9. Ejecutar workflow AstroClass CI; después AstroClass GCP lifecycle > start.
   A partir de aquí GKE tiene costos. No ejecutarlo sin autorización.
