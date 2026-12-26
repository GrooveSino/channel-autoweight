#!/usr/bin/env python3
"""RB8 per-(channel, model) abilities.weight-only controller (schema v2).
Reads live telemetry in REPEATABLE READ READ ONLY, evaluates per-model pools
with dynamic 3-component GMM-EM tiering, blackhole fast-bleed, and upstream
empty-reply penalties, and writes ONLY abilities.weight (never channels.weight)."""
import argparse, copy, datetime as dt, fcntl, hashlib, json, math, os, statistics, subprocess, sys
from pathlib import Path
import weight_sql as w

ROOT = Path('/workspace/ops/rb8-v2-20261125')
HOME = Path('/workspace/ops/channel-weight-only')
ZONE = dt.timezone(dt.timedelta(hours=8))
CONFIGS = [
    Path('/workspace/reports/ops/channel-autoweight-go/config.json'),
    Path('/workspace/reports/ops/channel-autoweight-claude/config.json'),
]
SSH = [
    'ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=15',
    'fiberstate-reverix', 'sudo', '-n', '-u', 'postgres', 'psql', '-X', '-qAt',
    '-h', '/var/run/postgresql-personal', '-p', '55432', '-d', 'newapi', '-v', 'ON_ERROR_STOP=1',
]


def now():
    return dt.datetime.now(ZONE).isoformat()


def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def atomic(p, data):
    t = Path(str(p) + '.tmp')
    fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2) if not isinstance(data, str) else data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(t, p)


def save(p, data):
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2) if not isinstance(data, str) else data)
        f.flush()
        os.fsync(f.fileno())


def classify_export_error(exc):
    if isinstance(exc, subprocess.TimeoutExpired):
        return 'ssh_or_psql_timeout'
    if isinstance(exc, json.JSONDecodeError):
        return 'invalid_export_json'
    s = str(exc).lower()
    if 'statement timeout' in s or 'canceling statement due to statement timeout' in s:
        return 'db_statement_timeout'
    if 'ssh:' in s or 'connection timed out' in s or 'could not resolve hostname' in s or 'connection closed' in s:
        return 'ssh_transport_failed'
    if 'psql:' in s or 'could not connect' in s or 'password' in s or 'sudo:' in s:
        return 'psql_or_sudo_failed'
    return 'readonly_export_failed'


def psql(sql, timeout=90):
    try:
        r = subprocess.run(SSH, input=sql, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f'psql timeout after {timeout}s') from exc
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or 'psql failed')[-1000:])
    return r.stdout.strip()


def record_export_failure(folder, mode, started, exc):
    info = {
        'mode': mode, 'state': 'failed', 'stage': 'readonly_export',
        'started': started, 'failed_at': now(),
        'failure_category': classify_export_error(exc),
        'production_write_attempted': False,
        'uncertain_latch_set': (HOME / 'UNCERTAIN.json').exists(),
        'authorized_by': ['pt70u', 'pt125u'],
    }
    atomic(folder / 'status.json', info)
    return info


class PrewriteGuardError(RuntimeError):
    def __init__(self, category, message, drift_summary=None):
        super().__init__(message)
        self.category = category
        self.drift_summary = drift_summary


def summarize_snapshot_drift(prior_snap, live_snap, expected_ch=13, expected_ab=110):
    live_ch = {c['id']: c for c in live_snap.get('channels', [])}
    live_ab = {w.ability_key(a): a for a in live_snap.get('abilities', [])}
    summary = {
        'expected_channels': expected_ch, 'observed_channels': len(live_ch),
        'expected_abilities': expected_ab, 'observed_abilities': len(live_ab),
    }
    if prior_snap:
        prior_ch = {c['id']: c for c in prior_snap.get('channels', [])}
        prior_ab = {w.ability_key(a): a for a in prior_snap.get('abilities', [])}
        summary['expected_channels'] = len(prior_ch)
        summary['expected_abilities'] = len(prior_ab)
        changed = []
        for cid in sorted(set(prior_ch) | set(live_ch)):
            o, n = prior_ch.get(cid), live_ch.get(cid)
            if o is None:
                changed.append({'id': cid, 'name': n.get('name'), 'fields': ['added']})
            elif n is None:
                changed.append({'id': cid, 'name': o.get('name'), 'fields': ['removed']})
            else:
                fields = [k for k in ('name', 'status', 'weight', 'priority', 'models') if o.get(k) != n.get(k)]
                if fields:
                    changed.append({'id': cid, 'name': n.get('name'), 'fields': fields})
        added = [{'channel_id': k[0], 'group': k[1], 'model': k[2]} for k in sorted(set(live_ab) - set(prior_ab))]
        removed = [{'channel_id': k[0], 'group': k[1], 'model': k[2]} for k in sorted(set(prior_ab) - set(live_ab))]
        summary['changed_channels'] = changed
        summary['added_abilities_count'] = len(added)
        summary['removed_abilities_count'] = len(removed)
        summary['added_abilities'] = added
        summary['removed_abilities'] = removed
    return summary


def check_prewrite_guards(before, schema, prior, cfghash, policy):
    exp_ch = int(policy.get('expected_channels', len(w.IDS)))
    exp_ab = int(policy.get('expected_abilities', 110))
    prior_snap = prior['snapshot'] if (prior and prior.get('schema_version') == 2) else None
    if len(before['channels']) != exp_ch or len(before['abilities']) != exp_ab:
        raise PrewriteGuardError(
            'scope_cardinality_drift',
            f"scope cardinality drift: expected {exp_ch}/{exp_ab}, observed {len(before['channels'])}/{len(before['abilities'])}",
            summarize_snapshot_drift(prior_snap, before, exp_ch, exp_ab),
        )
    if not (schema['custom_triggers'] == 0 and len(schema['weights']) == 2 and all(v['type'] == 'int8' for v in schema['weights'])):
        raise PrewriteGuardError('schema_guard_failed', 'schema guard failed: unexpected triggers or weight column types')
    if prior is not None and prior.get('schema_version') == 2:
        if prior['snapshot'] != before:
            raise PrewriteGuardError(
                'manual_or_config_drift',
                'manual/config/key drift: stop',
                summarize_snapshot_drift(prior_snap, before, exp_ch, exp_ab),
            )
        if prior['config_sha256'] != cfghash:
            raise PrewriteGuardError('operator_config_changed', 'operator config changed: stop for review')


def record_prewrite_guard_failure(folder, mode, started, err):
    info = {
        'mode': mode, 'state': 'failed', 'stage': 'prewrite_guard',
        'started': started, 'failed_at': now(),
        'failure_category': getattr(err, 'category', 'unknown_prewrite_guard_failure'),
        'production_write_attempted': False,
        'uncertain_latch_set': (HOME / 'UNCERTAIN.json').exists(),
        'authorized_by': ['pt70u', 'pt125u'],
    }
    if getattr(err, 'drift_summary', None) is not None:
        info['drift_summary'] = err.drift_summary
    atomic(folder / 'status.json', info)
    return info


