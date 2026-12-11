"""Build presentation exhibits from saved, verified analysis outputs.

No raw data access, model fitting, operational edits or changes to research files.
PNG exports are 1920 x 1080; SVG exports retain editable text and vector marks.
Run from the Capstone directory: python3 Presentation/build_visuals.py
"""
import argparse
import hashlib
import html
import json
import textwrap
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle
from matplotlib.ticker import FuncFormatter
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BRAND=json.loads((ROOT/'pbs_utah_brand.json').read_text())
# Legacy color keys preserve figure logic; identity colors now follow PBS Utah.
C={'ink':BRAND['navy'],'green':BRAND['primary'],'gray':BRAND['context_series'],
   'light':BRAND['light_surface'],'line':BRAND['border'],'muted':BRAND['muted_text'],
   'blue':BRAND['light_blue'],'amber':BRAND['accessible_coral']}
PDF_PAGES=None
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':15,'svg.fonttype':'none',
    'axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,
    'axes.spines.bottom':False,'axes.labelcolor':C['muted'],'xtick.color':C['muted'],
    'ytick.color':C['ink'],'axes.axisbelow':True,'savefig.facecolor':'white'})
FIGURES=[]


def money(value,sign=False):
    prefix='−' if value<0 else '+' if sign else ''
    return f'{prefix}${abs(value)/1000:,.1f}k'


def canvas(title,subtitle):
    fig=plt.figure(figsize=(1920/144,1080/144),facecolor='white')
    width=66
    while True:
        title_lines=textwrap.wrap(title,width)
        if len(title_lines)>2:raise ValueError('Shorten the exhibit headline: '+title)
        heading=fig.text(.055,.94,'\n'.join(title_lines),ha='left',va='top',fontsize=24,
                         fontweight='bold',color=C['ink'],linespacing=1.18,parse_math=False)
        fig.canvas.draw()
        if heading.get_window_extent(fig.canvas.get_renderer()).x1<=fig.bbox.width*.95:break
        heading.remove();width-=2
    subtitle_y=.855 if len(title_lines)==1 else .805
    fig.text(.055,subtitle_y,'\n'.join(textwrap.wrap(subtitle,112)),va='top',
             fontsize=13,color=C['muted'],linespacing=1.4)
    return fig


def footer(fig,text):
    lines=textwrap.wrap(text,141)
    if len(lines)>3:raise ValueError('Shorten the exhibit source note.')
    fig.text(.055,.055,'\n'.join(lines),fontsize=10.3,color=C['muted'],
             va='bottom',linespacing=1.45)


def save(fig,stem,slide,title,caption,source,values,form,display_slide=None):
    fig.canvas.draw()
    renderer=fig.canvas.get_renderer();width,height=fig.canvas.get_width_height()
    # Mechanical guard for clipped labels. Visual inspection remains separate.
    from matplotlib.text import Text
    for artist in fig.findobj(Text):
        if not artist.get_visible() or not artist.get_text():continue
        box=artist.get_window_extent(renderer)
        if box.x0 < -3 or box.y0 < -3 or box.x1 > width+3 or box.y1 > height+3:
            raise ValueError(f'Clipped text in {stem}: {artist.get_text()}')
    png=VISUALS/(stem+'.png');svg=VISUALS/(stem+'.svg')
    fig.savefig(png,dpi=144,facecolor=fig.get_facecolor(),metadata={'Title':title,'Description':caption})
    fig.savefig(svg,facecolor=fig.get_facecolor(),metadata={'Title':title,'Description':caption,'Date':None})
    if PDF_PAGES is not None:
        PDF_PAGES.mkdir(parents=True,exist_ok=True)
        fig.savefig(PDF_PAGES/(stem+'.pdf'),facecolor=fig.get_facecolor(),metadata={'Title':title,'Creator':'PBS Utah Capstone presentation builder'})
    FIGURES.append({'slide':slide,'stem':stem,'title':title,'caption':caption,
                    'png':str(png.relative_to(HERE)),'svg':str(svg.relative_to(HERE)),
                    'sources':source,'values':values,'form':form})
    if display_slide is not None:FIGURES[-1]['display_slide']=display_slide
    plt.close(fig)


def arrow(ax,start,end,color=None):
    ax.add_patch(FancyArrowPatch(start,end,arrowstyle='-|>',mutation_scale=15,
                 linewidth=1.7,color=color or C['gray'],shrinkA=3,shrinkB=3))


def node(ax,x,y,w,h,title,body='',focal=False,fontsize=16):
    ax.add_patch(Rectangle((x,y),w,h,facecolor=C['light'] if focal else 'white',
                          edgecolor=C['green'] if focal else C['line'],lw=1.4))
    lines=title.split('\n')
    ax.text(x+w/2,y+h*.72,title,ha='center',va='center',fontsize=fontsize,
            weight='bold',color=C['green'] if focal else C['ink'],linespacing=1.25)
    if body:ax.text(x+w/2,y+h*.31,body,ha='center',va='center',fontsize=13,
                   color=C['muted'],linespacing=1.45)


def diagram_axes(fig):
    ax=fig.add_axes([.045,.18,.91,.55]);ax.set_xlim(0,1);ax.set_ylim(0,1);ax.axis('off');return ax


