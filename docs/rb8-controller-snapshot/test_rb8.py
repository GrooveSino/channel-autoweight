import copy,json,math,unittest
from pathlib import Path
import rb8
class RB8Tests(unittest.TestCase):
 def setUp(self):self.p=json.loads((rb8.ROOT/'policy.json').read_text())
 def test_original_48_based_review_boundaries(self):
  for n,due,nxt in [(48,False,58),(49,False,58),(58,True,68),(68,True,78),(78,True,88),(79,False,88),(80,False,88),(87,False,88),(88,True,98),(98,True,108)]:
   self.assertEqual(rb8.review_schedule(n),{'ten_round_review_due':due,'next_review_at':nxt})
 def test_normalization(self):
  for v in [float('nan'),float('inf'),-float('inf'),None]:
   with self.assertRaises(ValueError):rb8.normalized(v)
  self.assertEqual(rb8.mapped(0),0);self.assertEqual(rb8.mapped(1),50);self.assertEqual(rb8.mapped(.347),17);self.assertIsNone(rb8.mapped(None))
  self.assertLess(rb8.normalized(.4),rb8.normalized(.9))
 def row(self,cid,i,lat):
  return {'id':cid*10000+i,'created_at':10000-i,'type':2,'channel_id':cid,'rid':str(cid)+'-'+str(i),'has_rid':True,'tok':str(i%5),'ct':500,'pt':100,'model_name':'same','is_stream':True,'use_time':lat,'ttft':lat/4,'class':'success','error_class':None}
 def test_disparity_and_missing(self):
  rows=[self.row(c,i,lat) for c,lat in [(2,8),(23,32),(73,8),(101,8),(67,8),(68,16),(72,24),(106,24)] for i in range(80)]
  current={cid:40 for cid in self.p['ids']};current[2]=30
  ms=rb8.metrics(rows,10001,self.p['ids']);target,r=rb8.independent(ms,rows,current,self.p,10001)
  self.assertGreater(target[2],target[23])
  # Same independent layer for all GPT; good evidence may raise 30, but never skip the ±6 cap to 50.
  self.assertGreater(target[2],30);self.assertLessEqual(target[2],36);self.assertNotEqual(target[2],50)
  self.assertGreater(r[2]['independent_normalized_reference'],r[23]['independent_normalized_reference'])
  self.assertFalse(any('keep30' in x or 'strict recovery' in x for x in r[2]['reasons']))
  empty=rb8.metrics([],10001,self.p['ids']);t,r=rb8.independent(empty,[],current,self.p,10001);self.assertEqual(t,current);self.assertIsNone(r[2]['independent_normalized_reference'])
 def test_fault_recovery_and_caps(self):
  current={cid:44 for cid in self.p['ids']};current[2]=32
  rows=[]
  for i in range(3):
   r=self.row(2,i,10);r.update(type=5,ct=0,error_class='channel',**{'class':'channel_fault'});rows.append(r)
  m=rb8.metrics(rows,10001,self.p['ids']);t,_=rb8.independent(m,rows,current,self.p,10001);self.assertEqual(t[2],30)
  t=rb8.apply_caps(t,[{'soft_caps':{'2':{'cap':20,'enabled':True}}}],10001);self.assertEqual(t[2],20)
 def test_no_rescue_no_fake_empty(self):
  r=self.row(2,1,10);r['ct']=0;r['pt']=0
  self.assertEqual(rb8.classify(r,1),'unknown')
  r['ct']=50;self.assertEqual(rb8.classify(r,2),'retry_not_original')
  r.update(ct=0,pt=100,frt_v2=True,timing_measured=True,chunks=0,end_reason='eof',toolish=False);self.assertEqual(rb8.classify(r,1),'explicit_empty')
  r['frt_v2']=False;self.assertEqual(rb8.classify(r,1),'unknown')
  r['frt_v2']=True;r['toolish']=True;self.assertEqual(rb8.classify(r,1),'unknown')
 def test_krl_nonoverlap(self):
  source={'consumed_windows':[],'last_consumed_window_end':'1970-01-01T08:00:00+08:00'}
  v=rb8.krl_windows([],3600,source);self.assertEqual(len(v['consumed_windows']),2)
  # Window ledger remains; pair/baseline stay null as observation and no longer lock weight.
  self.assertTrue(v['rise_allowed']);self.assertFalse(v['special_rise_lock'])
  self.assertEqual(v['weight_policy'],'same_independent_layer_as_other_gpt')
  prior={'krl_consumed_windows':v['consumed_windows'],'krl_last_window_end':v['last_consumed_window_end']}
  v2=rb8.krl_windows([],5400,source,prior);self.assertEqual(len(v2['consumed_windows']),3);self.assertIsNone(v2['consumed_windows'][-1]['pairs']);self.assertIsNone(v2['consumed_windows'][-1]['degradation_baseline'])
 def test_unknown_alone_does_not_block_increase_and_step_cap(self):
  rows=[self.row(c,i,lat) for c,lat in [(2,8),(23,32),(73,8),(101,8),(67,8),(68,16),(72,24),(106,24)] for i in range(80)]
  current={cid:40 for cid in self.p['ids']};current[2]=30
  # Locked 108-round scenario retargeted to in-scope GPT #2: unknown>0, channel_fault=0, mapping>current -> ±6 up, not hold 30, not jump to mapping/50.
  unknown=self.row(2,999,8);unknown.update(type=5,ct=0,error_class='unknown',**{'class':'unknown'});rows_u=rows+[unknown]
  ms=rb8.metrics(rows_u,10001,self.p['ids']);t,r=rb8.independent(ms,rows_u,current,self.p,10001)
  self.assertGreater(ms[2]['classes']['unknown'],0)
  self.assertEqual(ms[2]['classes']['channel_fault'],0)
  self.assertIsNotNone(r[2]['independent_mapping'])
  self.assertGreater(r[2]['independent_mapping'],30)
  self.assertEqual(t[2],min(30+self.p['max_performance_step'],r[2]['independent_mapping']))
  self.assertGreater(t[2],30);self.assertLessEqual(t[2],36);self.assertNotEqual(t[2],42);self.assertNotEqual(t[2],50)
  self.assertFalse(any('unknown' in x and 'blocks increases' in x for x in r[2]['reasons']))
  # Same rule on another GPT channel: unknown alone does not hold the old weight.
  unknown2=self.row(73,999,8);unknown2.update(type=5,ct=0,error_class='unknown',**{'class':'unknown'})
  current2=dict(current);current2[73]=30
  ms2=rb8.metrics(rows+[unknown2],10001,self.p['ids']);t2,r2=rb8.independent(ms2,rows+[unknown2],current2,self.p,10001)
  self.assertGreater(ms2[73]['classes']['unknown'],0);self.assertEqual(ms2[73]['classes']['channel_fault'],0)
  self.assertGreater(t2[73],30);self.assertLessEqual(t2[73],36)
  # Rescue/retry evidence may still only block an increase, not force a decrease.
  retry=self.row(2,998,8);retry.update(**{'class':'retry_not_original'})
  ms_r=rb8.metrics(rows+[retry],10001,self.p['ids']);t_r,r_r=rb8.independent(ms_r,rows+[retry],current,self.p,10001)
  self.assertEqual(t_r[2],30)
  self.assertTrue(any('rescue/retry evidence blocks increases' in x for x in r_r[2]['reasons']))
  # From 44, a strong mapping still cannot jump to 50 in one round.
  current[2]=44
  ms=rb8.metrics(rows,10001,self.p['ids']);t3,r3=rb8.independent(ms,rows,current,self.p,10001)
  self.assertLessEqual(t3[2],50);self.assertLessEqual(t3[2]-44,6)
  if r3[2]['independent_mapping'] is not None and r3[2]['independent_mapping']>=50:
   self.assertEqual(t3[2],50)
 def test_fault_cap30_still_applies_with_unknown(self):
  # Risk cap must still press to at most 30 when confirmed channel faults meet the threshold.
  current={cid:44 for cid in self.p['ids']};current[2]=32
  rows=[self.row(c,i,lat) for c,lat in [(2,8),(23,32),(73,8),(101,8),(67,8),(68,16),(72,24),(106,24)] for i in range(80)]
  faults=[]
  for i in range(3):
   r=self.row(2,80+i,10);r.update(type=5,ct=0,error_class='channel',created_at=10001-10-i,**{'class':'channel_fault'});faults.append(r)
  unknown=self.row(2,999,8);unknown.update(type=5,ct=0,error_class='unknown',**{'class':'unknown'})
  rows_f=rows+faults+[unknown]
  ms=rb8.metrics(rows_f,10001,self.p['ids']);t,r=rb8.independent(ms,rows_f,current,self.p,10001)
  self.assertGreaterEqual(ms[2]['recent_faults'],2)
  self.assertEqual(t[2],30)
  self.assertTrue(any('channel-fault protection cap30' in x for x in r[2]['reasons']))
  # 1h path: fault_den>=20, faults>=2, rate>=5% also caps at 30 even if recent window is clean.
  rows_old=list(rows)
  for i in range(5):
   r=self.row(2,800+i,10);r.update(type=5,ct=0,error_class='channel',created_at=10001-700,**{'class':'channel_fault'});rows_old.append(r)
  # 80 successes + 5 hour-old faults: den=85, rate=5/85>=5%, recent_faults=0
  ms_h=rb8.metrics(rows_old,10001,self.p['ids']);t_h,r_h=rb8.independent(ms_h,rows_old,current,self.p,10001)
  self.assertEqual(ms_h[2]['recent_faults'],0)
  self.assertGreaterEqual(ms_h[2]['fault_den'],20)
  self.assertGreaterEqual(ms_h[2]['faults'],2)
  self.assertGreaterEqual(ms_h[2]['fault_rate'],0.05)
  self.assertEqual(t_h[2],30)
  self.assertTrue(any('channel-fault protection cap30' in x for x in r_h[2]['reasons']))
 def test_exact_scope_and_six_columns(self):
  b=json.loads(rb8.w.BASE.read_text());b['database_identity']={'database':'newapi','system_identifier':rb8.w.EXPECTED_SYSTEM_IDENTIFIER}
  for c in b['channels']:c['models']='fixture'
  b=rb8.w.canon(b);target={c['id']:50 for c in b['channels']};target[2]=30
  after,sql,rollback=rb8.build_tx(b,target)
  self.assertNotIn('SET priority',sql);self.assertNotIn('SET status',sql);self.assertNotIn('SET enabled',sql);self.assertEqual(len(after['abilities']),66);self.assertEqual(len(after['abilities']),len(b['abilities']))
  for name in ['nan','extra','missing','disabled']:
   bad=copy.deepcopy(b);t=dict(target)
   if name=='nan':t[2]=math.nan
   if name=='extra':bad['abilities'].append(dict(bad['abilities'][0],model='EXTRA'))
   if name=='missing':bad['abilities'].pop()
   if name=='disabled':bad['channels'][0]['status']=2
   with self.assertRaises(ValueError):rb8.build_tx(bad,t)
  txt=rb8.table(b,after,rb8.metrics([],1,self.p['ids']),self.p['profiles'])
  for line in txt.splitlines():
   if line.startswith('|'):self.assertEqual(line.count('|'),7)

 def test_allowlist_66_drop26_drop101_and_authorized_disable_exception(self):
  b=json.loads(rb8.w.BASE.read_text());b['database_identity']={'database':'newapi','system_identifier':rb8.w.EXPECTED_SYSTEM_IDENTIFIER}
  for c in b['channels']:c['models']='fixture'
  b=rb8.w.canon(b)
  names={c['id']:c['name'] for c in b['channels']}
  self.assertEqual(len(b['abilities']),66)
  self.assertFalse(any(a['model'] in ('gpt-5.6-sol','gpt-5.6-terra') for a in b['abilities']))
  self.assertEqual(names[2],'[SWBS]-GPT-0.16');self.assertEqual(names[73],'[HL]-GPT-0.13');self.assertEqual(names[23],'[BL]-GPT-0.13')
  self.assertNotIn(32, names)
  self.assertTrue(any(a['channel_id']==2 and a['group']=='default' and a['model']=='gpt-6.1-terra' and a['enabled'] is True and a['priority']==10 for a in b['abilities']))
  self.assertTrue(any(a['channel_id']==73 and a['group']=='default' and a['model']=='gpt-6.1-terra' for a in b['abilities']))
  self.assertFalse(any(a['channel_id']==101 for a in b['abilities']))
  self.assertFalse(any(a['channel_id']==23 and a['group']=='default' and a['model']=='codex-auto-review' for a in b['abilities']))
  self.assertFalse(any(a['channel_id']==32 for a in b['abilities']))
  for cid,models in ((67,('claude-haiku-4-5','claude-opus-4-8','claude-sonnet-4-6')),(68,('claude-haiku-4-5','claude-opus-4-8','claude-sonnet-4-6')),(72,('claude-haiku-4-5','claude-opus-4-8','claude-sonnet-4-6'))):
   for model in models:
    self.assertTrue(any(a['channel_id']==cid and a['group']=='default' and a['model']==model and a['enabled'] is True for a in b['abilities']))
  self.assertFalse(any(a['channel_id']==2 and a['group']=='default' and a['model']=='gpt-6.3-astra' for a in b['abilities']))
  self.assertEqual(sum(1 for a in b['abilities'] if a['channel_id']==2),7)
  self.assertTrue(any(a['channel_id']==23 and a['group']=='default' and a['model']=='gpt-6.3-astra' and a['enabled'] is True and a['priority']==10 for a in b['abilities']))
  self.assertTrue(any(a['channel_id']==73 and a['group']=='default' and a['model']=='gpt-6.3-astra' and a['enabled'] is True and a['priority']==10 for a in b['abilities']))
  self.assertFalse(any(c['id']==101 for c in b['channels']))
  self.assertFalse(any(a['channel_id']==26 for a in b['abilities']))
  self.assertTrue(any(c['id']==106 and c['name']=='[MDKJ]-CC-0.9' for c in b['channels']))
  self.assertFalse(any(c['id']==26 for c in b['channels']))
  self.assertNotIn(26,self.p['ids'])
  self.assertEqual(len(b['channels']),8)
  mdkj_models=('claude-fable-5','claude-fable-5-1','claude-fable-5-2','claude-haiku-4-5','claude-haiku-5-5','claude-opus-4-6','claude-opus-4-7','claude-opus-4-8','claude-opus-5','claude-opus-5-5','claude-sonnet-4-6','claude-sonnet-5','claude-sonnet-5-5')
  for model in mdkj_models:
   self.assertTrue(any(a['channel_id']==106 and a['group']=='default' and a['model']==model and a['enabled'] is True and a['priority']==7 for a in b['abilities']))
  self.assertEqual(sum(1 for a in b['abilities'] if a['channel_id']==106),13)
  self.assertFalse(any(c['id']==102 for c in b['channels']))
  self.assertFalse(any(a['channel_id']==102 for a in b['abilities']))
  self.assertTrue(any(c['id']==108 and c['name']=='[BL]-GPT-0.1-6.3A' and c['status']==1 for c in b['channels']))
  self.assertEqual(sum(1 for a in b['abilities'] if a['channel_id']==108 and a['group']=='default' and a['model']=='gpt-6.3-astra' and a['enabled'] is True and a['priority']==10),1)
  target={c['id']:c['weight'] for c in b['channels']};target[2]=min(50,target[2]+1 if target[2]<50 else 49)
  # Authorized exception: HL terra may be enabled=False.
  ok=copy.deepcopy(b)
  for a in ok['abilities']:
   if names[a['channel_id']] in ('[HL]-GPT-0.13','[HL]-GPT-0.16') and a['group']=='default' and a['model']=='gpt-6.1-terra':
    a['enabled']=False
  after,sql,rollback=rb8.build_tx(ok,target)
  self.assertTrue(any(a['channel_id']==73 and a['model']=='gpt-6.1-terra' and a['enabled'] is False for a in after['abilities']))
  self.assertFalse(any(a['channel_id']==101 for a in after['abilities']))
  for line in sql.splitlines():
   if line.startswith('UPDATE '):
    self.assertTrue(line.startswith('UPDATE channels SET weight=') or line.startswith('UPDATE abilities SET weight='))
  self.assertNotIn('SET enabled',sql);self.assertNotIn('SET priority',sql);self.assertNotIn('SET status',sql)
  self.assertNotIn('SET "group"',sql);self.assertNotIn('SET models',sql);self.assertNotIn('SET name',sql)
  self.assertIn('SET weight=',sql)
  # A different authorized ability disabled still fails.
  bad=copy.deepcopy(b)
  flipped=False
  for a in bad['abilities']:
   if not (names[a['channel_id']]=='[HL]-GPT-0.13' and a['group']=='default' and a['model']=='gpt-6.1-terra'):
    a['enabled']=False;flipped=True;break
  self.assertTrue(flipped)
  with self.assertRaises(ValueError):rb8.build_tx(bad,target)
  # Extra non-allowlisted key still fails.
  extra=copy.deepcopy(ok);extra['abilities'].append(dict(ok['abilities'][0],model='unexpected-extra-model'))
  with self.assertRaises(ValueError) as ctx:rb8.build_tx(extra,target)
  self.assertIn('allowlist',str(ctx.exception).lower())

 def test_gpt_concentration_participates_cc_diversity_gate_kept(self):
  # Groove 2026-12-19 06:10 CST pt117u: every enabled GPT channel with valid window traffic participates.
  rows=[self.row(c,i,lat) for c,lat in [(2,8),(23,20),(73,24),(108,14),(67,8),(68,16)] for i in range(80)]
  for r in rows:
   if r['channel_id'] in (23,73,67,68):r['tok']='dominant' if r['id']%10<8 else 'other'+str(r['id']%2)
   if r['channel_id']==108:r['tok']='a' if r['id']%10<9 else 'b'
  current={cid:40 for cid in self.p['ids']}
  ms=rb8.metrics(rows,10001,self.p['ids'])
  for cid in (23,73,108):self.assertGreater(ms[cid]['top_share'],0.5)
  self.assertEqual(ms[108]['tokens'],2)
  t,rv=rb8.independent(ms,rows,current,self.p,10001)
  for cid in (23,73,108):
   self.assertIsNotNone(rv[cid]['independent_normalized_reference'])
   self.assertTrue(any('token concentration observed' in x for x in rv[cid]['reasons']))
   self.assertLessEqual(abs(t[cid]-current[cid]),self.p['max_performance_step']);self.assertTrue(0<=t[cid]<=50)
  self.assertLess(t[73],40)
  # CC keeps the token-diversity gate.
  for cid in (67,68):
   self.assertIsNone(rv[cid]['independent_normalized_reference']);self.assertEqual(t[cid],40)
  # GPT small-sample protection remains: fewer than min_real_success successes still holds.
  small=[r for r in rows if not (r['channel_id']==108 and (r['id']-108*10000)>=10)]
  ms_s=rb8.metrics(small,10001,self.p['ids']);self.assertLess(ms_s[108]['success_n'],self.p['min_real_success'])
  t_s,rv_s=rb8.independent(ms_s,small,current,self.p,10001)
  self.assertIsNone(rv_s[108]['independent_normalized_reference']);self.assertEqual(t_s[108],40)
  # GPT fault cap30 still applies under concentration.
  faults=[]
  for i in range(3):
   x=self.row(73,500+i,10);x.update(type=5,ct=0,error_class='channel',created_at=10001-10-i,**{'class':'channel_fault'});faults.append(x)
  ms_f=rb8.metrics(rows+faults,10001,self.p['ids']);t_f,rv_f=rb8.independent(ms_f,rows+faults,current,self.p,10001)
  self.assertEqual(t_f[73],30)
  self.assertNotIn(101,self.p['ids'])
 def test_sanitized_fault_and_stream_error_classification(self):
  sql=rb8.export_sql()
  for needle in [
   'Model service temporarily unavailable',
   'Model service access failed',
   'Upstream request failed',
   'Unknown parameter:%',
   'Unsupported parameter:%',
   'stream_error_class',
   'upstream http/2 stream failed',
   'upstream response stream',
   'response interrupted',
   'Model connection interrupted',
   'Stream read interrupted',
   'An error occurred while processing your request',
   'Model safety restriction',
   'flagged for possible cybersecurity risk',
   'Please check the request parameters',
   'No tool call found for function call output',
   'unsupported image format',
   'model connection interrupted',
   'stream read interrupted',
   'an error occurred while processing your request',
  ]:
   self.assertIn(needle,sql)
  # Privacy invariant: never export raw content or raw end_error.
  self.assertNotIn(",content,",sql)
  self.assertNotIn("end_error' end_error",sql)

  # classify(): stream_error_class='channel' -> channel_fault even with pt=0 & handler_stop/eof.
  r_hstop={'id':1,'created_at':1000,'type':2,'channel_id':23,'model_name':'gpt-6.3-astra','use_time':51,'is_stream':True,'ct':0,'pt':0,'rid':'r1','has_rid':True,'tok':'t1','error_class':None,'end_reason':'handler_stop','stream_error_class':'channel','frt_v2':True,'timing_measured':True,'chunks':0,'toolish':False}
  self.assertEqual(rb8.classify(r_hstop,1),'channel_fault')
  # stream_error_class='client' -> client (never channel_fault).
  r_scli=dict(r_hstop,rid='r2',stream_error_class='client')
  self.assertEqual(rb8.classify(r_scli,1),'client')
  # client_gone still wins as client even if stream_error_class were set.
  r_cg=dict(r_hstop,rid='r3',end_reason='client_gone',stream_error_class='channel')
  self.assertEqual(rb8.classify(r_cg,1),'client')
  # stream_error_class='unknown' stays unknown (no false cap30).
  r_sunk=dict(r_hstop,rid='r4',stream_error_class='unknown')
  self.assertEqual(rb8.classify(r_sunk,1),'unknown')

  # End-to-end: 2 recent stream_error_class='channel' rows trigger cap30; client rows do not.
  rows=[]
  for i in range(60):
   r2=self.row(2,i+1,10);r2.update(ttft=2.0,tok=f'u{i%6}');rows.append(r2)
   r23=self.row(23,1000+i+1,20);r23.update(ttft=4.0,tok=f'u{i%6}');rows.append(r23)
  rows_cli=list(rows)
  for i in range(4):
   rc=self.row(2,500+i,12);rc.update(type=2,ct=0,pt=0,end_reason='handler_stop',stream_error_class='client',created_at=10000-i);rows_cli.append(rc)
  d_cli=rb8.dedup(rows_cli);ms_cli=rb8.metrics(d_cli,10001,self.p['ids'])
  current={cid:45 for cid in self.p['ids']}
  t_cli,r_cli=rb8.independent(ms_cli,d_cli,current,self.p,10001)
  self.assertEqual(ms_cli[2]['recent_faults'],0)
  self.assertGreater(t_cli[2],30)

  rows_ch=list(rows)
  for i in range(2):
   rf=self.row(2,600+i,51);rf.update(type=2,ct=0,pt=0,end_reason='handler_stop',stream_error_class='channel',created_at=10000-i);rows_ch.append(rf)
  d_ch=rb8.dedup(rows_ch);ms_ch=rb8.metrics(d_ch,10001,self.p['ids'])
  t_ch,r_ch=rb8.independent(ms_ch,d_ch,current,self.p,10001)
  self.assertEqual(ms_ch[2]['recent_faults'],2)
  self.assertEqual(t_ch[2],30)
  self.assertTrue(any('channel-fault protection cap30' in x for x in r_ch[2]['reasons']))

 def test_scanner_error_and_safety_refusal_classification(self):
  # 2026-12-19 evidence: scanner_error with stream_error_class='channel' counts as channel_fault;
  # cybersecurity/safety refusal with stream_error_class='client' stays client and never triggers cap30.
  r_scan={'id':10,'created_at':1000,'type':2,'channel_id':26,'model_name':'gpt-6.3-astra','use_time':97,'is_stream':True,'ct':0,'pt':0,'rid':'rs1','has_rid':True,'tok':'t1','error_class':None,'end_reason':'scanner_error','stream_error_class':'channel','frt_v2':True,'timing_measured':True,'chunks':0,'toolish':False}
  self.assertEqual(rb8.classify(r_scan,1),'channel_fault')
  r_safe=dict(r_scan,id=11,rid='rs2',end_reason='handler_stop',stream_error_class='client')
  self.assertEqual(rb8.classify(r_safe,1),'client')
  # type=5 Model connection interrupted -> channel_fault; Model safety restriction -> client.
  r_t5_ch=dict(r_scan,id=12,type=5,rid='rs3',error_class='channel',stream_error_class=None)
  r_t5_cli=dict(r_scan,id=13,type=5,rid='rs4',error_class='client',stream_error_class=None)
  self.assertEqual(rb8.classify(r_t5_ch,1),'channel_fault')
  self.assertEqual(rb8.classify(r_t5_cli,1),'client')

 def test_export_failure_marks_run_failed_without_write(self):
  # 2026-12-20 evidence: rb8-20261220-043510+0800 (--apply) and the 11:40 preflight both died at the
  # READ ONLY export because newapi on the default endpoint refused connections, yet status.json
  # stayed "started". The failure must be recorded as failed / export_readonly / no write attempted,
  # and the sanitized category must not leak raw stderr.
  import tempfile,subprocess
  msg='psql: error: connection to server on socket "/var/run/postgresql/.s.PGSQL.5432" failed: FATAL:  database "newapi" is not currently accepting connections'
  self.assertEqual(rb8.db_failure_category(msg),'database_not_accepting_connections')
  self.assertEqual(rb8.db_failure_category('ssh: connect to host fiberstate-reverix port 22: Connection timed out'),'ssh_transport_failed')
  self.assertEqual(rb8.db_failure_category('',subprocess.TimeoutExpired('ssh',90)),'ssh_or_psql_timeout')
  self.assertEqual(rb8.db_failure_category('ERROR:  relation "logs" does not exist'),'sql_or_server_error')
  self.assertTrue(issubclass(rb8.DatabaseOperationError,RuntimeError))
  with rb8.tempfile.TemporaryDirectory() as td:
   folder=Path(td)
   rb8.save(folder/'status.json',{'mode':'run','state':'started','started':'t0','authorized_by':['pt70u']})
   err=rb8.DatabaseOperationError(folder,'export',rb8.db_failure_category(msg))
   info=rb8.record_export_failure(folder,'run','t0',err)
   st=json.loads((folder/'status.json').read_text())
   self.assertEqual(st,info)
   self.assertEqual(st['state'],'failed')
   self.assertEqual(st['stage'],'export_readonly')
   self.assertEqual(st['failure_category'],'database_not_accepting_connections')
   self.assertIs(st['production_write_attempted'],False)
   self.assertNotIn('PGSQL',json.dumps(st))
   self.assertEqual((folder/'status.json').stat().st_mode & 0o777,0o600)
   info2=rb8.record_export_failure(folder,'check-only','t0',ValueError('bad json'))
   self.assertEqual(info2['failure_category'],'export_output_invalid')
   self.assertEqual(info2['mode'],'check-only')
  src=Path(rb8.__file__).read_text()
  self.assertIn("record_export_failure(folder,'run' if a.apply else 'check-only',started,e);raise",src)
  # Classification rules and read-only export are unchanged by this guard.
  self.assertIn('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY',rb8.export_sql())

 def test_55432_endpoint_and_gpt_cap30_drop26(self):
  self.assertIn('/var/run/postgresql-personal', rb8.SSH)
  self.assertIn('55432', rb8.SSH)
  cfg=[json.loads(p.read_text()) for p in rb8.CONFIGS]
  raw={2:47,23:40,73:44,108:43,67:46,68:30,72:47,106:48}
  capped=rb8.apply_caps(dict(raw),cfg,1800000000)
  for cid in (2,23,73,108): self.assertEqual(capped[cid],30)
  for cid in (67,68,72,106): self.assertEqual(capped[cid],raw[cid])

 def test_dynamic_tiers_gmm_bimodal_suppression_and_scale_invariance(self):
  # Healthy channels (#2, #23, #108) have fast consistent accounts; #73 has 35% garbage accounts (high TTFT + high E2E).
  def make_pool(scale=1.0):
   rows=[]
   for i in range(120):
    # Healthy channels: fast with modest natural spread
    for cid,base_e,base_t in [(2,6.0,2.5),(23,7.0,3.0),(108,6.5,2.8)]:
     jit=1.0+0.15*((i%5)-2)
     r=self.row(cid,i,base_e*jit*scale);r['ttft']=base_t*jit*scale;r['ct']=500;rows.append(r)
    # #73: 65% good accounts (even slightly faster TPS) + 35% garbage accounts (5x TTFT & 4.5x E2E)
    if i%20<7:
     r=self.row(73,i,30.0*scale);r['ttft']=28.0*scale;r['ct']=500
    else:
     r=self.row(73,i,6.0*scale);r['ttft']=2.5*scale;r['ct']=500
    rows.append(r)
   return rows

  rows1=make_pool(1.0)
  dt1=rb8.dynamic_tiers(rows1,[2,23,73,108],self.p)
  self.assertEqual(dt1['status'],'active')
  # #73 must have clearly highest low-tier share and strong suppression; healthy channels stay unsuppressed.
  self.assertGreater(dt1['channels'][73]['low'],0.25)
  for cid in (2,23,108):
   self.assertLess(dt1['channels'][cid]['low'],dt1['channels'][73]['low']-0.15)
   self.assertGreaterEqual(dt1['channels'][cid]['suppression_mult'],0.95)
  self.assertLess(dt1['channels'][73]['suppression_mult'],0.65)

  # Scale invariance (no hardcoded second thresholds): multiplying ALL latencies by 3x must produce nearly identical tier shares and suppression!
  rows3=make_pool(3.0)
  dt3=rb8.dynamic_tiers(rows3,[2,23,73,108],self.p)
  self.assertEqual(dt3['status'],'active')
  self.assertAlmostEqual(dt1['channels'][73]['low'],dt3['channels'][73]['low'],delta=0.04)
  self.assertAlmostEqual(dt1['channels'][73]['suppression_mult'],dt3['channels'][73]['suppression_mult'],delta=0.06)

  # End-to-end independent(): #73 weight must drop significantly below healthy channels even when all start at 30.
  current={cid:30 for cid in self.p['ids']}
  ms1=rb8.metrics(rows1,10001,self.p['ids'])
  t1,rv1=rb8.independent(ms1,rows1,current,self.p,10001)
  self.assertLess(t1[73],30)
  self.assertLess(t1[73],t1[2])
  self.assertTrue(any('dynamic low-tier suppression' in x for x in rv1[73]['reasons']))
  self.assertIn('tier_shares',rv1[73]);self.assertIn('low_tier_suppression',rv1[73]);self.assertIn('pool_tier_boundaries',rv1[73])

  # Small pool protection: <30 requests abstains cleanly without fabricating tiers.
  small_rows=rows1[:20]
  dts=rb8.dynamic_tiers(small_rows,[2,23,73,108],self.p)
  self.assertEqual(dts['status'],'abstain_small_pool')
  for cid in (2,23,73,108):
   self.assertEqual(dts['channels'][cid]['suppression_mult'],1.0)
   self.assertIsNone(dts['channels'][cid]['low'])

  # Table output with review still preserves exact 6-column markdown tables (7 pipes per table line).
  b=json.loads(rb8.w.BASE.read_text());b['database_identity']={'database':'newapi','system_identifier':rb8.w.EXPECTED_SYSTEM_IDENTIFIER}
  for c in b['channels']:c['models']='fixture'
  b=rb8.w.canon(b);after,_,_=rb8.build_tx(b,t1)
  txt=rb8.table(b,after,ms1,self.p['profiles'],rv1)
  for line in txt.splitlines():
   if line.startswith('|'):self.assertEqual(line.count('|'),7)
  self.assertIn('动态号池质量分层',txt)
  self.assertIn('#73 [HL]-GPT-0.13',txt)

 def test_prewrite_guard_failure_records_status_and_sanitized_drift(self):
  # 2026-12-26 evidence: all 6 scheduled runs on 2026-12-25 18:06..2026-12-26 01:35 stopped on
  # 8/74 vs 8/66 scope drift and left status.json stuck at state="started".
  base=json.loads(rb8.w.BASE.read_text());base['database_identity']={'database':'newapi','system_identifier':rb8.w.EXPECTED_SYSTEM_IDENTIFIER}
  for c in base['channels']:c['models']='fixture'
  prior_snap=rb8.w.canon(base)
  live=copy.deepcopy(prior_snap)
  # Reproduce 2026-12-25/26 drift: #23 weight 30->10, #108 status 1->2, -1/+9 abilities -> 8/74.
  for c in live['channels']:
   if c['id']==23:c['weight']=10
   if c['id']==108:c['status']=2
  live['abilities']=[a for a in live['abilities'] if not (a['channel_id']==73 and a['group']=='default' and a['model']=='gpt-6.3-astra')]
  for cid,model,prio,w in [
   (2,'gpt-6.3-astra',10,30),
   (67,'claude-opus-5-6',7,46),(67,'claude-sonnet-5-6',7,46),
   (68,'claude-opus-5-6',7,30),(68,'claude-sonnet-5-6',7,30),
   (72,'claude-opus-5-6',7,47),(72,'claude-sonnet-5-6',7,47),
   (106,'claude-opus-5-6',7,48),(106,'claude-sonnet-5-6',7,48),
  ]:
   live['abilities'].append({'channel_id':cid,'group':'default','model':model,'enabled':True,'priority':prio,'weight':w})
  live_snap=rb8.w.canon(live)
  schema_ok={'custom_triggers':0,'weights':[{'type':'int8'},{'type':'int8'}]}
  prior={'snapshot':prior_snap,'config_sha256':['h1','h2']}
  # 1) Scope cardinality drift (8/74 vs 8/66)
  with self.assertRaises(rb8.PrewriteGuardError) as cm:
   rb8.check_prewrite_guards(live_snap,schema_ok,prior,['h1','h2'])
  self.assertEqual(cm.exception.category,'scope_cardinality_drift')
  ds=cm.exception.drift_summary
  self.assertEqual(ds['expected_channels'],8);self.assertEqual(ds['observed_channels'],8)
  self.assertEqual(ds['expected_abilities'],66);self.assertEqual(ds['observed_abilities'],74)
  self.assertEqual(ds['added_abilities_count'],9);self.assertEqual(ds['removed_abilities_count'],1)
  changed_map={x['id']:x['fields'] for x in ds['changed_channels']}
  self.assertIn('weight',changed_map[23]);self.assertIn('status',changed_map[108])
  self.assertNotIn(rb8.w.EXPECTED_SYSTEM_IDENTIFIER,json.dumps(ds))
  # 2) Schema guard failure
  with self.assertRaises(rb8.PrewriteGuardError) as cm2:
   rb8.check_prewrite_guards(prior_snap,{'custom_triggers':1,'weights':[{'type':'int8'},{'type':'int8'}]},prior,['h1','h2'])
  self.assertEqual(cm2.exception.category,'schema_guard_failed')
  # 3) Manual/config snapshot drift (same 8/66 cardinality, weight changed)
  drifted=copy.deepcopy(prior_snap);drifted['channels'][0]['weight']=12
  with self.assertRaises(rb8.PrewriteGuardError) as cm3:
   rb8.check_prewrite_guards(drifted,schema_ok,prior,['h1','h2'])
  self.assertEqual(cm3.exception.category,'manual_or_config_drift')
  self.assertTrue(any(x['id']==drifted['channels'][0]['id'] and 'weight' in x['fields'] for x in cm3.exception.drift_summary['changed_channels']))
  # 4) Operator config hash changed
  with self.assertRaises(rb8.PrewriteGuardError) as cm4:
   rb8.check_prewrite_guards(prior_snap,schema_ok,prior,['h1','changed'])
  self.assertEqual(cm4.exception.category,'operator_config_changed')
  # 5) record_prewrite_guard_failure overwrites started status.json cleanly
  with rb8.tempfile.TemporaryDirectory() as td:
   folder=Path(td)
   rb8.save(folder/'status.json',{'mode':'check-only','state':'started','started':'2026-12-26T11:30:00+08:00','authorized_by':['pt70u']})
   info=rb8.record_prewrite_guard_failure(folder,'check-only','2026-12-26T11:30:00+08:00',cm.exception)
   saved=json.loads((folder/'status.json').read_text())
   self.assertEqual(saved['state'],'failed');self.assertEqual(saved['stage'],'prewrite_guard')
   self.assertEqual(saved['failure_category'],'scope_cardinality_drift')
   self.assertFalse(saved['production_write_attempted'])
   self.assertEqual(saved['drift_summary']['observed_abilities'],74)
   self.assertEqual(info['failure_category'],'scope_cardinality_drift')

if __name__=='__main__':unittest.main()