READ = "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL statement_timeout='30s'; " + w.QUERY + '; ROLLBACK;'


def export_sql():
    ids_sql = w.IDS_SQL
    return rf"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL statement_timeout='30s';
WITH raw AS (
 SELECT id,created_at,type,channel_id,model_name,use_time,is_stream,coalesce(completion_tokens,0) ct,coalesce(prompt_tokens,0) pt,
 md5(coalesce(nullif(btrim(request_id),''),'missing:'||id::text)) rid,coalesce(btrim(request_id),'')<>'' has_rid,
 md5(token_id::text) tok,
 CASE WHEN other ~ '^\s*\{{' THEN other::jsonb ELSE '{{}}'::jsonb END oj,
 CASE WHEN type=5 AND (
   content ILIKE '%currently busy%' OR content ILIKE '%server is busy%' OR content ILIKE '%service is busy%'
   OR content ILIKE '%overloaded%' OR content ILIKE '%timed out%' OR content ILIKE '%Concurrency limit exceeded%'
   OR content ILIKE '%Too many pending requests%' OR content ILIKE '%rate limit exceeded%'
   OR content ILIKE '%Model service temporarily limited%' OR content ILIKE '%Model service temporarily unavailable%'
   OR content ILIKE '%temporarily unavailable%' OR content ILIKE '%Model service access failed%'
   OR content ILIKE '%Upstream request failed%' OR content ILIKE '%Upstream access forbidden%'
   OR content ILIKE '%Upstream authentication failed%' OR content ILIKE '%Model connection interrupted%'
   OR content ILIKE '%Stream read interrupted%' OR content ILIKE '%Response interrupted%'
   OR content ILIKE '%An error occurred while processing your request%'
   OR content ILIKE '%model_not_found%' OR content ILIKE '%is not available for this group%'
   OR content ILIKE '%model_capacity_exhausted%' OR content ILIKE '%Billing service%'
   OR content ILIKE '%connection reset by peer%'
   OR (content ILIKE '%unsupported_value%' AND content ILIKE '%is not supported with the%')
   OR content ~ 'status_code=(408|429|5[0-9][0-9])'
 ) THEN 'channel'
 WHEN type=5 AND (
   content ILIKE '%client_gone%' OR content ILIKE '%Client connection closed%' OR content ILIKE '%cancel%'
   OR content ILIKE '%Unknown parameter:%' OR content ILIKE '%Unsupported parameter:%'
   OR content ILIKE '%Missing required parameter:%' OR content ILIKE '%Invalid value:%'
   OR content ILIKE '%Input must be a list%' OR content ILIKE '%Invalid request parameters%'
   OR content ILIKE '%Tool result is missing call_id%' OR content ILIKE '%Adaptive thinking required%'
   OR content ILIKE '%exceeds the context window%' OR content ILIKE '%Invalid input image file%'
   OR content ILIKE '%客户端发来的请求格式有误%' OR content ILIKE '%rejected by the safety system%'
   OR content ILIKE '%危险指令片段%' OR content ILIKE '%Model safety restriction%'
   OR content ILIKE '%flagged for possible cybersecurity risk%' OR content ILIKE '%Please check the request parameters%'
   OR content ILIKE '%Invalid parameters.%' OR content ILIKE '%No tool call found for function call output%'
   OR content ILIKE '%unsupported image format%' OR content ILIKE '%Invalid `signature` in `thinking` block%'
   OR content ILIKE '%does not support reasoning effort%' OR content ILIKE '%does not support this model; version%'
   OR content ~ 'status_code=4[0-9][0-9]'
 ) THEN 'client'
 WHEN type=5 THEN 'unknown' ELSE NULL END error_class
 FROM logs WHERE channel_id IN ({ids_sql}) AND type IN (2,5)
 AND created_at>=extract(epoch FROM now())::bigint-3600 AND created_at<extract(epoch FROM now())::bigint
 AND coalesce(token_id,0) NOT IN (0,38,1305,1318)
), safe AS (
 SELECT id,created_at,type,channel_id,model_name,use_time,is_stream,ct,pt,rid,has_rid,tok,error_class,
 CASE WHEN (oj->>'frt_version')='2' AND (oj->>'frt') ~ '^[0-9]+(\.[0-9]+)?$' THEN (oj->>'frt')::float/1000.0 END ttft,
 oj->'stream_status'->>'end_reason' end_reason,
 CASE WHEN type=2 AND ct=0 AND (oj->'stream_status'->>'status')='error' AND coalesce(oj->'stream_status'->>'end_reason','') NOT IN ('client_gone','client_cancel','cancelled','canceled') THEN
  CASE WHEN coalesce(oj->'stream_status'->>'end_error','') ~* '(currently busy|server is busy|service is busy|overloaded|timed out|concurrency limit exceeded|too many pending requests|rate limit exceeded|temporarily limited|temporarily unavailable|access failed|upstream request failed|upstream http/2 stream failed|upstream response stream|upstream stream interrupted|response interrupted|upstream authentication failed|upstream access forbidden|model connection interrupted|stream read interrupted|an error occurred while processing your request|connection reset by peer)' THEN 'channel'
  WHEN coalesce(oj->'stream_status'->>'end_error','') ~* '(client_gone|client connection closed|cancel|exceeds the context window|requires call_id|unknown parameter:|unsupported parameter:|invalid value:|invalid request parameters|flagged for possible cybersecurity risk|model safety restriction|please check the request parameters|invalid parameters\.|no tool call found for function call output|unsupported image format|does not support reasoning effort)' THEN 'client'
  ELSE 'unknown' END
 ELSE NULL END stream_error_class,
 (oj->>'content_timing_measured') IN ('true','t') timing_measured,
 (oj->>'frt_version')='2' frt_v2,
 CASE WHEN (oj->>'content_chunks') ~ '^[0-9]+$' THEN (oj->>'content_chunks')::int END chunks,
 (EXISTS(SELECT 1 FROM jsonb_object_keys(oj) k WHERE k ~* '(tool|function_call|structured)')) toolish
 FROM raw
)
SELECT jsonb_build_object('cutoff',extract(epoch FROM now())::bigint,'checked_at',now(),
 'snapshot',({w.QUERY}),
 'schema',jsonb_build_object('weights',(SELECT jsonb_agg(jsonb_build_object('table',table_name,'type',udt_name)) FROM information_schema.columns WHERE table_schema='public' AND table_name IN ('channels','abilities') AND column_name='weight'),
 'constraints',(SELECT jsonb_agg(jsonb_build_object('table',conrelid::regclass::text,'definition',pg_get_constraintdef(oid))) FROM pg_constraint WHERE conrelid IN ('public.channels'::regclass,'public.abilities'::regclass)),
 'custom_triggers',(SELECT count(*) FROM pg_trigger WHERE tgrelid IN ('public.channels'::regclass,'public.abilities'::regclass) AND NOT tgisinternal),
 'log_columns',(SELECT jsonb_agg(column_name ORDER BY ordinal_position) FROM information_schema.columns WHERE table_schema='public' AND table_name='logs')),
 'rows',coalesce((SELECT jsonb_agg(to_jsonb(s) ORDER BY created_at,id) FROM safe s),'[]'::jsonb)); ROLLBACK;
