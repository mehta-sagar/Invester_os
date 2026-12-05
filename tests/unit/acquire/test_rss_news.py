"""S1-T24: news RSS feeds (second table, honest GET, 30-minute interval for news hosts); NSE/RBI/SEBI unchanged."""
from __future__ import annotations

import csv
from datetime import timedelta
from urllib.parse import urlsplit

import pytest

from _rss_helpers import (EXAMPLE_TOML, REPO, RssEnv, URL_RBI, body_of, frow, ist, scheduled_between, write_feeds)

NEWS_CSV = REPO / "config" / "rss_feeds_news.csv"
BS = "https://www.business-standard.com/rss/"
URL_MINT = "https://www.livemint.com/rss/markets"
URL_MINT2 = "https://www.livemint.com/rss/economy"
N_0900 = ist(2026, 11, 27, 9, 0, 30)
N_0915 = ist(2026, 11, 27, 9, 15, 30)
N_0930 = ist(2026, 11, 27, 9, 30, 30)
N_0945 = ist(2026, 11, 27, 9, 45, 30)


def rows():
    with NEWS_CSV.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# ------------------------------------------------------------------ the shipped news table
def test_news_table_loads_with_the_standard_loader_and_has_the_named_feeds():
    from investos.acquire.rss import load_feeds
    feeds = load_feeds(NEWS_CSV)
    by = {f.feed_id: f for f in feeds}
    assert len(feeds) == 17
    hosts = {urlsplit(f.url).hostname for f in feeds}
    assert hosts == {"www.business-standard.com", "www.livemint.com", "www.thehindubusinessline.com",
                     "www.moneycontrol.com", "economictimes.indiatimes.com"}
    assert all(f.kind == "news" for f in feeds)
    assert sum(f.url.startswith(BS) for f in feeds) == 6
    assert by["bs_markets"].url == BS + "markets-106.rss"
    assert sum("livemint.com" in f.url for f in feeds) == 3
    assert sum("thehindubusinessline.com" in f.url and f.url.endswith("/feeder/default.rss") for f in feeds) == 3
    assert sum("moneycontrol.com" in f.url for f in feeds) == 2


def test_economic_times_rows_are_on_with_sagar_confirmed_urls_and_marked_personal_use():
    # 5 Dec 21:30 IST: Sagar read the three URLs from ET rss.cms in his Chrome.
    et = {r["feed_id"]: r for r in rows() if "economictimes" in r["url"]}
    assert et["et_markets"]["url"] == "https://economictimes.indiatimes.com/market-data/rssfeeds/110737294.cms"
    assert et["et_top_stories"]["url"] == "https://economictimes.indiatimes.com/rssfeedstopstories.cms"
    assert et["et_industry"]["url"] == "https://economictimes.indiatimes.com/industry/rssfeeds/13352306.cms"
    for r in et.values():
        assert r["enabled"] == "yes" and r["status"] == "confirmed"
        assert "personal use only, no redistribution" in r["note"]


def test_the_original_table_is_untouched_by_the_news_rows():
    from investos.acquire.rss import feed_table_path, load_feeds
    from investos.core.config import load_config  # noqa: F401  (import check only)
    assert len(load_feeds(REPO / "config" / "rss_feeds.csv")) == 25


# ------------------------------------------------------------------ merged loading
def test_load_feed_set_merges_the_sibling_news_table(tmp_path):
    from investos.acquire.rss import load_feed_set
    write_feeds(tmp_path / "rss_feeds.csv", [frow("a", URL_RBI, "news", "RBI", scope="always", stale="5760")])
    write_feeds(tmp_path / "rss_feeds_news.csv", [frow("m1", URL_MINT, "news", "Mint", scope="always", stale="600")])
    assert [f.feed_id for f in load_feed_set(tmp_path / "rss_feeds.csv")] == ["a", "m1"]


def test_load_feed_set_without_a_news_table_equals_load_feeds(tmp_path):
    from investos.acquire.rss import load_feed_set, load_feeds
    p = write_feeds(tmp_path / "rss_feeds.csv", [frow("a", URL_RBI, "news", "RBI", scope="always", stale="5760")])
    assert load_feed_set(p) == load_feeds(p)


def test_load_feed_set_rejects_a_duplicate_id_across_the_two_tables(tmp_path):
    from investos.acquire.rss import FeedTableError, load_feed_set
    write_feeds(tmp_path / "rss_feeds.csv", [frow("a", URL_RBI, "news", "RBI", scope="always", stale="5760")])
    write_feeds(tmp_path / "rss_feeds_news.csv", [frow("a", URL_MINT, "news", "Mint", scope="always", stale="600")])
    with pytest.raises(FeedTableError) as ei:
        load_feed_set(tmp_path / "rss_feeds.csv")
    assert "duplicate" in str(ei.value)


