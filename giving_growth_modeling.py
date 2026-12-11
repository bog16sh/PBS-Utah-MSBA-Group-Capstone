"""General household giving-growth comparison. Original $2K analysis is unchanged.

Fixed primary target: next-year household recognized giving > current giving.
Selection: mean household precision@500 across expanding-window FY2022–FY2024.
Secondary: meaningful growth ($25 AND 10%), full-list net giving change and cash.
FY2025→FY2026 is previously observed synthetic shock-period stress evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parent
OUTPUT=ROOT/'outputs/giving_growth'
AMOUNT=['current','log_current']
FEATURES=AMOUNT+['previous','log_previous','prior_observed','prior_change','prior_growth',
    'current_hard','soft_share','historic_max','years_active','prior_mean','prior_std',
    'prior_major','is_recurring_t','score_year_payment_count','score_year_max_payment',
    'payment_count_to_score','modern_years_active','has_daf_history','has_legacy_history',
    'legacy_years_active','tenure_years','passport_titles_prior','passport_observed_prior',
    'prior_campaign_record_count','campaign_observed_prior']
SPECS={
 'Current giving':{'type':'rule','features':['current'],'choices':'Descending household recognized giving; ties evaluated fractionally'},
 'Amount logistic':{'type':'logistic','features':AMOUNT,'choices':'Unweighted L2 logistic C=0.3; training-only median imputation and scaling'},
 'History logistic':{'type':'logistic','features':FEATURES,'choices':'Unweighted L2 logistic C=0.3; frozen historical features; no tuning'},
 'Restricted boosting':{'type':'boosting','features':FEATURES,'choices':'Histogram boosting; 7 leaves; min leaf 250; 100 iterations; LR .05; L2 5; no tuning'},
}


def household_mapping(panel):
    parent={}
    def root(person):
        parent.setdefault(person,person)
        while person!=parent[person]:
            parent[person]=parent[parent[person]];person=parent[person]
        return person
    for person,spouse in panel[['constituent_id','spouse_id']].drop_duplicates().itertuples(index=False):
        a=root(str(person))
        if pd.notna(spouse):
            b=root(str(spouse));parent[max(a,b)]=min(a,b)
    return {person:root(person) for person in parent}


def build_panel(person_panel,recognized):
    """Reuse audited annual giving and score-date-safe features at household level.

    Scope: households represented by the existing active $1–$1,199 person panel.
    Sum all linked members' recognized giving, even where a linked member does
    not independently qualify for the original person modeling cohort.
    """
    p=person_panel.copy();mapping=household_mapping(p)
    p['household_id']=p.constituent_id.astype(str).map(mapping)
    giving=recognized.copy();giving['household_id']=giving.constituent_id.astype(str).map(mapping)
    annual=giving.dropna(subset=['household_id']).groupby(['household_id','fy'],as_index=False).agg(
        giving=('recognized_giving','sum'),hard=('hard_giving','sum'),soft=('soft_giving','sum'))
    years=sorted(annual.fy.unique());amounts=annual.pivot(index='household_id',columns='fy',values='giving').fillna(0)
    hard=annual.pivot(index='household_id',columns='fy',values='hard').fillna(0)
    aggregations={c:('sum' if c in ['score_year_payment_count','payment_count_to_score','passport_titles_prior','prior_campaign_record_count'] else 'max') for c in FEATURES if c in p.columns and c not in ['current','previous','prior_major']}
    chunks=[]
    for fy,individuals in p.groupby('score_fy'):
        fy=int(fy)
        if fy+1 not in years:continue # Never label an unobserved next year as zero.
        h=individuals.groupby('household_id',as_index=False).agg(aggregations)
        ids=h.household_id;current=ids.map(amounts[fy]);previous=ids.map(amounts.get(fy-1,pd.Series(dtype=float)))
        h['score_fy']=fy;h['current']=current;h['previous']=previous
        h['current_hard']=ids.map(hard[fy]);h['soft_share']=(current-h.current_hard)/current
        h['next_giving']=ids.map(amounts[fy+1]);h['next_hard']=ids.map(hard[fy+1])
        h['delta']=h.next_giving-h.current;h['hard_delta']=h.next_hard-h.current_hard
        h['increased']=h.delta.gt(.005).astype('int8')
        h['meaningful']=h.delta.ge(np.maximum(25,.1*h.current)).astype('int8')
        h['lapsed']=h.next_giving.le(0).astype('int8')
        h['prior_observed']=int(fy-1 in years)
        h['prior_change']=h.current-h.previous
        h['prior_growth']=((h.current-h.previous)/h.previous.clip(lower=1)).clip(-10,10)
        h['log_current']=np.log1p(h.current);h['log_previous']=np.log1p(h.previous)
        history=amounts.loc[:,[y for y in years if y<fy]]
        if history.shape[1]:
            h['prior_mean']=ids.map(history.mean(axis=1));h['prior_std']=ids.map(history.std(axis=1,ddof=0))
            h['prior_major']=ids.map(history.max(axis=1).ge(1200)).astype(int)
        else:
            h['prior_mean']=np.nan;h['prior_std']=np.nan;h['prior_major']=0
        to_date=amounts.loc[:,[y for y in years if y<=fy]]
        h['historic_max']=ids.map(to_date.max(axis=1));h['years_active']=ids.map(to_date.gt(0).sum(axis=1))
        chunks.append(h)
    result=pd.concat(chunks,ignore_index=True)
    assert not result.duplicated(['household_id','score_fy']).any()
    assert np.isfinite(result[['current','next_giving','delta']]).all().all()
    assert set(FEATURES).isdisjoint({'next_giving','next_hard','delta','hard_delta','increased','meaningful','lapsed','household_id'})
    return result,mapping


def fit_score(train,evaluation,name):
    spec=SPECS[name];features=spec['features']
    if spec['type']=='rule':return evaluation.current.to_numpy(dtype=float)
    imputer=SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True)
    if spec['type']=='logistic':
        model=Pipeline([('impute',imputer),('scale',StandardScaler()),('model',LogisticRegression(C=.3,max_iter=3000,random_state=42))])
    else:
        model=Pipeline([('impute',imputer),('model',HistGradientBoostingClassifier(learning_rate=.05,max_iter=100,max_leaf_nodes=7,min_samples_leaf=250,l2_regularization=5,random_state=42))])
    with threadpool_limits(limits=2):
        model.fit(train[features],train.increased)
        return model.predict_proba(evaluation[features])[:,1]


def fractional_weights(scores,k):
    scores=np.asarray(scores);unique,inverse,counts=np.unique(-scores,return_inverse=True,return_counts=True)
    before=np.cumsum(counts)-counts
    take=np.clip(k-before,0,counts)
    return (take/counts)[inverse]


def evaluate(frame,scores,k):
    w=fractional_weights(scores,k);n=float(w.sum());hits=float(w@frame.increased)
    delta=frame.delta.to_numpy()
    return {'capacity':k,'selected_households':n,'increases':hits,'precision':hits/n,
      'recall':hits/max(1,int(frame.increased.sum())),'meaningful_increases':float(w@frame.meaningful),
      'meaningful_precision':float(w@frame.meaningful)/n,'lapses':float(w@frame.lapsed),
      'positive_growth':float(w@np.maximum(delta,0)),'declines':float(w@np.minimum(delta,0)),
      'net_recognized_change':float(w@delta),'net_hard_change':float(w@frame.hard_delta),
      'current_selected_giving':float(w@frame.current),'next_selected_giving':float(w@frame.next_giving)}


def paired_bootstrap(folds,selected,draws=1000):
    """Conditional paired household resampling across all fold years, fixed fits."""
    ids=sorted(set().union(*(set(f.household_id) for f,_ in folds)))
    lookup={hid:i for i,hid in enumerate(ids)};prepared=[]
    for frame,scores in folds:
        idx=np.array([lookup[i] for i in frame.household_id]);data={}
        for name in {selected,'Current giving'}:
            _,inv=np.unique(-np.asarray(scores[name]),return_inverse=True)
            data[name]=inv
        prepared.append((idx,frame,data))
    rng=np.random.default_rng(42);samples=[]
    for _ in range(draws):
        multiplicity=np.bincount(rng.integers(0,len(ids),len(ids)),minlength=len(ids));values=[]
        for idx,frame,data in prepared:
            w=multiplicity[idx];row={}
            for name,inv in data.items():
                n=np.bincount(inv,weights=w);before=np.cumsum(n)-n
                for k in (500,1000):
                    take=np.minimum(np.maximum(k-before,0),n)
                    for outcome in ['increased','delta']:
                        sums=np.bincount(inv,weights=w*frame[outcome].to_numpy(),minlength=len(n))
                        per=np.divide(sums,n,out=np.zeros_like(sums),where=n>0)
                        row[name,k,outcome]=float(take@per)
            values.append(row)
        samples.append({key:float(np.mean([v[key] for v in values])) for key in values[0]})
    rows=[]
    for k in (500,1000):
        for outcome in ['increased','delta']:
            diffs=np.array([s[selected,k,outcome]-s['Current giving',k,outcome] for s in samples])
            rows.append({'comparison':f'{selected} minus Current giving','capacity':k,'metric':outcome,'low_95':float(np.quantile(diffs,.025)),'high_95':float(np.quantile(diffs,.975)),'draws':draws})
    for outcome in ['increased','delta']:
        diffs=np.array([s[selected,1000,outcome]-s[selected,500,outcome] for s in samples])
        rows.append({'comparison':'Additional households 501–1000, selected model','capacity':500,'metric':outcome,'low_95':float(np.quantile(diffs,.025)),'high_95':float(np.quantile(diffs,.975)),'draws':draws})
    return pd.DataFrame(rows)


def run_analysis(output=OUTPUT,draws=1000):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    sources={'panel':ROOT/'outputs/modeling_v1/person_year_features_v1.csv','giving':ROOT/'outputs/modeling_v1/recognized_giving_person_fy.csv'}
    people=pd.read_csv(sources['panel'],dtype={'constituent_id':'string','household_id':'string','spouse_id':'string'})
    giving=pd.read_csv(sources['giving'],dtype={'constituent_id':'string'})
    panel,mapping=build_panel(people,giving)
    rows=[];folds=[]
    for year in [2022,2023,2024]:
        train=panel.loc[panel.score_fy.lt(year)];ev=panel.loc[panel.score_fy.eq(year)].reset_index(drop=True)
        print(f'Growth CV: score FY{year}, {len(train):,} training households-years, {len(ev):,} evaluation households',flush=True)
        scores={}
        for name in SPECS:
            scores[name]=fit_score(train,ev,name)
            for k in [125,250,500,750,1000]:rows.append({'score_fy':year,'specification':name,'events':int(ev.increased.sum()),'rows':len(ev),**evaluate(ev,scores[name],k)})
        folds.append((ev,scores))
    cv=pd.DataFrame(rows);mean=cv.groupby(['specification','capacity'],as_index=False).mean(numeric_only=True)
    selection=mean.loc[mean.capacity.eq(500)].sort_values(['precision','specification'],ascending=[False,True])
    winner=selection.iloc[0].specification
    # Choice freezes before examining stress results. This later period has been
    # observed in prior analyses and is explicitly not an untouched final test.
    ev=panel.loc[panel.score_fy.eq(2025)].reset_index(drop=True)
    train=panel.loc[panel.score_fy.lt(2025)]
    score=fit_score(train,ev,winner);base=ev.current.to_numpy()
    stress=pd.DataFrame([{'specification':name,'score_fy':2025,**evaluate(ev,s,k)} for name,s in [(winner,score),('Current giving',base)] for k in [500,1000]])
    intervals=paired_bootstrap(folds,winner,draws)
    ranking=ev[['household_id','score_fy','current','previous','prior_major','is_recurring_t','current_hard']].copy()
    ranking['ranking_score']=score;ranking['method']=winner
    ranking=ranking.sort_values(['ranking_score','household_id'],ascending=[False,True]).reset_index(drop=True)
    ranking.insert(0,'rank',np.arange(1,len(ranking)+1))
    assert ranking.household_id.is_unique
    assert set(ranking.columns).isdisjoint({'next_giving','increased','delta','next_hard'})
    # Display historical observed household giving in detail views, not forecasts.
    h=giving.assign(household_id=giving.constituent_id.astype(str).map(mapping)).dropna(subset=['household_id'])
    history=h.loc[h.fy.le(2025)].groupby(['household_id','fy'],as_index=False).recognized_giving.sum()
    history.to_csv(output/'household_history.csv',index=False)
    cv.to_csv(output/'fold_metrics.csv',index=False);mean.to_csv(output/'cv_average.csv',index=False)
    stress.to_csv(output/'stress_metrics.csv',index=False);intervals.to_csv(output/'bootstrap_intervals.csv',index=False)
    ranking.to_csv(output/'household_rankings.csv',index=False)
    cohort=panel.groupby('score_fy',as_index=False).agg(households=('household_id','size'),increases=('increased','sum'),meaningful_increases=('meaningful','sum'))
    cohort.to_csv(output/'cohorts.csv',index=False)
    spec_rows=[{'specification':name,'features':','.join(spec['features']),'choices':spec['choices'],
      'validation_precision_500':float(selection.loc[selection.specification.eq(name),'precision'].iloc[0]),'status':'selected' if name==winner else 'comparison only'} for name,spec in SPECS.items()]
    pd.DataFrame(spec_rows).to_csv(output/'specifications.csv',index=False)
    manifest={'target':'Household next-year recognized giving exceeds current-year recognized giving',
      'scope':'Households represented by original active $1–$1,199 person-year feature panel; linked members giving summed without person-level cap',
      'household_definition':'Connected components of available spouse links; same mapping for current and next year',
      'meaningful_target':'Increase of at least $25 AND at least 10% of current household giving',
      'selection_metric':'Mean tie-aware household precision@500 across score FY2022–FY2024 expanding windows',
      'selected_specification':winner,'selection_is_exploratory':True,
      'stress':'FY2025→FY2026 previously observed synthetic shock period; no retuning after selection',
      'score_date':'2025-06-30','synthetic':True,'rankings_sha256':hashlib.sha256((output/'household_rankings.csv').read_bytes()).hexdigest(),
      'cash_note':'Recognized giving includes soft credits and is not cash revenue; net_hard_change is separate',
      'bootstrap':'Paired household resampling with repeated households kept together across folds; fits held fixed; conditional on selected specification; excludes training/selection uncertainty',
      'versions':{'python':platform.python_version(),'pandas':pd.__version__,'numpy':np.__version__,'scikit_learn':sklearn.__version__},
      'sources':{name:{'path':str(path.relative_to(ROOT)),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()} for name,path in sources.items()}}
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2))
    make_charts(mean,output,winner)
    print('SELECTED:',winner,flush=True)
    print(mean.loc[mean.capacity.isin([500,1000]),['specification','capacity','increases','precision','meaningful_increases','net_recognized_change','net_hard_change']].to_string(index=False),flush=True)
    print(intervals.to_string(index=False),flush=True)
    return {'manifest':manifest,'cv':cv,'mean':mean,'intervals':intervals,'stress':stress,'cohorts':cohort,'specifications':pd.DataFrame(spec_rows),'ranking':ranking}


def make_charts(mean,output,winner):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,2,figsize=(12,4.4))
    for name,color in zip(SPECS,['#175b4b','#ab8d4a','#4176a2','#9b5c84']):
        d=mean.loc[mean.specification.eq(name)]
        axes[0].plot(d.capacity,d.precision*100,marker='o',color=color,label=name)
        axes[1].plot(d.capacity,d.net_recognized_change,marker='o',color=color,label=name)
    axes[0].set(ylabel='Households increasing giving (%)',xlabel='List capacity',title='Growth frequency')
    axes[1].set(ylabel='Observed net recognized-giving change ($)',xlabel='List capacity',title='All selected households, including declines')
    axes[1].axhline(0,color='#999',linewidth=.8)
    for ax in axes:
        ax.axvline(500,color='#ccc',linestyle='--');ax.spines[['top','right']].set_visible(False);ax.grid(axis='y',alpha=.15)
    axes[0].legend(frameon=False,fontsize=9)
    fig.suptitle('General giving-growth target · mean of three temporal folds · synthetic data')
    fig.tight_layout();fig.savefig(output/'growth_capacity_comparison.png',dpi=180);plt.close(fig)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,default=OUTPUT);parser.add_argument('--bootstrap',type=int,default=1000)
    args=parser.parse_args();run_analysis(args.output,args.bootstrap)