def build_intro(source):
    """Cover for the image-based presentation; observed outcomes are not forecasts."""
    manifest=json.loads((source/'manifest.json').read_text())
    assert manifest['synthetic'] and manifest['review_capacity']==1000
    average=pd.read_csv(source/'cv_average.csv')
    rows=average.loc[average.capacity.eq(1000)].set_index('specification')
    selected=rows.loc[manifest['selected_specification']]
    team=['Bogdan Shalimov','Chance Hansen','Anna Reimers','Matthew Lebrecht']
    fig=plt.figure(figsize=(1920/144,1080/144),facecolor='white')
    # A single flat evidence field separates the result from the title and team.
    fig.add_artist(Rectangle((.635,.12),.365,.88,transform=fig.transFigure,
                             facecolor=C['light'],edgecolor='none',zorder=0))
    def text(x,y,value,size=15,color=None,bold=False,**kwargs):
        return fig.text(x,y,value,fontsize=size,color=color or C['ink'],
                        weight='bold' if bold else 'normal',ha='left',va='top',
                        parse_math=False,**kwargs)
    text(.06,.91,'PBS Utah',size=27,bold=True)
    text(.06,.845,'MSBA Capstone  ·  November 2026',size=12,color=C['muted'])
    text(.06,.70,'Donor outreach\npriorities',size=42,bold=True,linespacing=1.12)
    text(.062,.465,'A household ranking and shared workspace\nfor fundraising staff.',
         size=17,color=C['muted'],linespacing=1.5)
    text(.062,.285,'Presented by',size=11,color=C['muted'])
    for x,y,name in [(.062,.238,team[0]),(.335,.238,team[1]),
                     (.062,.192,team[2]),(.335,.192,team[3])]:
        text(x,y,name,size=15,bold=True)
    text(.675,.89,'Synthetic validation result',size=13,color=C['muted'])
    hero=text(.675,.79,money(float(selected.net_hard_change),True),size=64,bold=True,color=C['green'])
    fig.canvas.draw()
    while hero.get_window_extent(fig.canvas.get_renderer()).x1>fig.bbox.width*.95:
        hero.set_fontsize(hero.get_fontsize()-1)
        fig.canvas.draw()
    text(.678,.605,'Average direct-giving\ngrowth in the selected lists',size=17,bold=True,linespacing=1.3)
    text(.678,.493,'1,000 households per list\nThree historical validation years',
         size=13,color=C['muted'],linespacing=1.5)
    text(.678,.33,'Observed change,\nnot an outreach revenue forecast.',size=12,bold=True,linespacing=1.4)
    footer(fig,'Source: outputs/donation_value/cv_average.csv. FY2022–FY2024 validation means; declines included. Direct giving is a hard-credit proxy. Synthetic records; no promised or outreach-caused revenue.')
    values={'selected_growth':float(selected.net_hard_change),
            'households_per_list':1000,'validation_years':3,'team':team}
    save(fig,'slide_01_introduction',1,'PBS Utah: donor outreach priorities',
         'Opening slide with the project team and a clearly labeled synthetic historical result. The $34.3k is average observed direct-giving growth in selected validation lists; it is not predicted outreach revenue.',
         ['outputs/donation_value/cv_average.csv','User-specified team names'],values,
         'Title slide with historical result')
    DATA.mkdir(parents=True,exist_ok=True)
    (DATA/'introduction_sources.json').write_text(json.dumps({
        'analysis_manifest_sha256':hashlib.sha256((source/'manifest.json').read_bytes()).hexdigest(),
        'comparison_sha256':hashlib.sha256((source/'cv_average.csv').read_bytes()).hexdigest(),
        'values':values,'no_retraining':True,
        'result_label':'Observed synthetic historical change; not predicted or outreach-caused revenue',
        'display_precision':'Uniform $0.1k for dollar comparisons; source values remain unrounded.',
        'branding':'PBS Utah rendered as text; no imitation of an official logo.'},indent=2))


def build_thank_you():
    """Closing slide, using the same PBS palette and corrected team names."""
    fig=plt.figure(figsize=(1920/144,1080/144),facecolor=BRAND['primary'])
    fig.text(.08,.90,'PBS Utah',fontsize=27,color=BRAND['white'],weight='bold',va='top')
    fig.text(.08,.82,'Donor outreach priorities',fontsize=15,color=BRAND['light_surface'],va='top')
    fig.text(.08,.64,'Thank you',fontsize=62,color=BRAND['white'],weight='bold',va='top')
    fig.text(.083,.43,'Q&A',fontsize=29,color=BRAND['white'],va='top')
    names=['Bogdan Shalimov','Chance Hansen','Anna Reimers','Matthew Lebrecht']
    for x,y,name in [(.083,.235,names[0]),(.40,.235,names[1]),
                     (.083,.185,names[2]),(.40,.185,names[3])]:
        fig.text(x,y,name,fontsize=15,color=BRAND['white'],va='top')
    fig.text(.083,.07,'MSBA Capstone · Synthetic demonstration',fontsize=10.5,
             color=BRAND['light_surface'],va='bottom')
    save(fig,'slide_15_thank_you',15,'Thank you / Q&A',
         'Closing slide for questions and discussion, with the corrected team names.',
         ['Project presentation team'],{'team':names},'Thank-you and Q&A slide')


