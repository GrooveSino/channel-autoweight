#!/usr/bin/env python3
"""Evidence-only 8/66 weight controller. The second algorithm may honestly abstain.
No probing, application config edits, priority/status writes, or scheduling API.
"""
import argparse,copy,datetime as dt,fcntl,hashlib,json,math,os,statistics,subprocess,sys,tempfile
from pathlib import Path
import weight_sql as w
ROOT=Path(__file__).resolve().parent
HOME=Path('/workspace/ops/channel-weight-only')
KRL=Path('/workspace/ops/krl26-gradual-recovery-20261124/STATE.json')
CONFIGS=[Path('/workspace/reports/ops')/d/'config.json' for d in ['channel-autoweight-go','channel-autoweight-claude']]
SSH=['ssh','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=15','fiberstate-reverix','sudo','-n','-u','postgres','psql','-X','-qAt','-h','/var/run/postgresql-personal','-p','55432','-d','newapi','-v','ON_ERROR_STOP=1']
ZONE=dt.timezone(dt.timedelta(hours=8))
def now():return dt.datetime.now(ZONE).isoformat()
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,x):
 p=Path(p);body=x if isinstance(x,str) else json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)
 fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
 with os.fdopen(fd,'w') as f:f.write(body);f.flush();os.fsync(f.fileno())
def atomic(p,x):
 p=Path(p);fd,name=tempfile.mkstemp(dir=p.parent,prefix='.rb8-')
 try:
  with os.fdopen(fd,'w') as f:os.fchmod(f.fileno(),0o600);json.dump(x,f,ensure_ascii=False,indent=2,allow_nan=False);f.flush();os.fsync(f.fileno())
  os.replace(name,p);fd=os.open(p.parent,os.O_RDONLY);os.fsync(fd);os.close(fd)
 finally:
  if os.path.exists(name):os.unlink(name)
class DatabaseOperationError(RuntimeError):
 # Carries the label and a sanitized failure category; never the SQL text or credentials.
 def __init__(self,folder,label,category):
  super().__init__('Database operation failed; inspect private evidence '+str(folder))
  self.label=label;self.category=category
def db_failure_category(stderr,exc=None):
 # 2026-12-20 evidence: since 04:35 the default endpoint refuses newapi
 # ("database "newapi" is not currently accepting connections"); later rounds only
 # produced round-readonly-*-55432 snapshots. Categorize without exporting raw stderr.
 if isinstance(exc,subprocess.TimeoutExpired):return 'ssh_or_psql_timeout'
 s=(stderr or '').lower()
 if 'is not currently accepting connections' in s:return 'database_not_accepting_connections'
 if 'connection to server' in s or 'could not connect' in s:return 'database_connection_failed'
 if 'ssh:' in s or 'connection timed out' in s or 'could not resolve hostname' in s or 'connection closed' in s:return 'ssh_transport_failed'
 if 'error:' in s or 'fatal:' in s:return 'sql_or_server_error'
 return 'unknown_database_failure'
def db(sql,folder,label):
 try:r=subprocess.run(SSH,input=sql,capture_output=True,text=True,timeout=90)
 except subprocess.TimeoutExpired as e:
  raise DatabaseOperationError(folder,label,db_failure_category('',e)) from e
 save(folder/(label+'.stderr.txt'),r.stderr)
 if r.returncode:raise DatabaseOperationError(folder,label,db_failure_category(r.stderr))
 return r.stdout
def record_export_failure(folder,mode,started,err):
 # Export is the first DB access and is READ ONLY, and UNCERTAIN.json is only created
 # immediately before a write. A failure here therefore means zero production writes.
 # Mark the run as failed instead of leaving status.json at "started" (as happened for
 # rb8-20261220-043510+0800 and the 2026-12-20 11:40 preflight).
 category=getattr(err,'category',None) or ('export_output_invalid' if isinstance(err,ValueError) else 'unknown_database_failure')
 info={'mode':mode,'state':'failed','stage':'export_readonly','started':started,'failed_at':now(),
       'failure_category':category,'production_write_attempted':False,'uncertain_latch_set':(HOME/'UNCERTAIN.json').exists(),
       'authorized_by':['pt70u']}
 atomic(folder/'status.json',info)
 return info
class PrewriteGuardError(RuntimeError):
 # Raised strictly before any production write; carries a sanitized failure category and optional drift summary.
 def __init__(self,category,message,drift_summary=None):
  super().__init__(message)
  self.category=category;self.drift_summary=drift_summary
def summarize_snapshot_drift(prior_snap,live_snap):
 # Sanitized structural diff only (counts, channel IDs/names/field names, ability tuples).
 # Never exports database system_identifier, keys, credentials, or SQL.
 live_ch={c['id']:c for c in live_snap.get('channels',[])}
 live_ab={(a['channel_id'],a['group'],a['model']):a for a in live_snap.get('abilities',[])}
 summary={'expected_channels':8,'observed_channels':len(live_ch),'expected_abilities':66,'observed_abilities':len(live_ab)}
 if prior_snap:
  prior_ch={c['id']:c for c in prior_snap.get('channels',[])}
  prior_ab={(a['channel_id'],a['group'],a['model']):a for a in prior_snap.get('abilities',[])}
  summary['expected_channels']=len(prior_ch);summary['expected_abilities']=len(prior_ab)
  changed=[]
  for cid in sorted(set(prior_ch)|set(live_ch)):
   o,n=prior_ch.get(cid),live_ch.get(cid)
   if o is None:changed.append({'id':cid,'name':n.get('name'),'fields':['added']})
   elif n is None:changed.append({'id':cid,'name':o.get('name'),'fields':['removed']})
   else:
    fields=[k for k in ('name','status','weight','priority','models') if o.get(k)!=n.get(k)]
    if fields:changed.append({'id':cid,'name':n.get('name'),'fields':fields})
  added=[{'channel_id':k[0],'group':k[1],'model':k[2]} for k in sorted(set(live_ab)-set(prior_ab))]
  removed=[{'channel_id':k[0],'group':k[1],'model':k[2]} for k in sorted(set(prior_ab)-set(live_ab))]
  summary['changed_channels']=changed;summary['added_abilities_count']=len(added);summary['removed_abilities_count']=len(removed)
  summary['added_abilities']=added;summary['removed_abilities']=removed
 return summary
