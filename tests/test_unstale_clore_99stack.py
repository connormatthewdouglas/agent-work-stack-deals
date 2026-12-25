"""Regression tests for SDPE-71: Clore.ai USD-Blockchain marketplace pricing and 99Stack Cloud 1-GPU collector."""
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scout'))

# Stub collect_v2 & scout_nonfatal when running in repo without /workspace/lantern-scout on sys.path
if 'collect_v2' not in sys.modules:
    _c = types.ModuleType('collect_v2')
    _c.CLORE = 'https://api.clore.ai/v1/marketplace'
    _c.CLORE_NOTE = 'unrented servers (one server may hold several GPUs), any currency'
    _c.RPURL = 'https://api.runpod.io/graphql'
    _c.OBL_URL = 'https://oblivus.com/availability/'
    _c.NOW = lambda: '2026-12-24T23:38:00Z'
    _c.feed_min_market_offers = lambda: 5
    sys.modules['collect_v2'] = _c
if 'scout_nonfatal' not in sys.modules:
    _sn = types.ModuleType('scout_nonfatal')
    _sn.mark_kept_stale = lambda r, err: dict(r, feed_status='held_probe_error', probe_error=err)
    _sn.successful_check_at = lambda r: None
    _sn.sanitize_probe_message = lambda s: s
    sys.modules['scout_nonfatal'] = _sn

import wider_gpu as w  # noqa: E402
from scripts import import_scout_wider as imp  # noqa: E402

TS = '2026-12-24T23:38:00Z'

# Inline Clore marketplace fixture modeled on live api.clore.ai/v1/marketplace schema (Dec 24 2026)
def _clore_srv(sid, gpu_str, arr, gpuram, usd_day, rented=False):
    return {
        'id': sid,
        'rented': rented,
        'gpu_array': arr,
        'specs': {'gpu': gpu_str, 'gpuram': gpuram},
        'price': {'on_demand': {'USD-Blockchain': usd_day}, 'spot': {'USD-Blockchain': round(usd_day * 0.5, 4)}},
    }

CLORE_SERVERS = [
    # 6 distinct unrented RTX 4090 machines (mix of 1x and 2x GPUs -> USD/day / 24 / gpu_count)
    _clore_srv(101, '1x NVIDIA GeForce RTX 4090', ['RTX 4090'], 24, 9.6),    # $0.4000/hr
    _clore_srv(102, '2x NVIDIA GeForce RTX 4090', ['RTX 4090', 'RTX 4090'], 24, 19.2),  # $0.4000/hr
    _clore_srv(103, '1x NVIDIA GeForce RTX 4090', ['RTX 4090'], 24, 10.8),   # $0.4500/hr
    _clore_srv(104, '1x NVIDIA GeForce RTX 4090', ['RTX 4090'], 24, 12.0),   # $0.5000/hr
    _clore_srv(105, '4x NVIDIA GeForce RTX 4090', ['RTX 4090'] * 4, 24, 57.6),  # $0.6000/hr
    _clore_srv(106, '1x NVIDIA GeForce RTX 4090', ['RTX 4090'], 24, 7.2),    # $0.3000/hr
    # Excluded RTX 4090 variants: D, Laptop, rented, wrong VRAM, heterogeneous
    _clore_srv(107, '1x NVIDIA GeForce RTX 4090 D', ['RTX 4090 D'], 24, 2.4),
    _clore_srv(108, '1x NVIDIA GeForce RTX 4090 Laptop', ['RTX 4090 Laptop'], 24, 2.4),
    _clore_srv(109, '1x NVIDIA GeForce RTX 4090', ['RTX 4090'], 24, 1.2, rented=True),
    _clore_srv(110, '1x NVIDIA GeForce RTX 4090', ['RTX 4090'], 48, 2.4),
    _clore_srv(111, '2x NVIDIA GeForce RTX 4090', ['RTX 4090', 'RTX 3090'], 24, 2.4),
    # Thin market: only 2 distinct H100 NVL machines (< 5 -> held_below_min_offers, price withheld)
    _clore_srv(201, '1x NVIDIA H100 NVL', ['H100 NVL'], 94, 30.0),
    _clore_srv(202, '1x NVIDIA H100 NVL', ['H100 NVL'], 94, 30.5),
    # Stock-only CLORE_NEW row preserved
    _clore_srv(301, '1x NVIDIA L4', ['L4'], 23, 6.0),
]

