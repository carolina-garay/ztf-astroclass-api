"""Synthetic fixture is exclusively a software test, not astronomy evidence."""
import json,os,sqlite3,tempfile,unittest
from pathlib import Path
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
from astroclass.api import create_app
from astroclass.train import run
from astroclass.data import FEATURES

class IntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        root=Path(cls.tmp.name)
        os.environ.update(REGISTRY_DIR=str(root/"registry"),HISTORY_DB=str(root/"history.sqlite"),HISTORY_BACKEND="sqlite",ALLOW_TEST_FIXTURE="1")
        os.environ.pop("MODEL_BUCKET",None)
        rng=np.random.default_rng(42);n=80;y=np.arange(n)%2
        d=pd.DataFrame(dict(_row_id=[f"fixture:{i}" for i in range(n)],type_clean=np.where(y,"ECL","ROT"),log_Per=rng.normal(0,.25,n),gAmp=rng.uniform(.1,.8,n)+y*.2,rAmp=rng.uniform(.1,.6,n),g_r=rng.uniform(.2,1,n),rmag=rng.uniform(14,18,n),Ng=rng.integers(30,100,n),Nr=rng.integers(40,100,n)))
        cls.data=root/"fixture.csv";d.to_csv(cls.data,index=False)
        cls.a=run(str(cls.data),trees=5,fixture=True,version="v20260101_000001",cv_folds=2)
        cls.b=run(str(cls.data),trees=8,fixture=True,version="v20260101_000002",previous=cls.a["version"],cv_folds=2)
        os.environ["MODEL_VERSION"]=cls.b["version"]
    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
    def test_comparison(self):
        self.assertEqual(self.a["split_sha256"],self.b["split_sha256"])
        self.assertIsNotNone(self.b["delta_test"])
        self.assertGreater(self.b["fit_seconds"],0)
    def test_endpoints_and_history(self):
        with TestClient(create_app()) as c:
            self.assertEqual(c.get("/healthz").json()["status"],"ok")
            r=c.post("/predict",json={"log_Per":0,"gAmp":.2,"rAmp":.3,"g_r":.4,"rmag":16,"Ng":60,"Nr":80})
            self.assertEqual(r.status_code,200,r.text)
            self.assertAlmostEqual(sum(r.json()["probabilities"].values()),1)
            self.assertEqual(c.post("/predict",json={"gAmp":.2}).status_code,422)
            self.assertEqual(c.post("/predict",json={"log_Per":0,"gAmp":-.2,"rAmp":.3,"g_r":.4,"rmag":16,"Ng":60,"Nr":80}).status_code,422)
            self.assertIn('astroclass_predictions_total{status="200"} 1',c.get("/metrics").text)
            self.assertEqual(c.get("/model").json()["version"],self.b["version"])
        with sqlite3.connect(os.environ["HISTORY_DB"]) as db:
            self.assertEqual(db.execute("select count(*) from events where collection='models'").fetchone()[0],2)
            self.assertEqual(db.execute("select count(*) from events where collection='inferences'").fetchone()[0],3)
    def test_reject_fixture_by_default(self):
        os.environ.pop("ALLOW_TEST_FIXTURE")
        try:
            with self.assertRaises(RuntimeError):
                with TestClient(create_app()):pass
        finally:os.environ["ALLOW_TEST_FIXTURE"]="1"
    def test_raw_catalog_cleaning(self):
        from astroclass.data import clean
        raw=pd.DataFrame([
            dict(ID="123",RAJ2000=83.8,DEJ2000=-5.4,Per=2.0,gmag=16,rmag=15.5,gAmp=.4,rAmp=.3,Ng=50,Nr=60,Type="EA"),
            dict(ID="124",RAJ2000=83.9,DEJ2000=-5.3,Per=1.0,gmag=16,rmag=15.5,gAmp=.4,rAmp=.3,Ng=50,Nr=60,Type="BY"),
            dict(ID="125",RAJ2000=83.8,DEJ2000=-5.4,Per=0,gmag=16,rmag=15.5,gAmp=.4,rAmp=.3,Ng=50,Nr=60,Type="EA")
        ])
        d=clean(raw)
        self.assertEqual(len(d),2)
        self.assertEqual(d.target.tolist(),[1,0])
        self.assertAlmostEqual(d.log_Per.iloc[0],np.log10(2))
    def test_immutable(self):
        from astroclass.registry import Registry
        with self.assertRaises(FileExistsError):
            Registry().put("versions/"+self.b["version"]+"/metadata.json",b"do not overwrite")