def check_prewrite_guards(before,schema,prior,cfghash):
 prior_snap=prior['snapshot'] if prior else None
 if len(before['channels'])!=8 or len(before['abilities'])!=66:
  raise PrewriteGuardError('scope_cardinality_drift',f"scope cardinality drift: expected 8/66, observed {len(before['channels'])}/{len(before['abilities'])}",summarize_snapshot_drift(prior_snap,before))
 if not (schema['custom_triggers']==0 and len(schema['weights'])==2 and all(v['type']=='int8' for v in schema['weights'])):
  raise PrewriteGuardError('schema_guard_failed','schema guard failed: unexpected triggers or weight column types')
 if prior is not None:
  if prior['snapshot']!=before:
   raise PrewriteGuardError('manual_or_config_drift','manual/config/key drift: stop',summarize_snapshot_drift(prior_snap,before))
  if prior['config_sha256']!=cfghash:
   raise PrewriteGuardError('operator_config_changed','operator config changed: stop for review')
def record_prewrite_guard_failure(folder,mode,started,err):
 # All prewrite guards execute strictly before UNCERTAIN.json or any production write.
 # Mark status.json as failed instead of leaving state="started" (as happened in the
 # 6 scope-drift stops on 2026-12-25 18:06 through 2026-12-26 01:35 CST).
 info={'mode':mode,'state':'failed','stage':'prewrite_guard','started':started,'failed_at':now(),
       'failure_category':getattr(err,'category','unknown_prewrite_guard_failure'),
       'production_write_attempted':False,'uncertain_latch_set':(HOME/'UNCERTAIN.json').exists(),
       'authorized_by':['pt70u']}
 if getattr(err,'drift_summary',None) is not None:info['drift_summary']=err.drift_summary
 atomic(folder/'status.json',info)
 return info
READ="BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL statement_timeout='30s'; "+w.QUERY+'; ROLLBACK;'
def export_sql():
 # Only selected telemetry exported; no prompt, content, API key or raw other leaves production.
 return """BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL statement_timeout='30s';
WITH raw AS (
 SELECT id,created_at,type,channel_id,model_name,use_time,is_stream,coalesce(completion_tokens,0) ct,coalesce(prompt_tokens,0) pt,
 md5(coalesce(nullif(btrim(request_id),''),'missing:'||id::text)) rid,coalesce(btrim(request_id),'')<>'' has_rid,
 md5(token_id::text) tok,
 CASE WHEN other ~ '^\\s*\\{' THEN other::jsonb ELSE '{}'::jsonb END oj,
 CASE WHEN type=5 AND (content ILIKE '%currently busy%' OR content ILIKE '%server is busy%' OR content ILIKE '%service is busy%' OR content ILIKE '%overloaded%' OR content ILIKE '%timed out%' OR content ILIKE '%Concurrency limit exceeded%' OR content ILIKE '%Too many pending requests%' OR content ILIKE '%rate limit exceeded%' OR content ILIKE '%Model service temporarily limited%' OR content ILIKE '%Model service temporarily unavailable%' OR content ILIKE '%temporarily unavailable%' OR content ILIKE '%Model service access failed%' OR content ILIKE '%Upstream request failed%' OR content ILIKE '%Upstream access forbidden%' OR content ILIKE '%Upstream authentication failed%' OR content ILIKE '%Model connection interrupted%' OR content ILIKE '%Stream read interrupted%' OR content ILIKE '%Response interrupted%' OR content ILIKE '%An error occurred while processing your request%' OR content ~ 'status_code=(408|429|5[0-9][0-9])') THEN 'channel'
 WHEN type=5 AND (content ILIKE '%client_gone%' OR content ILIKE '%Client connection closed%' OR content ILIKE '%cancel%' OR content ILIKE '%Unknown parameter:%' OR content ILIKE '%Unsupported parameter:%' OR content ILIKE '%Missing required parameter:%' OR content ILIKE '%Invalid value:%' OR content ILIKE '%Input must be a list%' OR content ILIKE '%Invalid request parameters%' OR content ILIKE '%Tool result is missing call_id%' OR content ILIKE '%Adaptive thinking required%' OR content ILIKE '%exceeds the context window%' OR content ILIKE '%Invalid input image file%' OR content ILIKE '%客户端发来的请求格式有误%' OR content ILIKE '%rejected by the safety system%' OR content ILIKE '%危险指令片段%' OR content ILIKE '%Model safety restriction%' OR content ILIKE '%flagged for possible cybersecurity risk%' OR content ILIKE '%Please check the request parameters%' OR content ILIKE '%Invalid parameters.%' OR content ILIKE '%No tool call found for function call output%' OR content ILIKE '%unsupported image format%' OR content ILIKE '%Invalid `signature` in `thinking` block%' OR content ILIKE '%does not support reasoning effort%' OR content ILIKE '%does not support this model; version%' OR content ~ 'status_code=4[0-9][0-9]') THEN 'client'
 WHEN type=5 THEN 'unknown' ELSE NULL END error_class
 FROM logs WHERE channel_id IN (2,23,67,68,72,73,106,108) AND type IN (2,5)
 AND created_at>=extract(epoch FROM now())::bigint-7200 AND created_at<extract(epoch FROM now())::bigint
 AND coalesce(token_id,0) NOT IN (0,38,1305,1318)
), safe AS (
 SELECT id,created_at,type,channel_id,model_name,use_time,is_stream,ct,pt,rid,has_rid,tok,error_class,
 CASE WHEN (oj->>'frt_version')='2' AND (oj->>'frt') ~ '^[0-9]+(\\.[0-9]+)?$' THEN (oj->>'frt')::float/1000.0 END ttft,
 oj->'stream_status'->>'end_reason' end_reason,
 CASE WHEN type=2 AND ct=0 AND (oj->'stream_status'->>'status')='error' AND coalesce(oj->'stream_status'->>'end_reason','') NOT IN ('client_gone','client_cancel','cancelled','canceled') THEN
  CASE WHEN coalesce(oj->'stream_status'->>'end_error','') ~* '(currently busy|server is busy|service is busy|overloaded|timed out|concurrency limit exceeded|too many pending requests|rate limit exceeded|temporarily limited|temporarily unavailable|access failed|upstream request failed|upstream http/2 stream failed|upstream response stream|upstream stream interrupted|response interrupted|upstream authentication failed|upstream access forbidden|model connection interrupted|stream read interrupted|an error occurred while processing your request)' THEN 'channel'
  WHEN coalesce(oj->'stream_status'->>'end_error','') ~* '(client_gone|client connection closed|cancel|exceeds the context window|requires call_id|unknown parameter:|unsupported parameter:|invalid value:|invalid request parameters|flagged for possible cybersecurity risk|model safety restriction|please check the request parameters|invalid parameters\\.|no tool call found for function call output|unsupported image format|does not support reasoning effort)' THEN 'client'
  ELSE 'unknown' END
 ELSE NULL END stream_error_class,
 (oj->>'content_timing_measured') IN ('true','t') timing_measured,
 (oj->>'frt_version')='2' frt_v2,
 CASE WHEN (oj->>'content_chunks') ~ '^[0-9]+$' THEN (oj->>'content_chunks')::int END chunks,
 (EXISTS(SELECT 1 FROM jsonb_object_keys(oj) k WHERE k ~* '(tool|function_call|structured)')) toolish
 FROM raw
)
SELECT jsonb_build_object('cutoff',extract(epoch FROM now())::bigint,'checked_at',now(),
 'snapshot',("""+w.QUERY+"""),
 'schema',jsonb_build_object('weights',(SELECT jsonb_agg(jsonb_build_object('table',table_name,'type',udt_name)) FROM information_schema.columns WHERE table_schema='public' AND table_name IN ('channels','abilities') AND column_name='weight'),
 'constraints',(SELECT jsonb_agg(jsonb_build_object('table',conrelid::regclass::text,'definition',pg_get_constraintdef(oid))) FROM pg_constraint WHERE conrelid IN ('public.channels'::regclass,'public.abilities'::regclass)),
 'custom_triggers',(SELECT count(*) FROM pg_trigger WHERE tgrelid IN ('public.channels'::regclass,'public.abilities'::regclass) AND NOT tgisinternal),
 'log_columns',(SELECT jsonb_agg(column_name ORDER BY ordinal_position) FROM information_schema.columns WHERE table_schema='public' AND table_name='logs')),
 'rows',coalesce((SELECT jsonb_agg(to_jsonb(s) ORDER BY created_at,id) FROM safe s),'[]'::jsonb)); ROLLBACK;
"""
def percentile(v,q):
 if not v:return None
 v=sorted(v);at=(len(v)-1)*q;i=int(at);return v[i]+(v[min(i+1,len(v)-1)]-v[i])*(at-i)
