"""Numerical cross-checks and component-level data for the TRACE manuscript."""
from core import *
# Recompute five views from all 1,674 codes for every main run. Historical
# component exports round these values to four decimals before scoring.
assert [int(mask.sum()) for mask in masks.values()] == [726, 838, 110, 456, 270]
for name, runs in M.items():
    errors = abs(all_predictions[name] - observations.grade.to_numpy())
    for col, mask in masks.items():
        np.testing.assert_allclose(errors[:, mask].mean(axis=1), runs[col].to_numpy(),
                                   atol=0.0000500001, rtol=0, err_msg=f"{name} / {col}")
    time_series = ts[ts.arm == name]
    assert not time_series.duplicated(["seed", "minute"]).any()
    summary = time_series.groupby("seed").max(numeric_only=True).loc[ids]
    for step_col, run_col in (("active", "peak"), ("released", "released"), ("exits", "exits")):
        np.testing.assert_array_equal(summary[step_col], runs[run_col])
for group in ("controls", "replay", "literature", "interrupt", "counting"):
    assert js(B / group / "summary.json")["weights"] == weight_map
print("Verified the five scoring views and the time-series totals for every main run.")
assert len(main)==250 and len(ids)==len(set(ids))==50
assert len(obs)==726 and obs.site.nunique()==74 and obs.road.nunique()==9
assert (obs[obs.minute<105].grade==1).sum()==17
assert np.array_equal(np.bincount(truth)[1:],[111,100,72,388,55])
assert cm[:,3].sum()==618 and cm[3,3]==365 and cm[1:3,3].sum()==125
assert t0.released.max()==10388 and road.active_vehicles.max()==5786
assert road.new_departures.max()==1705
assert road.time[road.active_vehicles.idxmax()][11:16]=='10:15' and road.time[road.new_departures.idxmax()][11:16]=='09:00'
assert int(road.escaped_vehicles.iloc[-1])==15669
assert np.isclose(sum(r[-2] for r in win[1:3]),win[0][-2]) and np.isclose(win[0][-2],-2.94)
assert np.allclose(np.sum(np.array(balance)[:,0:1]*np.array(balance)[:,1:4],axis=0)/726,win[0][1:4])
assert np.allclose(np.sum(np.array(win)[1:3,0:1]*np.array(win)[1:3,1:4],axis=0)/726,win[0][1:4])
for a,g in M.items():
 assert np.allclose(err[a].mean(1),g.mae) and np.allclose(rat(g,M['Rule']),g.score)
 assert np.allclose((err[a]==0).mean(1)*100,g.exact_pct) and np.allclose((err[a]<=1).mean(1)*100,g.within_one_pct)
 assert np.allclose(100*g.exits/g.trips,g.exit_pct)
for a,g in lit.items():assert np.allclose(rat(g,lit['rule']),g.score)
for a,g in intv.items():
 assert np.allclose(g.exit_pct,g.exits/g.trips*100)
 if a in ['base','warning_issue_early30','warning_issue_late30','main_roads_capacity_plus_50']:
  u=np.load(W/(a+'.npy'))
  assert np.allclose(u[:,1,-1],g.exit_pct)
  assert np.allclose((np.argmax(u[:,1]>=50,axis=1)+1)*15,g.T50)
  assert np.allclose(u[:,0,8],g.entries_0845) and np.allclose(u[:,0,13],g.entries_1000)
 if a in ['pickup_fast','pickup_slow']:
  for prefix in ['pickup_official_','pickup_official_no_vehicle_','pickup_all_no_vehicle_']:
   assert (g[prefix+'roster_id']==intv['base'][prefix+'roster_id']).all()
# The public archive exposes roster size and matching counts, not passenger-level records.
roster = tb("replay")
assert len(roster) == 101 and roster.fixed_seed.eq(20260721).all()
assert roster.trips.eq(15488).all() and roster.pickup_assignments.eq(716).all()
assert roster.official_trips.eq(84).all()
for i in ['pd','pda','pdat']:
 assert rep[i].fire_replay.eq('native_noon').all()
 assert (rep[i].matched_trips+rep[i].unmatched_trips==15488).all()