# Inline 99Stack HTML fixtures modeled on live 99stack.com product pages (Dec 24 2026)
S99_L40S_URL = 'https://www.99stack.com/products/nvme-vps-gpu-nvidia-l40s'
S99_L4_URL = 'https://www.99stack.com/products/nvme-vps-gpu-nvidia-l4'
S99_L40S_HTML = (
    '<h3 class="mt-5 mb-1">G4 gpu NVIDIA L40S (1 GPU)</h3><table><tbody>'
    '<tr id="G4-gpu-l40s-c1-64m-8c"><td><b>G4-gpu-l40s-c1-64m-8c</b></td>'
    '<td>1280 GiB</td><td>64 GB</td><td>8 vCPUs</td><td>12 TB</td>'
    '<td><b class="price_hr" style="display:none;">$1.9178 /hr</b><b class="price_mo">$1 400 /mo</b></td><td>16</td></tr>'
    '<tr id="G4-gpu-l40s-c1-128m-12c"><td><b>G4-gpu-l40s-c1-128m-12c</b></td>'
    '<td>2560 GiB</td><td>128 GB</td><td>12 vCPUs</td><td>16 TB</td>'
    '<td><b class="price_hr" style="display:none;">$2.4658 /hr</b><b class="price_mo">$1 800 /mo</b></td><td>16</td></tr>'
    '</tbody></table>'
)
S99_L4_HTML = (
    '<h3 class="mt-5 mb-1">G4 gpu NVIDIA L4 (1 GPU)</h3><table><tbody>'
    '<tr id="G4-gpu-l4-c1-64m-8c"><td><b>G4-gpu-l4-c1-64m-8c</b></td>'
    '<td>1280 GiB</td><td>64 GB</td><td>8 vCPUs</td><td>16 TB</td>'
    '<td><b class="price_hr" style="display:none;">$1.0822 /hr</b><b class="price_mo">$790 /mo</b></td><td>16</td></tr>'
    '</tbody></table>'
)
S99_DUP_AMBIGUOUS_HTML = (
    '<h3 class="mt-5 mb-1">G4 gpu NVIDIA L40S (1 GPU)</h3><table><tbody>'
    '<tr id="G4-gpu-l40s-c1-64m-8c"><td><b>G4-gpu-l40s-c1-64m-8c</b></td>'
    '<td>1280 GiB</td><td>64 GB</td><td>8 vCPUs</td><td>12 TB</td>'
    '<td><b class="price_hr">$1.9178 /hr</b></td><td>16</td></tr>'
    '<tr id="G4-gpu-l40s-c1-64m-8c"><td><b>G4-gpu-l40s-c1-64m-8c</b></td>'
    '<td>1280 GiB</td><td>64 GB</td><td>8 vCPUs</td><td>12 TB</td>'
    '<td><b class="price_hr">$3.5000 /hr</b></td><td>16</td></tr>'
    '</tbody></table>'
)


def test_clore_rows_usd_blockchain_and_guards():
    rows = w.clore_rows(CLORE_SERVERS, TS, min_machines=5)
    by_gpu = {r['gpu_model']: r for r in rows}
    # Stock-only L4 preserved
    assert by_gpu['L4']['price_usd_hr'] is None and by_gpu['L4']['unrented_servers'] == 1
    # RTX 4090: prices [0.30, 0.40, 0.40, 0.45, 0.50, 0.60] -> median 0.425, min 0.30, max 0.60
    r4090 = by_gpu['RTX 4090']
    assert r4090['vram_gb'] == 24 and r4090['feed_status'] is None
    assert r4090['offer_count'] == 6 and r4090['distinct_machines'] == 6
    assert r4090['price_usd_hr'] == 0.425 and r4090['lowest_offer_usd'] == 0.3 and r4090['highest_offer_usd'] == 0.6
    assert r4090['gpu_count'] == 1 and r4090['min_gpus'] == 1
    # H100 NVL: 2 distinct machines < 5 -> held_below_min_offers, price withheld
    h100 = by_gpu['H100 NVL']
    assert h100['feed_status'] == 'held_below_min_offers' and h100['price_usd_hr'] is None
    assert h100['distinct_machines'] == 2