def finite(v):return type(v) in (float,int) and math.isfinite(v)
def normalized(v):
 if not finite(v):raise ValueError('non-finite/missing normalization')
 return round(max(0.,min(1.,v)),3)
def mapped(v):return None if v is None else int(math.floor(normalized(v)*50+0.5))
def classify(r,attempts):
 if not r['has_rid']:return 'unknown'
 if r['type']==5:return {'channel':'channel_fault','client':'client'}.get(r['error_class'],'unknown')
 if r['ct']>0:return 'success' if attempts==1 else 'retry_not_original'
 if r.get('end_reason') in ('client_gone','client_cancel','cancelled','canceled'):return 'client'
 if r.get('stream_error_class') in ('channel','client'):return 'channel_fault' if r['stream_error_class']=='channel' else 'client'
 if r.get('toolish'):return 'unknown'
 if r.get('frt_v2') and r.get('timing_measured') and r.get('chunks')==0 and r['pt']>0 and r.get('end_reason') in ('eof','complete','stop',''):return 'explicit_empty'
 return 'unknown'
def dedup(rows):
 # Preserve each error-vs-consume type separately; never erase a failed channel via retry success.
 counts={};latest={}
 for r in rows:
  key=(r['channel_id'],r['rid']);counts[key]=counts.get(key,0)+1
  k=key+(r['type'],)
  if k not in latest or (r['created_at'],r['id'])>(latest[k]['created_at'],latest[k]['id']):latest[k]=r
 out=[]
 for r in latest.values():
  x=dict(r);x['class']=classify(x,counts[(x['channel_id'],x['rid'])]);out.append(x)
 return out

def metrics(rows,cutoff,ids):
 result={}
 for cid in ids:
  rr=[r for r in rows if r['channel_id']==cid];ok=[r for r in rr if r['class']=='success']
  # Table: telemetry on nonempty consume observations, independently from first-attempt quality.
  consume=[r for r in rr if r['type']==2 and r['ct']>0]
  tt=[r['ttft'] for r in consume if finite(r.get('ttft')) and r['ttft']>0]
  ee=[r['use_time'] for r in consume if finite(r.get('use_time')) and r['use_time']>=0]
  speed=[r['ct']/(r['use_time']+0.5) for r in consume if r['ct']>=50 and r['use_time']>=3 and r['is_stream'] is not False]
  sol=[r['ct']/(r['use_time']+0.5) for r in consume if r.get('model_name')=='gpt-6.2-sol' and r['ct']>=50 and r['use_time']>=3 and r['is_stream'] is not False]
  classes={k:sum(r['class']==k for r in rr) for k in ['success','channel_fault','client','explicit_empty','unknown','retry_not_original']}
  recent=[r for r in rr if r['created_at']>=cutoff-600]
  faults=classes['channel_fault']+classes['explicit_empty'];den=len(ok)+faults
  tokens={}
  for r in ok:tokens[r['tok']]=tokens.get(r['tok'],0)+1
  result[cid]={'n':len(rr),'error':sum(r['type']==5 for r in rr),'classes':classes,'success_n':len(ok),'ttft_n':len(tt),'ttft_p50':percentile(tt,.5),'ttft_p90':percentile(tt,.9),'e2e_n':len(ee),'e2e_p50':percentile(ee,.5),'e2e_p90':percentile(ee,.9),'tps_n':len(speed),'tps_mean':statistics.mean(speed) if speed else None,'sol62_tps_n':len(sol),'sol62_tps_mean':statistics.mean(sol) if sol else None,'faults':faults,'fault_den':den,'fault_rate':faults/den if den else None,'recent_faults':sum(r['class'] in ('channel_fault','explicit_empty') for r in recent),'tokens':len(tokens),'top_share':max(tokens.values())/sum(tokens.values()) if tokens else None}
 return result

