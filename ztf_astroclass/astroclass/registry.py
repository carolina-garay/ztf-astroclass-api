"""Immutable model versions, local or Google Cloud Storage, and telemetry."""
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path

def sha(data): return hashlib.sha256(data).hexdigest()

def valid_version(v):
    if not re.fullmatch(r"v\d{8}_\d{6}(?:_\d{6})?",v):
        raise ValueError("Version must have format vYYYYMMDD_HHMMSS[_microseconds]")
    return v

class Registry:
    def __init__(self,root=None):
        self.root=Path(root or os.getenv("REGISTRY_DIR","artifacts"))
        bucket=os.getenv("MODEL_BUCKET")
        self.bucket=None
        if bucket:
            from google.cloud import storage
            self.bucket=storage.Client(project=os.getenv("GCP_PROJECT_ID")).bucket(bucket)
    def get(self,key):
        return self.bucket.blob(key).download_as_bytes(timeout=60) if self.bucket else (self.root/key).read_bytes()
    def put(self,key,data):
        if self.bucket:
            self.bucket.blob(key).upload_from_string(data,if_generation_match=0,timeout=60)
        else:
            path=self.root/key
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as f: f.write(data)
    def metadata(self,version):
        return json.loads(self.get(f"versions/{valid_version(version)}/metadata.json"))
    def model(self,version):
        import io,joblib
        md=self.metadata(version)
        raw=self.get(f"versions/{version}/model.joblib")
        if sha(raw)!=md["artifact_sha256"]: raise ValueError("Model checksum does not match metadata")
        return joblib.load(io.BytesIO(raw)),md

def read_dataset(uri):
    if uri.startswith("gs://"):
        from google.cloud import storage
        bucket,key=uri[5:].split("/",1)
        return storage.Client().bucket(bucket).blob(key).download_as_bytes(timeout=120)
    return Path(uri).read_bytes()

class History:
    def __init__(self):
        self.db=None
        self.path=Path(os.getenv("HISTORY_DB","artifacts/history.sqlite"))
        if os.getenv("HISTORY_BACKEND","sqlite")=="firestore":
            from google.cloud import firestore
            self.db=firestore.Client(project=os.environ["GCP_PROJECT_ID"],database=os.getenv("FIRESTORE_DATABASE","astroclass"))
        else:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with sqlite3.connect(self.path,timeout=15) as c:
                c.execute("PRAGMA journal_mode=WAL")
                c.execute("CREATE TABLE IF NOT EXISTS events (collection TEXT, id TEXT, payload TEXT, PRIMARY KEY(collection,id))")
    def write(self,collection,key,event):
        if self.db:
            self.db.collection(collection).document(key).set(event,timeout=10)
        else:
            with sqlite3.connect(self.path,timeout=15) as c:
                c.execute("INSERT OR REPLACE INTO events VALUES (?,?,?)",(collection,key,json.dumps(event,allow_nan=False)))
