#!/usr/bin/env python3
"""Isolated local PG17 verification for per-(channel, group, model) abilities.weight-only SQL.
Never touches production."""
import copy, hashlib, importlib.util, json, os, subprocess, tempfile
from pathlib import Path
import rb8

spec = importlib.util.spec_from_file_location('w', Path(__file__).with_name('weight_sql.py'))
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

PG = Path('/workspace/reverixai-weight-safety-20261120/opt/pgsql/bin')
root = Path(tempfile.mkdtemp(prefix='weight-only-per-model-test-', dir='/tmp'))
os.chmod(root, 0o700)
env = dict(os.environ, PGHOST=str(root), PGPORT='55439', PGUSER='box', PGDATABASE='newapi')


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def query(sql, ok=True):
    r = subprocess.run([str(PG / 'psql'), '-X', '-qAt', '-v', 'ON_ERROR_STOP=1'], input=sql, env=env, capture_output=True, text=True)
    if ok and r.returncode:
        raise AssertionError(r.stderr)
    if not ok and not r.returncode:
        raise AssertionError('unsafe mutation was not rejected')
    return r.stdout.strip()


try:
    run([str(PG / 'initdb'), '-D', str(root / 'data'), '-A', 'trust', '--no-instructions'])
    run([str(PG / 'pg_ctl'), '-D', str(root / 'data'), '-l', str(root / 'postgres.log'), '-o', f"-h '' -k {root} -p 55439", '-w', 'start'])
    run([str(PG / 'createdb'), 'newapi'], env=env)
    test_sid = query('SELECT system_identifier::text FROM pg_control_system();')
    w.EXPECTED_SYSTEM_IDENTIFIER_MD5 = hashlib.md5(test_sid.encode('utf-8')).hexdigest()

    b = json.loads(w.BASE.read_text())
    assert len(b['channels']) == 12
    assert len(b['abilities']) == 102

    query('CREATE TABLE channels(id integer PRIMARY KEY,name text,status integer,weight bigint,priority integer,"group" text,models text); '
          'CREATE TABLE abilities("group" text,model text,channel_id integer,enabled boolean,weight bigint,priority integer,PRIMARY KEY("group",model,channel_id));')
    for c in b['channels']:
        vals = [str(c['id']), w.quote(c['name']), str(c['status']), str(c['weight']), str(c['priority']), w.quote(c['group']), w.quote('fixture-models')]
        query('INSERT INTO channels VALUES(' + ','.join(vals) + ');')
    for a in b['abilities']:
        vals = [w.quote(a['group']), w.quote(a['model']), str(a['channel_id']), str(a['enabled']).lower(), str(a['weight']), str(a['priority'])]
        query('INSERT INTO abilities VALUES(' + ','.join(vals) + ');')
    query("INSERT INTO channels VALUES(999,'untouched',2,13,99,'other','other');")

    snap = lambda: w.canon(json.loads(query('BEGIN READ ONLY; ' + w.QUERY + '; ROLLBACK;')))
    s = snap()
    policy = json.loads((rb8.ROOT / 'policy.json').read_text())

    # 1. Per-model independent write: change ONLY (73, default, gpt-6.1-terra) to 0 and (2, default, gpt-6.2-sol) to 36; channels.weight MUST stay untouched!
    rb8.w = w
    targets = {w.ability_key(a): a['weight'] for a in s['abilities']}
    targets[(73, 'default', 'gpt-6.1-terra')] = 0
    targets[(2, 'default', 'gpt-6.2-sol')] = 36
    targets[(72, 'default', 'claude-opus-5-5')] = 41
    expected, apply_sql, rollback_sql = rb8.build_tx(s, targets, policy)

    assert 'UPDATE channels' not in apply_sql
    assert apply_sql.count('UPDATE abilities SET weight=') == 3
    query(apply_sql)
    after = snap()
    assert after == expected
    # channels.weight untouched!
    assert after['channels'] == s['channels']
    # #73 gpt-6.1-terra is 0, while sibling model weights stay at the snapshot preimage.
    ab_before = {w.ability_key(a): a['weight'] for a in s['abilities']}
    ab_after = {w.ability_key(a): a['weight'] for a in after['abilities']}
    assert ab_after[(73, 'default', 'gpt-6.1-terra')] == 0
    assert ab_after[(73, 'default', 'gpt-6.2-sol')] == ab_before[(73, 'default', 'gpt-6.2-sol')]
    assert ab_after[(2, 'default', 'gpt-6.2-sol')] == 36
    assert ab_after[(2, 'default', 'gpt-6.3-astra')] == ab_before[(2, 'default', 'gpt-6.3-astra')]
    assert query('SELECT weight FROM channels WHERE id=999') == '13'

    # 2. Exact rollback restores preimage
    query(rollback_sql)
    assert snap() == s

    # 3. External drift rejected without overwriting
    query("UPDATE abilities SET weight=7 WHERE channel_id=2 AND model='gpt-6.2-sol';")
    query(apply_sql, ok=False)
    assert query("SELECT weight FROM abilities WHERE channel_id=2 AND model='gpt-6.2-sol'") == '7'
    orig_w = next(a['weight'] for a in s['abilities'] if a['channel_id'] == 2 and a['model'] == 'gpt-6.2-sol')
    query(f"UPDATE abilities SET weight={orig_w} WHERE channel_id=2 AND model='gpt-6.2-sol';")

    # 4. Extra ability key rejected
    query("INSERT INTO abilities VALUES('default','unexpected',2,true,20,10);")
    query(apply_sql, ok=False)
    query("DELETE FROM abilities WHERE model='unexpected';")

    # 5. Scope validation fails closed on disabled / extra / missing / bad weight
    recs = []
    for prof in ['GPT', 'CC']:
        cids = set(policy['profiles'][prof])
        old_ab = {w.ability_key_str(w.ability_key(a)): a['weight'] for a in s['abilities'] if a['channel_id'] in cids}
        recs.append({'dry_run': True, 'applied': False, 'old_abilities': old_ab, 'system_target_abilities': dict(old_ab)})
    for case in ['disabled_ch', 'disabled_ab', 'extra', 'missing', 'weight_51', 'weight_neg']:
        bad = copy.deepcopy(s)
        rr = copy.deepcopy(recs)
        if case == 'disabled_ch':
            bad['channels'][0]['status'] = 2
        elif case == 'disabled_ab':
            bad['abilities'][0]['enabled'] = False
        elif case == 'extra':
            bad['abilities'].append(dict(bad['abilities'][0], model='unknown-model'))
        elif case == 'missing':
            bad['abilities'].pop()
        elif case == 'weight_51':
            rr[0]['system_target_abilities']['2|default|gpt-6.2-sol'] = 51
        else:
            rr[0]['system_target_abilities']['2|default|gpt-6.2-sol'] = -1
        try:
            w.validate(bad, rr)
        except ValueError:
            pass
        else:
            raise AssertionError(f'case {case} was not rejected')

    print(json.dumps({'ok': True, 'production_access': False, 'channels': 12, 'abilities': 102, 'cases_passed': 10}))
finally:
    subprocess.run([str(PG / 'pg_ctl'), '-D', str(root / 'data'), '-m', 'immediate', 'stop'], capture_output=True)
    subprocess.run(['rm', '-rf', str(root)], check=False)