def matched(rows,ids,min_n):
 # Exact-model/stream/output-band common support; descriptive, never causal first-pass evidence.
 cells={}
 for r in rows:
  if r['channel_id'] not in ids or r['class']!='success' or r['ct']<50 or r['use_time']<3:continue
  band=int(math.log2(max(1,r['ct']/50)));key=(r['model_name'],r['is_stream'],band)
  cells.setdefault(key,{}).setdefault(r['channel_id'],[]).append(r)
 ratios={cid:{'matched_e2e':[],'ttft':[],'e2e_tps':[]} for cid in ids};ns={cid:0 for cid in ids}
 for cell in cells.values():
  rich={cid:v for cid,v in cell.items() if len(v)>=min_n}
  if len(rich)<2:continue
  med={cid:statistics.median(r['use_time']*1000/r['ct'] for r in v) for cid,v in rich.items()}
  best=min(med.values())
  for cid,v in rich.items():
   if best>0:ratios[cid]['matched_e2e'].append(best/med[cid]);ns[cid]+=len(v)
  tts={cid:[r['ttft'] for r in v if finite(r.get('ttft')) and r['ttft']>0] for cid,v in rich.items()}
  tts={cid:v for cid,v in tts.items() if len(v)>=min_n}
  if len(tts)>=2:
   bt=min(statistics.median(v) for v in tts.values())
   for cid,v in tts.items():ratios[cid]['ttft'].append(bt/statistics.median(v))
  speeds={cid:statistics.mean(r['ct']/(r['use_time']+.5) for r in v) for cid,v in rich.items()}
  bs=max(speeds.values())
  if bs>0:
   for cid,v in speeds.items():ratios[cid]['e2e_tps'].append(v/bs)
 return {cid:{'quality':statistics.mean(ratios[cid]['matched_e2e']) if ratios[cid]['matched_e2e'] else None,'components':{k:statistics.mean(v) for k,v in ratios[cid].items() if v},'n':ns[cid],'cells':len(ratios[cid]['matched_e2e'])} for cid in ids}

def robust_stats(vals,min_scale=0.15):
 med=statistics.median(vals)
 mad=statistics.median(abs(x-med) for x in vals)
 iqr=(percentile(vals,0.75)-percentile(vals,0.25)) if len(vals)>=4 else 0.0
 return med,max(1.4826*mad,0.25*iqr,min_scale)

def gmm3_1d(xs,ws=None,max_iter=60,tol=1e-5,min_var=0.04):
 n=len(xs)
 if n<30:return None
 if ws is None:ws=[1.0]*n
 wsum=sum(ws)
 if wsum<=0:return None
 q15,q50,q85=percentile(xs,0.15),percentile(xs,0.50),percentile(xs,0.85)
 if q85-q15<1e-6:return None
 mu=[q15,q50,q85]
 mean_x=sum(w*x for w,x in zip(ws,xs))/wsum
 pool_var=sum(w*((x-mean_x)**2) for w,x in zip(ws,xs))/wsum
 var=[max(pool_var*0.25,min_var)]*3
 pi=[1.0/3.0]*3
 prev_ll=None;resp=[[0.0,0.0,0.0] for _ in range(n)];LOG2PI=math.log(2.0*math.pi)
 for _ in range(max_iter):
  ll=0.0
  for i,x in enumerate(xs):
   lws=[math.log(max(pi[k],1e-9))-0.5*(LOG2PI+math.log(var[k])+((x-mu[k])**2)/var[k]) for k in range(3)]
   m=max(lws);exps=[math.exp(lw-m) for lw in lws];s=sum(exps)
   ll+=ws[i]*(m+math.log(s));resp[i]=[e/s for e in exps]
  nk=[sum(ws[i]*resp[i][k] for i in range(n)) for k in range(3)]
  for k in range(3):
   if nk[k]<1e-6:continue
   pi[k]=max(nk[k]/wsum,1e-3)
   mu[k]=sum(ws[i]*resp[i][k]*xs[i] for i in range(n))/nk[k]
   var[k]=max(sum(ws[i]*resp[i][k]*((xs[i]-mu[k])**2) for i in range(n))/nk[k],min_var)
  sp=sum(pi);pi=[p/sp for p in pi]
  if prev_ll is not None and abs(ll-prev_ll)<tol*max(1.0,abs(ll)):break
  prev_ll=ll
 order=sorted(range(3),key=lambda k:mu[k])
 mu=[mu[k] for k in order];var=[var[k] for k in order];pi=[pi[k] for k in order]
 resp=[[r[order[0]],r[order[1]],r[order[2]]] for r in resp]
 def log_w(x,k):return math.log(max(pi[k],1e-9))-0.5*(LOG2PI+math.log(var[k])+((x-mu[k])**2)/var[k])
 def boundary(k0,k1):
  lo,hi=mu[k0],mu[k1]
  if hi-lo<1e-6:return round((lo+hi)/2.0,4)
  for _ in range(32):
   mid=(lo+hi)/2.0
   if log_w(mid,k1)-log_w(mid,k0)>=0:hi=mid
   else:lo=mid
  return round((lo+hi)/2.0,4)
 return {'mu':[round(m,4) for m in mu],'var':[round(v,4) for v in var],'pi':[round(p,4) for p in pi],'boundaries':[boundary(0,1),boundary(1,2)],'resp':resp}

