"""Published /data/snapshots/ paths are byte-identical copies of the source snapshots."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import publish_snapshots as ps  # noqa: E402

SRC = ROOT / "data" / "gpu_pricing" / "snapshots"


def test_every_source_snapshot_maps_to_published_path_and_index_matches(tmp_path):
    dates = ps.write_all(tmp_path)
    assert dates == ps.list_dates(SRC)
    assert dates, "expected committed daily snapshots"
    # Honest archive: list only files that exist, including known gaps.
    assert "2026-10-27" in dates and "2026-11-29" in dates
    assert "2026-11-07" not in dates and "2026-11-08" not in dates
    dest = tmp_path / "data" / "snapshots"
    published = sorted(p.stem for p in dest.glob("????-??-??.json"))
    assert published == dates
    for day in dates:
        assert (dest / f"{day}.json").read_bytes() == (SRC / f"{day}.json").read_bytes()
    index = json.loads((dest / "index.json").read_text(encoding="utf-8"))
    assert index["dates"] == dates
    assert index["count"] == len(dates)
    assert index["url_template"] == "https://thelanternworks.com/data/snapshots/{date}.json"
    assert index["attribution"] == "Lantern Works"
    # a stale published file is removed when the source no longer has that day
    (dest / "1999-01-01.json").write_text("{}")
    ps.write_all(tmp_path)
    assert not (dest / "1999-01-01.json").exists()
    assert json.loads((dest / "index.json").read_text(encoding="utf-8"))["dates"] == dates



def test_skips_symlinks_and_wrong_schema_and_impossible_dates(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    good = json.loads((SRC / "2026-11-29.json").read_text(encoding="utf-8"))
    (src / "2026-11-28.json").write_text(json.dumps(good), encoding="utf-8")
    (src / "2026-11-29.json").symlink_to(SRC / "2026-11-29.json")
    (src / "2026-11-27.json").write_text(
        json.dumps({"schema": "other", "date": "2026-11-27", "rows": []}), encoding="utf-8"
    )
    (src / "2026-13-40.json").write_text(json.dumps(good), encoding="utf-8")
    (src / "9999-99-99.json").write_text(json.dumps(good), encoding="utf-8")
    dest = tmp_path / "out"
    dates = ps.write_all(dest, src=src)
    assert dates == ["2026-11-28"]
    pub = dest / "data" / "snapshots"
    assert (pub / "2026-11-28.json").is_file()
    assert not (pub / "2026-11-28.json").is_symlink()
    assert not (pub / "2026-11-29.json").exists()
    assert not (pub / "2026-11-27.json").exists()
    assert not (pub / "2026-13-40.json").exists()
    assert not (pub / "9999-99-99.json").exists()
    assert json.loads((pub / "index.json").read_text(encoding="utf-8"))["dates"] == ["2026-11-28"]
