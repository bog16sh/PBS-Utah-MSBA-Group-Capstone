"""Time-ordered first-gift segmentation for people with no observed prior giving.

"Never donated" means no valid recognized giving through the score FY in the
available FY2021+ history. It is not a lifetime-donor claim. The model uses
only prior passport and campaign-membership summaries; it excludes campaign
responses, cultivation/contact fields, CRM donor snapshots, IDs, and future data.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

CLASSES=["no_gift","gift_1_50","gift_51_149","gift_150_299","gift_300_600","gift_600_plus"]
FEATURES=["prior_campaign_records","prior_campaign_observed","prior_passport_titles","prior_passport_observed"]

def first_gift_band(x):
    if pd.isna(x) or x<=0:return "no_gift"
    if x<=50:return "gift_1_50"
    if x<=149:return "gift_51_149"
    if x<=299:return "gift_150_299"
    if x<=600:return "gift_300_600"
    return "gift_600_plus"

def model():
    return Pipeline([("prep",ColumnTransformer([("num",Pipeline([("imp",SimpleImputer(strategy="constant",fill_value=0)),("scale",StandardScaler())]),FEATURES)])),("model",LogisticRegression(C=.3,max_iter=1000,random_state=42))])

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--tables-dir',type=Path,required=True);ap.add_argument('--giving',type=Path,required=True);ap.add_argument('--output-dir',type=Path,required=True);a=ap.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    roster=pd.read_csv(a.tables_dir/'constituents_w_memberships.csv',usecols=['Constituent ID','Constituent Type'],dtype={'Constituent ID':'string'},low_memory=False).rename(columns={'Constituent ID':'constituent_id'})
    roster=roster.loc[~roster['Constituent Type'].eq('Organization'),['constituent_id']].drop_duplicates()
    giving=pd.read_csv(a.giving,dtype={'constituent_id':'string'})[['constituent_id','fy','recognized_giving']]
    passport=pd.read_csv(a.tables_dir/'passport_viewing.csv',dtype={'constituent_id':'string'});passport=passport.groupby(['constituent_id','fiscal_year'],as_index=False).agg(prior_passport_titles=('titles_viewed','sum'))
    camp=pd.read_csv(a.tables_dir/'campaign_members.csv',usecols=['constituent_id','campaign_start_date'],dtype={'constituent_id':'string'});camp['date']=pd.to_datetime(camp.campaign_start_date,errors='coerce');camp['fy']=camp.date.dt.year+(camp.date.dt.month>=7);camp=camp.groupby(['constituent_id','fy'],as_index=False).size().rename(columns={'size':'n'})
    panels=[]
    for fy in [2022,2023,2024,2025]:
        past=set(giving.loc[giving.fy.le(fy),'constituent_id']);d=roster.loc[~roster.constituent_id.isin(past)].copy();d['score_fy']=fy
        cg=camp.loc[camp.fy.lt(fy)].groupby('constituent_id').n.sum();pg=passport.loc[passport.fiscal_year.lt(fy)].groupby('constituent_id').prior_passport_titles.sum()
        d['prior_campaign_records']=d.constituent_id.map(cg).fillna(0);d['prior_campaign_observed']=(d.prior_campaign_records>0).astype(int);d['prior_passport_titles']=d.constituent_id.map(pg).fillna(0);d['prior_passport_observed']=(d.prior_passport_titles>0).astype(int)
        nxt=giving.loc[giving.fy.eq(fy+1),['constituent_id','recognized_giving']].set_index('constituent_id').recognized_giving;d['next_year_giving']=d.constituent_id.map(nxt).fillna(0);d['first_gift_segment']=d.next_year_giving.map(first_gift_band);panels.append(d)
    panel=pd.concat(panels,ignore_index=True);train=panel[panel.score_fy.isin([2022,2023])];valid=panel[panel.score_fy.eq(2024)];test=panel[panel.score_fy.eq(2025)]
    m=model().fit(train[FEATURES],train.first_gift_segment); probs=pd.DataFrame(m.predict_proba(test[FEATURES]),columns=m.named_steps['model'].classes_,index=test.index)
    for c in CLASSES:
        if c not in probs:probs[c]=0
    out=test[['constituent_id','score_fy','prior_campaign_records','prior_passport_titles']].copy();out['probability_any_first_gift']=1-probs.no_gift;out['predicted_first_gift_segment']=probs[[x for x in CLASSES if x!='no_gift']].idxmax(axis=1);out['predicted_segment_probability']=out.apply(lambda r:probs.loc[r.name,r.predicted_first_gift_segment],axis=1);out['recommended_action']='direct-review candidate only; DO NOT CONTACT until CRM consent/contact eligibility is joined';out=out.sort_values(['predicted_first_gift_segment','predicted_segment_probability','constituent_id'],ascending=[True,False,True]);out['rank_within_predicted_segment']=out.groupby('predicted_first_gift_segment').cumcount()+1
    out.to_csv(a.output_dir/'never_donor_first_gift_rankings_FY2025_historical_demonstration.csv',index=False)
    # validation counts, including class scarcity warning
    valp=pd.DataFrame(m.predict_proba(valid[FEATURES]),columns=m.named_steps['model'].classes_,index=valid.index); anyp=1-valp.get('no_gift',0);valid_any=valid.next_year_giving.gt(0).astype(int)
    metrics=pd.DataFrame([{'training_rows':len(train),'validation_rows':len(valid),'training_first_gifts':int(train.next_year_giving.gt(0).sum()),'validation_first_gifts':int(valid_any.sum()),'validation_any_gift_rate':valid_any.mean(),'note':'$300-$600 and $600+ first gifts are rare; treat their segment rankings as exploratory.'}])
    metrics.to_csv(a.output_dir/'never_donor_model_summary.csv',index=False)
    print(metrics.to_string(index=False));print(out.predicted_first_gift_segment.value_counts().to_string())
if __name__=='__main__':main()