def test_the_shipped_pair_loads_together_without_clashes():
    from investos.acquire.rss import load_feed_set
    assert len(load_feed_set(REPO / "config" / "rss_feeds.csv")) == 25 + 17


# ------------------------------------------------------------------ routing and interval
def test_news_hosts_route_to_the_honest_collector():
    from investos.acquire.rss import RssFeedCollector, RssNseFeedCollector, collector_class_for, load_feeds
    for f in load_feeds(NEWS_CSV):
        assert collector_class_for(f) is RssFeedCollector and collector_class_for(f) is not RssNseFeedCollector
        assert RssFeedCollector.source == "rss"


def test_interval_is_30_for_news_hosts_and_15_for_everything_else():
    from investos.acquire.rss import feed_interval_min, load_feeds
    assert all(feed_interval_min(f) == 30 for f in load_feeds(NEWS_CSV))
    for f in load_feeds(REPO / "config" / "rss_feeds.csv"):
        assert feed_interval_min(f) == 15, f.feed_id


def test_slot_helpers_keep_their_default_behaviour():
    from investos.acquire.rss import _scheduled_between
    assert _scheduled_between("20261127T0900", "20261127T1100") == scheduled_between("20261127T0900", "20261127T1100")[1:-1]


# ------------------------------------------------------------------ the cycle
def news_env(tmp_path):
    e = RssEnv(tmp_path, [frow("m1", URL_MINT, "news", "Mint", scope="always", stale="600"),
                          frow("r1", URL_RBI, "news", "RBI", scope="always", stale="5760")])
    e.serve_all(body_of(1))
    return e


def test_news_feed_is_polled_on_the_half_hour_and_the_rbi_feed_every_quarter(tmp_path):
    e = news_env(tmp_path)
    assert set(e.cycle(N_0900).polled) == {"m1", "r1"}
    r = e.cycle(N_0915)
    assert r.polled == ("r1",)                                       # NSE-style 15-minute behaviour unchanged
    assert set(e.cycle(N_0930).polled) == {"m1", "r1"}


def test_off_slot_news_feed_makes_no_request_and_writes_no_gap_or_alarm(tmp_path):
    e = news_env(tmp_path)
    e.cycle(N_0900)
    n = len([c for c in e.transport.calls if "livemint" in str(c)])
    r = e.cycle(N_0915)
    assert len([c for c in e.transport.calls if "livemint" in str(c)]) == n
    assert r.alerts == () and e.gap_lines() == []


def test_a_missed_half_hour_slot_is_a_gap_but_the_odd_quarters_are_not(tmp_path):
    e = news_env(tmp_path)
    e.cycle(N_0900)
    e.cycle(N_0945)                                                  # news feed skipped 09:45 (off slot), 09:30 never ran
    gaps = [g for g in e.gap_lines() if g["feed_id"] == "m1"]
    assert [(g["from_slot"], g["to_slot"], g["slots"]) for g in gaps] == []   # 09:45 is off-slot for m1; nothing polled
    e.cycle(ist(2026, 11, 27, 10, 0, 30))
    gaps = [g for g in e.gap_lines() if g["feed_id"] == "m1"]
    assert [(g["from_slot"], g["to_slot"], g["slots"]) for g in gaps] == [("20261127T0930", "20261127T0930", 1)]


def test_judge_feed_does_not_raise_poll_missed_between_half_hour_polls(tmp_path):
    from investos.acquire.rss import judge_feed
    e = news_env(tmp_path)
    e.cycle(N_0900)
    st = e.state("m1")
    now = ist(2026, 11, 27, 9, 31, 0)          # latest due 15-minute slot is 09:15, last ok is 09:00
    v = judge_feed(e.feed("m1"), st, now, None)
    assert not [a for a in v.alarms if a[0] == "poll_missed"]
    v2 = judge_feed(e.feed("m1"), st, ist(2026, 11, 27, 10, 31, 0), None)
    assert [a for a in v2.alarms if a[0] == "poll_missed"]           # a real miss still alarms


def test_example_toml_sets_a_host_interval_for_each_news_host():
    text = EXAMPLE_TOML.read_text(encoding="utf-8")
    for h in ("www.business-standard.com", "www.livemint.com", "www.thehindubusinessline.com",
              "www.moneycontrol.com", "economictimes.indiatimes.com"):
        assert f'"{h}"' in text, h