def build_accuracy(source):
    """Add forecast-error evidence to the image-based deck without fitting models."""
    audit=ROOT/'outputs/prediction_accuracy'
    manifest=json.loads((audit/'manifest.json').read_text())
    assert manifest['synthetic'] and not manifest['retuned']
    assert manifest['frozen_artifacts_unchanged']
    assert manifest['source_manifest_sha256']==hashlib.sha256((source/'manifest.json').read_bytes()).hexdigest()
    errors=pd.read_csv(audit/'average_errors.csv')
    folds=pd.read_csv(audit/'fold_errors.csv')
    scope='Same model-selected 1000'
    methods=['No change','Selected growth model']
    rows=errors.loc[errors.scope.eq(scope)].set_index('method')
    assert set(methods).issubset(rows.index)
    for method in methods:
        yearly=folds.loc[folds.scope.eq(scope) & folds.method.eq(method)]
        assert set(yearly.score_fy)=={2022,2023,2024}
        assert yearly.effective_households.eq(1000).all()
        assert np.isclose(rows.loc[method,'mae'],yearly.mae.mean())
        assert np.isclose(rows.loc[method,'rmse'],np.sqrt(yearly.mse.mean()))
    title=f'Average forecast miss is ${rows.loc[methods[1],"mae"]:.0f} versus ${rows.loc[methods[0],"mae"]:.0f} for no change'
    fig=canvas(title,'Same model-selected 1,000 households · next-year direct-giving change · lower errors are better')
    labels=['No change','Growth model']
    for metric,x,title_text,note in [
        ('mae',.22,'Average absolute miss (MAE)','The model has a higher average dollar miss.'),
        ('rmse',.69,'Large-error measure (RMSE)','The model improves the measure that gives large misses more weight.')]:
        fig.text(x-.12,.73,title_text,fontsize=17,weight='bold',color=C['ink'])
        ax=fig.add_axes([x,.37,.25,.28])
        values=[float(rows.loc[m,metric]) for m in methods]
        ax.barh([0,1],values,height=.43,color=[C['gray'],C['green']])
        ax.set_yticks([0,1],labels,fontsize=14)
        ax.invert_yaxis();ax.set_xlim(0,150)
        ax.set_xticks([0,50,100,150],['$0','$50','$100','$150'],fontsize=11)
        ax.tick_params(axis='y',length=0,pad=12);ax.tick_params(axis='x',length=0,pad=8)
        ax.grid(axis='x',color=C['line'],lw=.8);ax.set_axisbelow(True)
        for y,value in enumerate(values):
            ax.text(value+3,y,f'${value:.0f}',va='center',fontsize=20,weight='bold',color=C['ink'])
        fig.text(x-.12,.28,'\n'.join(textwrap.wrap(note,44)),va='top',fontsize=13,
                 color=C['muted'],linespacing=1.35)
    fig.text(.10,.155,'Use the scores to guide reviews; individual dollar amounts remain uncertain.',
             fontsize=15,color=C['ink'],weight='bold')
    footer(fig,'Source: outputs/prediction_accuracy/average_errors.csv. Equal-year averages across FY2022–FY2024; RMSE uses mean yearly squared error. No change repeats current giving. Synthetic, post-selection evidence; no independent final test.')
    values={method:{metric:float(rows.loc[method,metric]) for metric in ('mae','rmse')} for method in methods}
    save(fig,'slide_06a_prediction_accuracy',6,title,
         'The model has higher average absolute error than no change ($51 versus $44), but lower RMSE ($108 versus $120). These are dollar-change forecast errors on the same selected households, not a percent-accuracy or outreach-effect measure.',
         ['outputs/prediction_accuracy/average_errors.csv','outputs/prediction_accuracy/fold_errors.csv'],
         values,'Two paired horizontal-bar comparisons from zero',display_slide='06A')
    DATA.mkdir(parents=True,exist_ok=True)
    errors.to_csv(DATA/'prediction_accuracy_comparison.csv',index=False)
    (DATA/'prediction_accuracy_sources.json').write_text(json.dumps({
        'source_manifest_sha256':manifest['source_manifest_sha256'],
        'audit_inputs':{name:hashlib.sha256((audit/name).read_bytes()).hexdigest()
                        for name in ('manifest.json','average_errors.csv','fold_errors.csv')},
        'scope':scope,'palette':{'model':C['green'],'no_change':C['gray']},
        'colour_meaning':'Identity only; green is the focal model, not a claim that it wins both measures.',
        'display_precision':'Nearest dollar for both metrics; full precision preserved in aggregate CSV.',
        'no_retraining':True},indent=2))


