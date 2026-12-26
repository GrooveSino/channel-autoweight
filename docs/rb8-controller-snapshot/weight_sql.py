#!/usr/bin/env python3
"""Per-(channel, group, model) abilities.weight-only transaction generator.
Never connects to or executes production SQL. Never modifies channels.weight."""
import argparse, copy, hashlib, json, os
from pathlib import Path

EXPECTED_SYSTEM_IDENTIFIER_MD5 = 'bcf38f1c4aef855d8bc72dc8a5adb144'
GPT_IDS = [2, 23, 73, 113, 115, 116, 117]
CC_IDS = [67, 68, 72, 106, 114]
IDS = sorted(GPT_IDS + CC_IDS)
BASE = Path('/workspace/ops/channel-weight-only/authorization/20261227-0250+0800-live102-fiberstate55432-drop26-per-model-ability-keys.json')
IDS_SQL = ','.join(str(i) for i in IDS)

QUERY = f"""SELECT jsonb_build_object(
'database_identity',jsonb_build_object('database',current_database(),'system_identifier',(SELECT system_identifier::text FROM pg_control_system())),
'channels',(SELECT jsonb_agg(to_jsonb(c) ORDER BY id) FROM (SELECT id,name,status,weight,priority,"group",models FROM channels WHERE id IN ({IDS_SQL})) c),
'abilities',(SELECT jsonb_agg(to_jsonb(a) ORDER BY channel_id,"group" COLLATE "C",model COLLATE "C") FROM (SELECT "group",model,channel_id,enabled,weight,priority FROM abilities WHERE channel_id IN ({IDS_SQL})) a))"""


def quote(s):
    return "'" + s.replace("'", "''") + "'"


def ability_key(a):
    return (int(a['channel_id']), str(a['group']), str(a['model']))


def ability_key_str(k):
    return f"{k[0]}|{k[1]}|{k[2]}"


def parse_ability_key(k):
    if isinstance(k, tuple) and len(k) == 3:
        return (int(k[0]), str(k[1]), str(k[2]))
    parts = str(k).split('|', 2)
    if len(parts) != 3:
        raise ValueError(f'invalid ability key: {k}')
    return (int(parts[0]), parts[1], parts[2])


def canon(d):
    d = copy.deepcopy(d)
    d['channels'].sort(key=lambda x: x['id'])
    d['abilities'].sort(key=lambda x: (x['channel_id'], x['group'], x['model']))
    return d


def _check_identity_and_scope(s):
    b = json.loads(BASE.read_text())
    s = canon(s)
    ident = s.get('database_identity') or {}
    sid = str(ident.get('system_identifier') or '')
    if ident.get('database') != 'newapi' or hashlib.md5(sid.encode('utf-8')).hexdigest() != EXPECTED_SYSTEM_IDENTIFIER_MD5:
        raise ValueError('database identity mismatch')
    if [x['id'] for x in s['channels']] != IDS:
        raise ValueError('channel set mismatch')
    if sorted(map(ability_key, s['abilities'])) != sorted(map(ability_key, b['abilities'])):
        raise ValueError('ability allowlist mismatch')
    for c in s['channels']:
        bc = next(x for x in b['channels'] if x['id'] == c['id'])
        if any(c[k] != bc[k] for k in ['name', 'group', 'priority', 'status']) or c['status'] != 1:
            raise ValueError('immutable channel mismatch')
    gpt_set = set(GPT_IDS)
    for a in s['abilities']:
        expected_prio = 10 if a['channel_id'] in gpt_set else 7
        if a['enabled'] is not True or a['group'] != 'default' or a['priority'] != expected_prio:
            raise ValueError('inactive or changed ability')
    return s


