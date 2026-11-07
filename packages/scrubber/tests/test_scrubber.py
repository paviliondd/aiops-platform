import pytest

from aiops_scrubber import REDACTED, scrub, scrub_obj, scrub_text

# (van ban, chuoi bi mat phai BIEN MAT khoi dau ra)
POSITIVE = [
    # key=value / key: value
    ("password=hunter2secret", "hunter2secret"),
    ("DB_PASSWORD=S3cr3tP@ssw0rd!", "S3cr3tP@ssw0rd!"),
    ('{"password": "my super secret"}', "my super secret"),
    ("api_key: abcd1234efgh5678", "abcd1234efgh5678"),
    ("API_KEY=zzzz9999yyyy8888", "zzzz9999yyyy8888"),
    ("client_secret = 'not-so-secret-value'", "not-so-secret-value"),
    ("aws_secret_access_key=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"),
    ("token: 9f8e7d6c5b4a3210", "9f8e7d6c5b4a3210"),
    ("secretKey=Qm9va3NoZWxmU2VjcmV0", "Qm9va3NoZWxmU2VjcmV0"),
    ("passwd: letmein123", "letmein123"),
    # chuoi ket noi
    ("postgresql://appuser:Tr0ub4dor@db.internal:5432/app", "Tr0ub4dor"),
    ("mongodb+srv://root:p4ssw0rdXYZ@cluster0.mongodb.net/test", "p4ssw0rdXYZ"),
    ("redis://:onlypass123@cache:6379/0", "onlypass123"),
    ("amqp://guest:guestpw99@rabbit:5672/", "guestpw99"),
    ("https://ghp_abcdefghijklmnopqrstuvwxyz0123456789ABCD@github.com/org/repo.git", "ghp_abcdefghijklmnopqrstuvwxyz0123456789ABCD"),
    # JWT
    ("auth failed for eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c", "eyJhbGciOiJIUzI1NiIs"),
    ("Authorization: Bearer abcdefghijklmnop1234567890", "abcdefghijklmnop1234567890"),
    ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA"),
    ("curl -H 'Authorization: token ghs_16C7e42F292c6912E7710c838347Ae178B4a' x", "16C7e42F292c6912E7710c838347Ae178B4a"),
    # token co dinh dang
    ("key AKIAIOSFODNN7EXAMPLE leaked", "AKIAIOSFODNN7EXAMPLE"),
    ("temp ASIAXYZ123456789ABCD found", "ASIAXYZ123456789ABCD"),
    ("ghp_abcdefghijklmnopqrstuvwxyz0123456789ABCD", "ghp_abcdefghijklmnopqrstuvwxyz0123456789ABCD"),
    ("slack xoxb-1234567890-abcdefghijklmnop", "xoxb-1234567890-abcdefghijklmnop"),
    ("AIzaSyA-1234567890abcdefghijklmnopqrstuv", "AIzaSyA-1234567890abcdefghijklmnopqrstuv"),
    ("sk-ant-api03-abcdefghijklmnopqrstuvwxyz", "sk-ant-api03-abcdefghijklmnopqrstuvwxyz"),
    ("OPENAI sk-proj-abcdefghijklmnopqrstuvwxyz123456", "sk-proj-abcdefghijklmnopqrstuvwxyz123456"),
    ("stripe sk_live_abcdefghijklmnopqrstuv", "sk_live_abcdefghijklmnopqrstuv"),
    # Azure
    ("DefaultEndpointsProtocol=https;AccountName=x;AccountKey=abc123def456ghi789+/==;EndpointSuffix=core.windows.net", "abc123def456ghi789+/=="),
    ("https://x.blob.core.windows.net/c?sv=2020&sig=AbCdEf1234567890%2Bxyz", "AbCdEf1234567890%2Bxyz"),
    # khoa rieng tu
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAxxxxSECRETBODYxxxx\nabcdef==\n-----END RSA PRIVATE KEY-----", "SECRETBODY"),
    ("-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n", "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"),
    # manifest K8s: env 2 dong va JSON
    ("env:\n- name: DB_PASSWORD\n  value: hunter2pw\n- name: LOG_LEVEL\n  value: debug", "hunter2pw"),
    ('{"name":"API_TOKEN","value":"tok_abcdef123456"}', "tok_abcdef123456"),
    ("data:\n  password: cGFzc3dvcmQxMjM=", "cGFzc3dvcmQxMjM="),
    # PII
    ("user john.doe@example.com failed login", "john.doe@example.com"),
    # entropy: chuoi ngau nhien khong co ten khoa
    ("unexpected value Zq8Xv3Lm9Pa2Rt7Yb5Nc1Hd4Fg6Jk0Wx here", "Zq8Xv3Lm9Pa2Rt7Yb5Nc1Hd4Fg6Jk0Wx"),
    ("got A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8", "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"),
]

