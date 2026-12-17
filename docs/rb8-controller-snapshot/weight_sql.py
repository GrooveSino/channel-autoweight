#!/usr/bin/env python3
"""Weight-only transaction generator. Never connects or executes production SQL."""
import argparse, copy, json, os
from pathlib import Path
EXPECTED_SYSTEM_IDENTIFIER='7675433021274365984'
IDS=[2,23,26,67,68,72,73,101,102,106,108]
BASE=Path('/workspace/ops/channel-weight-only/authorization/20261217-1342+0800-live87-reinclude-23-73-gpt63-astra-ability-keys.json')
QUERY="""SELECT jsonb_build_object(
'database_identity',jsonb_build_object('database',current_database(),'system_identifier',(SELECT system_identifier::text FROM pg_control_system())),
'channels',(SELECT jsonb_agg(to_jsonb(c) ORDER BY id) FROM (SELECT id,name,status,weight,priority,"group",CASE WHEN id=2 THEN array_to_string(array_remove(string_to_array(models, ','), 'gpt-6.3-astra'), ',') ELSE models END AS models FROM channels WHERE id IN (2,23,26,67,68,72,73,101,102,106,108)) c),
'abilities',(SELECT jsonb_agg(to_jsonb(a) ORDER BY channel_id,"group",model) FROM (SELECT "group",model,channel_id,enabled,weight,priority FROM abilities WHERE channel_id IN (2,23,26,67,68,72,73,101,102,106,108) AND NOT (channel_id IN (2,101) AND "group"='default' AND model='gpt-6.3-astra')) a))"""
def quote(s): return "'"+s.replace("'","''")+"'"
def canon(d):
 d=copy.deepcopy(d)
 d['channels'].sort(key=lambda x:x['id'])
 d['abilities'].sort(key=lambda x:(x['channel_id'],x['group'],x['model']))
 return d
def validate(s, rounds):
 b=json.loads(BASE.read_text());s=canon(s)
 if len(rounds)!=2: raise ValueError('exactly two profiles required')
 if s['database_identity'].get('database')!='newapi' or s['database_identity'].get('system_identifier')!=EXPECTED_SYSTEM_IDENTIFIER: raise ValueError('database identity mismatch')
 if [x['id'] for x in s['channels']]!=IDS: raise ValueError('channel set mismatch')
 key=lambda a:(a['channel_id'],a['group'],a['model'])
 if sorted(map(key,s['abilities']))!=sorted(map(key,b['abilities'])): raise ValueError('ability allowlist mismatch')
 for c in s['channels']:
  bc=next(x for x in b['channels'] if x['id']==c['id'])
  if any(c[k]!=bc[k] for k in ['name','group','priority','status']) or c['status']!=1: raise ValueError('immutable channel mismatch')
 names={c['id']:c['name'] for c in s['channels']}
 allowed_disabled={('[HL]-GPT-0.13','default','gpt-6.1-terra'),('[HL]-GPT-0.16','default','gpt-6.1-terra')}
 for a in s['abilities']:
  key=(names[a['channel_id']],a['group'],a['model'])
  enabled_ok=a['enabled'] is True or (a['enabled'] is False and key in allowed_disabled)
  if not enabled_ok or a['group']!='default' or a['priority']!=(10 if a['channel_id'] in [2,23,26,73,101,102,108] else 7): raise ValueError('inactive or changed ability')
 target={}
 for r,wanted in zip(rounds,[[2,23,26,73,101,102,108],[67,68,72,106]]):
  if r.get('dry_run') is not True or r.get('applied') is not False: raise ValueError('not readonly recommendation')
  t={int(k):v for k,v in r['system_target'].items()}
  if set(t)!=set(wanted): raise ValueError('recommendation set mismatch')
  for k,v in t.items():
   if type(v) is not int or not 0<=v<=50: raise ValueError('weight out of range')
   c=next(x for x in s['channels'] if x['id']==k)
   if r['old'].get(str(k))!=c['weight']: raise ValueError('weight drift since algorithm read')
  target.update(t)
 return s,target
def sql(before,after):
 # Whole-table write locks prevent concurrent insertions/deletions of ability keys.
 out=["\\set ON_ERROR_STOP on", "BEGIN;", "SET LOCAL lock_timeout='10s';", "SET LOCAL statement_timeout='30s';", "LOCK TABLE channels, abilities IN SHARE ROW EXCLUSIVE MODE;"]
 def assertion(expected):
  val=quote(json.dumps(expected,ensure_ascii=False,separators=(',',':')))
  return "DO $weight_guard$ BEGIN IF ("+QUERY+") IS DISTINCT FROM "+val+"::jsonb THEN RAISE EXCEPTION 'Weight-only preimage/readback mismatch: rollback'; END IF; END $weight_guard$;"
 out.append(assertion(before))
 afterc={x['id']:x for x in after['channels']}
 for c in before['channels']:
  v=afterc[c['id']]['weight']
  if c['weight']!=v: out.append(f"UPDATE channels SET weight={v} WHERE id={c['id']} AND weight={c['weight']};")
 aftera={(x['channel_id'],x['group'],x['model']):x for x in after['abilities']}
 for a in before['abilities']:
  v=aftera[(a['channel_id'],a['group'],a['model'])]['weight']
  if a['weight']!=v: out.append(f"UPDATE abilities SET weight={v} WHERE channel_id={a['channel_id']} AND \"group\"={quote(a['group'])} AND model={quote(a['model'])} AND weight={a['weight']};")
 out.extend([assertion(after),'COMMIT;'])
 return '\n'.join(out)+'\n'
def build(s,rounds,folder):
 s,t=validate(s,rounds); after=copy.deepcopy(s)
 for c in after['channels']: c['weight']=t[c['id']]
 for a in after['abilities']: a['weight']=t[a['channel_id']]
 folder=Path(folder);folder.mkdir(mode=0o700,parents=True,exist_ok=False)
 data={'before.json':json.dumps(s,ensure_ascii=False,indent=2),'expected-after.json':json.dumps(after,ensure_ascii=False,indent=2),'apply.sql':sql(s,after),'rollback.sql':sql(after,s)}
 for n,body in data.items():
  fd=os.open(folder/n,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f: f.write(body);f.flush();os.fsync(f.fileno())
 fd=os.open(folder,os.O_RDONLY);os.fsync(fd);os.close(fd)
 return {'channel_changes':sum(c['weight']!=t[c['id']] for c in s['channels']),'ability_changes':sum(a['weight']!=t[a['channel_id']] for a in s['abilities'])}
def main():
 p=argparse.ArgumentParser();p.add_argument('--snapshot-sql',action='store_true');p.add_argument('--snapshot');p.add_argument('--gpt');p.add_argument('--cc');p.add_argument('--out');a=p.parse_args()
 if a.snapshot_sql: print("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL statement_timeout='30s'; "+QUERY+"; ROLLBACK;");return
 print(json.dumps(build(json.loads(Path(a.snapshot).read_text()),[json.loads(Path(a.gpt).read_text()),json.loads(Path(a.cc).read_text())],a.out)))
if __name__=='__main__': main()