def validate(s, recommendations):
    """Validate snapshot and per-ability target weights.
    recommendations: list of 2 profile dicts ({dry_run: True, applied: False,
    old_abilities: {key_str: int}, system_target_abilities: {key_str: int}})."""
    s = _check_identity_and_scope(s)
    if len(recommendations) != 2:
        raise ValueError('exactly two profiles required')
    snap_ab = {ability_key(a): a for a in s['abilities']}
    target = {}
    for r, expected_cids in zip(recommendations, [set(GPT_IDS), set(CC_IDS)]):
        if r.get('dry_run') is not True or r.get('applied') is not False:
            raise ValueError('not readonly recommendation')
        t_raw = r.get('system_target_abilities')
        old_raw = r.get('old_abilities')
        if not isinstance(t_raw, dict) or not isinstance(old_raw, dict):
            raise ValueError('missing per-ability target/old map')
        wanted_keys = {k for k in snap_ab if k[0] in expected_cids}
        t = {parse_ability_key(k): v for k, v in t_raw.items()}
        if set(t) != wanted_keys:
            raise ValueError('recommendation ability set mismatch')
        for k, v in t.items():
            if type(v) is not int or not 0 <= v <= 50:
                raise ValueError('weight out of range')
            if old_raw.get(ability_key_str(k)) != snap_ab[k]['weight']:
                raise ValueError('ability weight drift since algorithm read')
        target.update(t)
    return s, target


def sql(before, after):
    """Generate transaction updating ONLY abilities.weight. Never updates channels.weight."""
    if before['channels'] != after['channels']:
        raise ValueError('channels table must remain untouched in per-model mode')
    out = [
        r"\set ON_ERROR_STOP on",
        "BEGIN;",
        "SET LOCAL lock_timeout='10s';",
        "SET LOCAL statement_timeout='30s';",
        "LOCK TABLE channels, abilities IN SHARE ROW EXCLUSIVE MODE;",
    ]
    def assertion(expected):
        val = quote(json.dumps(expected, ensure_ascii=False, separators=(',', ':')))
        return (
            "DO $weight_guard$ BEGIN IF ("
            + QUERY
            + ") IS DISTINCT FROM "
            + val
            + "::jsonb THEN RAISE EXCEPTION 'Weight-only preimage/readback mismatch: rollback'; END IF; END $weight_guard$;"
        )
    out.append(assertion(before))
    aftera = {ability_key(x): x for x in after['abilities']}
    for a in before['abilities']:
        k = ability_key(a)
        v = aftera[k]['weight']
        if a['weight'] != v:
            out.append(
                f"UPDATE abilities SET weight={v} WHERE channel_id={a['channel_id']} "
                f'AND "group"={quote(a["group"])} AND model={quote(a["model"])} AND weight={a["weight"]};'
            )
    out.extend([assertion(after), "COMMIT;"])
    return "\n".join(out) + "\n"


def build(s, recommendations, folder):
    s, t = validate(s, recommendations)
    after = copy.deepcopy(s)
    for a in after['abilities']:
        a['weight'] = t[ability_key(a)]
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    data = {
        'before.json': json.dumps(s, ensure_ascii=False, indent=2),
        'expected-after.json': json.dumps(after, ensure_ascii=False, indent=2),
        'apply.sql': sql(s, after),
        'rollback.sql': sql(after, s),
    }
    for n, body in data.items():
        fd = os.open(folder / n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
    fd = os.open(folder, os.O_RDONLY)
    os.fsync(fd)
    os.close(fd)
    return {
        'channel_changes': 0,
        'ability_changes': sum(a['weight'] != t[ability_key(a)] for a in s['abilities']),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--snapshot-sql', action='store_true')
    p.add_argument('--snapshot')
    p.add_argument('--gpt')
    p.add_argument('--cc')
    p.add_argument('--out')
    a = p.parse_args()
    if a.snapshot_sql:
        print("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL statement_timeout='30s'; " + QUERY + "; ROLLBACK;")
        return
    print(json.dumps(build(
        json.loads(Path(a.snapshot).read_text()),
        [json.loads(Path(a.gpt).read_text()), json.loads(Path(a.cc).read_text())],
        a.out,
    )))


if __name__ == '__main__':
    main()
