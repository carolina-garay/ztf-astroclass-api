"""Train, evaluate, version and register; no fitting at API startup."""
import argparse
from datetime import datetime, timezone
from importlib.metadata import version as pkg_version
from io import BytesIO
import json
import os
import platform
import time
import joblib
import pandas as pd
import numpy as np
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.ensemble import RandomForestClassifier
from sklearn.dummy import DummyClassifier
from sklearn.model_selection import train_test_split, StratifiedKFold, cross_validate
from sklearn.metrics import accuracy_score, balanced_accuracy_score, roc_auc_score, average_precision_score, f1_score, confusion_matrix
from .data import FEATURES, CATALOG, QUERY, CoverageSelector, clean, sample
from .registry import Registry, History, sha, read_dataset, valid_version

def scores(model,X,y):
    pred=model.predict(X)
    prob=model.predict_proba(X)[:,1]
    return dict(accuracy=accuracy_score(y,pred),balanced_accuracy=balanced_accuracy_score(y,pred),roc_auc=roc_auc_score(y,prob),average_precision=average_precision_score(y,prob),f1_ecl=f1_score(y,pred),confusion_matrix=confusion_matrix(y,pred,labels=[0,1]).tolist())

def run(dataset,trees=500,leaf=2,previous=None,version=None,fixture=False,cv_folds=5):
    if trees<1 or leaf<1: raise ValueError("Invalid hyperparameters")
    if fixture and os.getenv("MODEL_BUCKET"): raise ValueError("Synthetic data cannot be uploaded to production")
    started=datetime.now(timezone.utc)
    version=valid_version(version or started.strftime("v%Y%m%d_%H%M%S_%f"))
    registry=Registry()
    raw=read_dataset(dataset)
    frame=pd.read_csv(BytesIO(raw),dtype={"ID":str,"_row_id":str})
    d=sample(frame) if "_row_id" in frame and "type_clean" in frame else clean(frame)
    y=d.target.to_numpy()
    if d.target.nunique()!=2 or d.target.value_counts().min()<20: raise ValueError("Need both classes, >=20 examples each")
    X=d[FEATURES]
    tr,te=train_test_split(np.arange(len(d)),test_size=.25,random_state=42,stratify=y)
    folds=list(StratifiedKFold(n_splits=cv_folds,shuffle=True,random_state=42).split(X.iloc[tr],y[tr]))
    splits=pd.DataFrame({"row_id":d._row_id,"partition":"test","cv_validation_fold":pd.array([pd.NA]*len(d),dtype="Int64")})
    splits.loc[tr,"partition"]="train"
    for k,(_,va) in enumerate(folds,1): splits.loc[tr[va],"cv_validation_fold"]=k
    split_bytes=splits.to_csv(index=False).encode()
    fingerprint=sha(d[["_row_id","target",*FEATURES]].to_csv(index=False).encode())
    prior=registry.metadata(previous) if previous else None
    if prior and (prior["dataset_fingerprint"]!=fingerprint or prior["split_sha256"]!=sha(split_bytes)):
        raise ValueError("Previous version uses another dataset or split; no valid comparison")
    pipe=Pipeline([("coverage",CoverageSelector(.5)),("imputer",SimpleImputer(strategy="median")),("model",RandomForestClassifier(n_estimators=trees,min_samples_leaf=leaf,class_weight="balanced",random_state=42,n_jobs=1))])
    baseline=DummyClassifier(strategy="most_frequent").fit(X.iloc[tr],y[tr])
    start=time.perf_counter()
    cv=cross_validate(pipe,X.iloc[tr],y[tr],cv=folds,scoring={"accuracy":"accuracy","balanced_accuracy":"balanced_accuracy","roc_auc":"roc_auc","average_precision":"average_precision","f1_ecl":"f1"},error_score="raise")
    cv_seconds=time.perf_counter()-start
    start=time.perf_counter()
    pipe.fit(X.iloc[tr],y[tr])
    fit_seconds=time.perf_counter()-start
    train,test=scores(pipe,X.iloc[tr],y[tr]),scores(pipe,X.iloc[te],y[te])
    cv_metrics={k[5:]:{"mean":float(np.mean(v)),"std":float(np.std(v))} for k,v in cv.items() if k.startswith("test_")}
    delta={k:float(test[k]-prior["test"][k]) for k in test if k!="confusion_matrix"} if prior else None
    cv_delta=float(cv_metrics["balanced_accuracy"]["mean"]-prior["cv"]["balanced_accuracy"]["mean"]) if prior else None
    output=BytesIO();joblib.dump(pipe,output,compress=3);blob=output.getvalue()
    pred=pd.DataFrame({"row_id":d.iloc[te]._row_id.to_numpy(),"reference":y[te],"prediction":pipe.predict(X.iloc[te]),"prob_ecl":pipe.predict_proba(X.iloc[te])[:,1]}).to_csv(index=False).encode()
    md={"version":version,"created_utc":started.isoformat(),"model_type":"RandomForestClassifier","fixture_only":fixture,"dataset":dataset,"catalog":CATALOG,"query":QUERY,"raw_sha256":sha(raw),"dataset_fingerprint":fingerprint,"split_sha256":sha(split_bytes),"artifact_sha256":sha(blob),"artifact_bytes":len(blob),"n":len(d),"n_train":len(tr),"n_test":len(te),"class_counts":{str(k):int(v) for k,v in d.type_clean.value_counts().items()},"positive_class":"ECL","features":FEATURES,"selected_features":pipe.named_steps["coverage"].columns_,"hyperparameters":{"n_estimators":trees,"min_samples_leaf":leaf,"random_state":42,"class_weight":"balanced","n_jobs":1},"cv_folds":cv_folds,"fit_seconds":fit_seconds,"cv_seconds":cv_seconds,"train":train,"test":test,"cv":cv_metrics,"baseline_test":scores(baseline,X.iloc[te],y[te]),"previous_version":previous,"delta_test":delta,"delta_cv_balanced_accuracy":cv_delta,"versions":{"python":platform.python_version(),**{p:pkg_version(p) for p in ["numpy","pandas","scikit-learn","joblib"]}},"git_sha":os.getenv("GIT_SHA","unrecorded")}
    prefix=f"versions/{version}"
    for name,content in [("model.joblib",blob),("split_ids.csv",split_bytes),("test_predictions.csv",pred)]:
        registry.put(f"{prefix}/{name}",content)
    # Publish metadata last, marking the version complete.
    registry.put(f"{prefix}/metadata.json",json.dumps(md,indent=2,allow_nan=False).encode())
    History().write("models",version,md)
    print(json.dumps(md,indent=2,allow_nan=False))
    return md

def main():
    """Interfaz de ejecución para entrenar modelos Random Forest."""

    parser = argparse.ArgumentParser(
        description="Train and register ZTF AstroClass models"
    )

    parser.add_argument("--data", required=True)
    parser.add_argument("--trees", type=int, default=500)
    parser.add_argument("--leaf", type=int, default=2)
    parser.add_argument("--previous")
    parser.add_argument("--version")
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--folds", type=int, default=5)

    args = parser.parse_args()

    run(
        dataset=args.data,
        trees=args.trees,
        leaf=args.leaf,
        previous=args.previous,
        version=args.version,
        fixture=args.fixture,
        cv_folds=args.folds
    )
