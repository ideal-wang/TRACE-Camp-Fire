"""Rebuild manuscript and supplementary tables from the v5 study inputs."""
from core import *
tm,tsup=js(R/'table_layout.json')
T=tsup
def sign(x,d=2):
 return f'{x:+,.{d}f}'.replace('-','−')
def counts(z):
 return ' / '.join(str(int(q.sum()))for q in (z<0,z==0,z>0))
def conf(z,d=2):
 m,l,h=ci(z)
 return [sign(m,d),sign(l,d)+' to '+sign(h,d)]
def ratio(z):
 m,l,h=ci(z);return [f'{m:.4f}',f'{l:.4f}–{h:.4f}']
baseline=intv['base']
# Reconstruct all metadata that can be derived from the released evidence.
def family_size(batch,names):
    return f"{len(names)} × {n} = {sum(len(batch[name]) for name in names)}"

n = len(ids)
T[0][1][1:]=["Subset of main", f"PDAT {int(t0.seed.iloc[0])}. The maps and curves use this single run."]
T[0][2][1:]=["Subset of main", f"Rule and PDAT. Match {len(obs)} locations and times within each run."]
T[0][3][1:]=[family_size(M, arms), "Rule, P, PD, PDA and PDAT generate their own trips. Average run-specific peaks."]
T[0][4][1:]=[f"{len(rep['pd'])} + 2 × {n} = {sum(map(len, rep.values()))}",
             f"PD {rep['pd'].index[0]} once, plus {len(rep['pda'])} PDA and {len(rep['pdat'])} PDAT timing substitutions on the same roster."]
