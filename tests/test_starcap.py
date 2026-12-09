import datetime as dt
import random
import re
import importlib.machinery
import importlib.util
import pathlib

import pytest

_path = pathlib.Path(__file__).resolve().parent.parent / "starcap"
_loader = importlib.machinery.SourceFileLoader("starcap", str(_path))
_spec = importlib.util.spec_from_loader("starcap", _loader)
sc = importlib.util.module_from_spec(_spec)
_loader.exec_module(sc)


def test_parse_size_units():
    assert sc.parse_size("20G") == 20 * 2**30
    assert sc.parse_size("25M") == 25 * 2**20
    assert sc.parse_size("1.5GB") == int(1.5 * 2**30)


@pytest.mark.parametrize("bad", ["", "lots", "-5G", "5X"])
def test_parse_size_rejects_garbage(bad):
    with pytest.raises(ValueError):
        sc.parse_size(bad)


def test_cycle_start_same_month_and_previous_month():
    assert sc.cycle_start(dt.date(2026, 10, 15), 11) == dt.date(2026, 10, 11)
    assert sc.cycle_start(dt.date(2026, 10, 5), 11) == dt.date(2026, 9, 11)
    assert sc.cycle_start(dt.date(2026, 1, 5), 11) == dt.date(2025, 12, 11)


def test_cycle_start_clamps_short_month():
    assert sc.cycle_start(dt.date(2026, 2, 28), 31) == dt.date(2026, 2, 28)
    assert sc.cycle_start(dt.date(2026, 3, 1), 31) == dt.date(2026, 2, 28)


def test_cycle_day_out_of_range_raises():
    with pytest.raises(ValueError):
        sc.cycle_start(dt.date(2026, 3, 1), 0)


def test_counter_delta_normal_first_read_and_reset():
    assert sc.counter_delta(None, 500) == 0
    assert sc.counter_delta(100, 500) == 400
    assert sc.counter_delta(900, 50) == 50  # interface re-created


def test_roll_usage_resets_only_on_new_cycle():
    u = {"cycle": "2026-10-01", "rx": 5, "tx": 6, "warned": [0.5], "last_rx": 9, "last_tx": 9}
    assert sc.roll_usage(u, dt.date(2026, 10, 1)) is u
    fresh = sc.roll_usage(u, dt.date(2026, 11, 1))
    assert (fresh["rx"], fresh["tx"], fresh["warned"]) == (0, 0, [])
    assert fresh["last_rx"] == 9  # keep the counter baseline so nothing double counts


def test_decide_mode():
    assert sc.decide_mode(False, 10**12, 1) == "off"
    assert sc.decide_mode(True, 5, 10) == "normal"
    assert sc.decide_mode(True, 10, 10) == "over"


def test_new_warnings_fire_once_each():
    assert sc.new_warnings(85, 100, []) == [0.5, 0.8]
    assert sc.new_warnings(85, 100, [0.5, 0.8]) == []
    assert sc.new_warnings(100, 100, [0.5, 0.8]) == [1.0]


def test_nft_rules_carry_thresholds():
    rules = sc.nft_rules(dict(sc.DEFAULTS))
    assert f"ct reply bytes > {25 * 2**20}" in rules
    assert "0x00080000" in rules  # tailscale socket exempt


def test_prune_warnings_rearms_after_bump():
    assert sc.prune_warnings(85, 200, [0.5, 0.8, 1.0]) == []
    assert sc.prune_warnings(85, 100, [0.5, 0.8, 1.0]) == [0.5, 0.8]


def test_allowance_paces_budget_over_cycle_days():
    # Oct has 31 days: day 1 gets 1/31, the last day the whole budget.
    assert sc.allowance(3100, dt.date(2026, 10, 1), 1) == 100
    assert sc.allowance(3100, dt.date(2026, 10, 11), 1) == 1100
    assert sc.allowance(3100, dt.date(2026, 10, 31), 1) == 3100


