import hashlib
from pathlib import Path
from urllib.error import HTTPError

import pytest

from abtest_workbench import data


CSV_SAMPLE = (
    b"recency,history_segment,history,mens,womens,zip_code,newbie,channel,segment,visit,conversion,spend\r\n"
    b"9,low,50,0,1,Urban,0,Web,Womens E-Mail,1,1,10\r\n"
    b"3,low,75.30,1,0,Rural,0,Phone,No E-Mail,0,0,0\r\n"
    b"4,high,190.80,1,1,Urban,1,Multichannel,Mens E-Mail,1,0,0\r\n"
)


@pytest.fixture
def pinned_sample(monkeypatch):
    monkeypatch.setattr(data, "HILLSTROM_BYTES", len(CSV_SAMPLE))
    monkeypatch.setattr(data, "HILLSTROM_SHA256", hashlib.sha256(CSV_SAMPLE).hexdigest())
    monkeypatch.setattr(data, "HILLSTROM_SOURCE_ROWS", 3)
    return CSV_SAMPLE


def test_cached_source_keeps_only_the_named_comparison(tmp_path, monkeypatch, pinned_sample):
    (tmp_path / data.HILLSTROM_FILENAME).write_bytes(pinned_sample)

    def unexpected_network(*args):
        pytest.fail("A verified cache should never open the network")

    monkeypatch.setattr(data, "_read_url", unexpected_network)
    result = data.load_hillstrom(tmp_path)
    assert result.unit_id.tolist() == ["2", "3"]
    assert result.treatment.tolist() == [0, 1]
    assert result.outcome.tolist() == [0, 1]
    assert result.covariate.tolist() == [75.30, 190.80]
    assert result.segment.tolist() == ["Phone", "Multichannel"]
    assert result.expected_treatment_share == 0.5
    assert not result.has_chronology


def test_empty_cache_checks_robots_and_paces_public_download(tmp_path, monkeypatch, pinned_sample):
    events = []

    def read_url(url, maximum):
        events.append(url)
        if url.endswith("robots.txt"):
            raise HTTPError(url, 404, "No robots.txt", {}, None)
        assert maximum == len(pinned_sample)
        return pinned_sample

    monkeypatch.setattr(data, "_read_url", read_url)
    monkeypatch.setattr(data.time, "sleep", events.append)
    result = data.fetch_hillstrom(tmp_path)
    assert events[0].endswith("robots.txt")
    assert events[1] >= 0.5
    assert events[2] == data.HILLSTROM_URL
    assert result.read_bytes() == pinned_sample


def test_robots_disallow_never_downloads_the_csv(tmp_path, monkeypatch):
    def read_url(url, maximum):
        assert url.endswith("robots.txt")
        return b"User-agent: *\nDisallow: /\n"

    monkeypatch.setattr(data, "_read_url", read_url)
    with pytest.raises(data.DatasetError, match="robots.txt disallows"):
        data.fetch_hillstrom(tmp_path)
    assert not (tmp_path / data.HILLSTROM_FILENAME).exists()


def test_bad_download_is_rejected_without_replacing_the_existing_cache(
    tmp_path, monkeypatch, pinned_sample
):
    cache = tmp_path / data.HILLSTROM_FILENAME
    cache.write_bytes(b"previous, invalid data")

    def read_url(url, maximum):
        if url.endswith("robots.txt"):
            return b"User-agent: *\nDisallow:\n"
        return b"X" * len(pinned_sample)

    monkeypatch.setattr(data, "_read_url", read_url)
    monkeypatch.setattr(data.time, "sleep", lambda seconds: None)
    with pytest.raises(data.DatasetError, match="SHA-256"):
        data.fetch_hillstrom(tmp_path)
    assert cache.read_bytes() == b"previous, invalid data"
    assert list(tmp_path.iterdir()) == [cache]


def test_offline_cache_errors_are_actionable(tmp_path):
    with pytest.raises(data.DatasetError, match="missing"):
        data.fetch_hillstrom(tmp_path, download=False)
    (tmp_path / data.HILLSTROM_FILENAME).write_bytes(b"invalid")
    with pytest.raises(data.DatasetError, match="invalid"):
        data.fetch_hillstrom(tmp_path, download=False)


def test_publisher_csv_matches_challenge_table_if_cached():
    cache_dir = Path(__file__).resolve().parents[1] / ".cache"
    if not (cache_dir / data.HILLSTROM_FILENAME).exists():
        pytest.skip("The optional integration check needs a verified Hillstrom cache")
    sample = data.load_hillstrom(cache_dir, download=False)
    controls = sample.outcome[sample.treatment == 0]
    treated = sample.outcome[sample.treatment == 1]
    assert (len(controls), len(treated)) == (21_306, 21_307)
    assert (int(controls.sum()), int(treated.sum())) == (2_262, 3_894)
    assert set(sample.segment) == {"Phone", "Web", "Multichannel"}
    # Radcliffe (2008), Table 3, 100% row, independently published percentages.
    assert round(100 * treated.mean(), 2) == 18.28
    assert round(100 * controls.mean(), 2) == 10.62
    assert round(100 * (treated.mean() - controls.mean()), 2) == 7.66