def dynamic_tiers(rows,ids,policy):
 cfg=policy.get('dynamic_tiers',{})
 empty_ch=lambda:{cid:{'n':0,'high':None,'mid':None,'low':None,'tier_score':None,'tier_ratio':None,'excess_low':0.0,'z_low':0.0,'suppression_mult':1.0} for cid in ids}
 if not cfg.get('enabled',False):
  return {'status':'disabled','pool_n':0,'pool_summary':{'status':'disabled','pool_n':0},'channels':empty_ch()}
 min_pool=int(cfg.get('min_pool_n',30));min_ch=int(cfg.get('min_channel_n',20));min_st=int(cfg.get('min_stratum_n',10))
 min_sc=float(cfg.get('min_log_scale',0.15));w_t=float(cfg.get('ttft_weight',0.55));w_e=float(cfg.get('e2e_weight',0.45))
 clip_lo,clip_hi=cfg.get('score_clip',[-4.0,6.0])
 ok=[r for r in rows if r['channel_id'] in ids and r['class']=='success' and finite(r.get('use_time')) and r['use_time']>=0]
 if len(ok)<min_pool:
  return {'status':'abstain_small_pool','pool_n':len(ok),'pool_summary':{'status':'abstain_small_pool','pool_n':len(ok)},'channels':empty_ch()}
 by_mc,by_c,all_e={},{},[];by_mt,all_t={},[];ch_counts={}
 for r in ok:
  ch_counts[r['channel_id']]=ch_counts.get(r['channel_id'],0)+1
  xe=math.log1p(max(0.0,float(r['use_time'])))
  cb=int(math.log2(max(1.0,r['ct']/50.0))) if r['ct']>=50 else 0
  by_mc.setdefault((r['model_name'],cb),[]).append(xe);by_c.setdefault(cb,[]).append(xe);all_e.append(xe)
  if finite(r.get('ttft')) and r['ttft']>0:
   xt=math.log1p(float(r['ttft']));by_mt.setdefault(r['model_name'],[]).append(xt);all_t.append(xt)
 mc_stats={k:robust_stats(v,min_sc) for k,v in by_mc.items() if len(v)>=min_st}
 c_stats={k:robust_stats(v,min_sc) for k,v in by_c.items() if len(v)>=min_st}
 e_pool=robust_stats(all_e,min_sc)
 mt_stats={k:robust_stats(v,min_sc) for k,v in by_mt.items() if len(v)>=min_st}
 t_pool=robust_stats(all_t,min_sc) if len(all_t)>=min_st else None
 scores,ws=[],[]
 balanced=bool(cfg.get('channel_balanced_fit',True))
 avg_n=len(ok)/max(1,len(ch_counts))
 for r in ok:
  xe=math.log1p(max(0.0,float(r['use_time'])))
  cb=int(math.log2(max(1.0,r['ct']/50.0))) if r['ct']>=50 else 0
  med_e,sc_e=mc_stats.get((r['model_name'],cb)) or c_stats.get(cb) or e_pool
  ze=(xe-med_e)/sc_e
  if finite(r.get('ttft')) and r['ttft']>0 and t_pool is not None:
   xt=math.log1p(float(r['ttft']))
   med_t,sc_t=mt_stats.get(r['model_name']) or t_pool
   zt=(xt-med_t)/sc_t
   s=(w_t*zt+w_e*ze)/(w_t+w_e)
  else:
   s=ze
  scores.append(max(clip_lo,min(clip_hi,s)))
  ws.append(avg_n/ch_counts[r['channel_id']] if (balanced and ch_counts[r['channel_id']]>=min_ch) else 1.0)
 fit=gmm3_1d(scores,ws=ws,max_iter=int(cfg.get('gmm_max_iter',60)),tol=float(cfg.get('gmm_tol',1e-5)),min_var=float(cfg.get('gmm_min_var',0.04)))
 if not fit:
  return {'status':'abstain_degenerate','pool_n':len(ok),'pool_summary':{'status':'abstain_degenerate','pool_n':len(ok)},'channels':empty_ch()}
 resp=fit['resp'];ch={}
 for cid in ids:
  idxs=[i for i,r in enumerate(ok) if r['channel_id']==cid];n_c=len(idxs)
  if n_c==0:
   ch[cid]={'n':0,'high':None,'mid':None,'low':None,'tier_score':None,'tier_ratio':None,'excess_low':0.0,'z_low':0.0,'suppression_mult':1.0}
   continue
  ph=sum(resp[i][0] for i in idxs)/n_c;pm=sum(resp[i][1] for i in idxs)/n_c;pl=sum(resp[i][2] for i in idxs)/n_c
  ch[cid]={'n':n_c,'high':round(ph,4),'mid':round(pm,4),'low':round(pl,4),'tier_score':round(ph+0.5*pm,4),'tier_ratio':None,'excess_low':0.0,'z_low':0.0,'suppression_mult':1.0}
 eligible=[cid for cid in ids if ch[cid]['n']>=min_ch]
 ref_low=None;best_low=None
 if len(eligible)>=2:
  lows=sorted(ch[cid]['low'] for cid in eligible)
  ref_low=statistics.median(lows);best_low=lows[0]
  best_score=max(ch[cid]['tier_score'] for cid in eligible)
  sup_k=float(cfg.get('suppression_k',5.0));sup_min=float(cfg.get('suppression_min_mult',0.2))
  z_center=float(cfg.get('suppression_z_center',2.0));z_slope=float(cfg.get('suppression_z_slope',1.5))
  for cid in eligible:
   pl=ch[cid]['low'];n_c=ch[cid]['n']
   excess=max(0.0,pl-ref_low);gap_best=max(0.0,pl-best_low)
   se=math.sqrt(max(ref_low*(1.0-ref_low),0.02)/n_c)
   z_low=excess/se if se>0 else 0.0
   sig=1.0/(1.0+math.exp(-z_slope*(z_low-z_center))) if excess>0 else 0.0
   rel_excess=excess/max(1.0-ref_low,0.25);rel_gap=gap_best/max(1.0-best_low,0.25)
   mult=max(sup_min,math.exp(-sup_k*sig*(0.6*rel_excess+0.4*rel_gap)))
   ch[cid]['excess_low']=round(excess,4);ch[cid]['z_low']=round(z_low,2)
   ch[cid]['tier_ratio']=round(ch[cid]['tier_score']/best_score,4) if best_score>0 else None
   ch[cid]['suppression_mult']=round(mult,4)
 tier_ttft=[[],[],[]];tier_e2e=[[],[],[]]
 for i,r in enumerate(ok):
  t=max(range(3),key=lambda k:resp[i][k])
  tier_e2e[t].append(r['use_time'])
  if finite(r.get('ttft')) and r['ttft']>0:tier_ttft[t].append(r['ttft'])
 pool_summary={
  'status':'active','pool_n':len(ok),'ttft_n':len(all_t),'gmm_mu':fit['mu'],'gmm_pi':fit['pi'],
  'score_boundaries':fit['boundaries'],'ref_low':round(ref_low,4) if ref_low is not None else None,
  'best_low':round(best_low,4) if best_low is not None else None,
  'tier_ttft_median_s':[round(statistics.median(v),2) if v else None for v in tier_ttft],
  'tier_e2e_median_s':[round(statistics.median(v),2) if v else None for v in tier_e2e],
 }
 return {'status':'active','pool_n':len(ok),'pool_summary':pool_summary,'channels':ch}