"""


def percentile(v, q):
    if not v:
        return None
    v = sorted(v)
    at = (len(v) - 1) * q
    i = int(at)
    return v[i] + (v[min(i + 1, len(v) - 1)] - v[i]) * (at - i)


def finite(v):
    return type(v) in (float, int) and math.isfinite(v)


def normalized(v):
    if not finite(v):
        raise ValueError('non-finite/missing normalization')
    return round(max(0.0, min(1.0, v)), 3)


def mapped(v):
    return None if v is None else int(math.floor(normalized(v) * 50 + 0.5))


def is_client_disconnect(r):
    return r.get('end_reason') in ('client_gone', 'client_cancel', 'cancelled', 'canceled')


def classify(r, attempts):
    if not r['has_rid']:
        return 'unknown'
    if r['type'] == 5:
        return {'channel': 'channel_fault', 'client': 'client'}.get(r['error_class'], 'unknown')
    if r['ct'] > 0:
        return 'success' if attempts == 1 else 'retry_not_original'
    if is_client_disconnect(r):
        return 'client'
    if r.get('stream_error_class') in ('channel', 'client'):
        return 'channel_fault' if r['stream_error_class'] == 'channel' else 'client'
    if r.get('toolish'):
        return 'unknown'
    if r.get('frt_v2') and r.get('timing_measured') and r.get('chunks') == 0 and r['pt'] > 0 and r.get('end_reason') in ('eof', 'complete', 'stop', '', None):
        return 'explicit_empty'
    return 'unknown'


def dedup(rows):
    counts = {}
    latest = {}
    for r in rows:
        key = (r['channel_id'], r['rid'])
        counts[key] = counts.get(key, 0) + 1
        k = key + (r['type'],)
        if k not in latest or (r['created_at'], r['id']) > (latest[k]['created_at'], latest[k]['id']):
            latest[k] = r
    out = []
    for r in latest.values():
        x = dict(r)
        x['class'] = classify(x, counts[(x['channel_id'], x['rid'])])
        out.append(x)
    return out


def metrics_per_ability(rows, cutoff, abilities):
    by_cm = {}
    sol62_by_ch = {}
    for r in rows:
        by_cm.setdefault((r['channel_id'], r['model_name']), []).append(r)
        if r['type'] == 2 and r['ct'] >= 50 and r['use_time'] >= 3 and r['is_stream'] is not False and r.get('model_name') == 'gpt-6.2-sol':
            sol62_by_ch.setdefault(r['channel_id'], []).append(r['ct'] / (r['use_time'] + 0.5))
    ch_sol62 = {
        cid: {'n': len(vs), 'mean': statistics.mean(vs) if vs else None}
        for cid, vs in sol62_by_ch.items()
    }
    result = {}
    for a in abilities:
        k = w.ability_key(a)
        cid, _grp, model = k
        rr = by_cm.get((cid, model), [])
        ok = [r for r in rr if r['class'] == 'success']
        consume = [r for r in rr if r['type'] == 2 and r['ct'] > 0]
        tt = [r['ttft'] for r in consume if finite(r.get('ttft')) and r['ttft'] > 0]
        ee = [r['use_time'] for r in consume if finite(r.get('use_time')) and r['use_time'] >= 0]
        speed = [r['ct'] / (r['use_time'] + 0.5) for r in consume if r['ct'] >= 50 and r['use_time'] >= 3 and r['is_stream'] is not False]
        classes = {c: sum(r['class'] == c for r in rr) for c in ['success', 'channel_fault', 'client', 'explicit_empty', 'unknown', 'retry_not_original']}
        upstream_empty = sum(
            1 for r in rr
            if r['type'] == 2 and r['ct'] == 0 and r['pt'] > 0
            and not is_client_disconnect(r) and not r.get('toolish')
        )
        recent = [r for r in rr if r['created_at'] >= cutoff - 600]
        faults = classes['channel_fault'] + classes['explicit_empty']
        den = len(ok) + faults
        tokens = {}
        for r in ok:
            tokens[r['tok']] = tokens.get(r['tok'], 0) + 1
        ok_plus_empty = len(ok) + upstream_empty
        result[k] = {
            'n': len(rr),
            'error': sum(r['type'] == 5 for r in rr),
            'classes': classes,
            'success_n': len(ok),
            'ttft_n': len(tt),
            'ttft_p50': percentile(tt, 0.5),
            'ttft_p90': percentile(tt, 0.9),
            'e2e_n': len(ee),
            'e2e_p50': percentile(ee, 0.5),
            'e2e_p90': percentile(ee, 0.9),
            'tps_n': len(speed),
            'tps_mean': statistics.mean(speed) if speed else None,
            'faults': faults,
            'fault_den': den,
            'fault_rate': faults / den if den else None,
            'recent_faults': sum(r['class'] in ('channel_fault', 'explicit_empty') for r in recent),
            'upstream_empty': upstream_empty,
            'empty_rate': upstream_empty / ok_plus_empty if ok_plus_empty else 0.0,
            'tokens': len(tokens),
            'top_share': max(tokens.values()) / sum(tokens.values()) if tokens else None,
        }
    return result, ch_sol62


def matched_for_model(rows, model, cids, min_n):
    cells = {}
    cid_set = set(cids)
    for r in rows:
        if r['model_name'] != model or r['channel_id'] not in cid_set or r['class'] != 'success' or r['ct'] < 50 or r['use_time'] < 3:
            continue
        band = int(math.log2(max(1, r['ct'] / 50)))
        key = (r['is_stream'], band)
        cells.setdefault(key, {}).setdefault(r['channel_id'], []).append(r)
    ratios = {cid: {'matched_e2e': [], 'ttft': [], 'e2e_tps': []} for cid in cids}
    ns = {cid: 0 for cid in cids}
    for cell in cells.values():
        rich = {cid: v for cid, v in cell.items() if len(v) >= min_n}
        if len(rich) < 2:
            continue
        med = {cid: statistics.median(r['use_time'] * 1000 / r['ct'] for r in v) for cid, v in rich.items()}
        best = min(med.values())
        for cid, v in rich.items():
            if best > 0:
                ratios[cid]['matched_e2e'].append(best / med[cid])
                ns[cid] += len(v)
        tts = {cid: [r['ttft'] for r in v if finite(r.get('ttft')) and r['ttft'] > 0] for cid, v in rich.items()}
        tts = {cid: v for cid, v in tts.items() if len(v) >= min_n}
        if len(tts) >= 2:
            bt = min(statistics.median(v) for v in tts.values())
            for cid, v in tts.items():
                ratios[cid]['ttft'].append(bt / statistics.median(v))
        speeds = {cid: statistics.mean(r['ct'] / (r['use_time'] + 0.5) for r in v) for cid, v in rich.items()}
        bs = max(speeds.values())
        if bs > 0:
            for cid, v in speeds.items():
                ratios[cid]['e2e_tps'].append(v / bs)
    return {
        cid: {
            'quality': statistics.mean(ratios[cid]['matched_e2e']) if ratios[cid]['matched_e2e'] else None,
            'components': {k: statistics.mean(v) for k, v in ratios[cid].items() if v},
            'n': ns[cid],
            'cells': len(ratios[cid]['matched_e2e']),
        }
        for cid in cids
    }


def robust_stats(vals, min_scale=0.15):
    med = statistics.median(vals)
    mad = statistics.median(abs(x - med) for x in vals)
    iqr = (percentile(vals, 0.75) - percentile(vals, 0.25)) if len(vals) >= 4 else 0.0
    return med, max(1.4826 * mad, 0.25 * iqr, min_scale)


def gmm3_1d(xs, ws=None, max_iter=60, tol=1e-5, min_var=0.04):
    n = len(xs)
    if n < 30:
        return None
    if ws is None:
        ws = [1.0] * n
    wsum = sum(ws)
    if wsum <= 0:
        return None
    q15, q50, q85 = percentile(xs, 0.15), percentile(xs, 0.50), percentile(xs, 0.85)
    if q85 - q15 < 1e-6:
        return None
    mu = [q15, q50, q85]
    mean_x = sum(w_i * x for w_i, x in zip(ws, xs)) / wsum
    pool_var = sum(w_i * ((x - mean_x) ** 2) for w_i, x in zip(ws, xs)) / wsum
    var = [max(pool_var * 0.25, min_var)] * 3
    pi = [1.0 / 3.0] * 3
    prev_ll = None
    resp = [[0.0, 0.0, 0.0] for _ in range(n)]
    LOG2PI = math.log(2.0 * math.pi)
    for _ in range(max_iter):
        ll = 0.0
        for i, x in enumerate(xs):
            lws = [math.log(max(pi[k], 1e-9)) - 0.5 * (LOG2PI + math.log(var[k]) + ((x - mu[k]) ** 2) / var[k]) for k in range(3)]
            m = max(lws)
            exps = [math.exp(lw - m) for lw in lws]
            s = sum(exps)
            ll += ws[i] * (m + math.log(s))
            resp[i] = [e / s for e in exps]
        nk = [sum(ws[i] * resp[i][k] for i in range(n)) for k in range(3)]
        for k in range(3):
            if nk[k] < 1e-6:
                continue
            pi[k] = max(nk[k] / wsum, 1e-3)
            mu[k] = sum(ws[i] * resp[i][k] * xs[i] for i in range(n)) / nk[k]
            var[k] = max(sum(ws[i] * resp[i][k] * ((xs[i] - mu[k]) ** 2) for i in range(n)) / nk[k], min_var)
        sp = sum(pi)
        pi = [p / sp for p in pi]
        if prev_ll is not None and abs(ll - prev_ll) < tol * max(1.0, abs(ll)):
            break
        prev_ll = ll
    order = sorted(range(3), key=lambda k: mu[k])
    mu = [mu[k] for k in order]
    var = [var[k] for k in order]
    pi = [pi[k] for k in order]
    resp = [[r[order[0]], r[order[1]], r[order[2]]] for r in resp]
    def log_w(x, k):
        return math.log(max(pi[k], 1e-9)) - 0.5 * (LOG2PI + math.log(var[k]) + ((x - mu[k]) ** 2) / var[k])
    def boundary(k0, k1):
        lo, hi = mu[k0], mu[k1]
        if hi - lo < 1e-6:
            return round((lo + hi) / 2.0, 4)
        for _ in range(32):
            mid = (lo + hi) / 2.0
            if log_w(mid, k1) - log_w(mid, k0) >= 0:
                hi = mid
            else:
                lo = mid
        return round((lo + hi) / 2.0, 4)
    return {
        'mu': [round(m, 4) for m in mu],
        'var': [round(v, 4) for v in var],
        'pi': [round(p, 4) for p in pi],
        'boundaries': [boundary(0, 1), boundary(1, 2)],
        'resp': resp,
    }


def dynamic_tiers_for_model(rows, model, cids, policy):
    cfg = policy.get('dynamic_tiers', {})
    empty_ch = lambda: {
        cid: {'n': 0, 'high': None, 'mid': None, 'low': None, 'tier_score': None, 'tier_ratio': None, 'excess_low': 0.0, 'z_low': 0.0, 'suppression_mult': 1.0}
        for cid in cids
    }
    if not cfg.get('enabled', False):
        return {'status': 'disabled', 'pool_n': 0, 'pool_summary': {'status': 'disabled', 'pool_n': 0}, 'channels': empty_ch()}
    min_pool = int(cfg.get('min_pool_n', 30))
    min_ch = int(cfg.get('min_channel_n', 20))
    min_st = int(cfg.get('min_stratum_n', 10))
    min_sc = float(cfg.get('min_log_scale', 0.15))
    w_t = float(cfg.get('ttft_weight', 0.55))
    w_e = float(cfg.get('e2e_weight', 0.45))
    clip_lo, clip_hi = cfg.get('score_clip', [-4.0, 6.0])
    cid_set = set(cids)
    ok = [
        r for r in rows
        if r['model_name'] == model and r['channel_id'] in cid_set and r['class'] == 'success'
        and finite(r.get('use_time')) and r['use_time'] >= 0
    ]
    if len(ok) < min_pool:
        return {'status': 'abstain_small_pool', 'pool_n': len(ok), 'pool_summary': {'status': 'abstain_small_pool', 'pool_n': len(ok)}, 'channels': empty_ch()}
    by_c, all_e, all_t = {}, [], []
    ch_counts = {}
    for r in ok:
        ch_counts[r['channel_id']] = ch_counts.get(r['channel_id'], 0) + 1
        xe = math.log1p(max(0.0, float(r['use_time'])))
        cb = int(math.log2(max(1.0, r['ct'] / 50.0))) if r['ct'] >= 50 else 0
        by_c.setdefault(cb, []).append(xe)
        all_e.append(xe)
        if finite(r.get('ttft')) and r['ttft'] > 0:
            all_t.append(math.log1p(float(r['ttft'])))
    c_stats = {k: robust_stats(v, min_sc) for k, v in by_c.items() if len(v) >= min_st}
    e_pool = robust_stats(all_e, min_sc)
    t_pool = robust_stats(all_t, min_sc) if len(all_t) >= min_st else None
    scores, ws = [], []
    balanced = bool(cfg.get('channel_balanced_fit', True))
    avg_n = len(ok) / max(1, len(ch_counts))
    for r in ok:
        xe = math.log1p(max(0.0, float(r['use_time'])))
        cb = int(math.log2(max(1.0, r['ct'] / 50.0))) if r['ct'] >= 50 else 0
        med_e, sc_e = c_stats.get(cb) or e_pool
        ze = (xe - med_e) / sc_e
        if finite(r.get('ttft')) and r['ttft'] > 0 and t_pool is not None:
            xt = math.log1p(float(r['ttft']))
            med_t, sc_t = t_pool
            zt = (xt - med_t) / sc_t
            s = (w_t * zt + w_e * ze) / (w_t + w_e)
        else:
            s = ze
        scores.append(max(clip_lo, min(clip_hi, s)))
        ws.append(avg_n / ch_counts[r['channel_id']] if (balanced and ch_counts[r['channel_id']] >= min_ch) else 1.0)
    fit = gmm3_1d(scores, ws=ws, max_iter=int(cfg.get('gmm_max_iter', 60)), tol=float(cfg.get('gmm_tol', 1e-5)), min_var=float(cfg.get('gmm_min_var', 0.04)))
    if not fit:
        return {'status': 'abstain_degenerate', 'pool_n': len(ok), 'pool_summary': {'status': 'abstain_degenerate', 'pool_n': len(ok)}, 'channels': empty_ch()}
    resp = fit['resp']
    ch = {}
    for cid in cids:
        idxs = [i for i, r in enumerate(ok) if r['channel_id'] == cid]
        n_c = len(idxs)
        if n_c == 0:
            ch[cid] = {'n': 0, 'high': None, 'mid': None, 'low': None, 'tier_score': None, 'tier_ratio': None, 'excess_low': 0.0, 'z_low': 0.0, 'suppression_mult': 1.0}
            continue
        ph = sum(resp[i][0] for i in idxs) / n_c
        pm = sum(resp[i][1] for i in idxs) / n_c
        pl = sum(resp[i][2] for i in idxs) / n_c
        ch[cid] = {'n': n_c, 'high': round(ph, 4), 'mid': round(pm, 4), 'low': round(pl, 4), 'tier_score': round(ph + 0.5 * pm, 4), 'tier_ratio': None, 'excess_low': 0.0, 'z_low': 0.0, 'suppression_mult': 1.0}
    eligible = [cid for cid in cids if ch[cid]['n'] >= min_ch]
    ref_low = None
    best_low = None
    if len(eligible) >= 2:
        lows = sorted(ch[cid]['low'] for cid in eligible)
        ref_low = statistics.median(lows)
        best_low = lows[0]
        best_score = max(ch[cid]['tier_score'] for cid in eligible)
        sup_k = float(cfg.get('suppression_k', 5.0))
        sup_min = float(cfg.get('suppression_min_mult', 0.2))
        z_center = float(cfg.get('suppression_z_center', 2.0))
        z_slope = float(cfg.get('suppression_z_slope', 1.5))
        for cid in eligible:
            pl = ch[cid]['low']
            n_c = ch[cid]['n']
            excess = max(0.0, pl - ref_low)
            gap_best = max(0.0, pl - best_low)
            se = math.sqrt(max(ref_low * (1.0 - ref_low), 0.02) / n_c)
            z_low = excess / se if se > 0 else 0.0
            sig = 1.0 / (1.0 + math.exp(-z_slope * (z_low - z_center))) if excess > 0 else 0.0
            rel_excess = excess / max(1.0 - ref_low, 0.25)
            rel_gap = gap_best / max(1.0 - best_low, 0.25)
            mult = max(sup_min, math.exp(-sup_k * sig * (0.6 * rel_excess + 0.4 * rel_gap)))
            ch[cid]['excess_low'] = round(excess, 4)
            ch[cid]['z_low'] = round(z_low, 2)
            ch[cid]['tier_ratio'] = round(ch[cid]['tier_score'] / best_score, 4) if best_score > 0 else None
            ch[cid]['suppression_mult'] = round(mult, 4)
    tier_ttft = [[], [], []]
    tier_e2e = [[], [], []]
    for i, r in enumerate(ok):
        t = max(range(3), key=lambda k: resp[i][k])
        tier_e2e[t].append(r['use_time'])
        if finite(r.get('ttft')) and r['ttft'] > 0:
            tier_ttft[t].append(r['ttft'])
    pool_summary = {
        'status': 'active', 'pool_n': len(ok), 'ttft_n': len(all_t),
        'gmm_mu': fit['mu'], 'gmm_pi': fit['pi'], 'score_boundaries': fit['boundaries'],
        'ref_low': round(ref_low, 4) if ref_low is not None else None,
        'best_low': round(best_low, 4) if best_low is not None else None,
        'tier_ttft_median_s': [round(statistics.median(v), 2) if v else None for v in tier_ttft],
        'tier_e2e_median_s': [round(statistics.median(v), 2) if v else None for v in tier_e2e],
    }
    return {'status': 'active', 'pool_n': len(ok), 'pool_summary': pool_summary, 'channels': ch}


def independent_per_model(ms, rows, current_abilities, policy, cutoff):
    target = dict(current_abilities)
    review = {}
    pool_summaries = {}
    fc = policy['fault']
    ec = policy.get('empty_reply', {})
    cid_to_profile = {}
    for prof, ids in policy['profiles'].items():
        for cid in ids:
            cid_to_profile[cid] = prof

    pools = {}
    for k in sorted(current_abilities):
        cid, grp, model = k
        prof = cid_to_profile[cid]
        pools.setdefault((prof, model), []).append(k)

    for (profile, model), keys in sorted(pools.items()):
        cids = sorted(k[0] for k in keys)
        mm = matched_for_model(rows, model, cids, policy['min_common_stratum_n']) if len(cids) >= 2 else {
            cid: {'quality': None, 'components': {}, 'n': 0, 'cells': 0} for cid in cids
        }
        dt_res = dynamic_tiers_for_model(rows, model, cids, policy) if len(cids) >= 2 else {
            'status': 'single_channel_model', 'pool_n': 0,
            'pool_summary': {'status': 'single_channel_model', 'pool_n': 0},
            'channels': {cid: {'n': 0, 'high': None, 'mid': None, 'low': None, 'tier_score': None, 'tier_ratio': None, 'excess_low': 0.0, 'z_low': 0.0, 'suppression_mult': 1.0} for cid in cids},
        }
        pool_summaries[f"{profile}:{model}"] = dt_res['pool_summary']

        for k in keys:
            cid, grp, _m = k
            m = ms[k]
            old = current_abilities[k]
            components = dict(mm[cid]['components'])
            tc = dt_res['channels'][cid]
            if tc.get('tier_ratio') is not None and 'tier_quality' in policy['components']:
                components['tier_quality'] = tc['tier_ratio']
            reasons = []
            q = None
            raw = None
            q0_raw = None
            q0_sup = None
            final = old

            empty_mult = 1.0
            empty_severe = False
            ok_plus_empty = m['success_n'] + m['upstream_empty']
            if ok_plus_empty >= ec.get('min_ok_n', 20) and m['empty_rate'] >= ec.get('penalty_start_rate', 0.01):
                slope = float(ec.get('penalty_slope', 8.0))
                min_em = float(ec.get('min_mult', 0.35))
                empty_mult = round(max(min_em, 1.0 - min(1.0 - min_em, m['empty_rate'] * slope)), 4)
                reasons.append(f"upstream empty-reply penalty x{empty_mult:.3f} ({m['upstream_empty']}/{ok_plus_empty}, {m['empty_rate']*100:.2f}%)")
            if m['upstream_empty'] >= ec.get('severe_min_count', 5) and m['empty_rate'] >= ec.get('severe_rate', 0.05):
                empty_severe = True

            is_blackhole = (
                m['fault_den'] >= fc.get('blackhole_min_n', 10)
                and m['fault_rate'] is not None
                and m['fault_rate'] >= fc.get('blackhole_rate', 0.80)
            )
            is_high_fault = (
                not is_blackhole
                and m['fault_den'] >= fc.get('high_fault_min_n', 20)
                and m['fault_rate'] is not None
                and m['fault_rate'] >= fc.get('high_fault_rate', 0.25)
            )

            if is_blackhole:
                step = int(fc.get('blackhole_step', 15))
                final = max(0, old - step)
                reasons.append(f"single-model blackhole fast-bleed -{step} (confirmed faults {m['faults']}/{m['fault_den']}, {m['fault_rate']*100:.1f}%)")
            elif is_high_fault:
                step = int(fc.get('high_fault_step', 10))
                final = min(int(fc.get('cap_weight', 30)), max(0, old - step))
                reasons.append(f"single-model high-fault fast-drop -{step} (confirmed faults {m['faults']}/{m['fault_den']}, {m['fault_rate']*100:.1f}%)")
            else:
                concentrated = not (m['tokens'] >= 3 and m['top_share'] is not None and m['top_share'] <= 0.5)
                diversity_ok = (profile == 'GPT') or not concentrated
                if len(cids) < 2:
                    reasons.append('single-channel model: hold')
                elif m['success_n'] >= policy['min_real_success'] and diversity_ok and len(components) >= 2 and mm[cid]['n'] >= policy['min_latency_n']:
                    weights = policy['components']
                    q0_raw = sum(weights[ck] * cv for ck, cv in components.items()) / sum(weights[ck] for ck in components)
                    tier_mult = tc['suppression_mult']
                    q0_sup = q0_raw * tier_mult * empty_mult
                    conf = m['success_n'] / (m['success_n'] + policy['confidence_k'])
                    q = normalized(conf * q0_sup + (1.0 - conf) * old / 50.0)
                    raw = mapped(q)
                    step = policy['max_performance_step']
                    final = max(old - step, min(old + step, raw))
                    reasons.append('per-model pool independent score')
                    if tier_mult < 0.99:
                        reasons.append(f"dynamic low-tier suppression x{tier_mult:.3f} (low={tc['low']*100:.1f}%, excess={tc['excess_low']*100:.1f}%, z={tc['z_low']:.2f})")
                    if profile == 'GPT' and concentrated:
                        reasons.append('token concentration observed (observational only for GPT per pt117u)')
                else:
                    reasons.append('sparse/small-sample/missing matched data: hold')

            severe_fault = (
                m['fault_den'] >= fc['severe_min_n']
                and m['faults'] >= fc['severe_min_count']
                and m['fault_rate'] is not None
                and m['fault_rate'] >= fc['severe_rate']
            ) or (m['recent_faults'] >= fc['recent_min_count'])
            if severe_fault:
                final = min(final, int(fc.get('cap_weight', 30)), old)
                reasons.append('channel-fault protection cap30 & no-increase')
            if empty_severe:
                final = min(final, int(ec.get('severe_cap_weight', 30)), old)
                reasons.append('severe upstream empty-reply cap30 & no-increase')
            if m['classes']['retry_not_original']:
                final = min(final, old)
                reasons.append('rescue/retry evidence blocks increases')

            target[k] = int(max(0, min(50, final)))
            review[w.ability_key_str(k)] = {
                'profile': profile,
                'channel_id': cid,
                'group': grp,
                'model': model,
                'old_weight': old,
                'independent_normalized_reference': q,
                'independent_mapping': raw,
                'components': components,
                'matched': mm[cid],
                'tier_shares': {'n': tc['n'], 'high': tc['high'], 'mid': tc['mid'], 'low': tc['low'], 'tier_score': tc['tier_score'], 'tier_ratio': tc['tier_ratio']},
                'low_tier_suppression': {
                    'excess_low': tc['excess_low'], 'z_low': tc['z_low'], 'suppression_mult': tc['suppression_mult'],
                    'empty_mult': empty_mult, 'upstream_empty': m['upstream_empty'], 'empty_rate': round(m['empty_rate'], 4),
                    'q0_before_suppression': round(q0_raw, 4) if q0_raw is not None else None,
                    'q0_after_suppression': round(q0_sup, 4) if q0_sup is not None else None,
                },
                'blackhole_triggered': is_blackhole,
                'high_fault_triggered': is_high_fault,
                'final_target': target[k],
                'reasons': reasons,
            }
    return target, review, pool_summaries


def apply_caps_per_model(target, configs, cutoff):
    out = dict(target)
    for cfg in configs:
        for cid_s, cap in cfg.get('soft_caps', {}).items():
            if not cid_s.isdigit() or not isinstance(cap, dict) or cap.get('enabled', True) is False:
                continue
            if cap.get('until') and dt.datetime.fromisoformat(cap['until']).timestamp() <= cutoff:
                continue
            v = cap['cap']
            if type(v) is not int or not 0 <= v <= 50:
                raise ValueError('invalid operator cap')
            cid_i = int(cid_s)
            for k in list(out):
                if k[0] == cid_i:
                    out[k] = min(out[k], v)
        for mk, cap in cfg.get('model_soft_caps', {}).items():
            if not isinstance(cap, dict) or cap.get('enabled', True) is False:
                continue
            if cap.get('until') and dt.datetime.fromisoformat(cap['until']).timestamp() <= cutoff:
                continue
            v = cap['cap']
            if type(v) is not int or not 0 <= v <= 50:
                raise ValueError('invalid operator model cap')
            parts = mk.split('|', 1)
            if len(parts) == 2 and parts[0].isdigit():
                cid_i, mod = int(parts[0]), parts[1]
                for k in list(out):
                    if k[0] == cid_i and k[2] == mod:
                        out[k] = min(out[k], v)
    return out


def build_tx(before, target, policy):
    recs = []
    for prof in ['GPT', 'CC']:
        cids = set(policy['profiles'][prof])
        old_ab = {w.ability_key_str(w.ability_key(a)): a['weight'] for a in before['abilities'] if a['channel_id'] in cids}
        tgt_ab = {w.ability_key_str(k): v for k, v in target.items() if k[0] in cids}
        recs.append({'dry_run': True, 'applied': False, 'old_abilities': old_ab, 'system_target_abilities': tgt_ab})
    w.validate(before, recs)
    after = copy.deepcopy(before)
    for a in after['abilities']:
        a['weight'] = target[w.ability_key(a)]
    assert before['channels'] == after['channels'], 'channels must remain untouched'
    for a, b in zip(before['abilities'], after['abilities']):
        assert {k: v for k, v in a.items() if k != 'weight'} == {k: v for k, v in b.items() if k != 'weight'}
    sql = w.sql(before, after)
    rollback = w.sql(after, before)
    for line in sql.splitlines():
        if line.startswith('UPDATE '):
            assert line.startswith('UPDATE abilities SET weight='), f'unexpected UPDATE: {line}'
    return after, sql, rollback


def table_per_model(before, after, ms, ch_sol62, policy, review, pool_summaries):
    ch_names = {c['id']: c['name'] for c in before['channels']}
    old_ab = {w.ability_key(a): a['weight'] for a in before['abilities']}
    new_ab = {w.ability_key(a): a['weight'] for a in after['abilities']}
    lines = []

    def val(v):
        return '缺测' if v is None else f'{v:.2f}'

    def pct_s(v):
        return '缺测' if v is None else f'{v*100:.1f}%'

    def fmt_row(k):
        cid, _grp, model = k
        m = ms[k]
        rate = 100.0 * m['error'] / m['n'] if m['n'] else None
        s62 = ch_sol62.get(cid, {'n': 0, 'mean': None})
        if model == 'gpt-6.2-sol':
            tps_txt = f"{val(m['tps_mean'])}; n={m['tps_n']}（gpt-6.2-sol）"
        else:
            tps_txt = f"{val(m['tps_mean'])}; n={m['tps_n']}；gpt-6.2-sol {val(s62['mean'])}; n={s62['n']}"
        tag = ' 小样本' if m['n'] < 30 else ''
        empty_note = f" 空回{m['upstream_empty']}" if m['upstream_empty'] > 0 else ''
        return (
            f"|#{cid} {ch_names[cid]}|{model}|{old_ab[k]}→{new_ab[k]}|"
            f"{val(m['ttft_p50'])}/{val(m['ttft_p90'])}; n={m['ttft_n']}|"
            f"{val(m['e2e_p50'])}/{val(m['e2e_p90'])}|"
            f"{tps_txt}|"
            f"{m['error']}/{m['n']} ({val(rate)}%){empty_note}{tag}|"
        )

    for prof in ['GPT', 'CC']:
        cids = set(policy['profiles'][prof])
        focus = policy.get('focus_models', {}).get(prof, [])
        lines.append(f"## {prof}（重点 Top 3 模型）")
        lines.append('|编号及实际渠道名|模型|旧→新权重|首字p50/p90(s)与n|端到端耗时p50/p90(s)|平均端到端token/s与n|错误/总请求(率)|')
        lines.append('|---|---|---|---|---|---|---|')
        for fm in focus:
            fkeys = sorted(k for k in old_ab if k[0] in cids and k[2] == fm)
            for k in fkeys:
                lines.append(fmt_row(k))
        other_keys = sorted(
            (k for k in old_ab if k[0] in cids and k[2] not in focus and (old_ab[k] != new_ab[k] or ms[k]['n'] > 0)),
            key=lambda x: (x[2], x[0]),
        )
        if other_keys:
            lines.append('')
            lines.append(f"### {prof} 其他模型（有变动或当窗有流量）")
            lines.append('|编号及实际渠道名|模型|旧→新权重|首字p50/p90(s)与n|端到端耗时p50/p90(s)|平均端到端token/s与n|错误/总请求(率)|')
            lines.append('|---|---|---|---|---|---|---|')
            for k in other_keys:
                lines.append(fmt_row(k))
        lines.append('')

    lines.append('### 分模型动态号池质量分层（3分量 GMM-EM 软占比，无写死阈值）')
    for pk, ps in sorted(pool_summaries.items()):
        prof, model = pk.split(':', 1)
        is_focus = model in policy.get('focus_models', {}).get(prof, [])
        if ps.get('status') == 'active':
            tt_m = '/'.join(val(x) for x in ps.get('tier_ttft_median_s', []))
            ee_m = '/'.join(val(x) for x in ps.get('tier_e2e_median_s', []))
            lines.append(f"- **{prof} / {model}**（n={ps['pool_n']}，低质量基准中位 {pct_s(ps.get('ref_low'))}，高/中/低中位：TTFT {tt_m}s，E2E {ee_m}s）：")
            for k in sorted(old_ab):
                if k[2] == model and k[0] in policy['profiles'][prof]:
                    rv = review.get(w.ability_key_str(k), {})
                    ts = rv.get('tier_shares', {})
                    ls = rv.get('low_tier_suppression', {})
                    if ts.get('n', 0) > 0:
                        sup_txt = f"，超额低质量 +{ls['excess_low']*100:.1f}% (z={ls['z_low']:.2f})，压制×{ls['suppression_mult']:.3f}" if ls.get('suppression_mult', 1.0) < 0.99 else "，无低质量压制"
                        em_txt = f"，空回惩罚×{ls['empty_mult']:.3f} ({ls['upstream_empty']}条)" if ls.get('empty_mult', 1.0) < 0.999 else ""
                        lines.append(f"  - #{k[0]} {ch_names[k[0]]}（n={ts['n']}）：高 {pct_s(ts['high'])} / 中 {pct_s(ts['mid'])} / 低 {pct_s(ts['low'])}{sup_txt}{em_txt}")
        elif is_focus:
            lines.append(f"- **{prof} / {model}**：{ps.get('status', 'unavailable')}（n={ps.get('pool_n', 0)}，跳过动态分层压制）")

    return '\n'.join(lines) + '\n'


def verify_install():
    manifest = json.loads((ROOT / 'manifest.json').read_text())
    for name, h in manifest['sha256'].items():
        assert digest(name) == h, 'installed artifact drift: ' + name
    return manifest


def review_schedule(ordinal):
    baseline = 48
    interval = 10
    return {
        'ten_round_review_due': ordinal > baseline and (ordinal - baseline) % interval == 0,
        'next_review_at': baseline + ((max(ordinal, baseline) - baseline) // interval + 1) * interval,
    }


def record_ledger(folder, result):
    path = HOME / 'learning/state.json'
    lock = open(path.with_name('state.lock'), 'a')
    fcntl.flock(lock, fcntl.LOCK_EX)
    s = json.loads(path.read_text())
    key = str(folder)
    if key not in s['rounds']:
        ordinal = len(s['rounds']) + 1
        s['rounds'][key] = {
            'run_id': folder.name,
            'started': result['started'],
            'outcome': 'verified_write' if result['applied'] else 'verified_noop',
            'applied': result['applied'],
            'evidence': [str(folder / 'result.json')],
            'ordinal': ordinal,
            'registered_at': now(),
            'improvement': {
                'commit': result['main_sha'],
                'note': 'RB8 per-(channel, model) abilities.weight controller (schema v2)',
            },
        }
    atomic(path, s)
    return {'ordinal': s['rounds'][key]['ordinal'], **review_schedule(s['rounds'][key]['ordinal'])}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--preflight', action='store_true')
    p.add_argument('--apply', action='store_true')
    a = p.parse_args()
    if a.preflight == a.apply:
        p.error('specify exactly one of --preflight or --apply')
    verify_install()
    if (HOME / 'UNCERTAIN.json').exists():
        sys.exit('UNCERTAIN.json present: manual readback required')
    lock = open(HOME / 'round.lock', 'a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit('round.lock busy')

    started = now()
    policy = json.loads((ROOT / 'policy.json').read_text())
    cfgs = [json.loads(c.read_text()) for c in CONFIGS]
    cfghash = hashlib.sha256(b''.join(c.read_bytes() for c in CONFIGS)).hexdigest()
    folder = HOME / 'runs' / ('rb8-' + dt.datetime.now(ZONE).strftime('%Y%m%d-%H%M%S+0800'))
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    mode = 'apply' if a.apply else 'preflight'
    atomic(folder / 'status.json', {'mode': mode, 'state': 'started', 'started': started, 'authorized_by': ['pt70u', 'pt125u']})

    try:
        data = json.loads(psql(export_sql()))
    except Exception as exc:
        info = record_export_failure(folder, mode, started, exc)
        print(json.dumps(info, ensure_ascii=False), file=sys.stderr)
        sys.exit(f"readonly export failed ({info['failure_category']}): see {folder / 'status.json'}")

    before = w.canon(data['snapshot'])
    schema = data['schema']
    save(folder / 'readonly-export.json', {'cutoff': data['cutoff'], 'checked_at': data['checked_at'], 'schema': schema, 'row_count': len(data['rows'])})
    controller = ROOT / 'STATE.json'
    prior = json.loads(controller.read_text()) if controller.exists() else None
    try:
        check_prewrite_guards(before, schema, prior, cfghash, policy)
    except PrewriteGuardError as err:
        info = record_prewrite_guard_failure(folder, mode, started, err)
        print(json.dumps(info, ensure_ascii=False), file=sys.stderr)
        sys.exit(f"prewrite guard failed ({info['failure_category']}): {err}; see {folder / 'status.json'}")

    rows = dedup([r for r in data['rows'] if r['created_at'] >= data['cutoff'] - policy['window_seconds']])
    ms, ch_sol62 = metrics_per_ability(rows, data['cutoff'], before['abilities'])
    current_abilities = {w.ability_key(ab): ab['weight'] for ab in before['abilities']}
    target, review, pool_summaries = independent_per_model(ms, rows, current_abilities, policy, data['cutoff'])
    target = apply_caps_per_model(target, cfgs, data['cutoff'])
    after, sql, rollback = build_tx(before, target, policy)

    achanged = sum(a['weight'] != b['weight'] for a, b in zip(before['abilities'], after['abilities']))
    applied = False
    actual = before

    save(folder / 'before.json', before)
    save(folder / 'expected-after.json', after)
    save(folder / 'apply.sql', sql)
    save(folder / 'rollback.sql', rollback)
    save(folder / 'independent-review.json', {'review': review, 'pool_summaries': pool_summaries})

    if a.apply and achanged > 0:
        atomic(HOME / 'UNCERTAIN.json', {'run': str(folder), 'started': started, 'status': 'write_in_progress'})
        atomic(folder / 'status.json', {'mode': 'apply', 'state': 'write_in_progress', 'started': started})
        psql(sql)
        applied = True
        actual = w.canon(json.loads(psql(READ)))
        assert actual == after, 'independent post-commit readback mismatch'
        atomic(folder / 'status.json', {'mode': 'apply', 'state': 'verified_write', 'finished': now()})
    else:
        atomic(folder / 'status.json', {'mode': mode, 'state': 'verified_noop' if a.apply else 'preflight_ok', 'finished': now()})

    report = table_per_model(before, actual if a.apply else after, ms, ch_sol62, policy, review, pool_summaries)
    save(folder / 'tables.md', report)

    changed_list = [
        {'channel_id': k[0], 'group': k[1], 'model': k[2], 'old': current_abilities[k], 'new': target[k]}
        for k in sorted(current_abilities) if current_abilities[k] != target[k]
    ]
    result = {
        'state': 'verified',
        'schema_version': 2,
        'granularity': 'per_channel_model',
        'mode': 'run' if a.apply else 'check-only',
        'applied': applied,
        'started': started,
        'finished': now(),
        'authorized_by': ['pt70u', 'pt125u'],
        'main_sha': policy['main_sha'],
        'manifest_sha256': digest(ROOT / 'manifest.json'),
        'window_start': dt.datetime.fromtimestamp(data['cutoff'] - policy['window_seconds'], ZONE).isoformat(),
        'window_end': dt.datetime.fromtimestamp(data['cutoff'], ZONE).isoformat(),
        'managed_channels': len(before['channels']),
        'managed_abilities': len(before['abilities']),
        'channel_changes': 0,
        'ability_changes': achanged,
        'changed_abilities': changed_list,
        'only_ability_weight_changed': True,
        'cache_effect_verified': False,
        'run_dir': str(folder),
    }
    save(folder / 'result.json', result)
    if a.apply:
        atomic(controller, {
            'schema_version': 2,
            'snapshot': actual,
            'config_sha256': cfghash,
            'last_verified_at': result['finished'],
            'last_run': str(folder),
            'main_sha': policy['main_sha'],
        })
        ledger = record_ledger(folder, result)
        save(folder / 'ledger.json', ledger)
        result['ledger'] = ledger
        if applied:
            assert json.loads((HOME / 'UNCERTAIN.json').read_text())['run'] == str(folder)
            (HOME / 'UNCERTAIN.json').unlink()
    print(json.dumps(result, ensure_ascii=False))
    print(report)


if __name__ == '__main__':
    main()
