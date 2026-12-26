#!/usr/bin/env python3
import copy, datetime as dt, json, tempfile, unittest
from pathlib import Path
import rb8
import weight_sql as w


def make_row(cid, model, ct=200, use_time=6.0, ttft=2.5, rtype=2, err_class=None,
             rid='r1', tok='t1', created_at=1000, end_reason='stop', pt=100,
             stream_error_class=None, frt_v2=True, timing_measured=True, chunks=5, toolish=False):
    return {
        'id': hash((cid, model, rid, created_at, rtype)) & 0x7fffffff,
        'created_at': created_at, 'type': rtype, 'channel_id': cid, 'model_name': model,
        'use_time': use_time, 'is_stream': True, 'ct': ct, 'pt': pt,
        'rid': rid, 'has_rid': True, 'tok': tok, 'error_class': err_class,
        'ttft': ttft, 'end_reason': end_reason, 'stream_error_class': stream_error_class,
        'timing_measured': timing_measured, 'frt_v2': frt_v2, 'chunks': chunks, 'toolish': toolish,
    }


def make_policy():
    return json.loads((rb8.ROOT / 'policy.json').read_text())


class TestPerModelRB8(unittest.TestCase):
    def test_blackhole_isolated_to_single_model(self):
        policy = make_policy()
        cutoff = 5000
        abilities = [
            {'channel_id': 2, 'group': 'default', 'model': 'gpt-6.2-sol', 'enabled': True, 'weight': 30, 'priority': 10},
            {'channel_id': 73, 'group': 'default', 'model': 'gpt-6.2-sol', 'enabled': True, 'weight': 30, 'priority': 10},
            {'channel_id': 2, 'group': 'default', 'model': 'gpt-6.1-terra', 'enabled': True, 'weight': 30, 'priority': 10},
            {'channel_id': 73, 'group': 'default', 'model': 'gpt-6.1-terra', 'enabled': True, 'weight': 30, 'priority': 10},
        ]
        rows = []
        # #2 and #73 both fast and healthy on gpt-6.2-sol
        for i in range(45):
            rows.append(make_row(2, 'gpt-6.2-sol', ct=300, use_time=5.0, ttft=2.0, rid=f's2-{i}', tok=f't{i%5}', created_at=4000+i))
            rows.append(make_row(73, 'gpt-6.2-sol', ct=300, use_time=5.0, ttft=2.0, rid=f's73-{i}', tok=f't{i%5}', created_at=4000+i))
        # #73 is 100% 404 channel_fault blackhole on gpt-6.1-terra (only n=12, < 30!)
        for i in range(12):
            rows.append(make_row(73, 'gpt-6.1-terra', ct=0, use_time=1.0, ttft=None, rtype=5, err_class='channel', rid=f'bh-{i}', tok=f't{i%4}', created_at=4500+i))
        for i in range(40):
            rows.append(make_row(2, 'gpt-6.1-terra', ct=300, use_time=4.0, ttft=2.0, rid=f't2-{i}', tok=f't{i%5}', created_at=4000+i))

        drows = rb8.dedup(rows)
        ms, _ = rb8.metrics_per_ability(drows, cutoff, abilities)
        cur = {w.ability_key(a): a['weight'] for a in abilities}
        tgt, rev, _ = rb8.independent_per_model(ms, drows, cur, policy, cutoff)

        # #73 gpt-6.1-terra must fast-bleed -15 (30 -> 15) despite n=12 < 30
        self.assertEqual(tgt[(73, 'default', 'gpt-6.1-terra')], 15)
        self.assertTrue(rev['73|default|gpt-6.1-terra']['blackhole_triggered'])
        # #73 gpt-6.2-sol must NOT be dragged down by gpt-6.1-terra!
        self.assertGreaterEqual(tgt[(73, 'default', 'gpt-6.2-sol')], 30)
        self.assertFalse(rev['73|default|gpt-6.2-sol']['blackhole_triggered'])

    def test_upstream_empty_reply_penalty_vs_client_gone(self):
        policy = make_policy()
        cutoff = 5000
        abilities = [
            {'channel_id': 2, 'group': 'default', 'model': 'gpt-6.3-astra', 'enabled': True, 'weight': 30, 'priority': 10},
            {'channel_id': 23, 'group': 'default', 'model': 'gpt-6.3-astra', 'enabled': True, 'weight': 40, 'priority': 10},
        ]
        rows = []
        for i in range(60):
            rows.append(make_row(2, 'gpt-6.3-astra', ct=300, use_time=6.0, ttft=2.5, rid=f'a2-{i}', tok=f't{i%5}', created_at=4000+i))
            rows.append(make_row(23, 'gpt-6.3-astra', ct=300, use_time=6.0, ttft=2.5, rid=f'a23-{i}', tok=f't{i%5}', created_at=4000+i))
        # #23 has 6 non-client_gone silent empty replies (~9.1% -> severe empty cap30!)
        for i in range(6):
            rows.append(make_row(23, 'gpt-6.3-astra', ct=0, pt=500, use_time=50.0, ttft=None, end_reason='eof', chunks=0, rid=f'emp-{i}', tok=f't{i%3}', created_at=4600+i))
        # #2 has 6 client_gone empty replies -> MUST be exempted!
        for i in range(6):
            rows.append(make_row(2, 'gpt-6.3-astra', ct=0, pt=500, use_time=10.0, ttft=None, end_reason='client_gone', chunks=0, rid=f'cg-{i}', tok=f't{i%3}', created_at=4600+i))

        drows = rb8.dedup(rows)
        ms, _ = rb8.metrics_per_ability(drows, cutoff, abilities)
        self.assertEqual(ms[(2, 'default', 'gpt-6.3-astra')]['upstream_empty'], 0)
        self.assertEqual(ms[(23, 'default', 'gpt-6.3-astra')]['upstream_empty'], 6)
        cur = {w.ability_key(a): a['weight'] for a in abilities}
        tgt, rev, _ = rb8.independent_per_model(ms, drows, cur, policy, cutoff)
        self.assertLessEqual(tgt[(23, 'default', 'gpt-6.3-astra')], 30)
        self.assertLess(rev['23|default|gpt-6.3-astra']['low_tier_suppression']['empty_mult'], 1.0)
        self.assertEqual(rev['2|default|gpt-6.3-astra']['low_tier_suppression']['empty_mult'], 1.0)

    def test_dynamic_gmm_tier_suppression_per_model(self):
        policy = make_policy()
        cutoff = 5000
        abilities = [
            {'channel_id': 2, 'group': 'default', 'model': 'gpt-6.2-sol', 'enabled': True, 'weight': 30, 'priority': 10},
            {'channel_id': 23, 'group': 'default', 'model': 'gpt-6.2-sol', 'enabled': True, 'weight': 30, 'priority': 10},
            {'channel_id': 73, 'group': 'default', 'model': 'gpt-6.2-sol', 'enabled': True, 'weight': 30, 'priority': 10},
        ]
        rows = []
        for i in range(60):
            rows.append(make_row(2, 'gpt-6.2-sol', ct=300, use_time=4.0 + (i % 3) * 0.5, ttft=1.5 + (i % 3) * 0.2, rid=f'g2-{i}', tok=f't{i%5}', created_at=4000+i))
            rows.append(make_row(23, 'gpt-6.2-sol', ct=300, use_time=4.5 + (i % 3) * 0.5, ttft=1.8 + (i % 3) * 0.2, rid=f'g23-{i}', tok=f't{i%5}', created_at=4000+i))
            # #73 much slower
            rows.append(make_row(73, 'gpt-6.2-sol', ct=300, use_time=25.0 + (i % 5) * 3.0, ttft=12.0 + (i % 4) * 2.0, rid=f'g73-{i}', tok=f't{i%5}', created_at=4000+i))
        drows = rb8.dedup(rows)
        ms, _ = rb8.metrics_per_ability(drows, cutoff, abilities)
        cur = {w.ability_key(a): a['weight'] for a in abilities}
        tgt, rev, pools = rb8.independent_per_model(ms, drows, cur, policy, cutoff)
        self.assertEqual(pools['GPT:gpt-6.2-sol']['status'], 'active')
        self.assertLess(rev['73|default|gpt-6.2-sol']['low_tier_suppression']['suppression_mult'], 0.9)
        self.assertLess(tgt[(73, 'default', 'gpt-6.2-sol')], 30)
        self.assertGreater(tgt[(2, 'default', 'gpt-6.2-sol')], 30)

    def test_unknown_alone_does_not_block_increase_and_retry_does(self):
        policy = make_policy()
        cutoff = 5000
        abilities = [
            {'channel_id': 2, 'group': 'default', 'model': 'gpt-6-sol', 'enabled': True, 'weight': 20, 'priority': 10},
            {'channel_id': 23, 'group': 'default', 'model': 'gpt-6-sol', 'enabled': True, 'weight': 20, 'priority': 10},
        ]
        rows = []
        for i in range(50):
            rows.append(make_row(2, 'gpt-6-sol', ct=300, use_time=4.0, ttft=1.5, rid=f'u2-{i}', tok=f't{i%5}', created_at=4000+i))
            rows.append(make_row(23, 'gpt-6-sol', ct=300, use_time=4.0, ttft=1.5, rid=f'u23-{i}', tok=f't{i%5}', created_at=4000+i))
        # #2 has unknown type=5 errors -> must NOT block upward move
        for i in range(3):
            rows.append(make_row(2, 'gpt-6-sol', ct=0, use_time=1.0, ttft=None, rtype=5, err_class='unknown', rid=f'unk-{i}', tok='t1', created_at=4700+i))
        # #23 has a retry_not_original (same rid appears twice on #23) -> MUST block upward move
        rows.append(make_row(23, 'gpt-6-sol', ct=0, use_time=1.0, ttft=None, rtype=5, err_class='unknown', rid='u23-0', tok='t0', created_at=3999))

        drows = rb8.dedup(rows)
        ms, _ = rb8.metrics_per_ability(drows, cutoff, abilities)
        cur = {w.ability_key(a): a['weight'] for a in abilities}
        tgt, _, _ = rb8.independent_per_model(ms, drows, cur, policy, cutoff)
        self.assertGreater(tgt[(2, 'default', 'gpt-6-sol')], 20)
        self.assertEqual(tgt[(23, 'default', 'gpt-6-sol')], 20)

    def test_small_sample_and_single_channel_hold(self):
        policy = make_policy()
        cutoff = 5000
        abilities = [
            {'channel_id': 106, 'group': 'default', 'model': 'claude-opus-4-6', 'enabled': True, 'weight': 48, 'priority': 7},
            {'channel_id': 67, 'group': 'default', 'model': 'claude-sonnet-5', 'enabled': True, 'weight': 46, 'priority': 7},
            {'channel_id': 72, 'group': 'default', 'model': 'claude-sonnet-5', 'enabled': True, 'weight': 47, 'priority': 7},
        ]
        rows = [make_row(106, 'claude-opus-4-6', ct=300, use_time=5.0, ttft=2.0, rid=f'o-{i}', tok=f't{i%5}', created_at=4000+i) for i in range(40)]
        rows += [make_row(67, 'claude-sonnet-5', ct=300, use_time=5.0, ttft=2.0, rid=f's67-{i}', tok=f't{i%5}', created_at=4000+i) for i in range(10)]
        rows += [make_row(72, 'claude-sonnet-5', ct=300, use_time=20.0, ttft=8.0, rid=f's72-{i}', tok=f't{i%5}', created_at=4000+i) for i in range(10)]
        drows = rb8.dedup(rows)
        ms, _ = rb8.metrics_per_ability(drows, cutoff, abilities)
        cur = {w.ability_key(a): a['weight'] for a in abilities}
        tgt, _, _ = rb8.independent_per_model(ms, drows, cur, policy, cutoff)
        self.assertEqual(tgt, cur)

    def test_soft_caps_channel_and_model(self):
        cur = {
            (2, 'default', 'gpt-6.2-sol'): 36,
            (26, 'default', 'gpt-6.1-terra'): 40,
            (26, 'default', 'gpt-6.2-sol'): 40,
        }
        cfgs = [{
            'soft_caps': {'2': {'cap': 30, 'enabled': True}},
            'model_soft_caps': {'26|gpt-6.1-terra': {'cap': 15, 'enabled': True}},
        }]
        capped = rb8.apply_caps_per_model(cur, cfgs, 5000)
        self.assertEqual(capped[(2, 'default', 'gpt-6.2-sol')], 30)
        self.assertEqual(capped[(26, 'default', 'gpt-6.1-terra')], 15)
        self.assertEqual(capped[(26, 'default', 'gpt-6.2-sol')], 40)

    def test_prewrite_guard_sanitized_status(self):
        policy = make_policy()
        snap = json.loads(w.BASE.read_text())
        bad_snap = copy.deepcopy(snap)
        bad_snap['abilities'].pop()
        schema = {'custom_triggers': 0, 'weights': [{'table': 'channels', 'type': 'int8'}, {'table': 'abilities', 'type': 'int8'}]}
        with self.assertRaises(rb8.PrewriteGuardError) as ctx:
            rb8.check_prewrite_guards(bad_snap, schema, None, 'abc', policy)
        self.assertEqual(ctx.exception.category, 'scope_cardinality_drift')
        with tempfile.TemporaryDirectory() as td:
            info = rb8.record_prewrite_guard_failure(Path(td), 'apply', rb8.now(), ctx.exception)
            self.assertEqual(info['stage'], 'prewrite_guard')
            self.assertFalse(info['production_write_attempted'])
            raw = (Path(td) / 'status.json').read_text()
            self.assertNotIn(snap['database_identity']['system_identifier'], raw)

    def test_table_formatting(self):
        policy = make_policy()
        snap = json.loads(w.BASE.read_text())
        ms, s62 = rb8.metrics_per_ability([], 5000, snap['abilities'])
        txt = rb8.table_per_model(snap, snap, ms, s62, policy, {}, {})
        self.assertIn('## GPT（重点 Top 3 模型）', txt)
        self.assertIn('## CC（重点 Top 3 模型）', txt)
        self.assertIn('gpt-6.2-sol', txt)
        self.assertIn('claude-opus-5-5', txt)
        self.assertIn('缺测', txt)
        self.assertIn('小样本', txt)


if __name__ == '__main__':
    unittest.main(verbosity=2)