def independent(ms,rows,current,policy,cutoff):
 target=dict(current);review={}
 for profile,ids in policy['profiles'].items():
  mm=matched(rows,ids,policy['min_common_stratum_n'])
  dt_res=dynamic_tiers(rows,ids,policy)
  for cid in ids:
   m=ms[cid];components=dict(mm[cid]['components']);tc=dt_res['channels'][cid];reasons=[];old=current[cid]
   if tc.get('tier_ratio') is not None and 'tier_quality' in policy['components']:
    components['tier_quality']=tc['tier_ratio']
   q=None;raw=None;final=old;q0_raw=None;q0_sup=None
   # GPT: Groove 2026-12-19 06:10 CST (pt117u) requires every enabled GPT channel with valid
   # window traffic to participate. Token-diversity/concentration (tokens>=3, top_share<=0.5) is
   # recorded as observation only for GPT and no longer holds it. CC keeps the diversity gate.
   # Small-sample protection (min_real_success, matched n>=20, >=2 components), +/-step,
   # 0-50 integer mapping, fault cap30, rescue/retry and operator soft caps all remain.
   concentrated=not (m['tokens']>=3 and m['top_share'] is not None and m['top_share']<=0.5)
   diversity_ok=(profile=='GPT') or not concentrated
   if m['success_n']>=policy['min_real_success'] and diversity_ok and len(components)>=2 and mm[cid]['n']>=20:
    weights=policy['components'];q0_raw=sum(weights[k]*v for k,v in components.items())/sum(weights[k] for k in components)
    mult=tc['suppression_mult'];q0_sup=q0_raw*mult
    conf=m['success_n']/(m['success_n']+policy['confidence_k'])
    # Fixed shrinkage toward previous normalized weight; no within-round min/max stretching.
    q=normalized(conf*q0_sup+(1-conf)*old/50);raw=mapped(q)
    step=policy['max_performance_step'];final=max(old-step,min(old+step,raw));reasons.append('observational descriptive evidence, not causal algorithm score')
    if mult<0.99:
     reasons.append(f"dynamic low-tier suppression x{mult:.3f} (low={tc['low']*100:.1f}%, excess={tc['excess_low']*100:.1f}%, z={tc['z_low']:.2f})")
    if profile=='GPT' and concentrated:reasons.append('token concentration observed (observational only; does not hold GPT per 2026-12-19 pt117u)')
   else:reasons.append('sparse/confounded/missing matched data: hold')
   f=policy['fault'];severe=m['recent_faults']>=f['recent_min_count'] or (m['fault_den']>=f['severe_min_n'] and m['faults']>=f['severe_min_count'] and m['fault_rate']>=f['severe_rate'])
   if severe:final=min(final,30);reasons.append('channel-fault protection cap30')
   # Rescue/retry evidence may only block an increase. Unknown alone must not
   # (all GPT/CC; no channel-specific lock). Confirmed channel_fault and
   # explicit_empty still use the risk cap above. Authorized 2026-11-26 pt80u.
   if m['classes']['retry_not_original']:
    final=min(final,old);reasons.append('rescue/retry evidence blocks increases')
   # [KRL]-GPT-0.13 uses the same independent layer as other GPT channels
   # (map floor(50*q+.5), max ±6, rescue/retry may block increases, fault cap30).
   # The special pair/baseline rise lock was revoked 2026-11-26 (pt79u).
   # Unknown-alone increase block was revoked 2026-11-26 (pt80u).
   target[cid]=final
   review[cid]={
    'profile':profile,'independent_normalized_reference':q,'independent_mapping':raw,'components':components,'matched':mm[cid],
    'tier_shares':{'n':tc['n'],'high':tc['high'],'mid':tc['mid'],'low':tc['low'],'tier_score':tc['tier_score'],'tier_ratio':tc['tier_ratio']},
    'low_tier_suppression':{'excess_low':tc['excess_low'],'z_low':tc['z_low'],'suppression_mult':tc['suppression_mult'],'q0_before_suppression':round(q0_raw,4) if q0_raw is not None else None,'q0_after_suppression':round(q0_sup,4) if q0_sup is not None else None},
    'pool_tier_boundaries':dt_res['pool_summary'],
    'final_target':final,'reasons':reasons,
   }
 return target,review

def krl_windows(rows,cutoff,source,prior=None):
 windows=copy.deepcopy(prior['krl_consumed_windows'] if prior else source['consumed_windows'])
 last=prior['krl_last_window_end'] if prior else source['last_consumed_window_end']
 start=int(dt.datetime.fromisoformat(last).timestamp());gap=None
 if start<cutoff-7200:
  gap={'from':last,'to':dt.datetime.fromtimestamp(cutoff-7200,ZONE).isoformat(),'reason':'missed telemetry interval, not healthy and not fabricated'}
  start+=max(0,math.ceil((cutoff-7200-start)/1800))*1800
 while start+1800<=cutoff:
  end=start+1800; rr=[r for r in rows if r['channel_id']==26 and start<=r['created_at']<end];m=metrics(rr,end,[26])[26]
  windows.append({'start':dt.datetime.fromtimestamp(start,ZONE).isoformat(),'end':dt.datetime.fromtimestamp(end,ZONE).isoformat(),'healthy':False,'success':m['success_n'],'channel_fault':m['classes']['channel_fault'],'explicit_empty':m['classes']['explicit_empty'],'unknown':m['classes']['unknown'],'ttft_n':m['ttft_n'],'ttft_p50_s':m['ttft_p50'],'ttft_p90_s':m['ttft_p90'],'tokens':m['tokens'],'max_token_share':m['top_share'],'pairs':None,'degradation_baseline':None,'observational_notes':['verified comparable pairs still unavailable','fault-period TTFT baseline still unidentifiable; not used to hold weight'],'source':'rb8 unified90m; window ledger observational only, does not gate weight after 2026-11-26 pt79u'})
  start=end;last=dt.datetime.fromtimestamp(end,ZONE).isoformat()
 return {'consumed_windows':windows,'last_consumed_window_end':last,'gap':gap,'healthy_streak':0,'special_rise_lock':False,'rise_allowed':True,'weight_policy':'same_independent_layer_as_other_gpt','policy_amendment_applied':'2026-11-26T20:14:00+08:00 pt80u: unknown alone no longer blocks increases; rescue/retry may only block increases; ±6 and fault cap30 remain; pt79u pair/baseline lock stays revoked'}

def apply_caps(target,configs,cutoff):
 for cfg in configs:
  for k,cap in cfg.get('soft_caps',{}).items():
   if not k.isdigit() or int(k) not in target or not isinstance(cap,dict) or cap.get('enabled',True) is False:continue
   if cap.get('until') and dt.datetime.fromisoformat(cap['until']).timestamp()<=cutoff:continue
   v=cap['cap']
   if type(v) is not int or not 0<=v<=50:raise ValueError('invalid operator cap')
   target[int(k)]=min(target[int(k)],v)
 return target

def build_tx(before,target):
 rounds=[]
 for ids in [[2,23,73,108],[67,68,72,106]]:
  old={str(c['id']):c['weight'] for c in before['channels'] if c['id'] in ids}
  rounds.append({'old':old,'dry_run':True,'applied':False,'system_target':{str(i):target[i] for i in ids}})
 w.validate(before,rounds)
 after=copy.deepcopy(before)
 for c in after['channels']:c['weight']=target[c['id']]
 for a in after['abilities']:a['weight']=target[a['channel_id']]
 for aa,bb in [(before['channels'],after['channels']),(before['abilities'],after['abilities'])]:
  for a,b in zip(aa,bb):assert {k:v for k,v in a.items() if k!='weight'}=={k:v for k,v in b.items() if k!='weight'}
 sql=w.sql(before,after);rollback=w.sql(after,before)
 for line in sql.splitlines():
  if line.startswith('UPDATE '):assert line.startswith('UPDATE channels SET weight=') or line.startswith('UPDATE abilities SET weight=')
 return after,sql,rollback