def write_catalogue():
    # Stable sorting keeps original 06 before the new 06A without renumbering files.
    FIGURES.sort(key=lambda item:item['slide'])
    (HERE/'visuals_manifest.json').write_text(json.dumps(FIGURES,indent=2))
    index=['# Visuals for the presentation','',
           'Each exhibit includes its takeaway headline, units, source and relevant limitation. PNG files are 1920 × 1080; SVG files retain vector marks and text.','']
    for item in FIGURES:
        label=item.get('display_slide',f'{item["slide"]:02d}')
        index += [f'## Slide {label} — {item["title"]}',
                  f'[PNG]({item["png"]}) · [SVG]({item["svg"]})',item['caption'],
                  '**Source:** '+', '.join('`'+s+'`' for s in item['sources']),'']
    (HERE/'FIGURE_INDEX.md').write_text('\n'.join(index))
    gallery='<!doctype html><meta charset="utf-8"><title>Presentation visuals</title><style>body{max-width:1200px;margin:35px auto;padding:0 24px;font-family:Arial,sans-serif;color:#0A145A}figure{margin:0 0 55px}img{width:100%;height:auto;border:1px solid #D3D7F3}figcaption{font-size:16px;line-height:1.6;color:#5B627A}a{color:#2638C4}</style><h1>Presentation visuals</h1><p>Current synthetic analysis · 1,000-household review policy</p>'
    for item in FIGURES:
        label=item.get('display_slide',str(item['slide']))
        gallery+=f'<figure id="{item["stem"]}"><img src="{item["png"]}" alt="{html.escape(item["title"],quote=True)}"><figcaption><b>Slide {label}</b> · {html.escape(item["caption"])} <a href="{item["svg"]}">SVG</a></figcaption></figure>'
    (HERE/'VISUAL_GALLERY.html').write_text(gallery)