def test_allowance_uses_this_cycles_length_and_adds_bump():
    # cycle_day 15: Feb 15 - Mar 15 is 28 days in 2027.
    assert sc.allowance(2800, dt.date(2027, 2, 15), 15) == 100
    assert sc.allowance(2800, dt.date(2027, 3, 14), 15, extra=50) == 2850


def test_cycle_bounds_clamps_day_31_into_short_months():
    assert sc.cycle_bounds(dt.date(2027, 2, 10), 31) == (dt.date(2027, 1, 31), dt.date(2027, 2, 28))


def test_parse_hostport_rejects_missing_port():
    assert sc.parse_hostport("192.168.100.1:9200") == ("192.168.100.1", 9200)
    with pytest.raises(ValueError):
        sc.parse_hostport("192.168.100.1")


def _cfg(**capped):
    cfg = dict(sc.DEFAULTS, iface="wlan0")
    cfg["capped_when"] = capped
    return cfg


def test_capped_when_always_skips_probes(monkeypatch):
    monkeypatch.setattr(sc, "current_ssid", lambda dev: pytest.fail("probed"))
    assert sc.on_capped_network(_cfg(always=True))


def test_capped_when_ssid_matches_case_insensitively(monkeypatch):
    monkeypatch.setattr(sc, "current_ssid", lambda dev: "STARLINK-5G")
    assert sc.on_capped_network(_cfg(ssid_contains=["starlink"]))
    monkeypatch.setattr(sc, "current_ssid", lambda dev: "HomeWiFi")
    assert not sc.on_capped_network(_cfg(ssid_contains=["starlink"]))


def test_parse_until_accepts_days_and_dates_and_rejects_past():
    today = dt.date(2026, 10, 25)
    assert sc.parse_until("30d", today) == dt.date(2026, 11, 24)
    assert sc.parse_until("2026-11-24", today) == dt.date(2026, 11, 24)
    for bad in ("0d", "2026-10-25", "soon"):
        with pytest.raises(ValueError):
            sc.parse_until(bad, today)


def test_pause_expires_on_its_date_without_resume():
    cfg = {"paused_until": "2026-11-24"}
    assert sc.paused_until(cfg, dt.date(2026, 11, 23)) == dt.date(2026, 11, 24)
    assert sc.paused_until(cfg, dt.date(2026, 11, 24)) is None
    assert sc.paused_until({"paused_until": None}, dt.date(2026, 11, 1)) is None


def test_tick_while_paused_neither_counts_nor_shapes(monkeypatch):
    calls = []
    monkeypatch.setattr(sc, "iface_of", lambda cfg: "wlan0")
    monkeypatch.setattr(sc, "on_capped_network", lambda cfg: True)
    monkeypatch.setattr(sc, "read_counters", lambda dev: (5000, 5000))
    monkeypatch.setattr(sc, "apply", lambda mode, cfg: calls.append(mode))
    monkeypatch.setattr(sc, "teardown", lambda cfg: calls.append("teardown"))
    cfg = dict(sc.DEFAULTS, paused_until=(dt.date.today() + dt.timedelta(days=3)).isoformat())
    usage = {"cycle": sc.cycle_start(dt.date.today(), 1).isoformat(), "rx": 0, "tx": 0,
             "warned": [], "last_rx": 1000, "last_tx": 1000, "last_dev": "wlan0"}
    usage, applied = sc.tick(usage, cfg, applied=("normal",))
    assert usage["rx"] == usage["tx"] == 0
    assert applied is None and calls == ["teardown"]


