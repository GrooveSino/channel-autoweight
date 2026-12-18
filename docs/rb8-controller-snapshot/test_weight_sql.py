import copy, importlib.util, json, os, subprocess, tempfile
import rb8
from pathlib import Path
spec=importlib.util.spec_from_file_location('w',Path(__file__).with_name('weight_sql.py'));w=importlib.util.module_from_spec(spec);spec.loader.exec_module(w)
PG=Path('/workspace/reverixai-weight-safety-20261120/opt/pgsql/bin');root=Path(tempfile.mkdtemp(prefix='weight-only-test-',dir='/tmp')); os.chmod(root,0o700)
env=dict(os.environ,PGHOST=str(root),PGPORT='55439',PGUSER='box',PGDATABASE='newapi')
def run(cmd,**kw): return subprocess.run(cmd,check=True,capture_output=True,text=True,**kw)
def query(sql,ok=True):
 r=subprocess.run([str(PG/'psql'),'-X','-qAt','-v','ON_ERROR_STOP=1'],input=sql,env=env,capture_output=True,text=True)
 if ok and r.returncode: raise AssertionError(r.stderr)
 if not ok and not r.returncode: raise AssertionError('unsafe mutation was not rejected')
 return r.stdout.strip()
try:
 run([str(PG/'initdb'),'-D',str(root/'data'),'-A','trust','--no-instructions'])
 run([str(PG/'pg_ctl'),'-D',str(root/'data'),'-l',str(root/'postgres.log'),'-o',f"-h '' -k {root} -p 55439",'-w','start'])
 run([str(PG/'createdb'),'newapi'],env=env)
 w.EXPECTED_SYSTEM_IDENTIFIER=query('SELECT system_identifier::text FROM pg_control_system();') # isolated test cluster only
 b=json.loads(w.BASE.read_text())
 query('CREATE TABLE channels(id integer PRIMARY KEY,name text,status integer,weight bigint,priority integer,"group" text,models text); CREATE TABLE abilities("group" text,model text,channel_id integer,enabled boolean,weight bigint,priority integer,PRIMARY KEY("group",model,channel_id));')
 for c in b['channels']:
  vals=[str(c['id']),w.quote(c['name']),str(c['status']),str(c['weight']),str(c['priority']),w.quote(c['group']),w.quote('fixture-models')]
  query('INSERT INTO channels VALUES('+','.join(vals)+');')
 for a in b['abilities']:
  vals=[w.quote(a['group']),w.quote(a['model']),str(a['channel_id']),str(a['enabled']).lower(),str(a['weight']),str(a['priority'])]
  query('INSERT INTO abilities VALUES('+','.join(vals)+');')
 query("INSERT INTO channels VALUES(999,'untouched',2,13,99,'other','other'); UPDATE abilities SET weight=11 WHERE channel_id=2 AND model='codex-auto-review';")
 snap=lambda: w.canon(json.loads(query('BEGIN READ ONLY; '+w.QUERY+';ROLLBACK;')))
 s=snap();rs=[]
 for kind,ids in [('gpt',[2,23,26,73,108]),('cc',[67,68,72,106])]:
  old={str(c['id']):c['weight'] for c in s['channels'] if c['id'] in ids};r={'dry_run':True,'applied':False,'old':old,'system_target':dict(old)}
  if kind=='gpt': tgt2=49 if old['2']==50 else 50; r['system_target']['2']=tgt2
  rs.append(r)
 info=w.build(s,rs,root/'bundle');assert info['channel_changes']==1
 apply=(root/'bundle/apply.sql').read_text();restore=(root/'bundle/rollback.sql').read_text()
 query(apply); after=snap();assert next(c for c in after['channels'] if c['id']==2)['weight']==tgt2
 assert all(a['weight']==tgt2 for a in after['abilities'] if a['channel_id']==2)
 assert query('SELECT weight FROM channels WHERE id=999')=='13'
 query(restore);assert snap()==s
 # Exercise the actual unified runner builder against real Postgres as well.
 rb8.w=w
 targets={c['id']:c['weight'] for c in s['channels']};targets[2]=0;targets[23]=50
 expected,actual_apply,actual_rollback=rb8.build_tx(s,targets)
 query(actual_apply);assert snap()==expected
 query(actual_rollback);assert snap()==s
 # Real zero-boundary transaction and exact conditional rollback.
 zero=copy.deepcopy(s)
 for c in zero['channels']:
  if c['id']==2:c['weight']=0
 for a in zero['abilities']:
  if a['channel_id']==2:a['weight']=0
 query(w.sql(s,zero));assert snap()==zero
 query(w.sql(zero,s));assert snap()==s
 # Drift is rejected without overwriting an external actor.
 query('UPDATE channels SET weight=7 WHERE id=2;');query(apply,ok=False)
 assert query('SELECT weight FROM channels WHERE id=2')=='7'
 ch2_seed=next(c['weight'] for c in b['channels'] if c['id']==2); query(f'UPDATE channels SET weight={ch2_seed} WHERE id=2;')
 # Changed ability key set cannot be written.
 query("INSERT INTO abilities VALUES('default','unexpected',2,true,20,10);");query(apply,ok=False)
 query("DELETE FROM abilities WHERE model='unexpected';")
 query(apply);query('UPDATE channels SET weight=8 WHERE id=2;');query(restore,ok=False)
 assert query('SELECT weight FROM channels WHERE id=2')=='8'
 # Scope checks fail closed for disabled, missing, extra and bad weights.
 for case in ['disabled','extra','missing','weight']:
  bad=copy.deepcopy(s); rr=copy.deepcopy(rs)
  if case=='disabled': bad['channels'][0]['status']=2
  elif case=='extra': bad['abilities'].append(dict(bad['abilities'][0],model='unknown'))
  elif case=='missing': bad['abilities'].pop()
  else: rr[0]['system_target']['2']=51
  try: w.validate(bad,rr)
  except ValueError: pass
  else: raise AssertionError(case)
 # 74-key allowlist (dropped deleted #104 [SJ]-GPT-0.15;  (#2 [SWBS]-GPT-0.16 gpt-6.1-terra added;  (#26 disabled removed; #73/#101 gpt-6.3-astra added after 00:00 enablement; #106 [MDKJ]-CC-0.9 13 abilities; #2/#23 astra kept; HL terra disable exception retained).
 names={c['id']:c['name'] for c in s['channels']}
 assert len(b['abilities'])==74
 assert not any(a['model'] in ('gpt-5.6-sol','gpt-5.6-terra') for a in b['abilities'])
 assert names[2]=='[SWBS]-GPT-0.16' and names[73]=='[HL]-GPT-0.13' and names[23]=='[BL]-GPT-0.13'
 assert any(a['channel_id']==2 and a['group']=='default' and a['model']=='gpt-6.1-terra' and a['enabled'] is True and a['priority']==10 for a in b['abilities'])
 assert not any(a['channel_id']==23 and a['group']=='default' and a['model']=='codex-auto-review' for a in b['abilities'])
 assert not any(a['channel_id']==32 for a in b['abilities'])
 assert not any(c['id']==32 for c in b['channels'])
 assert not any(a['channel_id']==2 and a['group']=='default' and a['model']=='gpt-6.3-astra' for a in b['abilities'])
 assert sum(1 for a in b['abilities'] if a['channel_id']==2)==7
 assert any(a['channel_id']==23 and a['group']=='default' and a['model']=='gpt-6.3-astra' and a['enabled'] is True and a['priority']==10 for a in b['abilities'])
 assert any(a['channel_id']==73 and a['group']=='default' and a['model']=='gpt-6.3-astra' and a['enabled'] is True and a['priority']==10 for a in b['abilities'])
 assert not any(c['id']==101 for c in b['channels']) and not any(a['channel_id']==101 for a in b['abilities'])
 assert sum(1 for a in b['abilities'] if a['channel_id']==26 and a['enabled'] is True and a['priority']==10)==8
 assert any(c['id']==106 and c['name']=='[MDKJ]-CC-0.9' for c in b['channels'])
 assert any(c['id']==26 and c['name']=='[KRL]-GPT-0.15' and c['status']==1 for c in b['channels'])
 assert len(b['channels'])==9
 assert sum(1 for a in b['abilities'] if a['channel_id']==106)==13
 assert not any(c['id']==102 for c in b['channels'])
 assert not any(a['channel_id']==102 for a in b['abilities'])
 assert any(c['id']==108 and c['name']=='[BL]-GPT-0.1-6.3A' and c['status']==1 for c in b['channels'])
 assert sum(1 for a in b['abilities'] if a['channel_id']==108 and a['group']=='default' and a['model']=='gpt-6.3-astra' and a['enabled'] is True and a['priority']==10)==1
 for model in ('claude-fable-5','claude-fable-5-1','claude-fable-5-2','claude-haiku-4-5','claude-haiku-5-5','claude-opus-4-6','claude-opus-4-7','claude-opus-4-8','claude-opus-5','claude-opus-5-5','claude-sonnet-4-6','claude-sonnet-5','claude-sonnet-5-5'):
  assert any(a['channel_id']==106 and a['group']=='default' and a['model']==model and a['enabled'] is True and a['priority']==7 for a in b['abilities'])
 ok=copy.deepcopy(s)
 for a in ok['abilities']:
  if names[a['channel_id']] in ('[HL]-GPT-0.13','[HL]-GPT-0.16') and a['group']=='default' and a['model']=='gpt-6.1-terra':
   a['enabled']=False
 assert any(a['channel_id']==73 and a['model']=='gpt-6.1-terra' and a['enabled'] is False for a in ok['abilities'])
 assert not any(a['channel_id']==101 for a in ok['abilities'])
 w.validate(ok,rs)
 ok_after=copy.deepcopy(ok)
 for c in ok_after['channels']:
  if c['id']==2:c['weight']=50 if c['weight']!=50 else 49
 for a in ok_after['abilities']:
  if a['channel_id']==2:a['weight']=ok_after['channels'][0]['weight'] if ok_after['channels'][0]['id']==2 else a['weight']
 # keep ability weights consistent with the channel-2 target used above
 ch2w=next(c['weight'] for c in ok_after['channels'] if c['id']==2)
 for a in ok_after['abilities']:
  if a['channel_id']==2:a['weight']=ch2w
 sql_ok=w.sql(ok,ok_after)
 for line in sql_ok.splitlines():
  if line.startswith('UPDATE '):
   assert line.startswith('UPDATE channels SET weight=') or line.startswith('UPDATE abilities SET weight=')
 assert 'SET enabled' not in sql_ok and 'SET priority' not in sql_ok and 'SET status' not in sql_ok
 other=copy.deepcopy(s);flipped=False
 for a in other['abilities']:
  if not (names[a['channel_id']]=='[HL]-GPT-0.13' and a['group']=='default' and a['model']=='gpt-6.1-terra'):
   a['enabled']=False;flipped=True;break
 assert flipped
 try: w.validate(other,rs)
 except ValueError: pass
 else: raise AssertionError('other disabled ability accepted')
 # Regression (2026-12-18): fiberstate newapi uses en_US.UTF-8, where gpt-6.1-sol sorts before gpt-6-astra.
 # The preimage/readback guard must order abilities exactly like Python canon() (code points), i.e. COLLATE "C".
 assert 'ORDER BY channel_id,"group" COLLATE "C",model COLLATE "C"' in w.QUERY
 loc=Path(__file__).resolve().with_name('test-locales')
 assert (loc/'en_US.UTF-8').is_dir(),'en_US.UTF-8 test locale missing'
 root2=Path(tempfile.mkdtemp(prefix='weight-only-test-enus-',dir='/tmp')); os.chmod(root2,0o700)
 env2=dict(env,PGHOST=str(root2),PGPORT='55440',LOCPATH=str(loc))
 def query2(sql,ok=True):
  r=subprocess.run([str(PG/'psql'),'-X','-qAt','-v','ON_ERROR_STOP=1'],input=sql,env=env2,capture_output=True,text=True)
  if ok and r.returncode: raise AssertionError(r.stderr)
  if not ok and not r.returncode: raise AssertionError('unsafe mutation was not rejected')
  return r.stdout.strip()
 try:
  run([str(PG/'initdb'),'-D',str(root2/'data'),'-A','trust','--no-instructions','--locale=en_US.UTF-8'],env=env2)
  run([str(PG/'pg_ctl'),'-D',str(root2/'data'),'-l',str(root2/'postgres.log'),'-o',f"-h '' -k {root2} -p 55440",'-w','start'],env=env2)
  run([str(PG/'createdb'),'newapi'],env=env2)
  assert query2("SELECT datcollate FROM pg_database WHERE datname=current_database()")=='en_US.UTF-8'
  assert query2("SELECT string_agg(m,',' ORDER BY m) FROM (VALUES ('gpt-6-astra'),('gpt-6.1-sol')) v(m)")=='gpt-6.1-sol,gpt-6-astra','fixture locale does not reproduce en_US ordering'
  w.EXPECTED_SYSTEM_IDENTIFIER=query2('SELECT system_identifier::text FROM pg_control_system();') # isolated test cluster only
  query2('CREATE TABLE channels(id integer PRIMARY KEY,name text,status integer,weight bigint,priority integer,"group" text,models text); CREATE TABLE abilities("group" text,model text,channel_id integer,enabled boolean,weight bigint,priority integer,PRIMARY KEY("group",model,channel_id));')
  for c in b['channels']:
   vals=[str(c['id']),w.quote(c['name']),str(c['status']),str(c['weight']),str(c['priority']),w.quote(c['group']),w.quote('fixture-models')]
   query2('INSERT INTO channels VALUES('+','.join(vals)+');')
  for a in b['abilities']:
   vals=[w.quote(a['group']),w.quote(a['model']),str(a['channel_id']),str(a['enabled']).lower(),str(a['weight']),str(a['priority'])]
   query2('INSERT INTO abilities VALUES('+','.join(vals)+');')
  raw2=json.loads(query2('BEGIN READ ONLY; '+w.QUERY+';ROLLBACK;'))
  assert any(a['model']=='gpt-6-astra' for a in raw2['abilities']) and any(a['model']=='gpt-6.1-sol' for a in raw2['abilities'])
  assert raw2['abilities']==w.canon(raw2)['abilities'],'DB ability order differs from Python canon()'
  keys2=[(a['channel_id'],a['group'],a['model']) for a in raw2['abilities']]
  assert keys2==sorted(keys2)
  s2=w.canon(raw2);rs2=[]
  for kind,ids in [('gpt',[2,23,26,73,108]),('cc',[67,68,72,106])]:
   old={str(c['id']):c['weight'] for c in s2['channels'] if c['id'] in ids};r={'dry_run':True,'applied':False,'old':old,'system_target':dict(old)}
   if kind=='gpt': tgt2=49 if old['2']==50 else 50; r['system_target']['2']=tgt2 if old['2']!='50' else 49
   rs2.append(r)
  exp2,ap2,rb2=rb8.build_tx(s2,{**{c['id']:c['weight'] for c in s2['channels']},2:int(rs2[0]['system_target']['2'])})
  query2(ap2);got2=w.canon(json.loads(query2('BEGIN READ ONLY; '+w.QUERY+';ROLLBACK;')))
  assert got2==exp2,'en_US apply/readback mismatch'
  query2(rb2);assert w.canon(json.loads(query2('BEGIN READ ONLY; '+w.QUERY+';ROLLBACK;')))==s2
  query2('UPDATE channels SET weight=7 WHERE id=2;');query2(ap2,ok=False)
  assert query2('SELECT weight FROM channels WHERE id=2')=='7'
 finally:
  subprocess.run([str(PG/'pg_ctl'),'-D',str(root2/'data'),'-m','fast','-w','stop'],capture_output=True,env=env2)
 print(json.dumps({'passed':True,'tests':['real PostgreSQL17 unified runner builder 0 and 50 apply+rollback','exact unequal ability rollback','outside scope unchanged','concurrent drift rejected','ability insertion rejected','rollback external drift rejected','disabled/extra/missing/out-of-range rejected','allowlist 74 fiberstate removes draining #101 [HL]-GPT-0.16 (weight=0), keeps #26 [KRL]-GPT-0.15 (8 keys), include #2/#23/#73/#101 gpt-6.3-astra and #2 SWBS gpt-6.1-terra, adds #106 13 CC abilities, excludes gpt-5.6-sol/terra and SJ channel 32 and BL default codex-auto-review','HL terra disabled exception validate and weight-only SQL','other disabled ability rejected','en_US.UTF-8 collation: abilities ordered by COLLATE "C" like canon(), gpt-6-astra/gpt-6.1-sol mixed, apply+rollback+drift rejection'],'production_access':False,'root':str(root)},ensure_ascii=False))
finally:
 subprocess.run([str(PG/'pg_ctl'),'-D',str(root/'data'),'-m','fast','-w','stop'],capture_output=True)
