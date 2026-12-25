"""The paid allowance, the gateway in front of it, and the nightly loop. No network, no money."""

import json
import socket
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import allowance  # noqa: E402
import common  # noqa: E402
import outer  # noqa: E402
import paid_gateway as gw  # noqa: E402


@pytest.fixture
def money(tmp_path, monkeypatch):
    monkeypatch.setattr(allowance, "LIMITS", tmp_path / "allowance.json")
    monkeypatch.setattr(allowance, "SPEND", tmp_path / "spend.tsv")

    def set_limits(daily, monthly):
        allowance.LIMITS.write_text(json.dumps({"daily_usd": daily, "monthly_usd": monthly}))
    return set_limits


def test_the_shipped_limits_are_zero():
    assert json.loads((common.BENCH / "allowance.json").read_text()) == {"daily_usd": 0, "monthly_usd": 0}


@pytest.mark.parametrize("text", ["", "{}", '{"daily_usd": 5}', '{"daily_usd": 5, "monthly_usd": 0}',
                                  '{"daily_usd": -1, "monthly_usd": 9}', '{"daily_usd": NaN, "monthly_usd": 9}',
                                  '{"daily_usd": Infinity, "monthly_usd": 9}', '{"daily_usd": "x", "monthly_usd": 9}'])
def test_anything_but_two_positive_limits_means_no_spending(money, text):
    allowance.LIMITS.write_text(text)
    assert allowance.limits() == (0.0, 0.0) and allowance.left() == 0
    with pytest.raises(allowance.OverAllowance):
        allowance.reserve("t", 0.000001)


def test_a_reservation_counts_until_it_is_settled(money):
    money(1, 10)
    ticket = allowance.reserve("a", 0.9)
    with pytest.raises(allowance.OverAllowance):
        allowance.reserve("b", 0.2)
    allowance.settle(ticket, 0.1)
    allowance.reserve("b", 0.2)
    assert allowance.spent()[0] == pytest.approx(0.3)
    assert allowance.by_source() == pytest.approx({"a": 0.1, "b": 0.2})


def test_the_month_caps_what_the_days_allow(money):
    money(1, 1.5)
    month = time.strftime("%Y-%m", time.gmtime())
    allowance.SPEND.write_text(f"{month}-00T00:00:00Z\tx\told\t1.4\n")
    assert allowance.left() == pytest.approx(0.1)


def test_parallel_requests_cannot_pass_the_cap_together(money):
    money(1, 10)

    def one(_):
        try:
            allowance.reserve("p", 0.3)
            return 1
        except allowance.OverAllowance:
            return 0
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(one, range(20))) == 3


def ask(url, body):
    req = urllib.request.Request(url + "/chat/completions", data=json.dumps(body).encode())
    # The session's proxy settings must not swallow a local call.
    return json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10))