for a in ['Rule','P']:
 assert M[a].aware_0900.eq(9142).all()
assert M['Rule'].preparing_0900.eq(3525).all() and M['P'].preparing_0900.eq(4497).all()
for a in arms:
 assert (M[a].demand_seed==ids).all() and (M[a].occupancy_mode=='transfer_extra_driver_from_source_vehicle').all()
for x in (cnt['interval_pda'],cnt['interval_pdat'],urg['INT']):
 assert (x.demand_seed==ids).all() and (x.occupancy=='transfer').all()
for k in ['trips','peak','peak_min','exits','exit_pct','T50']:
 assert np.allclose(M['PDAT'][k],intv['base'][k])
for a in ['pda','pdat']:
 s=rep[a]
 assert (s.matched_official_trips==84).all() and (s.matched_trips>=14145).all()
 assert (s.donor_trips==M[a.upper()].trips).all()
 assert (s.changed_times<=s.matched_trips).all()
 assert (s.changed_times==s.earlier+s.later).all()
 assert np.allclose(s.unmatched_trips.mean(),1208.74 if a=='pda' else 1220.44)
assert (rep['pdat'].peak<rep['pda'].peak).all()
assert np.allclose(M['PDAT'].peak.mean()-M['PDA'].peak.mean(),-1654.42)
assert (urg['INT'].peak>cnt['pda'].peak).sum()==48
demand=df(W/'demand.csv')
assert (demand.base+demand.extra==demand.total).all()
for a in arms:assert np.array_equal(demand[demand.arm==a].set_index('seed').loc[ids].total,M[a].trips)
rp=df(W/'release_pairs.csv')
assert (rp.common+rp.first_only==rp.n1).all() and (rp.common+rp.second_only==rp.n2).all() and (rp.earlier+rp.same+rp.later==rp.common).all()
sc=df(W/'grading.csv')
rows7=[]
for v in [216,233,240]:
 n=sc.sim_sum_vehicle_count
 sc['abs_error']=abs(np.minimum(4,n+1)+(n>=v)-sc.real_category)
 q=sc.groupby(['seed','arm']).abs_error.mean().unstack('arm')
 if v==233:
  for a in q.columns:assert np.allclose(q.loc[ids,a],M[a].mae)
 rows7.append([v,q.Rule.mean(),q.PDAT.mean(),int((q.PDAT<q.Rule).sum())])
pd.DataFrame(rows7,columns=['threshold','Rule','PDAT','pairs_lower']).to_csv(W/'threshold_check.csv',index=False)
assert sc.query("seed==20260721 and arm=='PDAT' and intersection_id=='P010' and time=='2018-11-08 08:15:00'").iloc[0].sim_sum_vehicle_count==9
for x,c in [('P030',4),('P080',2)]:assert obs.loc[(obs.site==x)&(obs.minute==120),'grade'].iloc[0]==c
per=pd.DataFrame({'seed':ids}).set_index('seed')
for a,u in {**M,'interval_PDA':cnt['interval_pda'],'interval_PDAT':cnt['interval_pdat'],'interrupt':urg['INT']}.items():
 for k in ['released','median_release','trips','peak','mae','score','exit_pct','T50']:per[a+'_'+k]=u[k]
for k in ['peak','trips','mae','score','exit_pct','T50']:
 per['onset_delta_'+k]=per['PDAT_'+k]-per['PDA_'+k];per['interval_delta_'+k]=per['interval_PDAT_'+k]-per['interval_PDA_'+k]
