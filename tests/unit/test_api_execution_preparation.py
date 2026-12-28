from copy import deepcopy
from datetime import timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from test_api_preflight import environment as _environment
from test_api_preflight import payload

from backend.migrato import execution_destination as destination
from backend.migrato.api import execution_preparation as prep
from backend.migrato.api import preflight, review
from backend.migrato.api.main import app

environment = _environment
client = TestClient(app)
BASE = "/api/planning/execution"


@pytest.fixture
def isolated(environment, monkeypatch):
    env = environment
    env.target.url.database = destination.DATABASE
    env.target.url.port = destination.PORT
    env.target.url.username = destination.WRITER
    identity = {
        **destination.destination_label(),
        "database_oid": "16384",
        "role_oid": "16385",
        "server_started": "1234567890.000000",
        "table_oids": {
            name: str(17000 + i)
            for i, name in enumerate(sorted(preflight.TARGET_COLUMNS))
        },
    }
    counts = dict.fromkeys(preflight.TARGET_COLUMNS, 0)
    env.identity = identity
    env.counts = counts
    env.state = Mock(side_effect=lambda _: (deepcopy(identity), counts.copy()))
    monkeypatch.setattr(prep, "create_execution_engines", env.engines)
    monkeypatch.setattr(prep, "read_source_rows", env.reader)
    monkeypatch.setattr(prep, "read_destination_state", env.state)
    monkeypatch.setattr(prep, "_pending", None)
    monkeypatch.setattr(prep, "_approval", None)
    return env


def run(env):
    response = client.post(f"{BASE}/preflight", json=payload(env))
    assert response.status_code == 200, response.text
    return response.json()


def approval_payload(env, report):
    return {
        **payload(env),
        **{
            key: report[key]
            for key in (
                "preflight_sha256",
                "source_snapshot_sha256",
                "destination_sha256",
            )
        },
        "confirm_destination": destination.DATABASE,
    }


def approve(env, report):
    return client.post(f"{BASE}/approve", json=approval_payload(env, report))


def assert_locked(report):
    assert report["execution_available"] is False
    assert report["migration_execution_authorized"] is False
    assert report["destination_writes"] == report["live_api_requests"] == 0


def test_candidate_and_status_do_not_connect(isolated):
    for endpoint in ("candidate", "status"):
        result = client.get(f"{BASE}/{endpoint}")
        assert result.status_code == 200
        assert_locked(result.json())
        assert result.json()["destination"] == destination.destination_label()
    isolated.engines.assert_not_called()


def test_complete_preflight_and_human_approval(isolated):
    env = isolated
    original = env.path.read_bytes()
    report = run(env)
    assert report["status"] == "ready_for_approval"
    assert report["approval_eligible"] is True
    assert report["approved"] is False
    assert report["dry_run_passed"] is True
    assert report["destination_empty"] is True
    assert report["source_records"] == report["transformed_records"] == 7
    assert report["record_verification"]["matched_records"] == 7
    assert report["financial_reconciliation"]["passed"] is True
    assert report["destination_sha256"] == review.canonical_digest(env.identity)
    assert report["preflight_sha256"] == review.canonical_digest(
        {k: v for k, v in report.items() if k != "preflight_sha256"}
    )
    assert_locked(report)
    assert client.get(f"{BASE}/status").json()["pending_preflight"] is True
    response = approve(env, report)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["approved"] is True
    assert result["status"] == "approved_execution_locked"
    for key in (*prep.BINDINGS, "preflight_sha256"):
        assert result[key] == report[key]
    assert result["approval_sha256"] == review.canonical_digest(
        {k: v for k, v in result.items() if k != "approval_sha256"}
    )
    assert_locked(result)
    status = client.get(f"{BASE}/status").json()
    assert status["active_approval"] is True
    assert status["pending_preflight"] is False
    assert approve(env, report).status_code == 409
    assert env.reader.call_count == 2
    assert env.path.read_bytes() == original
    env.source.begin.assert_not_called()
    env.target.begin.assert_not_called()
    env.destination.assert_not_called()
    assert "private-sentinel" not in response.text
    assert client.post(f"{BASE}/execute", json={}).status_code == 404