adaptations=[a for a in lit if a not in {"rule", "pdat"}]
T[0][5][1:]=[family_size(lit, adaptations), f"Reuse {n} Rule and {n} PDAT runs from the main series. Normalize to paired Rule."]
T[0][6][1:]=[family_size(intv, intv),f"One baseline and {len(intv)-1} changes per identifier. The baseline shares the main PDAT road runs. Mean baseline exit share is {baseline.exit_pct.mean():.2f}%."]
T[0][7][1:]=[family_size(ctl, ctl), "Compare both simplifications with the full PDAT run in the same batch."]
T[0][8][1:]=[family_size(cnt, ["interval_pda", "interval_pdat"]), "Interval-based PDA and PDAT versus their main onset-based counterparts."]
T[0][9][1:]=[family_size(urg, ["INT"]), "Immediate-danger interruption versus main PDAT and main PDA."]
for i in range(0,n,5):
    T[1][1+i//5]=[f"{i+1}–{i+5}", *map(str,ids[i:i+5])]
for i in range(1,6):
    T[4][i][4:]=[str(abs(i-4)),str(abs(i-3))]
T[4][6][1]="—"
T[4][6][4:]=[f"{np.abs(np.unique(truth)-k).mean():.3f}" for k in (4,3)]
observed = df(R / "calibration/intersection_comparison_cells.csv").real_category.value_counts()
closures = observed[6] + observed[7]
assert intv["class6_blockage_prevented"].closure_events.eq(observed[7]).all()
assert all(intv[name].closure_events.eq(closures).all() for name in ["base","block_early30","block_late30"])
T[8][2][1]=(f"One closure may span several 15-min records (NIST TN 2252, Fig. 16 and Sections 7.5.3–7.5.4). "
            f"Map each category 6 or 7 record to all nodes within 30 m of the intersection. If none qualify, use the nearest node within 80 m. "
            f"Both 30-minute shifts preserve all {closures} records. Removing category 6 retains {observed[7]} category 7 records.")
pickup = ["pickup_fast","base","pickup_slow"]
delays = [intv[k].pickup_configured_delay_min.iloc[0] for k in pickup]
ticks = [intv[k].pickup_response_min.iloc[0] for k in pickup]
assert np.array_equal(np.ceil(np.array(delays)/15)*15,ticks)
for j,row in enumerate(T[7][1:]):
    row[1]=str(int(ticks[j%3]))
T[8][4][1]=(f"One vehicle per eligible unmatched household, with no fleet limit. Response delays of "
            f"{delays[0]:g}, {delays[1]:g} and {delays[2]:g} min round up to {ticks[0]:g}, {ticks[1]:g} and {ticks[2]:g} min on the household clock.")
households=11161
no_car=baseline.pickup_all_no_vehicle_households.mean()
T[8][9][1]=(f"The 2018 ACS one-year Public Use Microdata Sample for California (PUMA 00702) provided 497 eligible household records. "
            f"We adjusted the original household survey weights over 80 iterations to match the 2014–2018 ACS five-year estimates for Paradise. "
            f"The zero-vehicle margin was 778 of 11,118 households. The draw yielded {no_car:,.0f} of {households:,} ({100*no_car/households:.2f}%) without a fixed quota.")

# Policy counters are checked by policies/verify.py during full reproduction.
policy_root=ROOT/'policies'
c=js(policy_root/'counts.json')
destinations=df(policy_root/'inputs/agent_destinations.csv.gz')
mapped=destinations[destinations.archetype_id!='other']
assert len(destinations)==c['destination_agent_runs']
T[10][1][1]=f"Mean state changes from {c['transition_rows']:,} linked transition rows. At least 20 rows per lookup cell."
T[10][2][1]=(f"Of {len(destinations):,} resident–run records, {len(mapped):,} mapped to the seven household types "
              f"and {mapped.destination_name.notna().sum():,} specified a named exit. Area priors and profile-specific impedance weights.")
T[10][3][1]=(f"{c['activity_onsets']:,} onsets from {c['action_fit_rows']:,} eligible intervals. "
              "Labels use proposed actions, intent and coordination. Add 0.5 to each of eight counts.")
T[10][4][1]=(f"{c['persistent_spells']:,} spells of persistent activities, including {c['right_censored_persistent_spells']:,} right-censored spells. "
              f"Add 0.25 per bin to counts from {c['duration_fit_spells']:,} completed spells.")
example=df(policy_root/'example.csv').set_index('step')
assert example.loc[3:4,['intent_type','physical_action','teacher_action']].nunique().eq(1).all()
e=example.loc[3]
T[11][1][1]=(f"At both times the model returned {e.intent_type} as the intent and {e.physical_action} as the physical action. "
              f"The compiler assigned {e.teacher_action} to both intervals.")
e=example.loc[5]
T[11][3][1]=(f"The model set intent_type to {e.intent_type} and urgency to {e.urgency}. "
              f"The changes in panic, normalcy bias and confusion contribute one observation "
              f"({sign(e.panic_delta,1)}, {sign(e.normalcy_delta)}, {sign(e.confusion_delta)}) to P.")

def draw(cell,distribution,labels,support,alpha,u):
    """Recover empirical counts from fitted probabilities, mask and sample."""
    p=cell[distribution]
    scale=round(1/alpha)
    total=cell[support]*scale+len(p)
    numerator=np.rint([p[k]*total for k in labels]).astype(int)
    assert np.all((numerator-1)%scale==0)
    raw=(numerator-1)//scale
    index=np.searchsorted(np.cumsum(numerator)/sum(numerator),u,side="right")
    return labels[index],raw,numerator

def english(items):
    return ", ".join(map(str,items[:-1]))+" and "+str(items[-1])

action_policy=js(policy_root/'runtime/action_table.json')
duration_policy=js(policy_root/'runtime/duration_table.json')
context=dict(archetype_id="vehicle_phone_family_with_children",semantic_area_id="central_paradise",
             hazard_level="LOW",official_signal="none",neighbor_alarm="false",psych_state_before="calm",
             time_bin="early_000_075",hazard_elapsed_bin="elapsed_000_030",official_elapsed_bin="pre_cue",
             previous_teacher_action="START",has_vehicle="true",has_smartphone="true")
action,=[cell for cell in action_policy["levels"][0]["cells"] if cell["context"]==context]
eligible=["MONITOR","PREPARE","WAIT_COORDINATION","DEPART_FOOT","FOLLOW_DEPARTURE"]
ua,ut=0.943984,0.821428
choice,raw,nums=draw(action,"probabilities",eligible,"support_rows",action_policy["smoothing_alpha"],ua)
T[12][1][1]=(f"Central Paradise, family with children, car and phone, low hazard, calm, no official or neighbor cue, "
              f"first time and hazard intervals, no previous action. Exact A lookup. The cell contains {action['support_rows']} "
              f"rows from {action['support_agents']} resident–runs in {action['support_source_runs']} runs.")
T[12][2][1]=(f"Eligible labels in sampling order were monitor, prepare, wait, walk and follow. Counts were {english(raw)}. "
              f"After smoothing and masking the other three labels, the probabilities were {english([f'{x}/{sum(nums)}' for x in nums])}. "
              f"A draw of {ua} selected {choice}.")
dur_ctx={key:context[key] for key in ["archetype_id","official_signal","psych_state_before"]}
dur_ctx["selected_action"]=choice
duration,=[cell for cell in duration_policy["levels"][0]["cells"] if cell["context"]==dur_ctx]
bins=list(map(str,duration_policy["duration_support_minutes"]))
selected,raw,nums=draw(duration,"duration_min_probabilities",bins,"support_spells",duration_policy["smoothing_alpha"],ut)
T[12][3][1]=(f"The exact type, cue and state cell contained {duration['support_spells']} completed spells from "
              f"{duration['support_agents']} resident–runs in {duration['support_source_runs']} runs. "
              f"Counts for 15 through 120 min were {english(raw)}. Adding {duration_policy['smoothing_alpha']} per bin gives "
              f"{english(nums)} divided by {sum(nums)}. A draw of {ut} selected {selected} min.")

adapted=tb("literature")
adapted=adapted[adapted.arm.isin(adaptations)]
sizes=[int(masks[col].sum()) for col in cols]
for row,weight in zip(T[13][1:],weights,strict=True):
    row[1]=f"{weight:.2f}"
T[13][1][2]=f"Common cut points of 1, 2, 3 and 233 across {sizes[0]} observations in each run."
for j,label in [(2,"segment"),(3,"corridor")]:
    field="cut_"+label
    exceptions=adapted[adapted[field]!="1-2-3-216"]
    totals=exceptions[field].value_counts().sort_index()
    description=", ".join(f"{key.replace('-', '/')} ({number} runs)" for key,number in totals.items())
    T[13][j][2]=(f"{sizes[j-1]} records. Of {len(adapted)} adaptations, {len(exceptions)} used cut points "
                 f"other than 1/2/3/216. The alternatives were {description}.")
T[13][4][2]=f"Clark, Elliott, Foster, Pearson, Pentz and Wagstaff roads ({sizes[3]} scored observations)."
road_counts=obs.road.value_counts()
T[13][5][2]=(f"Bille Road ({road_counts['Bille Rd']}), Neal Road ({road_counts['Neal Rd']}) and Skyway "
             f"({road_counts['Skyway']}). Bille and Neal also contributed to earlier calibration.")
for row,family in zip(T[20][1:],["grajdura","iabwem","beloglazov","roxborough","agentsoz","pishahang"],strict=True):
    row[1]=str(sum(name.startswith(family) for name in adaptations))
idx=np.random.default_rng(20261229).integers(0,len(ids),(20000,len(ids)))
for row,(a,b) in zip(T[2][1:],zip(['Rule','P','PD','PDA','PD','Rule'],['P','PD','PDA','PDAT','PDAT','PDAT'])):
 u=M[b].score.to_numpy();v=M[a].score.to_numpy()
 boot=100*(u[idx].mean(1)/v[idx].mean(1)-1)
 row[1:]=[sign(100*(u.mean()/v.mean()-1))+'%',' to '.join(sign(x)for x in np.quantile(boot,[.025,.975])),counts(u-v),sign(100*(rat(M[b],M[a]).mean()-1))+'%']
for r,(n,l,t,z,q,*_) in zip(T[3][1:],win):
 r[1:]=[str(n),f'{l:.6f}',f'{t:.6f}',f'{z:.6f}',f'{q:.2f}%']
for r,(n,l,t,*_) in zip(T[4][1:6],balance):r[1:4]=[str(n),f'{l:.4f}',f'{t:.4f}']
T[4][6][2:4]=[f'{q:.4f}'for q in np.mean(balance,axis=0)[1:3]]
for i,a in enumerate(['pd','pda']):T[5][i+1][2:]=ratio(rat(rep['pdat'],rep[a]))
for i,a in enumerate(['pda','pdat']):
 t=rep[a]
 assert (t.matched_trips+t.unmatched_trips==15488).all()
 for j,fn in enumerate([np.mean,np.min,np.max]):
  T[6][1+i*3+j][2:]=[f'{fn(t[k]):,.{0 if j else 2}f}'for k in ['matched_trips','unmatched_trips','changed_times','matched_official_trips','release_before_request']]
for i,co in enumerate(['official','official_no_vehicle','all_no_vehicle']):
 for j,a in enumerate(['pickup_fast','base','pickup_slow']):
  t=intv[a]; k='pickup_'+co+'_'
  assert t[k+'roster_id'].equals(baseline[k+'roster_id']) and (t[k+'request_unassigned']==0).all()
  T[7][1+i*3+j][2:]=[f'{t[k+col].mean():.2f}'for col in ['households','assigned_not_picked_up','served_not_exited','exited','no_recorded_request']]
T[9]=[['Arm','Released, %','Release time¹','Base trips','Extra trips','All trips','Peak²']]
for a,q in separate(df(W/'demand.csv')).items():
 u=M[a]
 T[9].append([a,f'{u.released.mean()/households*100:.2f}',hm(u.median_release.mean()),*[f'{q[col].mean():,.2f}'for col in ('base','extra','total')],f'{u.peak.mean():,.2f}'])
lit_raw=tb('literature')
assert (lit_raw.dropna(subset=['cut_intersection']).cut_segment!='1-2-3-216').sum()==35
assert (lit_raw.dropna(subset=['cut_intersection']).cut_corridor!='1-2-3-216').sum()==13
assert (lit_raw.dropna(subset=['cut_intersection']).cut_intersection=='1-2-3-233').all()
assert lit_raw.groupby('arm').score.mean().sort_values().index.equals(lit_raw.groupby('arm').common_score.mean().sort_values().index)
rawc=df(W/'grading.csv'); cc=rawc.sim_sum_vehicle_count.to_numpy()
for i,cut in enumerate([216,233,240]):
 rawc['ae']=abs(np.minimum(4,1+cc)+(cc>=cut)-rawc.real_category.values)
 sc=rawc.groupby(['arm','seed']).ae.mean().unstack(0)
 if cut==233:
  for a in sc.columns:assert np.allclose(sc.loc[ids,a],M[a].mae)
 s=sc.mean()
 T[14][i+1][1:]=[f'{s.Rule:.6f}',f'{s.PDAT:.6f}',f'{100*(1-s.PDAT/s.Rule):.2f}%']
for i,k in enumerate(["no_action_history","action_marginal_duration"]):
 v=tb('controls','household_release'); v=v[v.candidate==k]; q=ctl[k]
 assert np.allclose(v.set_index('seed').loc[ids].direct_ratio,rat(q,ctl['full_pdat']))
 assert np.allclose(v.changed_pct,100*v.changed/v.common_released)
 T[15][i+1][1:]=ratio(rat(q,ctl['full_pdat']))+[f'{(100*v.changed/v.common_released).mean():.1f}%']
 T[16][i+1][1:]=[f'{v.common_released.mean():,.2f}',f'{v.changed.mean():,.2f}',f'{q.trips.mean():,.0f}',f'{q.peak.mean():,.0f}',f'{q.mae.mean():.4f}',str(sum(v.direct_ratio<1))+'/50']
for i,k in enumerate(['','interval_']):
 a,b=cnt[k+'pda'],cnt[k+'pdat']
 T[17][i+1][1:]=[f'{t[c].mean():,.2f}' for c in ('trips','peak')for t in (a,b)]+[sign(100*(b[c].mean()/a[c].mean()-1))+'%'for c in ('peak','trips')]
for j,u in enumerate([cnt['pda'],cnt['pdat'],cnt['interval_pda'],cnt['interval_pdat'],urg['INT']]):
 T[18][j+1][1:]=[f'{u.released.mean():,.2f}',hm(u.median_release.mean()),f'{u.mae.mean():.4f}',f'{u.score.mean():.4f}',f'{u.T50.mean():.1f}',f'{u.exit_pct.mean():.2f}']
for i,k in enumerate(['pdat','pda']):
 for j,col in enumerate(['peak','trips','mae','exit_pct','T50']):
  z=urg['INT'][col]-urg[k][col];T[19][i*5+j+1][2:]=conf(z,4 if j==2 else 2)+[counts(z)]
for i,scenario in enumerate(SCENARIOS["interventions"][1:]):
 u=intv[scenario]
 v=u.exit_pct-baseline.exit_pct
 T[21][i+1][1:]=[f'{u.exit_pct.mean():.2f}',*conf(v),sign((u.T50-baseline.T50).mean(),1),sign((u.peak-baseline.peak).mean(),1),str(sum(v>0))]
(W/'tables.json').write_text(json.dumps([tm,T],ensure_ascii=False,indent=1),encoding='utf8')
for k,docs in [('Main',tm),('Supp',T)]:
 for i,t in enumerate(docs):
  assert all(len(r)==len(t[0]) and None not in r for r in t), (k,i+1)
  pd.DataFrame(t[1:],columns=t[0]).to_csv(W/(k+str(i+1).zfill(2)+'.csv'),index=False,encoding='utf-8-sig')

state_table=js(R/'S2c_layout.json')
for row in state_table[1:]:row[3]=str(observed[int(row[0])])
pd.DataFrame(state_table[1:],columns=state_table[0]).to_csv(W/'Table_S2c.csv',index=False,encoding='utf-8-sig')
