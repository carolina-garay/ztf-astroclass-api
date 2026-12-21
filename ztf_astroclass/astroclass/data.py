"""Data preparation matching TP1's ZTF sample and feature semantics."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

FEATURES = ["log_Per", "gAmp", "rAmp", "g_r", "rmag", "Ng", "Nr"]
COLS = ["ID", "RAJ2000", "DEJ2000", "Per", "gmag", "rmag", "gAmp", "rAmp", "Ng", "Nr", "Type"]
CATALOG = "J/ApJS/249/18/table2"
QUERY = {"ra_deg": 83.8221, "dec_deg": -5.3911, "radius_deg": 5.0, "row_limit": 50000}

def fetch(path: Path):
    from astropy.coordinates import SkyCoord
    import astropy.units as u
    from astroquery.vizier import Vizier
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError("Existing snapshot: choose another path instead of overwriting.")
    last = None
    for server in ["vizier.cds.unistra.fr", "vizier.cfa.harvard.edu", "vizier.china-vo.org"]:
        try:
            v = Vizier(columns=COLS, row_limit=QUERY["row_limit"])
            v.VIZIER_SERVER, v.TIMEOUT = server, 90
            result = v.query_region(SkyCoord(QUERY["ra_deg"]*u.deg, QUERY["dec_deg"]*u.deg),
                                    radius=QUERY["radius_deg"]*u.deg, catalog=CATALOG)
            if not result or not len(result[0]):
                raise ValueError("Empty result")
            d = result[0].to_pandas()
            if len(d) >= QUERY["row_limit"]:
                raise ValueError("Possible truncation: review query limits")
            d.to_csv(path, index=False)
            print(f"{server}: {len(d)} rows -> {path}")
            return
        except Exception as exc:
            last = exc
            print(f"{server}: {exc}")
    raise RuntimeError("VizieR download failed; retry in Colab or use a saved CSV") from last

def clean(raw):
    d = raw.copy()
    if not set(COLS).issubset(d.columns):
        raise ValueError(f"Required raw catalog columns: {COLS}")
    d["ID"] = d.ID.astype("string").str.strip()
    if d.ID.isna().any() or d.ID.eq("").any():
        raise ValueError("Missing catalog ID")
    for c in COLS[1:-1]:
        d[c] = pd.to_numeric(d[c], errors="coerce").replace([np.inf,-np.inf], np.nan)
    d = d[d.RAJ2000.between(0,360,inclusive="left") & d.DEJ2000.between(-90,90)].drop_duplicates().copy()
    if d.ID.duplicated().any():
        raise ValueError("Duplicate catalog IDs with different rows")
    d["_row_id"] = "ztf:" + d.ID
    d = d[d.Per.between(.02,5000)].copy()
    for c in ["gAmp","rAmp"]:
        d.loc[~d[c].between(0,10),c]=np.nan
    for c in ["gmag","rmag"]:
        d.loc[~d[c].between(5,30),c]=np.nan
    for c in ["Ng","Nr"]:
        d.loc[(d[c]<0)|(d[c]!=np.floor(d[c])),c]=np.nan
    d["log_Per"]=np.log10(d.Per)
    d["g_r"]=d.gmag-d.rmag
    d.loc[~d.g_r.between(-3,6),"g_r"]=np.nan
    t=d.Type.fillna("").astype(str).str.upper().str.replace(" ","",regex=False).str.strip()
    d["type_clean"]=np.select([t.str.startswith(("EA","EB","EW","ECL")),t.str.startswith(("BY","RSCVN","RS","ROT"))],["ECL","ROT"],default="OTHER")
    return sample(d)

def sample(d):
    d=d.copy()
    required=["_row_id","type_clean",*FEATURES]
    if not set(required).issubset(d.columns):
        raise ValueError(f"Required clean columns: {required}")
    d=d[d.type_clean.isin(["ROT","ECL"])].copy()
    for c in FEATURES:
        d[c]=pd.to_numeric(d[c],errors="coerce").replace([np.inf,-np.inf],np.nan)
    d=d[d[FEATURES].notna().mean(axis=1)>=.60].copy()
    if d._row_id.isna().any() or d._row_id.duplicated().any():
        raise ValueError("Missing or duplicate row IDs")
    d["target"]=(d.type_clean=="ECL").astype(int)
    return d.sort_values("_row_id",kind="stable").reset_index(drop=True)

class CoverageSelector(BaseEstimator, TransformerMixin):
    def __init__(self,min_coverage=.5): self.min_coverage=min_coverage
    def fit(self,X,y=None):
        self.columns_=X.columns[X.notna().mean()>=self.min_coverage].tolist()
        if not self.columns_: raise ValueError("No features meet training coverage")
        return self
    def transform(self,X): return X.loc[:,self.columns_]
    def get_feature_names_out(self,input_features=None): return np.asarray(self.columns_,dtype=object)

def main():
    """Interfaz de ejecución para descargar el catálogo ZTF."""

    parser = argparse.ArgumentParser(
        description="Download ZTF astronomical catalog"
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/ztf_raw.csv")
    )

    args = parser.parse_args()

    fetch(args.output)
