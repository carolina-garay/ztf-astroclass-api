# ZTF AstroClass API — Trabajo final UNLu

**Carolina del Valle Garay — Diplomatura de Posgrado en Desarrollo de Soluciones de Inteligencia Artificial Generativa en la Nube**

Servicio de clasificación ROT/ECL para variables periódicas ZTF. Extensión del Trabajo Práctico 1 (Random Forest y FFNN) y del template [infra-cloud-template](https://github.com/dpetrocelli/infra-cloud-template). Esta carpeta y los workflows `astroclass-*.yml` se agregan al repositorio generado desde la plantilla sin modificar los ejercicios de la cursada.

**Estado:** implementación, entrenamiento, evaluación, publicación de imágenes Docker, despliegue en GKE y pruebas de rendimiento completados satisfactoriamente. El clúster fue eliminado al finalizar los experimentos para controlar los costos.

## Caso científico

Chen et al. (2020), VizieR J/ApJS/249/18/table2, centro ICRS RA=83.8221°, Dec=-5.3911°, radio 5°. Etiquetas ECL/ROT; siete features del TP1. El periodo P se expresa en días y se transforma a log10(P); g-r es color fotométrico en magnitudes. El filtro mínimo exige 5 de 7 features observadas. El selector y las medianas se ajustan exclusivamente sobre train (y dentro de cada fold), luego Random Forest. Test estratificado 25%, semilla 42, CV estratificada en train. Los scores del modelo no son probabilidades calibradas. Las etiquetas son referencias de catálogo, no confirmación independiente.

## Instalación y descarga en Linux o Colab

Ejecutar en `ztf_astroclass/` con Python 3.12 y acceso a Internet. No subir credenciales, datos temporales, SQLite ni archivos de estado a Git.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-data.txt
python -m unittest discover -s tests
ztf-fetch --output data/ztf_raw.csv
```

Si VizieR no responde en Linux, ejecutar el mismo módulo en Colab y descargar el CSV. La fecha de consulta y el servidor se deben documentar. La muestra puede no coincidir exactamente con el TP1; usar el CSV congelado para todas las versiones. El código acepta también la tabla limpia original con `_row_id`, `type_clean` y features. No sobrescribe una descarga existente.

## Entrenamiento, evaluación y registro

Dos configuraciones propuestas: v1 reproduce el bosque del TP1 (500 árboles, hoja mínima 2), v2 explora un bosque más pequeño (100 árboles, hoja mínima 2). No se presume que mejore. Comparar CV de train para elegir y reportar test sin usarlo como optimizador repetitivo. Para un estudio posterior, reservar un conjunto externo completamente nuevo.

```bash
V1=$(date -u +v%Y%m%d_%H%M%S)
ztf-train --data data/ztf_raw.csv --version "$V1" --trees 500
V2=$(date -u +v%Y%m%d_%H%M%S)
ztf-train --data data/ztf_raw.csv --version "$V2" --trees 100 --previous "$V1"
export MODEL_VERSION="$V1"
uvicorn astroclass.api:app --host 127.0.0.1 --port 8081
```

Cada versión contiene `model.joblib`, `metadata.json` (tamaño, hashes, versiones, hiperparámetros, clases, tiempos de ajuste/CV, métricas train/test/CV, baseline, comparación previa), `split_ids.csv` y `test_predictions.csv`. Se rechaza comparar distinta muestra o partición. Los archivos no se sobreescriben. En nube se escriben en `gs://PROJECT-ztf-astroclass/versions/VERSION/`. Firestore conserva los registros de modelos y de inferencia. Cargar joblib únicamente desde nuestro bucket de confianza; el hash verifica integridad, no firma o autenticidad frente a un atacante con permisos de escritura.

## API

| Método | Ruta | Propósito |
|---|---|---|
| GET | /healthz | Estado y versión cargada |
| GET | /metrics | Prometheus contador, histograma de latencia y fallos de registro |
| GET | /model | Metadata de la versión activa |
| GET | /docs | Swagger/OpenAPI |
| POST | /predict | Clasificar una fuente ROT/ECL |

Ejemplo (valores ilustrativos, no una fuente medida):

```bash
curl -s http://127.0.0.1:8081/healthz
curl -s http://127.0.0.1:8081/predict -H 'Content-Type: application/json' \
  -d '{"log_Per":0.15,"gAmp":0.30,"rAmp":0.25,"g_r":0.5,"rmag":16.1,"Ng":80,"Nr":75}'
curl -s http://127.0.0.1:8081/metrics
```

Respuesta: `request_id` (UUID), `model_version`, `classification` ROT/ECL, `probabilities` ROT y ECL que suman 1, `inference_ms`. Error 422 si falta cobertura, campo inválido o desconocido; 503 si falla persistencia; 500 si falla inferencia. Los valores ausentes son null, no cero; mínimo cinco no nulos. La latencia del histograma incluye registro en DB; la latencia en respuesta es de inferencia y preparación. Firestore registra timestamp UTC, estado, latencia previa al registro, pod, entrada válida, resultado y versión. Las métricas se exponen por pod.

## Arquitectura del servicio

```mermaid
flowchart LR
  Z[VizieR ZTF] --> D[GCS: snapshot]
  G[GitHub Actions / OIDC] --> T[Terraform]
  G --> A[Artifact Registry]
  T --> K[GKE]
  A --> K
  D --> J[Job de entrenamiento]
  J --> M[GCS: versiones y metadata]
  J --> F[Firestore: historial]
  M --> P[Deployment FastAPI]
  U[Cliente de prueba dentro de GKE] --> S[Service ClusterIP]
  S --> P
  P --> F
  P --> R[Prometheus: /metrics]
```

GKE Standard zonal, propuesta: 2 nodos e2-standard-2, región us-central1, zona us-central1-a; 1, 3 o 5 réplicas del API, 200m/384Mi por pod solicitados, 700m/768Mi límites. Una réplica no equivale a un nodo; varias comparten un nodo. Firestore externo evita bases SQLite separadas por réplicas. Service ClusterIP privado: para ensayo externo usar port-forward autenticado; no expone endpoint público sin TLS/auth. El benchmark usa servicio interno para distribuir peticiones. La cuenta de entrenamiento escribe versiones, API sólo lee bucket; ambas registran con Workload Identity. El modelo no se entrena al arrancar un contenedor y la versión activa es explícita.

## Nube: secuencia reproducible

1. Crear repo desde **Use this template**, no fork. Copiar esta extensión incluida en el ZIP a la raíz. Revisar y ejecutar `git add ztf_astroclass .github/workflows/astroclass-*.yml`; commit y push.
2. Seguir [bootstrap](scripts/bootstrap-checklist.md). Configurar presupuesto antes de crear recursos.
3. En Actions ejecutar CI; verificar test, build, Terraform validate y Helm lint. CI local no gasta GCP.
4. En Actions > AstroClass GCP lifecycle > Run workflow > `start`: Terraform crea infraestructura y GKE. Revisar logs y outputs.
5. Congelar y upload de datos desde entorno autenticado (no ejecutar si el proyecto no está confirmado):

```bash
export PROJECT_ID="TU_ID_REAL"
gcloud storage cp --no-clobber data/ztf_raw.csv "gs://${PROJECT_ID}-ztf-astroclass/datasets/ztf_raw.csv"
```

6. Workflow `train`, data_uri del CSV, version UTC de v1, trees=500, leaf=2. Repetir con v2, trees=100, previous=v1. Conservar logs y descargar metadata. El mismo código de entrenamiento corre como Kubernetes Job con recursos CPU; no requiere GPU.
7. Elegir una versión según CV/compromiso científico y de recursos; workflow `deploy` con version exacta. El tag de contenedor usa SHA y el modelo es independiente.
8. Desde Cloud Shell, verificá:

```bash
gcloud container clusters get-credentials astroclass-gke --zone us-central1-a --project "$PROJECT_ID"
kubectl -n astroclass get pods,svc,deploy -o wide
kubectl get nodes -o wide
kubectl -n astroclass port-forward svc/astroclass 8081:8081
```

9. Workflow `benchmark`: 12 escenarios, 30 s por combinación con concurrencias 1/2/5/10 y réplicas 1/3/5. Reporta JSONL, nodos, pods, uso de CPU/memoria si metrics-server está disponible, p50/p95/p99 en respuestas exitosas, throughput, error rate y código. No confundir cantidad de concurrentes con requests por segundo. No usar port-forward como generador de carga. Sin HPA durante las mediciones controladas; repetir escenarios si hay tiempo y anotar condiciones. Descargar artefactos de Actions antes de detener.
10. Configurar scrape de Prometheus desde infraestructura de observabilidad del curso (labels app=astroclass, puerto http, path /metrics) si se usa Grafana. Confirmar targets activos; las anotaciones requieren un scraper que las interprete.
11. Workflow `stop` pone enable_cluster=false y elimina el GKE y node pool del proyecto **AstroClass**, preservando bucket, Firestore, repositorio de imágenes y estado. Verificar que desapareció el cluster y revisar facturación residual; borrar recursos persistentes solamente tras exportar resultados y autorización expresa. No destruir la infraestructura de otras prácticas.

## Limitaciones y análisis

- Los resultados del TP1 (626 objetos, BA RF=0.9041, AUC 0.9649) son referencia histórica, no nueva ejecución.
- No hay garantía de replicar el TP1 si cambia el catálogo, versiones o partición exacta. No falsear ni repetir números de test como si fueran de la nueva descarga.
- Sesgo observacional, etiquetas imperfectas, cobertura pequeña y ausencia de validación externa. No detectar objetos arbitrarios: la API presupone variables periódicas de las poblaciones entrenadas.
- Seguridad: no acceso público por defecto, sin claves de servicio, privilegios separados. Para producción abierta faltan autenticación/autorización de clientes, rate limiting, TLS, gestión de incidentes, alertas y SLO.
- Costos: GKE, Firestore, almacenamiento y Artifact Registry generan gastos. La alerta de presupuesto no fija un límite de gasto. Los datos de benchmarking contabilizan escrituras; revisar consumo. No operar la infraestructura por fuera de un presupuesto autorizado.

## Resultados experimentales obtenidos

Proyecto GCP: `unlu-ia-garay`.

- 626 objetos astronómicos reales del catálogo ZTF.
- Dos versiones de Random Forest: 500 y 100 árboles.
- Accuracy test: 90,45 % en ambas versiones.
- Modelo seleccionado: `v20261221_000732`.
- Despliegue efectivo en GKE con dos nodos e2-standard-2.
- Doce escenarios de carga: 1, 3 y 5 réplicas,
  con 1, 2, 5 y 10 clientes concurrentes.
- 14.329 peticiones exitosas y cero errores HTTP.
- Throughput máximo observado: 69,60 peticiones/s.
- Reducción de latencia media: 65,9 % al pasar
  de una a cinco réplicas con diez clientes.

El entrenamiento y aprovisionamiento se realizaron localmente.
La publicación de imágenes, el despliegue y las pruebas de carga
se ejecutaron mediante GitHub Actions con autenticación OIDC.

El flujo de entrenamiento en Kubernetes está implementado,
pero no fue ejecutado en esta experiencia. Requiere revisar
los permisos de creación del namespace.

No se obtuvieron mediciones de CPU y memoria durante el benchmark
debido a restricciones de acceso a la API de métricas.

### Evidencias de ejecución

- [Integración continua](https://github.com/carolina-garay/ztf-astroclass-api/actions/runs/50716093520)
- [Publicación Docker](https://github.com/carolina-garay/ztf-astroclass-api/actions/runs/50716725933)
- [Despliegue GKE](https://github.com/carolina-garay/ztf-astroclass-api/actions/runs/50719975109)
- [Benchmark](https://github.com/carolina-garay/ztf-astroclass-api/actions/runs/50721921694)

El clúster GKE fue eliminado mediante Terraform, conservando
los datos, modelos, Firestore y Artifact Registry.
