terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
  backend "gcs" {
    prefix = "ztf-astroclass"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

data "google_project" "this" {
  project_id = var.project_id
}

locals {
  bucket = "${var.project_id}-ztf-astroclass"
  principals = {
    for name in ["astroclass-api", "astroclass-trainer"] :
    name => "principal://iam.googleapis.com/projects/${data.google_project.this.number}/locations/global/workloadIdentityPools/${var.project_id}.svc.id.goog/subject/ns/astroclass/sa/${name}"
  }
}

resource "google_project_service" "apis" {
  for_each           = toset(["compute.googleapis.com", "container.googleapis.com", "artifactregistry.googleapis.com", "firestore.googleapis.com", "storage.googleapis.com", "iam.googleapis.com", "iamcredentials.googleapis.com"])
  service            = each.key
  disable_on_destroy = false
}

resource "google_storage_bucket" "models" {
  name                        = local.bucket
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  versioning { enabled = true }
  depends_on = [google_project_service.apis]
}

resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = "ztf-astroclass"
  format        = "DOCKER"
  description   = "Git SHA versioned AstroClass images"
  depends_on    = [google_project_service.apis]
}

resource "google_firestore_database" "history" {
  project                 = var.project_id
  name                    = "astroclass"
  location_id             = var.region
  type                    = "FIRESTORE_NATIVE"
  deletion_policy         = "ABANDON"
  delete_protection_state = "DELETE_PROTECTION_ENABLED"
  depends_on              = [google_project_service.apis]
}

resource "google_compute_network" "network" {
  name                    = "astroclass-network"
  auto_create_subnetworks = false
  depends_on              = [google_project_service.apis]
}

resource "google_compute_subnetwork" "subnet" {
  name          = "astroclass-subnet"
  region        = var.region
  network       = google_compute_network.network.id
  ip_cidr_range = "10.41.0.0/24"
  secondary_ip_range {
    range_name    = "pods"
    ip_cidr_range = "10.42.0.0/16"
  }
  secondary_ip_range {
    range_name    = "services"
    ip_cidr_range = "10.43.0.0/20"
  }
}

resource "google_service_account" "node" {
  account_id   = "astroclass-gke-node"
  display_name = "AstroClass GKE node"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "node" {
  for_each = toset(["roles/container.defaultNodeServiceAccount", "roles/artifactregistry.reader"])
  project  = var.project_id
  role     = each.key
  member   = "serviceAccount:${google_service_account.node.email}"
}

resource "google_container_cluster" "gke" {
  count                    = var.enable_cluster ? 1 : 0
  name                     = "astroclass-gke"
  location                 = var.zone
  network                  = google_compute_network.network.id
  subnetwork               = google_compute_subnetwork.subnet.id
  remove_default_node_pool = true
  initial_node_count       = 1
  deletion_protection      = false
  release_channel { channel = "REGULAR" }
  workload_identity_config { workload_pool = "${var.project_id}.svc.id.goog" }
  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }
  depends_on = [google_project_iam_member.node]
}

resource "google_container_node_pool" "nodes" {
  count      = var.enable_cluster ? 1 : 0
  name       = "cpu-pool"
  location   = var.zone
  cluster    = google_container_cluster.gke[0].name
  node_count = var.node_count
  node_config {
    machine_type    = var.machine_type
    disk_type       = "pd-standard"
    disk_size_gb    = 30
    service_account = google_service_account.node.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
    workload_metadata_config { mode = "GKE_METADATA" }
    shielded_instance_config { enable_secure_boot = true }
  }
}

# Kubernetes service accounts get distinct storage permissions.
resource "google_storage_bucket_iam_member" "api" {
  count      = var.enable_cluster ? 1 : 0
  bucket     = google_storage_bucket.models.name
  member     = local.principals["astroclass-api"]
  role       = "roles/storage.objectViewer"
  depends_on = [google_container_cluster.gke]
}
resource "google_storage_bucket_iam_member" "trainer" {
  for_each   = var.enable_cluster ? toset(["roles/storage.objectViewer", "roles/storage.objectCreator"]) : toset([])
  bucket     = google_storage_bucket.models.name
  member     = local.principals["astroclass-trainer"]
  role       = each.key
  depends_on = [google_container_cluster.gke]
}
resource "google_project_iam_member" "history" {
  for_each = var.enable_cluster ? local.principals : {}
  project  = var.project_id
  role     = "roles/datastore.user"
  member   = each.value
  condition {
    title       = "AstroclassDatabaseOnly"
    expression  = "resource.name == 'projects/${var.project_id}/databases/astroclass'"
    description = "Allow access to only the named AstroClass database"
  }
  depends_on = [google_container_cluster.gke, google_firestore_database.history]
}

output "bucket" { value = google_storage_bucket.models.name }
output "registry" { value = "${var.region}-docker.pkg.dev/${var.project_id}/ztf-astroclass" }
output "cluster" { value = var.enable_cluster ? google_container_cluster.gke[0].name : null }
