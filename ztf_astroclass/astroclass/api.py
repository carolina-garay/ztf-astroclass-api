"""A stateless, fixed-version inference service with persistent audit history."""
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime,timezone
import logging
import math
import os
import threading
import time
import uuid
import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool
from .data import FEATURES
from .registry import Registry,History

log=logging.getLogger(__name__)
class Features(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    log_Per:float|None=Field(None,ge=math.log10(.02),le=math.log10(5000))
    gAmp:float|None=Field(None,ge=0,le=10)
    rAmp:float|None=Field(None,ge=0,le=10)
    g_r:float|None=Field(None,ge=-3,le=6)
    rmag:float|None=Field(None,ge=5,le=30)
    Ng:int|None=Field(None,ge=0)
    Nr:int|None=Field(None,ge=0)
    @model_validator(mode="after")
    def coverage(self):
        if sum(v is not None for v in self.model_dump().values())<5:
            raise ValueError("At least five of seven features required")
        return self

class Prediction(BaseModel):
    request_id:str
    model_version:str
    classification:str
    probabilities:dict[str,float]
    inference_ms:float

# Prometheus text exposition with per-process histogram, low-cardinality labels.
BUCKETS=(.005,.01,.025,.05,.1,.25,.5,1,2.5,5,10)
class Metrics:
    def __init__(self):
        self.lock=threading.Lock();self.count=Counter();self.buckets=Counter();self.total=0;self.sum=0.;self.db_errors=0
    def observe(self,status,secs):
        with self.lock:
            self.count[status]+=1;self.total+=1;self.sum+=secs
            for b in BUCKETS:
                if secs<=b:self.buckets[b]+=1
    def db_failure(self):
        with self.lock:self.db_errors+=1
    def render(self):
        with self.lock:
            lines=["# HELP astroclass_predictions_total Prediction requests by HTTP status.","# TYPE astroclass_predictions_total counter"]
            lines += [f'astroclass_predictions_total{{status="{s}"}} {n}' for s,n in sorted(self.count.items())]
            lines += ["# HELP astroclass_request_duration_seconds Full predict request latency.","# TYPE astroclass_request_duration_seconds histogram"]
            lines += [f'astroclass_request_duration_seconds_bucket{{le="{b}"}} {self.buckets[b]}' for b in BUCKETS]
            lines += [f'astroclass_request_duration_seconds_bucket{{le="+Inf"}} {self.total}',f"astroclass_request_duration_seconds_count {self.total}",f"astroclass_request_duration_seconds_sum {self.sum}","# TYPE astroclass_history_errors_total counter",f"astroclass_history_errors_total {self.db_errors}"]
            return "\n".join(lines)+"\n"

def create_app():
    metrics=Metrics()
    @asynccontextmanager
    async def lifespan(app):
        version=os.environ["MODEL_VERSION"]
        model,md=Registry().model(version)
        if md.get("fixture_only") and os.getenv("ALLOW_TEST_FIXTURE")!="1":
            raise RuntimeError("Synthetic model cannot serve real inference")
        if md.get("features")!=FEATURES:
            raise RuntimeError("Model feature schema differs from API")
        app.state.model=model;app.state.metadata=md;app.state.history=History()
        yield
    app=FastAPI(title="ZTF AstroClass API",version="1.0.0",lifespan=lifespan)
    @app.middleware("http")
    async def record(request,call_next):
        if request.url.path!="/predict":return await call_next(request)
        start=time.perf_counter();request.state.request_id=str(uuid.uuid4())
        try: response=await call_next(request)
        except Exception:
            log.exception("Inference failed")
            response=JSONResponse({"detail":"Inference failed"},status_code=500)
        payload={"request_id":request.state.request_id,"timestamp_utc":datetime.now(timezone.utc).isoformat(),"status":response.status_code,"latency_before_history_ms":(time.perf_counter()-start)*1000,"model_version":app.state.metadata["version"],"pod":os.getenv("HOSTNAME","local"),**getattr(request.state,"event",{})}
        try: await run_in_threadpool(app.state.history.write,"inferences",request.state.request_id,payload)
        except Exception:
            log.exception("History persistence failed");metrics.db_failure()
            response=JSONResponse({"detail":"History unavailable; retry later"},status_code=503)
        metrics.observe(response.status_code,time.perf_counter()-start)
        return response
    @app.get("/healthz")
    def health():return {"status":"ok","model_version":app.state.metadata["version"]}
    @app.get("/metrics",response_class=PlainTextResponse)
    def prometheus():return PlainTextResponse(metrics.render(),media_type="text/plain; version=0.0.4")
    @app.get("/model")
    def metadata():return app.state.metadata
    @app.post("/predict",response_model=Prediction)
    def predict(features:Features,request:Request):
        start=time.perf_counter()
        x=pd.DataFrame([features.model_dump()],columns=FEATURES,dtype=float)
        prob=app.state.model.predict_proba(x)[0]
        label="ECL" if int(prob.argmax())==1 else "ROT"
        result={"request_id":request.state.request_id,"model_version":app.state.metadata["version"],"classification":label,"probabilities":{"ROT":float(prob[0]),"ECL":float(prob[1])},"inference_ms":(time.perf_counter()-start)*1000}
        request.state.event={"input":features.model_dump(),"prediction":result}
        return result
    return app

app=create_app()