@pytest.mark.parametrize("confirmation", [False, 1, "true"])
def test_strict_preflight_confirmation(isolated, confirmation):
    request = {**payload(isolated), "confirmed": confirmation}
    assert client.post(f"{BASE}/preflight", json=request).status_code == 422
    isolated.engines.assert_not_called()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("confirmed", False),
        ("confirmed", 1),
        ("confirmed", "true"),
        ("confirm_destination", "modern_parking"),
        ("migration_execution_authorized", True),
        ("destination", {"port": 15433}),
    ],
)
def test_strict_approval_request(isolated, key, value):
    report = run(isolated)
    request = {**approval_payload(isolated, report), key: value}
    assert client.post(f"{BASE}/approve", json=request).status_code == 422
    isolated.reader.assert_called_once()


@pytest.mark.parametrize(
    "key",
    [
        "artifact_sha256",
        "review_sha256",
        "plan_sha256",
        "preflight_sha256",
        "source_snapshot_sha256",
        "destination_sha256",
    ],
)
def test_wrong_approval_binding(isolated, key):
    report = run(isolated)
    request = {**approval_payload(isolated, report), key: "f" * 64}
    assert client.post(f"{BASE}/approve", json=request).status_code == 409
    isolated.reader.assert_called_once()


def test_no_client_forged_preflight(isolated):
    request = {
        **payload(isolated),
        "preflight_sha256": "a" * 64,
        "source_snapshot_sha256": "b" * 64,
        "destination_sha256": "c" * 64,
        "confirm_destination": destination.DATABASE,
    }
    assert client.post(f"{BASE}/approve", json=request).status_code == 409
    isolated.engines.assert_not_called()


def test_nonempty_destination_blocks_even_passing_dry_run(isolated):
    isolated.counts["citations"] = 1
    report = run(isolated)
    assert report["dry_run_passed"] is True
    assert report["approval_eligible"] is False
    assert report["destination_empty"] is False
    assert approve(isolated, report).status_code == 409
    isolated.reader.assert_called_once()


def test_failed_verification_blocks_approval(isolated):
    isolated.rows["tbl_prk_veh"][0]["prs_ref"] = 999
    report = run(isolated)
    assert report["dry_run_passed"] is False
    assert report["approval_eligible"] is False
    assert approve(isolated, report).status_code == 409


@pytest.mark.parametrize("change", ["source", "destination", "identity", "archive"])
def test_revalidate_before_approval(isolated, change):
    env = isolated
    report = run(env)
    if change == "source":
        # Same row count and same aggregate evidence, but actual values changed.
        env.rows["tbl_prk_person"][0]["nm_full"] = "Other Person"
    elif change == "destination":
        env.counts["citations"] = 1
    elif change == "identity":
        env.identity["server_started"] = "1234567891.000000"
    else:
        env.path.write_bytes(env.path.read_bytes() + b" ")
    request = {
        **approval_payload(env, report),
        "artifact_sha256": report["artifact_sha256"],
    }
    response = client.post(f"{BASE}/approve", json=request)
    assert response.status_code == 409
    assert client.get(f"{BASE}/status").json()["active_approval"] is False
    assert client.post(f"{BASE}/approve", json=request).status_code == 409


def test_expired_preflight(isolated, monkeypatch):
    report = run(isolated)
    clock = prep.now()
    monkeypatch.setattr(prep, "now", lambda: clock + prep.TTL + timedelta(seconds=1))
    assert approve(isolated, report).status_code == 409
    isolated.reader.assert_called_once()


def test_server_restart_discards_preflight(isolated, monkeypatch):
    report = run(isolated)
    monkeypatch.setattr(prep, "_pending", None)
    assert approve(isolated, report).status_code == 409


def test_new_preflight_invalidates_existing_approval(isolated):
    original = run(isolated)
    assert approve(isolated, original).status_code == 200
    new = run(isolated)
    assert new["preflight_sha256"] != original["preflight_sha256"]
    assert approve(isolated, original).status_code == 409
    assert client.get(f"{BASE}/status").json()["active_approval"] is False
    assert approve(isolated, new).status_code == 200