def test_exempt_flow_is_stamped_from_both_ends_before_the_threshold_check():
    entry = {"to": "100.64.0.5", "udp": [47998, 47999, 48000]}
    rules = sc.nft_rules(dict(sc.DEFAULTS, exempt=[entry]))
    out_chain, pre_chain = rules.split("chain out {")[1], rules.split("chain pre {")[1]
    stamp = "ct mark set ct mark or 0x2"
    assert f"ip daddr 100.64.0.5 udp dport {{ 47998, 47999, 48000 }} {stamp}" in out_chain
    assert f"ip saddr 100.64.0.5 udp sport {{ 47998, 47999, 48000 }} {stamp}" in pre_chain
    # The stamp must land before classify reads the mark, or the first packet past the threshold turns heavy.
    # (Match on the port, not on the stamp text: the Tailscale socket rule above it ends the same way.)
    assert out_chain.index("udp dport {") < out_chain.index("jump classify")
    assert pre_chain.index("udp sport {") < pre_chain.index("jump classify")


def test_no_exempt_rules_by_default():
    rules = sc.nft_rules(dict(sc.DEFAULTS))
    assert "dport" not in rules and "sport" not in rules


def test_exempt_entry_can_name_a_prefix_and_tcp():
    rules = sc.nft_rules(dict(sc.DEFAULTS, exempt=[{"to": "100.64.0.0/10", "tcp": [22]}]))
    assert "ip daddr 100.64.0.0/10 tcp dport { 22 } ct mark set" in rules
    assert "ip saddr 100.64.0.0/10 tcp sport { 22 } ct mark set" in rules


def test_exempt_entry_ipv6_uses_ip6_matches():
    rules = sc.nft_rules(dict(sc.DEFAULTS, exempt=[{"to": "fd7a:115c:a1e0::1", "udp": [53]}]))
    assert "ip6 daddr fd7a:115c:a1e0::1 udp dport { 53 } ct mark set ct mark or 0x2" in rules
    assert "ip6 saddr fd7a:115c:a1e0::1 udp sport { 53 } ct mark set ct mark or 0x2" in rules
    assert " ip daddr" not in rules


@pytest.mark.parametrize("bad", [
    {"udp": [53]},                        # no address
    {"to": "1.1.1.1; }", "udp": [53]},    # nft syntax smuggled into the address
    {"to": "desktop.lan", "udp": [53]},   # a name: nft would look it up while loading
    {"to": 3232235521, "udp": [53]},      # an int parses as an address
    {"to": b"1.1.1.1", "udp": [53]},      # so do packed bytes
    {"to": "10.0.0.5", "udp": ["53"]},    # ports must be ints
    {"to": "10.0.0.5", "udp": [0]},
    {"to": "10.0.0.5", "udp": [65536]},
    {"to": "10.0.0.5", "udp": [53.0]},
    {"to": "10.0.0.5", "udp": [True]},
    {"to": "10.0.0.5", "udp": 53},
    {"to": "10.0.0.5", "udp": None},
    {"to": "10.0.0.5", "udp": []},        # nothing to match
    {"to": "10.0.0.5", "tcp": "22"},
    {"to": "10.0.0.5", "tcp": ("22",)},
    {"to": "10.0.0.5"},                   # no ports at all
    {"to": "fe80::1%eth0", "udp": [53]},
    {"to": "1.1.1.1\n;", "udp": [53]},
    "desktop.lan", [53], None, 5, "x;y", "",
])
def test_exempt_entry_rejects_anything_but_an_address_and_ports(bad):
    with pytest.raises(ValueError):
        sc.exempt_rules({"exempt": [bad]})


@pytest.mark.parametrize("exempt", [{}, "100.64.0.5", 5, True])
def test_exempt_list_rejects_non_lists(exempt):
    with pytest.raises(ValueError):
        sc.exempt_rules({"exempt": exempt})