def table(before,after,ms,profiles,review=None):
 old={c['id']:c for c in before['channels']};new={c['id']:c['weight'] for c in after['channels']};lines=[]
 def val(v):return '缺测' if v is None else f'{v:.2f}'
 def pct_s(v):return '缺测' if v is None else f'{v*100:.1f}%'
 for name,ids in profiles.items():
  lines += ['## '+name,'|编号及实际渠道名|旧→新权重|首字p50/p90(s)与n|端到端耗时p50/p90(s)|平均端到端token/s与n|错误/总请求(率)|','|---|---|---|---|---|---|']
  for cid in ids:
   m=ms[cid];rate=100*m['error']/m['n'] if m['n'] else None
   sol_txt=f"gpt-6.2-sol {val(m.get('sol62_tps_mean'))}; n={m.get('sol62_tps_n',0)}"
   lines.append(f"|#{cid} {old[cid]['name']}|{old[cid]['weight']}→{new[cid]}|{val(m['ttft_p50'])}/{val(m['ttft_p90'])}; n={m['ttft_n']}|{val(m['e2e_p50'])}/{val(m['e2e_p90'])}|{val(m['tps_mean'])}; n={m['tps_n']}；{sol_txt}|{m['error']}/{m['n']} ({val(rate)}%)|"+(' 小样本' if m['n']<30 else ''))
 if review:
  lines += ['','### 动态号池质量分层（3分量 GMM-EM 软占比，无写死阈值）']
  for name,ids in profiles.items():
   ps=review[ids[0]].get('pool_tier_boundaries',{}) if ids and ids[0] in review else {}
   if ps.get('status')=='active':
    tt_m='/'.join(val(x) for x in ps.get('tier_ttft_median_s',[]))
    ee_m='/'.join(val(x) for x in ps.get('tier_e2e_median_s',[]))
    lines.append(f"- **{name} 池**（n={ps['pool_n']}，低质量基准中位 {pct_s(ps.get('ref_low'))}，当窗高/中/低中位参考：TTFT {tt_m}s，E2E {ee_m}s）：")
    for cid in ids:
     rv=review.get(cid,{});ts=rv.get('tier_shares',{});ls=rv.get('low_tier_suppression',{})
     if ts.get('n',0)>0:
      sup_txt=f"，超额低质量 +{ls['excess_low']*100:.1f}% (z={ls['z_low']:.2f})，压制×{ls['suppression_mult']:.3f}" if ls.get('suppression_mult',1.0)<0.99 else "，无低质量压制"
      lines.append(f"  - #{cid} {old[cid]['name']}（n={ts['n']}）：高 {pct_s(ts['high'])} / 中 {pct_s(ts['mid'])} / 低 {pct_s(ts['low'])}{sup_txt}")
     else:
      lines.append(f"  - #{cid} {old[cid]['name']}（n=0）：缺测")
   else:
    lines.append(f"- **{name} 池**：{ps.get('status','unavailable')}（n={ps.get('pool_n',0)}，跳过动态分层压制）")
 return '\n'.join(lines)+'\n'

def verify_install():
 manifest=json.loads((ROOT/'manifest.json').read_text())
 for name,h in manifest['sha256'].items():assert digest(name)==h,'installed artifact drift: '+name
 assert manifest['main_sha']=='88e0646ff79d8b99e27164c6ae6267aa505a234b'
 return manifest