def answer(cost=0.01):
    return {"choices": [{"message": {"role": "assistant", "content": "ok"}}], "provider": "p",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": cost}}


def test_the_gateway_pins_the_model_counts_and_charges(money):
    money(1, 10)
    sent, meter = [], gw.Meter("t", 2)

    def post(url, key, body, timeout=0):
        sent.append((key, body))
        return answer()
    with gw.Gateway(meter, "pinned", "secret", gw.Price(1e-6, 1e-6), post=post) as url:
        for _ in range(2):
            out = ask(url, {"model": "other", "models": ["x"], "stream": True, "max_tokens": 10 ** 9,
                            "messages": [{"role": "user", "content": "hi"}]})
        assert "secret" not in json.dumps(out)
        with pytest.raises(urllib.error.HTTPError) as err:
            ask(url, {"messages": []})
    assert err.value.code == 403 and b"exam_requests_spent" in err.value.read()
    assert len(sent) == 2 and sent[0][0] == "secret"
    body = sent[0][1]
    assert body["model"] == "pinned" and body["max_tokens"] == gw.MAX_TOKENS
    assert "models" not in body and "stream" not in body
    assert (meter.requests, meter.refused, meter.usd) == (2, 1, 0.02)
    assert allowance.spent()[0] == pytest.approx(0.02)


def test_the_gateway_stops_before_the_request_that_could_pass_the_cap(money):
    money(0.05, 10)
    sent, meter = [], gw.Meter("t", 100)
    price = gw.Price(0, 0.02 / gw.MAX_TOKENS)   # each request could cost two cents
    with gw.Gateway(meter, "m", "k", price, post=lambda *a, **k: sent.append(1) or answer(0.02)) as url:
        ask(url, {"messages": []})
        ask(url, {"messages": []})
        with pytest.raises(urllib.error.HTTPError):
            ask(url, {"messages": []})
    assert len(sent) == 2 and meter.over_allowance and allowance.spent()[0] <= 0.05


def test_a_reply_without_a_cost_is_priced_and_a_lost_one_keeps_its_reservation(money):
    money(1, 10)
    meter = gw.Meter("t", 9)
    replies = [{"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 100}}, OSError("lost")]

    def post(*a, **k):
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    with gw.Gateway(meter, "m", "k", gw.Price(0, 1e-6), post=post, max_tokens=1000) as url:
        ask(url, {"messages": []})
        assert allowance.spent()[0] == pytest.approx(0.0001)
        with pytest.raises(urllib.error.HTTPError):
            ask(url, {"messages": []})
    assert allowance.spent()[0] == pytest.approx(0.0011) and meter.upstream_errors == 1


# --------------------------------------------------------------------------- the nightly loop

@pytest.fixture
def night(tmp_path, monkeypatch, money):
    monkeypatch.setattr(common, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(outer, "EXPERIMENTS", tmp_path / "experiments.tsv")
    monkeypatch.setattr(outer, "STATE", tmp_path / "state.json")
    with socket.create_server(("127.0.0.1", 0)) as probe:      # tests may run side by side
        port = probe.getsockname()[1]
    monkeypatch.setattr(outer, "PAID_PORT", port)
    monkeypatch.setattr(paid := outer.paid_gateway, "fetch_price", lambda m: paid.Price(1e-7, 5e-7))
    real = outer.paid_models
    monkeypatch.setattr(outer, "paid_models", lambda key: real(key, price_of=paid.fetch_price))
    monkeypatch.setenv("BENCH_PAID_API_KEY", "secret")
    args = type("A", (), {"hours": 1, "open_pr": False, "confirm": None, "heldout": None})()
    return args, monkeypatch


def script(monkeypatch, steps):
    """Replace the three steps with scripted outcomes; returns what ran."""
    ran = []

    def fake(name):
        def step(args, budget, base, state):
            ran.append((name, getattr(args, name, None) if name != "new_experiment" else None))
            split = {"new_experiment": "smoke"}.get(name, name)
            budget.check(split)
            return {"exp_id": "e1", "step": name, **steps.pop(0)}
        step.__name__ = name
        return step
    for name in ("new_experiment", "confirm", "heldout"):
        monkeypatch.setattr(outer, name, fake(name))
    return ran


def test_nightly_with_no_allowance_does_nothing(night):
    args, mp = night
    ran = script(mp, [])
    assert outer.nightly(args) == 0 and not ran and not outer.EXPERIMENTS.exists()


def test_nightly_takes_one_idea_from_reference_to_heldout_in_a_night(night, money):
    args, mp = night
    money(50, 500)
    ran = script(mp, [{"decision": "calibrating", "note": "1/2"}, {"decision": "calibrating", "note": "2/2"},
                      {"decision": "screen_pass"}, {"decision": "confirming"}, {"decision": "confirming"},
                      {"decision": "keep"}, {"decision": "heldout_pass"}, {"decision": "nothing_to_fix"}])
    assert outer.nightly(args) == 0
    assert [n for n, _ in ran] == ["new_experiment"] * 3 + ["confirm"] * 3 + ["heldout", "new_experiment"]
    assert len(outer.tsv_rows(outer.EXPERIMENTS)) == 8
    import os
    assert os.environ["BENCH_PAID_API_KEY"] == "secret" and "BENCH_LLM_BASE_URL" not in os.environ


def test_nightly_stops_when_the_next_step_does_not_fit_the_allowance(night, money):
    args, mp = night
    step = outer.PaidBudget(outer.paid_gateway.Price(1e-7, 5e-7)).cost("smoke")
    money(step * 0.9, 500)
    ran = script(mp, [])
    outer.nightly(args)
    rows = outer.tsv_rows(outer.EXPERIMENTS)
    assert len(ran) == 1 and [r["decision"] for r in rows] == ["out_of_budget"] and "paid" in rows[0]["note"]


@pytest.mark.parametrize("dud", [{"decision": "invalid_edit"}, {"decision": "incomplete"},
                                 {"decision": "calibrating", "note": "main smoke runs: 0/2"}])
def test_nightly_does_not_burn_the_allowance_on_steps_that_lead_nowhere(night, money, dud):
    args, mp = night
    money(50, 500)
    ran = script(mp, [dict(dud) for _ in range(50)])
    outer.nightly(args)
    assert len(ran) <= 4


def test_an_experiment_that_cannot_be_decided_does_not_block_the_next(night, money):
    args, mp = night
    money(50, 500)
    outer.append_experiment({"exp_id": "old", "step": "screen", "decision": "screen_pass"})
    ran = script(mp, [{"decision": "nothing_to_fix"}])

    def gone(args, budget, base, state):
        raise SystemExit("branch is gone")
    mp.setattr(outer, "confirm", gone)
    outer.nightly(args)
    rows = outer.tsv_rows(outer.EXPERIMENTS)
    assert [r["decision"] for r in rows] == ["screen_pass", "abandoned", "nothing_to_fix"] and len(ran) == 1


def test_the_nightly_job_hides_the_key_and_keeps_its_own_request_count(night, money):
    import os
    args, mp = night
    money(50, 500)
    free = common.LEDGER
    with outer.paid_models("secret"):
        assert "secret" not in "".join(os.environ.get(k, "") for k in ("BENCH_LLM_API_KEY", "BENCH_EDITOR_API_KEY"))
        assert "BENCH_PAID_API_KEY" not in os.environ
        assert common.LEDGER != free and os.environ["BENCH_LLM_BASE_URL"].endswith(f":{outer.PAID_PORT}/v1")
    assert common.LEDGER == free