per.to_csv(W/'s8_paired.csv')
q=pd.DataFrame({k:rat(rep['pdat'],rep[k]) for k in ['pd','pda']},index=ids)
q.index.name='seed';q.to_csv(W/'s3_ratios.csv')
spatial=obs.copy()
for a in arms:spatial[a]=err[a].mean(0)
spatial['modal_PDAT']=modal
for a,b in [('Rule','PDAT'),('PD','PDA'),('PDA','PDAT')]:spatial[a+'_minus_'+b]=spatial[a]-spatial[b]
spatial.to_csv(W/'s2_error_by_cell.csv',index=False)
spatial.groupby(['site','road']).agg(n=('grade','size'),Rule=('Rule','mean'),PDAT=('PDAT','mean'),gain=('Rule_minus_PDAT','mean')).to_csv(W/'s2_sites.csv')
figures=[]
for a in ['warning_issue_early30','warning_issue_late30']:
 r=np.load(W/(a+'.npy'))-np.load(W/'base.npy')
 for i,z in enumerate(r.mean(0).T):figures.append([a,hm(15*(i+1)),*z])
pd.DataFrame(figures,columns=['arm','clock','first_entries_delta','exit_share_delta_pp']).to_csv(W/'figure8_curves.csv',index=False)
assert all(x<0 for x in per.onset_delta_peak)and all(x<0 for x in per.interval_delta_peak)
assert np.isclose((intv['warning_issue_early30'].exit_pct-intv['base'].exit_pct).mean(),1.750713,atol=1e-5)
print('PASS. Paired runs, intersection scores and strata, thresholds, three pickup cohorts, replay, T50 and intervention curves.')
print('Cut points',rows7)

replay_summary=[];pickup_summary=[];controls_data=tb('controls','household_release')
for k in ['pda','pdat']:
 q=rep[k][['matched_trips','unmatched_trips','changed_times','matched_official_trips','release_before_request','trips','official_trips','pickup_assignments']].copy()
 q.columns=[k+'_'+c for c in q];replay_summary.append(q)
for a in ['pickup_fast','base','pickup_slow']:
 for name in ['official','official_no_vehicle','all_no_vehicle']:
  pref='pickup_'+name+'_'
  r=intv[a][[pref+c for c in ['roster_id','households','exited','served_not_exited','assigned_not_picked_up','no_recorded_request']]].copy()
  assert np.allclose(r[pref+'households'],r.iloc[:,2:].sum(axis=1))
  r['delta_exit']=r[pref+'exited']-intv['base'][pref+'exited']
  r.columns=[a+'_'+pref+'delta_exit'if c=='delta_exit'else a+'_'+c for c in r];pickup_summary.append(r)
pd.concat(replay_summary,axis=1).to_csv(W/'s3_matching.csv')
pd.concat(pickup_summary,axis=1).to_csv(W/'s4_rosters.csv')
controls_data.pivot(index='seed',columns='candidate',values=['common_released','changed','changed_pct','direct_ratio']).loc[ids].to_csv(W/'s8_controls.csv')
q=tb('literature').groupby('arm')[['mae','score','common_score']+cols].mean()
for k in ['mae','score','common_score']:q['rank_'+k]=q[k].rank().astype('int')
q.sort_values('score').to_csv(W/'s1_ranks.csv')
s=[]
for a in SCENARIOS["interventions"]:
 if a == "base":continue
 g=intv[a]
 for k in ('exit_pct','T50','peak','exits','trips'):
  v=g[k]-intv['base'][k]
  s.append([a,k,g[k].mean(),intv['base'][k].mean(),*ci(v),sum(v<0),sum(v==0),sum(v>0),-v.mean()])
pd.DataFrame(s,columns=['scenario','metric','scenario_mean','baseline_mean','scenario_minus_baseline','low95','high95','lower','tied','higher','baseline_minus_scenario']).to_csv(W/'s11_audit.csv',index=False)
point=df(W/'s2_sites.csv')
print('Sites',point.gain.gt(1.e-10).sum(),point.gain.lt(-1.e-10).sum(),np.isclose(point.gain,0).sum())
