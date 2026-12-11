"""Build separate, time-ordered growth models for three donor tiers.

Tiers are $51-$149 -> $250+, $150-$299 -> $500+, and $300-$600 -> $1,200+.
Models select from FY2024 -> FY2025 validation only; FY2025 -> FY2026 is a
frozen stress test. Each queue is household-deduplicated and contains no
contact information. The top 20 are marked for human review; all other rows
are only candidates for consent-filtered, approved digital nurture.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

NUM=["score_year_giving","score_year_payment_count","score_year_max_payment","payment_amount_to_score","payment_count_to_score","modern_years_active","recurring_giving_t","is_recurring_t","has_outright_t","soft_amount_to_score","soft_credit_count_to_score","has_soft_credit_history","has_daf_history","has_legacy_history","legacy_years_active","tenure_years","prior_year_giving","prior_year_observed","growth_vs_prior","prior_major","passport_titles_prior","passport_genre_breadth_prior","passport_observed_prior","prior_campaign_record_count","prior_campaign_method_breadth","campaign_observed_prior"]
CAT=["momentum_group"]
TIERS=[("early_growth_51_149",51,149,250),("mid_growth_150_299",150,299,500),("upper_growth_300_600",300,600,1200)]
KS=(20,125,1000,5000)

def model():
    prep=ColumnTransformer([("n",Pipeline([("imp",SimpleImputer(strategy="median",add_indicator=True)),("scale",StandardScaler())]),NUM),("c",Pipeline([("imp",SimpleImputer(strategy="most_frequent")),("oh",OneHotEncoder(handle_unknown="ignore"))]),CAT)])
    return Pipeline([("prep",prep),("m",LogisticRegression(C=.3,class_weight="balanced",max_iter=3000,random_state=42))])

def metrics(y,score):
    d=pd.DataFrame({"y":y.astype(float),"s":score.astype(float).fillna(-np.inf)})
    rate=d.y.mean(); g=d.groupby("s").agg(n=("y","size"),e=("y","sum")).sort_index(ascending=False); before=g.n.cumsum()-g.n
    r={"rows":len(d),"events":int(d.y.sum()),"event_rate":rate,"pr_auc":average_precision_score(d.y,d.s) if d.y.nunique()==2 else np.nan}
    for k in KS:
        take=(k-before).clip(0,g.n); hits=float((take/g.n*g.e).sum()); r.update({f"expected_hits_at_{k}":hits,f"precision_at_{k}":hits/min(k,len(d)),f"lift_at_{k}":(hits/min(k,len(d)))/rate if rate else np.nan})
    return r

def hh(frame,score,target):
    d=frame[["household_id","constituent_id",target]].copy();d["score"]=score.to_numpy();d=d.sort_values(["household_id","score","constituent_id"],ascending=[True,False,True]); p=d.drop_duplicates("household_id");out=d.groupby("household_id",as_index=False)[target].max();return p.drop(columns=target).merge(out,on="household_id",validate="one_to_one")

def queue(frame,score):
    cols=["constituent_id","spouse_id","household_id","score_fy","score_year_giving","prior_year_giving","momentum_group","tenure_years","is_recurring_t","has_soft_credit_history","has_daf_history"]
    d=frame[cols].copy();d["model_score"]=score.to_numpy();d=d.sort_values(["household_id","model_score","constituent_id"],ascending=[True,False,True]).drop_duplicates("household_id");d=d.sort_values(["model_score","constituent_id"],ascending=[False,True]).reset_index(drop=True);d.insert(0,"rank",np.arange(1,len(d)+1));d.insert(1,"recommended_route",np.where(d["rank"]<=20,"human_review","consent_filtered_digital_nurture"));return d

def main():
    a=argparse.ArgumentParser();a.add_argument("--feature-panel",type=Path,required=True);a.add_argument("--output-dir",type=Path,required=True);args=a.parse_args();args.output_dir.mkdir(parents=True,exist_ok=True)
    panel=pd.read_csv(args.feature_panel,dtype={"constituent_id":"string","spouse_id":"string","household_id":"string"})
    allm=[]; selections=[]; scenarios=[]
    for name,lo,hi,target in TIERS:
        d=panel[panel.score_year_giving.between(lo,hi)].copy(); ycol="target";d[ycol]=d.next_year_giving.ge(target).astype(int)
        tr=d[d.score_fy.isin([2022,2023])];va=d[d.score_fy.eq(2024)];te=d[d.score_fy.eq(2025)]
        xtr=tr[NUM+CAT];m=model().fit(xtr,tr[ycol]); scores={"giving_band_baseline":va.score_year_giving.astype(float),"regularized_logistic":pd.Series(m.predict_proba(va[NUM+CAT])[:,1],index=va.index)}
        val=[]
        for spec,s in scores.items():
            h=hh(va,s,ycol); val.append({"tier":name,"current_range":f"${lo}-${hi}","next_year_target":f"${target}+","period":"FY2024_to_FY2025_validation","specification":spec,**metrics(h[ycol],h.score)})
        v=pd.DataFrame(val); allm.append(v);chosen=v.sort_values(["precision_at_20","pr_auc"],ascending=False).iloc[0]; selections.append(chosen.to_dict())
        # Refit already uses only train data; select frozen logistic or baseline for FY2025 scoring.
        spec=chosen.specification
        if spec=="giving_band_baseline": ts=te.score_year_giving.astype(float)
        else: ts=pd.Series(m.predict_proba(te[NUM+CAT])[:,1],index=te.index)
        htest=hh(te,ts,ycol);allm.append(pd.DataFrame([{ "tier":name,"current_range":f"${lo}-${hi}","next_year_target":f"${target}+","period":"FY2025_to_FY2026_stress_test","specification":spec,**metrics(htest[ycol],htest.score)}]))
        q=queue(te,ts);q.to_csv(args.output_dir/f"{name}_FY2025_historical_demonstration.csv",index=False)
        scenarios.append({"tier":name,"current_range":f"${lo}-${hi}","next_year_target":f"${target}+","FY2025_households":len(q),"human_review_capacity":20,"digital_nurture_candidates":max(len(q)-20,0),"selected_specification":spec,"validation_expected_hits_at_20":chosen.expected_hits_at_20,"validation_precision_at_20":chosen.precision_at_20,"validation_lift_at_20":chosen.lift_at_20})
    pd.concat(allm,ignore_index=True).to_csv(args.output_dir/"tier_validation_and_stress_metrics.csv",index=False)
    pd.DataFrame(selections).to_csv(args.output_dir/"tier_model_selection.csv",index=False)
    pd.DataFrame(scenarios).to_csv(args.output_dir/"tier_operational_scenarios.csv",index=False)
    print(pd.DataFrame(scenarios).to_string(index=False))
if __name__=="__main__":main()
