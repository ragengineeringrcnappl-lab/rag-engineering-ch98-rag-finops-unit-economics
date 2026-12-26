"""Ledger writes: one transaction per charge, duplicate and conflict handling, rollback and recovery."""

import pytest

from app.finops.ledger import write_charge
from tests.helpers import POLICY, FakeConn, FakeStore, charge

WRITE = dict(actor="data-plane", service_identity="data-plane", policy_version=POLICY["version"])


def test_first_write_commits_usage_lines_and_audit_together():
    store = FakeStore()
    plan = charge()
    result = write_charge(FakeConn(store), plan, **WRITE)
    assert result["status"] == "recorded"
    assert len(store.lines) == len(plan["lines"])
    assert store.committed == 1
    actions = [row[5] for row in store.audit]
    assert "usage.charged" in actions


def test_duplicate_telemetry_writes_no_cost_lines_and_does_not_double_count():
    store = FakeStore()
    conn = FakeConn(store)
    write_charge(conn, charge(), **WRITE)
    lines_after_first = len(store.lines)
    again = write_charge(conn, charge(), **WRITE)
    assert again["status"] == "duplicate"
    assert len(store.lines) == lines_after_first
    assert "usage.duplicate" in [row[5] for row in store.audit]


def test_same_request_with_different_content_is_a_conflict_not_an_overwrite():
    store = FakeStore()
    conn = FakeConn(store)
    write_charge(conn, charge(), **WRITE)
    before = len(store.lines)
    conflict = write_charge(conn, charge(input_tokens=5000), **WRITE)
    assert conflict["status"] == "conflict"
    assert len(store.lines) == before


def test_failure_mid_charge_rolls_back_the_usage_row_and_every_line():
    store = FakeStore()
    with pytest.raises(RuntimeError):
        write_charge(FakeConn(store, fail_on_line=2), charge(), **WRITE)
    assert store.usage == {}
    assert store.lines == []
    assert store.audit == []
    assert store.rolled_back == 1


def test_retry_after_a_failed_write_records_the_charge_exactly_once():
    store = FakeStore()
    with pytest.raises(RuntimeError):
        write_charge(FakeConn(store, fail_on_line=1), charge(), **WRITE)
    plan = charge()
    result = write_charge(FakeConn(store), plan, **WRITE)
    assert result["status"] == "recorded"
    assert len(store.lines) == len(plan["lines"])
    assert len(store.usage) == 1