def test_exempt_rules_survive_arbitrary_config_values():
    """Seeded fuzz with no extra dependency: the ruleset is loaded as root, so any JSON-shaped
    value must either raise ValueError or come out built from a parsed address and port numbers."""
    rng = random.Random(20261130)
    atoms = [None, True, False, 0, 53, 47998, 65535, 65536, -1, 3.0, "53", "1.1.1.1", "100.64.0.5",
             "100.64.0.0/10", "fd7a::1", "desktop.lan", "1.1.1.1; }", "}", "", "x\n;y", "0x35", "１.１.１.１"]

    def value(depth=0):
        if depth >= 3 or rng.random() < 0.6:
            return rng.choice(atoms)
        if rng.random() < 0.5:
            return [value(depth + 1) for _ in range(rng.randint(0, 3))]
        return {rng.choice(["to", "udp", "tcp", "x", ""]): value(depth + 1) for _ in range(rng.randint(0, 3))}

    shape = re.compile(r"(ip|ip6) (daddr|saddr) [0-9a-f.:]+(/\d+)? (udp|tcp) (dport|sport) \{ [0-9]+(, [0-9]+)* \} "
                       r"ct mark set ct mark or 0x2")
    raised = built = 0
    for _ in range(5000):
        entry = value()
        if rng.random() < 0.5:  # stay near the valid shape so the building path is exercised too
            entry = {"to": rng.choice(atoms + ["10.0.0.0/8", "192.168.1.30", "fd7a:115c:a1e0::1"]),
                     "udp": rng.choice(atoms + [[53], [53, 54], [47998], [1, 65535]])}
        try:
            rules = sc.exempt_rules({"exempt": [entry]})
        except ValueError:
            raised += 1
            continue
        assert all(shape.fullmatch(rule) for pair in rules for rule in pair), (entry, rules)
        built += 1
    assert raised > 1000 and built > 100  # both paths were really hit


def test_parse_ports_accepts_comma_separated_numbers_only():
    assert sc.parse_ports("47998,47999,48000") == [47998, 47999, 48000]
    for bad in ("", "47998,", "a", "0", "65536", "53 54", "-1", None):
        with pytest.raises(ValueError):
            sc.parse_ports(bad)


def _capped_tick(monkeypatch, calls):
    monkeypatch.setattr(sc, "iface_of", lambda cfg: "wlan0")
    monkeypatch.setattr(sc, "on_capped_network", lambda cfg: True)
    monkeypatch.setattr(sc, "read_counters", lambda dev: (5000, 5000))
    monkeypatch.setattr(sc, "apply", lambda mode, cfg: calls.append(mode))
    monkeypatch.setattr(sc, "shaping_present", lambda cfg: True)
    return {"cycle": sc.cycle_start(dt.date.today(), 1).isoformat(), "rx": 0, "tx": 0,
            "warned": [], "last_rx": 1000, "last_tx": 1000, "last_dev": "wlan0"}


def test_tick_reapplies_when_the_exempt_list_changes(monkeypatch):
    calls = []
    cfg = dict(sc.DEFAULTS, exempt=[])
    usage, applied = sc.tick(_capped_tick(monkeypatch, calls), cfg, applied=None)
    usage, same = sc.tick(usage, dict(cfg, exempt=[]), applied=applied)
    assert same == applied and calls == ["normal"]  # an equal list is not a change
    entry = [{"to": "100.64.0.5", "udp": [47998]}]
    _, changed = sc.tick(usage, dict(cfg, exempt=entry), applied=applied)
    assert changed != applied and calls == ["normal", "normal"]


def test_describe_exempt_names_each_flow_or_the_bad_entry():
    assert sc.describe_exempt(dict(sc.DEFAULTS)) == "none"
    cfg = dict(sc.DEFAULTS, exempt=[{"to": "100.64.0.5", "udp": [47998, 48000], "tcp": [22]}])
    assert sc.describe_exempt(cfg) == "100.64.0.5 udp 47998,48000; 100.64.0.5 tcp 22"
    assert "INVALID" in sc.describe_exempt(dict(sc.DEFAULTS, exempt=[{"to": "desktop.lan", "udp": [53]}]))