# Van ban KHONG duoc thay doi
NEGATIVE = [
    "2026-10-30T10:15:42.123Z INFO controller reconciled deployment=web replicas=3",
    "Back-off restarting failed container app in pod web-7d9f8c6b5-x2k4p_default",
    "OOMKilled: container exceeded memory limit 512Mi",
    "image: nginx:1.25.3",
    "image: registry.example.com/team/app@sha256:3f1c0a7b9d2e4f5a6b7c8d9e0f1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c",
    "request id 550e8400-e29b-41d4-a716-446655440000 completed",
    "commit 9fceb02d0ae598e95dc970b74767f19372d61af8 deployed",
    "connect to postgres:5432 refused",
    "https://example.com/path?page=2&sort=asc",
    "token_count: 5",
    "secretName: tls-cert-store",
    "password_policy: strict",
    "kube-controller-manager-ip-10-0-1-5.ec2.internal",
    "node 10.0.12.34 NotReady since 10:00",
    "password: ${DB_PASSWORD}",
    "token: null",
    "Liveness probe failed: HTTP probe failed with statuscode: 503",
]


def test_positive_corpus_has_at_least_30_samples():
    assert len(POSITIVE) >= 30


@pytest.mark.parametrize("text,secret", POSITIVE)
def test_secret_is_redacted(text, secret):
    r = scrub(text)
    assert secret not in r.text, f"ro ri: {r.text!r}"
    assert REDACTED in r.text
    assert r.redacted


@pytest.mark.parametrize("text", NEGATIVE)
def test_non_secret_is_untouched(text):
    r = scrub(text)
    assert r.text == text, f"che nham: {r.text!r}"
    assert not r.redacted


@pytest.mark.parametrize("text,secret", POSITIVE)
def test_scrub_is_idempotent(text, secret):
    once = scrub_text(text)
    assert scrub_text(once) == once


def test_connection_string_keeps_host_and_user_for_diagnosis():
    out = scrub_text("postgresql://appuser:Tr0ub4dor@db.internal:5432/app")
    assert "appuser" in out and "db.internal:5432" in out


def test_key_name_is_kept_value_is_hidden():
    assert scrub_text("DB_PASSWORD=abc12345") == f"DB_PASSWORD={REDACTED}"


def test_multiline_log_only_redacts_sensitive_lines():
    log = "starting app\npassword=abc12345\nlistening on :8080\n"
    out = scrub_text(log)
    assert "starting app" in out and "listening on :8080" in out
    assert "abc12345" not in out


def test_findings_are_counted_by_type():
    r = scrub("password=abc12345 and AKIAIOSFODNN7EXAMPLE")
    assert r.findings.get("aws_access_key") == 1
    assert r.findings.get("secret_kv") == 1


def test_pii_can_be_disabled():
    assert scrub_text("mail a@b.com", pii=False) == "mail a@b.com"


def test_empty_and_none_safe():
    assert scrub("").text == ""
    assert scrub(None).text == ""  # type: ignore[arg-type]


# ----------------------------------------------------------- scrub_obj
def test_scrub_obj_redacts_sensitive_keys_and_nested_strings():
    obj = {
        "user": "alice",
        "password": "hunter2pw",
        "nested": {"log": "token=abcdef123456", "ok": "hello"},
        "items": ["x", "api_key=zzzzzzzz9999"],
    }
    out = scrub_obj(obj)
    assert out["password"] == REDACTED
    assert "abcdef123456" not in str(out)
    assert "zzzzzzzz9999" not in str(out)
    assert out["user"] == "alice" and out["nested"]["ok"] == "hello"


def test_scrub_obj_k8s_secret_hides_all_data_values():
    secret = {
        "kind": "Secret",
        "metadata": {"name": "db"},
        "data": {"username": "YWRtaW4=", "password": "cGFzcw=="},
        "stringData": {"conf": "anything"},
    }
    out = scrub_obj(secret)
    assert set(out["data"].values()) == {REDACTED}
    assert out["stringData"]["conf"] == REDACTED
    assert out["metadata"]["name"] == "db"


def test_scrub_obj_does_not_mutate_input():
    obj = {"password": "abc12345"}
    scrub_obj(obj)
    assert obj["password"] == "abc12345"
