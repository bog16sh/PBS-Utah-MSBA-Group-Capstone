"""Create configurable cost-aware donor contact decisions without causal claims.

Probability: unweighted regularized logistic probability of reaching the tier's
next-year target. Amount: training-period median next-year recognized giving
among target achievers (a conditional historical amount proxy, not an amount
model). Expected revenue = probability * conditional amount proxy.

No channel eligibility, consent, opt-out, names, or causal channel effect is in
the supplied data. Therefore every operational recommendation defaults to
hold/do-not-contact pending CRM enrichment and uplift evidence. The output
reports break-even incremental uplift required to cover each outreach cost.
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
from sklearn.preprocessing import OneHotEncoder, StandardScaler

NUM=["score_year_giving","score_year_payment_count","score_year_max_payment","payment_amount_to_score","payment_count_to_score","modern_years_active","recurring_giving_t","is_recurring_t","has_outright_t","soft_amount_to_score","soft_credit_count_to_score","has_soft_credit_history","has_daf_history","legacy_years_active","tenure_years","prior_year_giving","prior_year_observed","growth_vs_prior","prior_major","passport_titles_prior","passport_genre_breadth_prior","passport_observed_prior","prior_campaign_record_count","prior_campaign_method_breadth","campaign_observed_prior"]
CAT=["momentum_group"]
TIERS=[("small_donor_1_50",1,50,100,20),("early_growth_51_149",51,149,250,0),("mid_growth_150_299",150,299,500,20),("upper_growth_300_600",300,600,1200,125)]
COSTS=pd.DataFrame([
    ("personal_phone_call",10,5,15),("local_in_person_meeting",150,100,250),("automated_email",.05,.01,.10),("automated_sms",.05,.02,.10),
],columns=["contact_method","default_cost_usd","low_cost_usd","high_cost_usd"])

def probability_model():
    prep=ColumnTransformer([("n",Pipeline([("imp",SimpleImputer(strategy="median",add_indicator=True)),("scale",StandardScaler())]),NUM),("c",Pipeline([("imp",SimpleImputer(strategy="most_frequent")),("oh",OneHotEncoder(handle_unknown="ignore"))]),CAT)])
    return Pipeline([("prep",prep),("model",LogisticRegression(C=.3,max_iter=3000,random_state=42))])

def household_primary(d):
    return d.sort_values(["household_id","predicted_donation_probability","constituent_id"],ascending=[True,False,True]).drop_duplicates("household_id").sort_values(["predicted_donation_probability","constituent_id"],ascending=[False,True]).reset_index(drop=True)

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--feature-panel",type=Path,required=True);ap.add_argument("--output-dir",type=Path,required=True);args=ap.parse_args();args.output_dir.mkdir(parents=True,exist_ok=True)
    p=pd.read_csv(args.feature_panel,dtype={"constituent_id":"string","spouse_id":"string","household_id":"string"})
    rows=[]; summary=[]
    for tier,lo,hi,target,hcap in TIERS:
        d=p[p.score_year_giving.between(lo,hi)].copy();tr=d[d.score_fy.isin([2022,2023])];sc=d[d.score_fy.eq(2025)].copy();y=tr.next_year_giving.ge(target).astype(int)
        m=probability_model().fit(tr[NUM+CAT],y);sc["predicted_donation_probability"]=m.predict_proba(sc[NUM+CAT])[:,1]
        conditional=float(tr.loc[y.eq(1),"next_year_giving"].median())
        sc["predicted_conditional_amount_usd"]=conditional;sc["expected_revenue_usd"]=sc.predicted_donation_probability*conditional
        q=household_primary(sc);q.insert(0,"rank",np.arange(1,len(q)+1));q.insert(1,"tier",tier);q["current_giving_range"]=f"${lo}-${hi}";q["next_year_target"]=f"${target}+";q["predicted_amount_definition"]="Training-FY2022-2023 median next-year recognized giving among donors meeting this tier target; conditional historical amount proxy, not an amount model.";q["channel_eligibility"]="unknown_not_in_source_data";q["opt_out_status"]="unknown_not_in_source_data";q["recommended_channel"]="none_pending_CRM_eligibility_and_uplift_evidence";q["estimated_contact_cost_usd"]=0.0;q["expected_incremental_net_value_usd"]=np.nan;q["recommendation_reason"]=np.where(q["rank"]<=hcap,"High ranking; human-review candidate only after eligibility and causal-uplift evidence.","Ranked candidate for future consent-filtered nurture; no contact selected from available data.")
        for _,c in COSTS.iterrows():
            q[f"break_even_uplift_{c.contact_method}"]=c.default_cost_usd/q.expected_revenue_usd.replace(0,np.nan)
        keep=["rank","tier","constituent_id","spouse_id","household_id","score_fy","current_giving_range","score_year_giving","next_year_target","predicted_donation_probability","predicted_conditional_amount_usd","predicted_amount_definition","expected_revenue_usd","recommended_channel","estimated_contact_cost_usd","expected_incremental_net_value_usd","channel_eligibility","opt_out_status","recommendation_reason"]+[x for x in q.columns if x.startswith("break_even_")]
        rows.append(q[keep]);summary.append({"tier":tier,"households":len(q),"human_review_candidates":hcap,"conditional_amount_proxy_usd":conditional,"sum_predicted_revenue_usd":q.expected_revenue_usd.sum(),"selected_outreach_cost_usd":0,"incremental_value_estimable":False})
    contacts=pd.concat(rows,ignore_index=True)
    previous_files={
        "small_donor_1_50":Path("outputs/modeling_v1/small_donor_growth/small_donor_growth_queue_FY2025_historical_demonstration.csv"),
        "early_growth_51_149":Path("outputs/modeling_v1/donor_tier_growth/early_growth_51_149_FY2025_historical_demonstration.csv"),
        "mid_growth_150_299":Path("outputs/modeling_v1/donor_tier_growth/mid_growth_150_299_FY2025_historical_demonstration.csv"),
        "upper_growth_300_600":Path("outputs/modeling_v1/donor_tier_growth/upper_growth_300_600_FY2025_historical_demonstration.csv"),
    }
    prior=[]
    for tier,path in previous_files.items():
        old=pd.read_csv(path,usecols=["household_id","rank"]);old["tier"]=tier;old=old.rename(columns={"rank":"previous_rank"});prior.append(old)
    contacts=contacts.merge(pd.concat(prior),on=["tier","household_id"],how="left",validate="one_to_one")
    contacts["rank_change_vs_previous"] = contacts["previous_rank"]-contacts["rank"]
    contacts.to_csv(args.output_dir/"cost_aware_contact_list_FY2025_historical_demonstration.csv",index=False)
    contacts[["tier","household_id","previous_rank","rank","rank_change_vs_previous","predicted_donation_probability","expected_revenue_usd"]].to_csv(args.output_dir/"ranking_comparison_vs_previous.csv",index=False)
    caps={tier:hcap for tier,_,_,_,hcap in TIERS}
    routing=contacts.copy()
    routing["human_priority"] = routing.apply(lambda r: r["rank"] <= caps[r["tier"]], axis=1)
    routing["provisional_channel"] = np.where(routing["human_priority"], "personal_phone_call", "automated_email")
    routing["provisional_channel_cost_usd"] = np.where(routing["human_priority"], 10.0, 0.05)
    routing["contact_execution_status"] = "DO_NOT_SEND_pending_valid_contact_consent_opt_out_and_channel_eligibility"
    routing["sms_policy"] = "Do not send SMS unless explicit SMS consent and preference are present in CRM."
    routing["meeting_policy"] = "No meeting selected by default; fundraiser override requires documented case, capacity, and approved uplift/business case."
    routing["channel_reason"] = np.where(routing["human_priority"], "High-confidence human-review portfolio; phone is a provisional action after CRM review, not a causal recommendation.", "No high-confidence human-contact allocation; email is a provisional scalable action after CRM review, not a causal recommendation.")
    routing.to_csv(args.output_dir/"provisional_channel_routing_list_FY2025_historical_demonstration.csv",index=False)
    route_summary=routing.groupby("provisional_channel",as_index=False).agg(households=("household_id","size"),projected_cost_usd=("provisional_channel_cost_usd","sum"),predicted_revenue_usd_not_incremental=("expected_revenue_usd","sum"))
    route_summary["execution_status"]="DO_NOT_SEND_pending_CRM_eligibility_and_causal_uplift_evidence"
    route_summary.to_csv(args.output_dir/"provisional_channel_routing_summary.csv",index=False)
    COSTS.assign(planning_assumption=True,causal_uplift_available=False).to_csv(args.output_dir/"outreach_cost_assumptions.csv",index=False)
    pd.DataFrame(summary).to_csv(args.output_dir/"cost_aware_portfolio_summary.csv",index=False)
    # Scenario grid: conditional on a user-supplied uplift, not a claimed effect.
    scenario=[]
    for _,s in pd.DataFrame(summary).iterrows():
        for _,c in COSTS.iterrows():
            for label,cost in [("low",c.low_cost_usd),("default",c.default_cost_usd),("high",c.high_cost_usd)]:
                scenario.append({"tier":s.tier,"contact_method":c.contact_method,"cost_scenario":label,"cost_per_action_usd":cost,"required_incremental_uplift_rate_to_break_even":"cost / donor expected revenue; see row-level field","causal_uplift_assumed":False,"recommendation":"not selectable without CRM eligibility plus measured or approved uplift scenario"})
    pd.DataFrame(scenario).to_csv(args.output_dir/"contact_cost_scenario_comparison.csv",index=False)
    human=pd.concat([g.nsmallest(caps[t],"rank") for t,g in contacts.groupby("tier") if caps[t]>0],ignore_index=True)
    portfolio=[]
    for _,c in COSTS.iterrows():
        for label,cost in [("low",c.low_cost_usd),("default",c.default_cost_usd),("high",c.high_cost_usd)]:
            total_cost=len(human)*cost; expected=human.expected_revenue_usd.sum()
            portfolio.append({"portfolio":"165_high_confidence_human_candidates","contacts":len(human),"contact_method":c.contact_method,"cost_scenario":label,"total_outreach_cost_usd":total_cost,"predicted_revenue_usd_not_incremental":expected,"revenue_minus_cost_usd_not_incremental":expected-total_cost,"required_relative_revenue_uplift_to_break_even":total_cost/expected,"incremental_net_value_estimable":False,"note":"Do not treat predicted revenue minus cost as causal net return; required uplift is a planning threshold only."})
    pd.DataFrame(portfolio).to_csv(args.output_dir/"human_portfolio_cost_scenarios.csv",index=False)
    print(pd.DataFrame(summary).to_string(index=False))
if __name__=='__main__':main()