def review_schedule(ordinal):
 # Standing user schedule: after baseline48, batches49-58,59-68,69-78,79-88...
 baseline=48;interval=10
 return {'ten_round_review_due':ordinal>baseline and (ordinal-baseline)%interval==0,
         'next_review_at':baseline+((max(ordinal,baseline)-baseline)//interval+1)*interval}

def record_ledger(folder,result):
 # Same unique ledger, preserve all existing rounds and reviews, ordinal80 follows79.
 path=HOME/'learning/state.json';lock=open(path.with_name('state.lock'),'a');fcntl.flock(lock,fcntl.LOCK_EX)
 s=json.loads(path.read_text());key=str(folder)
 if key not in s['rounds']:
  ordinal=len(s['rounds'])+1
  s['rounds'][key]={'run_id':folder.name,'started':result['started'],'outcome':'verified_write' if result['applied'] else 'verified_noop','applied':result['applied'],'evidence':[str(folder/'result.json')],'ordinal':ordinal,'registered_at':now(),'improvement':{'commit':result['main_sha'],'note':'RB8 first-pass-v1 reference + independent observational review; no fabricated first-attempt evidence'}}
 atomic(path,s)
 return {'ordinal':s['rounds'][key]['ordinal'],**review_schedule(s['rounds'][key]['ordinal'])}

def main():
 os.umask(0o077);ap=argparse.ArgumentParser();ap.add_argument('--apply',action='store_true');ap.add_argument('--preflight',action='store_true');a=ap.parse_args()
 assert a.apply!=a.preflight,'choose apply or preflight'
 manifest=verify_install();policy=json.loads((ROOT/'policy.json').read_text())
 lock=open(HOME/'round.lock','a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 assert not (HOME/'UNCERTAIN.json').exists(),'unresolved write; stop'
 if a.apply:
  checks=json.loads((ROOT/'acceptance.json').read_text());assert checks['passed'] and checks['manifest_sha256']==digest(ROOT/'manifest.json'),'tests required after any change'
 folder=HOME/'runs'/('rb8-'+dt.datetime.now(ZONE).strftime('%Y%m%d-%H%M%S%z'));folder.mkdir(mode=0o700)
 started=now();save(folder/'status.json',{'mode':'run' if a.apply else 'check-only','state':'started','started':started,'authorized_by':['pt70u']})
 cfgbytes=[p.read_bytes() for p in CONFIGS];cfghash=[hashlib.sha256(b).hexdigest() for b in cfgbytes];cfg=[json.loads(b) for b in cfgbytes]
 state_before=KRL.read_bytes();ks=json.loads(state_before);save(folder/'krl-state-before.json',ks)
 sql=export_sql();save(folder/'export.sql',sql)
 try:data=json.loads(db(sql,folder,'export'))
 except (RuntimeError,ValueError,OSError) as e:
  record_export_failure(folder,'run' if a.apply else 'check-only',started,e);raise
 save(folder/'export.json',data)
 before=w.canon(data['snapshot']);schema=data['schema']
 controller=ROOT/'STATE.json';prior=json.loads(controller.read_text()) if controller.exists() else None
 try:check_prewrite_guards(before,schema,prior,cfghash)
 except PrewriteGuardError as e:
  record_prewrite_guard_failure(folder,'run' if a.apply else 'check-only',started,e);raise
 current={c['id']:c['weight'] for c in before['channels']}
 # Old KRL STATE last_verified_weight is frozen historical (that file is no longer written).
 # Manual drift for all scoped channels is caught by check_prewrite_guards against STATE.json.
 allrows=dedup(data['rows']);rows=[r for r in allrows if r['created_at']>=data['cutoff']-3600];ms=metrics(rows,data['cutoff'],policy['ids'])
 krl_eval=krl_windows(allrows,data['cutoff'],ks,json.loads(controller.read_text()) if controller.exists() else None);save(folder/'krl-window-review.json',krl_eval)
 # The live legacy schema cannot identify random first attempt, arrival maturity, protocol usability or complete route pool.
 # Do NOT label observational records random or generate fictitious SLO strata. Invoke real second algorithm with zero eligible events.
 v2in={'Cutoff':data['cutoff'],'WindowSeconds':3600,'MinUsers':3,'WeightScale':50,'EquivalenceGap':0.05,'Current':current,'Caps':{cid:50 for cid in current},'Fixed':[],'Strata':[],'Events':[]}
 save(folder/'firstpass-input.json',v2in)
 rr=subprocess.run([str(ROOT/'awfirstpass')],input=json.dumps(v2in),capture_output=True,text=True,timeout=30);save(folder/'firstpass.stderr.txt',rr.stderr);assert rr.returncode==0
 alg=json.loads(rr.stdout);save(folder/'firstpass-result.json',alg)
 target,review=independent(ms,rows,current,policy,data['cutoff']);target=apply_caps(target,cfg,data['cutoff'])
 for cid in target:
  row=alg['Channels'][str(cid)];review[cid].update(algorithm_normalized=row['target_strength'],algorithm_mapping=mapped(row['target_strength']),algorithm_status=row['Status'],final_after_caps=target[cid])
 after,applysql,rollback=build_tx(before,target)
 save(folder/'metrics.json',ms);save(folder/'assessment.json',review);save(folder/'expected-after.json',after);save(folder/'before.json',before);save(folder/'apply.sql',applysql);save(folder/'rollback.sql',rollback)
 save(folder/'algorithm-gap.json',{'observed_rows':len(data['rows']),'eligible_verified_random_first_attempts':None,'missing':['first-attempt chain','random-vs-affinity/retry provenance','available timestamp','protocol usability','complete candidate pool/order','approved fixed demand/SLO strata'],'decision':'honest abstain; independent descriptive evidence only','causal_normalized_score':None,'krl_pair_count':None,'krl_degradation_baseline':None,'krl_pair_or_baseline_blocks_rise':False,'krl_weight_policy':'same_independent_layer_as_other_gpt'})
 try:
  for p,h in zip(CONFIGS,cfghash):
   if digest(p)!=h:raise PrewriteGuardError('config_drift_before_write','config drift before write')
  if KRL.read_bytes()!=state_before:raise PrewriteGuardError('concurrent_krl_state_change','concurrent KRL state change; stop')
  if verify_install()!=manifest:raise PrewriteGuardError('installed_artifact_drift','installed artifact drift before write')
  if (dt.datetime.now().timestamp()-data['cutoff'])>180:raise PrewriteGuardError('stale_preimage','stale preimage')
 except PrewriteGuardError as e:
  record_prewrite_guard_failure(folder,'run' if a.apply else 'check-only',started,e);raise
 changed=sum(c['weight']!=target[c['id']] for c in before['channels']);achanged=sum(b['weight']!=target[b['channel_id']] for b in before['abilities'])
 applied=False
 if a.apply and (changed or achanged):
  save(HOME/'UNCERTAIN.json',{'run':str(folder),'state':'rb8-write-intent','authorized_by':['pt70u']})
  save(folder/'apply-output.txt',db(applysql,folder,'apply'));applied=True
 actual=w.canon(json.loads(db(READ,folder,'independent-readback')));save(folder/'readback.json',actual)
 expected=after if a.apply else before
 if actual!=expected:
  if not (HOME/'UNCERTAIN.json').exists():save(HOME/'UNCERTAIN.json',{'run':str(folder),'state':'readback-mismatch'})
  raise RuntimeError('readback mismatch; no automatic retry or rollback')
 report=table(before,actual,ms,policy['profiles'],review);save(folder/'tables.md',report)
 result={'state':'verified','mode':'run' if a.apply else 'check-only','applied':applied,'started':started,'finished':now(),'authorized_by':['pt70u'],'main_sha':policy['main_sha'],'manifest_sha256':digest(ROOT/'manifest.json'),'window_start':dt.datetime.fromtimestamp(data['cutoff']-3600,ZONE).isoformat(),'window_end':dt.datetime.fromtimestamp(data['cutoff'],ZONE).isoformat(),'algorithm_window':'same last1h, eligible events unavailable; all abstain','krl_source_window_count':len(ks['consumed_windows']),'krl_total_window_count':len(krl_eval['consumed_windows']),'targets':target if a.apply else current,'channel_changes':changed if a.apply else 0,'ability_changes':achanged if a.apply else 0,'only_weight_changed':True,'cache_effect_verified':False,'krl_held':(target[26]==current[26]) if (26 in target and 26 in current) else None,'krl_weight_policy':'same_independent_layer_as_other_gpt','run_dir':str(folder)}
 save(folder/'result.json',result)
 if a.apply:
  atomic(controller,{'snapshot':actual,'config_sha256':cfghash,'last_verified_at':result['finished'],'last_run':str(folder),'krl_source_state_sha256':hashlib.sha256(state_before).hexdigest(),'krl_recovery_policy':'special rise lock revoked 2026-11-26 pt79u; unknown-alone increase block revoked 2026-11-26 pt80u; same independent layer as other GPT; windows observational only; rescue/retry may only block increases; max step 6; fault cap30 remains','krl_consumed_windows':krl_eval['consumed_windows'],'krl_last_window_end':krl_eval['last_consumed_window_end'],'main_sha':policy['main_sha']})
  ledger=record_ledger(folder,result);save(folder/'ledger.json',ledger)
  if applied:
   assert json.loads((HOME/'UNCERTAIN.json').read_text())['run']==str(folder);(HOME/'UNCERTAIN.json').unlink()
 print(json.dumps(result,ensure_ascii=False));print(report)
if __name__=='__main__':main()