def test_reject_original_destination_before_read(isolated):
    isolated.target.url.database = "modern_parking"
    isolated.target.url.port = 15433
    assert client.post(f"{BASE}/preflight", json=payload(isolated)).status_code == 503
    isolated.reader.assert_not_called()
    isolated.state.assert_not_called()


def test_parallel_operation_rejected(isolated):
    assert prep._lock.acquire(blocking=False)
    try:
        response = client.post(f"{BASE}/preflight", json=payload(isolated))
        assert response.status_code == 409
        isolated.engines.assert_not_called()
    finally:
        prep._lock.release()


def test_sanitized_destination_failure(isolated):
    isolated.state.side_effect = RuntimeError("PRIVATE_PASSWORD_SENTINEL")
    response = client.post(f"{BASE}/preflight", json=payload(isolated))
    assert response.status_code == 503
    assert "PRIVATE_PASSWORD_SENTINEL" not in response.text
    isolated.source.dispose.assert_called_once()
    isolated.target.dispose.assert_called_once()


def identity_rows():
    return (
        {
            "database": destination.DATABASE,
            "username": destination.WRITER,
            "session_username": destination.WRITER,
            "schema": destination.SCHEMA,
            "database_oid": "16384",
            "role_oid": "16385",
            "server_started": "1234567890.000000",
            "unsafe_role": False,
        },
        [
            {"name": name, "table_oid": str(17000 + i), "unsafe_table": False}
            for i, name in enumerate(sorted(preflight.TARGET_COLUMNS))
        ],
    )


@pytest.mark.parametrize("change", ["role", "privilege", "table", "extra", "schema"])
def test_actual_identity_and_role_boundary(change):
    identity, tables = identity_rows()
    if change == "role":
        identity["username"] = "execution_owner"
    elif change == "privilege":
        identity["unsafe_role"] = True
    elif change == "table":
        tables[0]["unsafe_table"] = True
    elif change == "extra":
        tables.append({"name": "extra", "table_oid": "99999", "unsafe_table": False})
    else:
        identity["schema"] = "other"
    with pytest.raises(ValueError):
        destination.check_identity(identity, tables)


def test_read_only_identity_and_counts(isolated):
    conn = isolated.target.connect.return_value.__enter__.return_value
    identity, tables = identity_rows()
    first, second = Mock(), Mock()
    first.mappings.return_value.one.return_value = identity
    second.mappings.return_value.all.return_value = tables
    conn.execute.side_effect = [first, second]
    conn.scalar.return_value = 0
    identity_result, counts = destination.read_destination_state(isolated.target)
    assert identity_result == isolated.identity
    assert counts == isolated.counts
    conn.exec_driver_sql.assert_called_once_with(
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    )
    assert conn.scalar.call_count == 5
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
    isolated.target.begin.assert_not_called()


@pytest.fixture
def writer_file(tmp_path, monkeypatch):
    path = tmp_path.resolve() / "writer.env"
    path.write_text(
        "".join(f"{k}={v}\n" for k, v in destination.CONFIG_FIELDS.items())
        + "EXECUTION_PASSWORD=test-only-secret\n"
    )
    path.chmod(0o600)
    monkeypatch.setattr(destination, "WRITER_CONFIG", path)
    return path


def test_restricted_writer_file(writer_file):
    assert destination.read_writer_config()["EXECUTION_PASSWORD"] == "test-only-secret"


@pytest.mark.parametrize("change", ["mode", "port", "user", "extra", "symlink"])
def test_reject_unsafe_writer_file(writer_file, change):
    path = writer_file
    if change == "mode":
        path.chmod(0o644)
    elif change == "symlink":
        original = path.with_name("other")
        path.rename(original)
        path.symlink_to(original)
    else:
        content = path.read_text()
        if change == "port":
            content = content.replace("15435", "15433")
        elif change == "user":
            content = content.replace("execution_writer", "execution_owner")
        else:
            content += "EXTRA=invalid\n"
        path.write_text(content)
    with pytest.raises(ValueError):
        destination.read_writer_config()