def test_stack99_rows_unique_1gpu_and_duplicate_guard():
    rows = w.stack99_rows({S99_L40S_URL: S99_L40S_HTML, S99_L4_URL: S99_L4_HTML}, TS)
    by_gpu = {r['gpu_model']: r for r in rows}
    assert set(by_gpu) == {'L40S', 'L4'}
    assert by_gpu['L40S']['price_usd_hr'] == 1.9178 and by_gpu['L40S']['vram_gb'] == 48
    assert by_gpu['L40S']['source_url'] == S99_L40S_URL
    assert '$1.9178 /hr' in by_gpu['L40S']['quote_verbatim'] and 'G4-gpu-l40s-c1-64m-8c' in by_gpu['L40S']['quote_verbatim']
    assert by_gpu['L4']['price_usd_hr'] == 1.0822 and by_gpu['L4']['vram_gb'] == 24
    assert by_gpu['L4']['source_url'] == S99_L4_URL
    # Duplicate plan IDs (H100/B200-style ambiguity) fail closed and emit no row
    dup_rows = w.stack99_rows({S99_L40S_URL: S99_DUP_AMBIGUOUS_HTML}, TS)
    assert dup_rows == []


def test_import_scout_wider_merges_clore_and_99stack_preserving_affiliates():
    clore_doc = json.loads((ROOT / 'data' / 'gpu_pricing' / 'clore.json').read_text(encoding='utf-8'))
    s99_doc = json.loads((ROOT / 'data' / 'gpu_pricing' / '99stack.json').read_text(encoding='utf-8'))
    rows = w.clore_rows(CLORE_SERVERS, TS, min_machines=5) + w.stack99_rows({S99_L40S_URL: S99_L40S_HTML, S99_L4_URL: S99_L4_HTML}, TS)
    out, unres, total = imp.apply({'Clore.ai': clore_doc, '99Stack Cloud': s99_doc}, rows)
    assert total == 3  # Clore RTX 4090 + 99Stack L40S + 99Stack L4
    # Clore affiliate wiring + curated rows preserved; wider RTX 4090 imported as marketplace
    assert out['Clore.ai']['deal_id'] == 'deal-clore-ai'
    cl_wider = [r for r in out['Clore.ai']['records'] if r.get('batch') == 'wider-gpu']
    assert len(cl_wider) == 1 and cl_wider[0]['gpu'] == 'RTX 4090'
    assert cl_wider[0]['hourly_usd'] == 0.425 and cl_wider[0]['price_status'] == 'marketplace'
    assert cl_wider[0]['tier_class'] == 'marketplace' and cl_wider[0]['lowest_offer_usd'] == 0.3
    assert '$0.425/hr' in cl_wider[0]['evidence']['quote']
    # H100 NVL thin-market row stays unresolved, never imported
    assert any(u['vendor'] == 'Clore.ai' and u['gpu_model'] == 'H100 NVL' for u in unres)
    # 99Stack affiliate wiring + stale curated H100 preserved; L40S + L4 imported
    assert out['99Stack Cloud']['deal_id'] == 'deal-99stack-001'
    s99_wider = {r['gpu']: r for r in out['99Stack Cloud']['records'] if r.get('batch') == 'wider-gpu'}
    assert set(s99_wider) == {'L40S', 'L4'}
    assert s99_wider['L40S']['hourly_usd'] == 1.9178 and s99_wider['L40S']['source_url'] == S99_L40S_URL
    assert s99_wider['L4']['hourly_usd'] == 1.0822 and s99_wider['L4']['source_url'] == S99_L4_URL
    assert any(r['gpu'] == 'H100' and r.get('batch') != 'wider-gpu' for r in out['99Stack Cloud']['records'])