def build(source):
    manifest=json.loads((source/'manifest.json').read_text())
    assert manifest['synthetic'] and manifest['review_capacity']==1000
    for filename,key in [('household_rankings.csv','rankings_sha256'),
                         ('household_review_list.csv','review_list_sha256')]:
        assert hashlib.sha256((source/filename).read_bytes()).hexdigest()==manifest[key]
    average=pd.read_csv(source/'cv_average.csv');folds=pd.read_csv(source/'fold_metrics.csv')
    intervals=pd.read_csv(source/'bootstrap_intervals.csv')
    review=pd.read_csv(source/'household_review_list.csv')
    assert set(average.capacity)==set(folds.capacity)==set(intervals.capacity)=={1000}
    assert len(review)==review.household_id.nunique()==1000
    assert np.allclose(average.current_hard_giving+average.net_hard_change,average.next_hard_giving)
    selected=manifest['selected_specification']
    win=average.loc[average.specification.eq(selected)].iloc[0]
    freq=average.loc[average.specification.eq('Any giving increase')].iloc[0]
    meaningful=average.loc[average.specification.eq('Meaningful giving increase')].iloc[0]
    retention=average.loc[average.specification.eq('Next-year hard-credit dollars')].iloc[0]
    difference=float(win.net_hard_change-freq.net_hard_change)
    ci=intervals.loc[intervals.comparison.eq(selected+' minus Any giving increase') & intervals.metric.eq('hard_delta')].iloc[0]
    absolute=intervals.loc[intervals.comparison.eq(selected+' absolute') & intervals.metric.eq('hard_delta')].iloc[0]
    current={'households':len(review),'recognized_150plus':int(review.current.ge(150).sum()),
             'hard_150plus':int(review.current_hard.ge(150).sum()),
             'soft_dominant':int((review.current-review.current_hard>review.current_hard).sum()),
             'former':int(review.prior_major.sum()),'recurring':int(review.is_recurring_t.sum())}
    facts={'selected':selected,'capacity':1000,'score_date':manifest['score_date'],
           'net_hard_growth':float(win.net_hard_change),'frequency_net_hard_growth':float(freq.net_hard_change),
           'meaningful_net_hard_growth':float(meaningful.net_hard_change),
           'net_recognized_growth':float(win.net_recognized_change),'advantage':difference,
           'advantage_low95':float(ci.low_95),'advantage_high95':float(ci.high_95),
           'absolute_low95':float(absolute.low_95),'absolute_high95':float(absolute.high_95),
           'retention_current_hard':float(retention.current_hard_giving),
           'retention_next_hard':float(retention.next_hard_giving),
           'retention_net_hard':float(retention.net_hard_change),
           'growth_current_hard':float(win.current_hard_giving),'growth_next_hard':float(win.next_hard_giving),
           'snapshot':current}
    # Presentation data is aggregate only; no household IDs are copied here.
    DATA.mkdir(parents=True,exist_ok=True)
    average.to_csv(DATA/'model_comparison.csv',index=False)
    folds.to_csv(DATA/'fold_metrics.csv',index=False)
    intervals.to_csv(DATA/'bootstrap_intervals.csv',index=False)
    pd.DataFrame([current]).to_csv(DATA/'review_composition.csv',index=False)
    (HERE/'presentation_facts.json').write_text(json.dumps(facts,indent=2))
    source_record={'analysis_manifest':manifest,'presentation_input_hashes':{
        name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in
        ['cv_average.csv','fold_metrics.csv','bootstrap_intervals.csv','household_review_list.csv']},
        'display_precision':{'dollars':'Uniform $0.1k for mean/interval comparisons; data remains unrounded.',
                             'counts':'Exact integer roster counts: operational membership lookup and verification.',
                             'years':'Fiscal-year coordinate labels, not measured quantities.'},
        'palette':C,'no_retraining':True}
    (DATA/'sources.json').write_text(json.dumps(source_record,indent=2))

    build_intro(source)

    title='One household receives one coordinated outreach plan'
    fig=canvas(title,'Available spouse links combine giving and context; the final outreach unit is the household.')
    ax=diagram_axes(fig)
    node(ax,.015,.59,.23,.29,'Linked person A','Gift records')
    node(ax,.015,.12,.23,.29,'Linked person B','Gift records')
    node(ax,.37,.30,.26,.40,'One household','Sum linked giving\nKeep shared history',True)
    node(ax,.76,.24,.225,.52,'One outreach record','One priority rank\nOne assigned owner\nOne contact history')
    arrow(ax,(.245,.735),(.37,.56));arrow(ax,(.245,.265),(.37,.44));arrow(ax,(.63,.5),(.76,.5),C['green'])
    footer(fig,'Source: giving_growth_modeling.py household mapping and donor_ops_hub household workflow. Synthetic project; available links may not represent full CRM householding.')
    save(fig,'slide_02_household_outreach',2,title,
         'Giving and context are combined across available linked members before household review. This prevents separate outreach plans for linked people.',
         ['giving_growth_modeling.py','donor_ops_hub/store.py'],{'outreach_unit':'household'},'Workflow diagram')

    title='Models learn from completed outcomes before scoring'
    fig=canvas(title,'Three expanding-window evaluations; every comparison uses a 1,000-household list.')
    ax=diagram_axes(fig)
    for index,year in enumerate(sorted(folds.score_fy.unique())):
        y=.70-index*.29
        ax.text(.02,y+.09,f'Fold {index+1}',fontsize=14,color=C['muted'],va='center')
        node(ax,.13,y,.32,.22,f'Learn through FY{year}','Completed next-year outcomes',fontsize=14)
        node(ax,.51,y,.19,.22,f'Score in FY{year}','June 30 cutoff',True,fontsize=14)
        node(ax,.77,y,.21,.22,f'Check FY{year+1}','Next-year giving',fontsize=14)
        arrow(ax,(.45,y+.11),(.51,y+.11));arrow(ax,(.70,y+.11),(.77,y+.11))
    footer(fig,'Source: donation_value_modeling.py time splits. Training outcomes end by the score cutoff. FY2025→FY2026 is previously observed stress evidence, not an untouched test.')
    save(fig,'slide_03_temporal_validation',3,title,
         'Training includes only outcomes completed by each June 30 scoring date. The later shock period stays separate from model selection.',
         ['donation_value_modeling.py','outputs/donation_value/fold_metrics.csv'],
         {'score_years':[int(y) for y in sorted(folds.score_fy.unique())]},'Time-split workflow')

    title=f'Dollar-growth list averages {money(win.net_hard_change,True)} in hard-credit growth'
    fig=canvas(title,'Mean observed net hard-credit change · score FY2022–FY2024 · 1,000 households per list')
    ax=fig.add_axes([.30,.25,.62,.47]);vals=[win.net_hard_change,freq.net_hard_change,meaningful.net_hard_change]
    labels=['Dollar-growth ranking','Any-increase ranking','Meaningful-increase ranking']
    ax.barh(range(3),vals,height=.44,color=[C['green'],C['gray'],C['gray']]);ax.invert_yaxis()
    ax.set_yticks(range(3),labels,fontsize=16);ax.tick_params(axis='y',length=0,pad=15)
    ax.set_xlim(0,max(vals)*1.22);ax.set_xticks([]);ax.axvline(0,color=C['line'],lw=1)
    for y,val in enumerate(vals):ax.text(val+max(vals)*.025,y,money(val,True),va='center',fontsize=20,weight='bold',color=C['green'] if y==0 else C['ink'])
    footer(fig,'Source: outputs/donation_value/cv_average.csv. Includes declines and lapses. All outcomes are synthetic; these are not forecasts or revenue caused by outreach.')
    save(fig,'slide_04_dollar_growth_comparison',4,title,
         f'The selected ranking averages {money(win.net_hard_change)} in hard-credit growth versus {money(freq.net_hard_change)} for the any-increase list. These are observed synthetic changes, not contact effects.',
         ['outputs/donation_value/cv_average.csv'],dict(zip(labels,map(float,vals))),'Horizontal bars from zero')

    title='Dollar-growth ranking leads in all three validation years'
    fig=canvas(title,'Net hard-credit change at a fixed 1,000-household review capacity')
    ax=fig.add_axes([.09,.22,.64,.49]);series={}
    for name,label,color,weight in [(selected,'Dollar-growth ranking',C['green'],3.4),('Any giving increase','Any-increase ranking',C['gray'],2.2)]:
        d=folds.loc[folds.specification.eq(name)].sort_values('score_fy')
        series[name]=d.net_hard_change.to_list()
        ax.plot(d.score_fy,d.net_hard_change,marker='o',markersize=8,color=color,lw=weight)
        ax.text(d.score_fy.iloc[-1]+.12,d.net_hard_change.iloc[-1],label+'\n'+money(d.net_hard_change.iloc[-1]),color=color,va='center',fontsize=15,weight='bold')
        for row in d.iloc[:-1].itertuples():ax.annotate(money(row.net_hard_change),(row.score_fy,row.net_hard_change),xytext=(0,13),textcoords='offset points',ha='center',fontsize=14,color=color)
    assert all(a>b for a,b in zip(series[selected],series['Any giving increase']))
    ax.set_xticks([2022,2023,2024],['FY2022','FY2023','FY2024']);ax.set_xlim(2021.85,2024.03)
    ax.set_ylim(0,max(series[selected])*1.18);ax.set_yticks([0,20000,40000]);ax.yaxis.set_major_formatter(FuncFormatter(lambda v,p:money(v).replace('.0k','k')))
    ax.grid(axis='y',color=C['line'],lw=.9);ax.tick_params(length=0,pad=10)
    footer(fig,'Source: outputs/donation_value/fold_metrics.csv. The three years provide limited historical evidence; they do not establish performance on real PBS data.')
    save(fig,'slide_05_growth_by_validation_year',5,title,
         'The dollar-growth ranking exceeds the any-increase ranking in every validation year. The selected ranking’s gain declines across these three years, so stability remains a limitation.',
         ['outputs/donation_value/fold_metrics.csv'],series,'Two directly labeled lines')

    title=f'Historical advantage over any-increase ranking is {money(difference)}'
    fig=canvas(title,'Difference in mean net hard-credit growth · 1,000-household lists · conditional on fixed fitted models')
    ax=fig.add_axes([.09,.27,.80,.40]);lo,hi=float(ci.low_95),float(ci.high_95)
    ax.hlines(0,lo,hi,color=C['green'],linewidth=7);ax.vlines([lo,hi],-.065,.065,color=C['green'],lw=2)
    ax.scatter([difference],[0],s=180,color=C['green'],zorder=3)
    ax.text(difference,.20,money(difference),ha='center',color=C['green'],fontsize=27,weight='bold')
    for value in [lo,hi]:ax.text(value,-.19,money(value),ha='center',va='top',fontsize=17,color=C['ink'])
    ax.axvline(0,color=C['gray'],lw=1.1);ax.text(0,-.40,'No advantage',ha='left',color=C['muted'],fontsize=13)
    ax.set_xlim(0,hi*1.14);ax.set_ylim(-.58,.52);ax.set_yticks([]);ax.set_xticks([])
    footer(fig,'Source: bootstrap_intervals.csv and cv_average.csv. 95% interval from 1,000 paired household resamples. Fits fixed; training and selection uncertainty excluded. Synthetic, noncausal outcomes.')
    save(fig,'slide_06_conditional_uncertainty',6,title,
         f'The conditional 95% interval for the historical difference is {money(lo)} to {money(hi)}. It excludes training and model-selection uncertainty and cannot establish real-world fundraising lift.',
         ['outputs/donation_value/bootstrap_intervals.csv','outputs/donation_value/cv_average.csv'],
         {'estimate':difference,'low95':lo,'high95':hi,'draws':int(ci.draws)},'Point and interval with zero reference')

    title='Hard-credit giving rises while recognized giving falls'
    fig=canvas(title,'Selected dollar-growth ranking · mean year-over-year change · 1,000 households')
    ax=fig.add_axes([.30,.26,.61,.45]);vals=[float(win.net_hard_change),float(win.net_recognized_change)]
    ax.barh([0,1],vals,height=.43,color=[C['green'],C['amber']]);ax.invert_yaxis()
    ax.set_yticks([0,1],['Hard-credit\ngiving change','Recognized\ngiving change'],fontsize=16)
    ax.tick_params(axis='y',length=0,pad=15);ax.set_xticks([]);ax.axvline(0,color=C['gray'],lw=1.1)
    span=max(vals)-min(vals);ax.set_xlim(min(vals)-span*.45,max(vals)+span*.25)
    for y,val in enumerate(vals):ax.text(val+(1 if val>=0 else -1)*span*.025,y,money(val,True),ha='left' if val>=0 else 'right',va='center',fontsize=21,weight='bold',color=C['green'] if y==0 else C['amber'])
    footer(fig,'Source: cv_average.csv. Recognized giving includes soft credits. Hard credit is a positive-payment proxy, not audited net receipts. Changing credit mix may explain part of the apparent gain.')
    save(fig,'slide_07_credit_mix_caveat',7,title,
         f'The selected list has {money(win.net_hard_change,True)} hard-credit change alongside {money(win.net_recognized_change,True)} recognized change. Credit allocation must be reviewed before interpreting this as station revenue growth.',
         ['outputs/donation_value/cv_average.csv'],{'hard_credit_change':vals[0],'recognized_change':vals[1]},'Signed horizontal bars')

    title=f'Only {current["hard_150plus"]} of 1,000 households give $150+ directly'
    fig=canvas(title,'Current annual household giving in the June 30, 2025 scoring snapshot')
    ax=fig.add_axes([.34,.25,.55,.46]);vals=[current['recognized_150plus'],current['hard_150plus']]
    ax.barh([0,1],vals,height=.43,color=[C['gray'],C['green']]);ax.invert_yaxis()
    ax.set_yticks([0,1],['$150+ recognized giving','$150+ hard-credit giving'],fontsize=16)
    ax.tick_params(axis='y',length=0,pad=15);ax.set_xticks([]);ax.axvline(0,color=C['line'],lw=1)
    ax.set_xlim(0,max(vals)*1.45)
    for y,val in enumerate(vals):ax.text(val+max(vals)*.025,y,f'{val} households\n{val/1000:.1%} of the list',va='center',fontsize=17,color=C['green'] if y==1 else C['ink'],weight='bold')
    footer(fig,'Source: household_review_list.csv, not CV averages. Both counts use the same 1,000-household denominator; groups overlap and must not be added. All records are synthetic.')
    save(fig,'slide_08_actual_list_credit_composition',8,title,
         f'The saved list contains {current["recognized_150plus"]} households with $150+ recognized giving but {current["hard_150plus"]} with $150+ hard credit. The list should not be described as 1,000 established major direct donors.',
         ['outputs/donation_value/household_review_list.csv'],current,'Two comparable count bars')

    title=f'The larger-total-giving list declines by {money(abs(retention.net_hard_change))}'
    fig=canvas(title,'Observed current and next-year hard-credit totals · CV mean · 1,000 households in each list')
    ax=fig.add_axes([.29,.23,.54,.48]);maxval=max(retention.current_hard_giving,retention.next_hard_giving)*1.18
    for y,row,label,color in [(1,win,'Dollar-growth ranking',C['green']),(0,retention,'Next-year-dollar ranking',C['blue'])]:
        before,after=float(row.current_hard_giving),float(row.next_hard_giving)
        ax.add_patch(FancyArrowPatch((before,y),(after,y),arrowstyle='-|>',mutation_scale=19,color=color,lw=2.5,shrinkA=8,shrinkB=8))
        ax.scatter([before],[y],s=100,facecolor='white',edgecolor=C['gray'],lw=2,zorder=3)
        ax.scatter([after],[y],s=110,color=color,zorder=3)
        ax.annotate('Current '+money(before),(before,y),xytext=(0,20),textcoords='offset points',ha='center',fontsize=13.5,color=C['muted'])
        ax.annotate('Next year '+money(after),(after,y),xytext=(0,-28),textcoords='offset points',ha='center',fontsize=13.5,color=color)
        ax.text(1.04,y,money(float(row.net_hard_change),True),transform=ax.get_yaxis_transform(),va='center',fontsize=18,weight='bold',color=color)
    ax.set_yticks([1,0],['Dollar-growth\nranking','Next-year-dollar\nranking'],fontsize=16)
    ax.tick_params(axis='y',length=0,pad=15);ax.set_ylim(-.52,1.55);ax.set_xlim(0,maxval)
    ax.set_xticks([0,100000,200000,300000]);ax.xaxis.set_major_formatter(FuncFormatter(lambda v,p:f'${v/1000:.0f}k'))
    ax.tick_params(axis='x',length=0,pad=10);ax.grid(axis='x',color=C['line'],lw=.8)
    footer(fig,'Source: cv_average.csv. Larger established donors may still warrant retention outreach. This prediction comparison cannot estimate the benefit of contacting them.')
    save(fig,'slide_09_growth_and_retention',9,title,
         f'The next-year-dollar list contains {money(retention.next_hard_giving)} of next-year hard credit, versus {money(win.next_hard_giving)} in the growth list. Its higher starting level means that total still represents a decline.',
         ['outputs/donation_value/cv_average.csv'],
         {'growth_current':float(win.current_hard_giving),'growth_next':float(win.next_hard_giving),
          'retention_current':float(retention.current_hard_giving),'retention_next':float(retention.next_hard_giving)},'Two paired-value rows on one dollar scale')

    title='One priority list connects staff to household context'
    fig=canvas(title,'Live demo navigation: the daily workspace keeps technical model evidence out of staff screens.')
    ax=diagram_axes(fig)
    for x,t,b in [(.015,'Today','Next priorities\nFollow-ups\nRecent activity'),(.37,'Households','Search and filters\nOne row per household'),(.725,'Household record','Giving history\nNotes and preferences\nContact restrictions')]:
        node(ax,x,.28,.26,.49,t,b,focal=t=='Household record')
    arrow(ax,(.275,.525),(.37,.525));arrow(ax,(.63,.525),(.725,.525))
    ax.text(.5,.10,'Managers also have team assignments and prepared CSV uploads.',ha='center',fontsize=15,color=C['muted'])
    footer(fig,'Source: donor_ops_hub/web/workspace.js and app.js. Navigation guide, not a screenshot. Sample donor records only; demo outreach is paused.')
    save(fig,'slide_10_staff_demo_navigation',10,title,
         'The staff workflow centers on priorities, household context and the next action. Model evaluation and system history stay in separate reference tools.',
         ['donor_ops_hub/web/workspace.js','donor_ops_hub/web/app.js'],{'navigation':['Today','Households','Household record','Team (manager)']},'Product navigation diagram')

    title='Gift and preference updates can pause outreach'
    fig=canvas(title,'A stable review list is combined with current contact restrictions.')
    ax=diagram_axes(fig)
    node(ax,.015,.59,.29,.31,'Ranked review list','1,000 households\nStable priority order',True)
    node(ax,.015,.10,.29,.31,'Operational updates','Gifts, activity, preferences')
    node(ax,.39,.10,.23,.31,'Contact checks','Consent and cooldowns')
    node(ax,.72,.34,.265,.40,'Staff workspace','Review priority plus\ncurrent eligibility',True)
    arrow(ax,(.305,.745),(.72,.64));arrow(ax,(.305,.255),(.39,.255));arrow(ax,(.62,.255),(.72,.44))
    footer(fig,'Source: donor_ops_hub/store.py and jobs.py. CSV updates and contact guards are implemented. Unattended scheduling and live fiscal-year feature refresh remain deployment work.')
    save(fig,'slide_11_updates_and_contact_rules',11,title,
         'A payment or preference change can restrict contact immediately while preserving list order. This separation supports a stable review process without ignoring new donor information.',
         ['donor_ops_hub/store.py','donor_ops_hub/jobs.py'],{'rank_policy':'stable','eligibility':'rechecked'},'Operational workflow diagram')

    title='A household holdout can measure outreach’s added effect'
    fig=canvas(title,'Proposed measurement design; predictive rankings alone do not establish a contact effect.')
    ax=diagram_axes(fig)
    node(ax,.005,.34,.205,.37,'Eligible households','Permission and\npreferences checked',fontsize=14)
    node(ax,.275,.34,.205,.37,'Random assignment','Whole households',True,fontsize=14)
    node(ax,.55,.62,.19,.25,'Outreach group','Coordinated contact',fontsize=14)
    node(ax,.55,.14,.19,.25,'Holdout group','No campaign contact',fontsize=14)
    node(ax,.805,.33,.19,.39,'Compare outcomes','Giving, retention,\ncost and experience',fontsize=14)
    arrow(ax,(.21,.525),(.275,.525));arrow(ax,(.48,.57),(.55,.745));arrow(ax,(.48,.48),(.55,.265))
    arrow(ax,(.74,.745),(.805,.59));arrow(ax,(.74,.265),(.805,.46))
    footer(fig,'Proposed design only. The previous pilot is archived; no replacement experiment is enrolled. Define the protocol, complete follow-up and uncertainty analysis before claiming incremental revenue.')
    save(fig,'slide_12_household_holdout_plan',12,title,
         'Randomizing whole households would support a contacted-versus-holdout comparison over the same follow-up window. The current synthetic results do not supply that causal estimate.',
         ['Project measurement proposal','donor_ops_hub/store.py'],{'implemented_experiment':False,'unit':'household'},'Proposed experiment diagram')

    title='Dollar-growth ranking leads the six primary policies'
    fig=canvas(title,'Appendix · mean observed net hard-credit change · three validation years · 1,000 households per list')
    names={selected:'Dollar-growth ranking','Any giving increase':'Any-increase ranking',
           'Meaningful giving increase':'Meaningful-increase ranking',
           'Next-year hard-credit dollars':'Next-year-dollar ranking',
           'Current recognized giving':'Current recognized giving',
           'Current hard-credit giving':'Current hard-credit giving'}
    d=average.loc[average.specification.isin(names)].sort_values('net_hard_change',ascending=False)
    ax=fig.add_axes([.32,.24,.61,.48]);vals=d.net_hard_change.to_numpy()
    ax.barh(range(len(d)),vals,height=.51,color=[C['green'] if n==selected else C['gray'] for n in d.specification])
    ax.invert_yaxis();ax.set_yticks(range(len(d)),[names[n] for n in d.specification],fontsize=14)
    ax.tick_params(axis='y',length=0,pad=15);ax.set_xticks([]);ax.axvline(0,color=C['gray'],lw=1)
    span=vals.max()-vals.min();ax.set_xlim(vals.min()-span*.36,vals.max()+span*.22)
    for y,(name,val) in enumerate(zip(d.specification,vals)):
        ax.text(val+(1 if val>=0 else -1)*span*.02,y,money(val,True),
                ha='left' if val>=0 else 'right',va='center',fontsize=16,
                color=C['green'] if name==selected else C['ink'],weight='bold')
    footer(fig,'Source: cv_average.csv and donation_value_modeling.py SPECS. Two post-comparison recognized-credit sensitivities are excluded from this primary-policy chart. Synthetic, noncausal outcomes.')
    save(fig,'slide_14_all_primary_policies',14,title,
         'The dollar-growth ranking has the highest mean hard-credit change among the six primary policies. This same validation evidence selected the policy; it is not an independent confirmation of its performance.',
         ['outputs/donation_value/cv_average.csv','donation_value_modeling.py'],
         dict(zip(d.specification,map(float,vals))),'Six signed horizontal bars')

    build_accuracy(source)
    build_thank_you()
    write_catalogue()
    print(f'Built {len(FIGURES)} figures in PNG and SVG; saved aggregate data and source hashes.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',type=Path,default=ROOT/'outputs/donation_value')
    parser.add_argument('--output-dir',type=Path,help='Image output directory within Presentation; defaults to visuals/pbs_utah so original images are preserved.')
    parser.add_argument('--pdf-pages-dir',type=Path,help='Optional temporary directory for vector PDF pages.')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--accuracy-only',action='store_true',help='Add/update only the 06A forecast-error image; preserve existing images.')
    mode.add_argument('--intro-only',action='store_true',help='Add/update only the opening slide; preserve existing images.')
    args=parser.parse_args()
    VISUALS=args.output_dir.resolve() if args.output_dir else HERE/'visuals/pbs_utah'
    if not VISUALS.is_relative_to(HERE):parser.error('The image output directory must be within Presentation.')
    PDF_PAGES=args.pdf_pages_dir.resolve() if args.pdf_pages_dir else None
    DATA=HERE/'data';VISUALS.mkdir(parents=True,exist_ok=True)
    if args.intro_only:
        old=json.loads((HERE/'visuals_manifest.json').read_text())
        FIGURES.extend(item for item in old if item['stem']!='slide_01_introduction')
        build_intro(args.source_dir)
        write_catalogue()
        print('Added introduction slide 01; existing images unchanged.')
    elif args.accuracy_only:
        old=json.loads((HERE/'visuals_manifest.json').read_text())
        FIGURES.extend(item for item in old if item['stem']!='slide_06a_prediction_accuracy')
        build_accuracy(args.source_dir)
        write_catalogue()
        print('Added forecast-error slide 06A; existing PNG/SVG files unchanged.')
    else:
        build(args.source_dir)
