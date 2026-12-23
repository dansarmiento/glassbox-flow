"""Golden .gbx.ndjson fixture validation, wire JSON-Schema checks, and offline hook tests."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

import jsonpatch
import pytest
from ag_ui.core import Event, EventType
from ag_ui.encoder import EventEncoder
from pydantic import TypeAdapter
from scripts.generate_golden_fixtures import (
    build_lakehouse_events,
    build_prior_auth_events,
    render_ndjson,
)

from src.contracts import (
    BANNED_LEGACY_PORTS,
    MAX_BUNDLE_BYTES,
    ArtifactEmittedPayload,
    ArtifactType,
    GlassboxCustomEventPayload,
    GlassboxMetadata,
    HitlDecisionArtifact,
    HitlDisposition,
    JsonStateArtifact,
    MetricCompareArtifact,
    OriginManifestPayload,
    TableDeltaArtifact,
    TextProvenanceArtifact,
    TraceBundleReceipt,
)

_HOST_HOME_PREFIX = "/" + "Users" + "/"
_HOST_USER_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9])" + re.escape(_HOST_HOME_PREFIX) + r"[A-Za-z0-9._-]+"
)
_SECRET_RE = re.compile(
    r"(?:\bdapi[A-Fa-f0-9]{16,}\b"
    r"|(?i:\bbearer\s+[A-Za-z0-9._~+/=-]{16,})"
    r"|\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"
    r"|\b[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:'\"`]*:[^\s/@'\"`]+@[^\s/'\"`]+)"
)
_BANNED_PORT_RE = re.compile(
    r":(?:" + "|".join(str(p) for p in sorted(BANNED_LEGACY_PORTS)) + r")(?:[/\"'\s]|$)"
)

_AGUI_EVENT_ADAPTER: TypeAdapter[Any] = TypeAdapter(Event)
_CUSTOM_PAYLOAD_ADAPTER: TypeAdapter[Any] = TypeAdapter(GlassboxCustomEventPayload)


# ---------------------------------------------------------------------------
# Pure-Stdlib JSON Schema Draft 2020-12 Wire Validator (Zero Extra Deps)
# ---------------------------------------------------------------------------


def _json_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return bool(a == b)


def _matches_json_type(instance: Any, expected_type: str) -> bool:
    if expected_type == "null":
        return instance is None
    if expected_type == "boolean":
        return isinstance(instance, bool)
    if expected_type == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    if expected_type == "number":
        return isinstance(instance, (int, float)) and not isinstance(instance, bool)
    if expected_type == "string":
        return isinstance(instance, str)
    if expected_type == "array":
        return isinstance(instance, list)
    if expected_type == "object":
        return isinstance(instance, dict)
    return False


def _resolve_ref(ref: str, root_schema: dict[str, Any]) -> dict[str, Any]:
    assert ref.startswith("#/$defs/"), f"Unsupported $ref: {ref}"
    def_name = ref.removeprefix("#/$defs/")
    defs = root_schema.get("$defs", {})
    assert isinstance(defs, dict) and def_name in defs, f"Missing $defs entry: {def_name}"
    target = defs[def_name]
    assert isinstance(target, dict)
    return target


def validate_against_json_schema(
    instance: Any,
    schema: dict[str, Any],
    root_schema: dict[str, Any],
    path: str = "$",
) -> list[str]:
    """Validate raw JSON data against glassbox.v1.1.schema.json (stdlib only)."""
    errors: list[str] = []

    if "$ref" in schema:
        target = _resolve_ref(str(schema["$ref"]), root_schema)
        errors.extend(validate_against_json_schema(instance, target, root_schema, path))

    if "allOf" in schema:
        for sub in schema["allOf"]:
            errors.extend(validate_against_json_schema(instance, sub, root_schema, path))

    if "anyOf" in schema:
        sub_errors = [
            validate_against_json_schema(instance, sub, root_schema, path)
            for sub in schema["anyOf"]
        ]
        if not any(not errs for errs in sub_errors):
            errors.append(f"{path}: value failed all anyOf branches ({sub_errors[0][:2]})")

    if "oneOf" in schema:
        discriminator = schema.get("discriminator")
        if (
            isinstance(discriminator, dict)
            and isinstance(instance, dict)
            and isinstance(discriminator.get("propertyName"), str)
            and isinstance(discriminator.get("mapping"), dict)
        ):
            prop_name = discriminator["propertyName"]
            disc_val = instance.get(prop_name)
            mapping = discriminator["mapping"]
            if disc_val in mapping:
                target = _resolve_ref(str(mapping[disc_val]), root_schema)
                errors.extend(validate_against_json_schema(instance, target, root_schema, path))
            else:
                errors.append(
                    f"{path}: discriminator {prop_name!r}={disc_val!r} not in {sorted(mapping)}"
                )
        else:
            matches = [
                sub
                for sub in schema["oneOf"]
                if not validate_against_json_schema(instance, sub, root_schema, path)
            ]
            if len(matches) != 1:
                errors.append(f"{path}: expected exactly 1 oneOf match, got {len(matches)}")

    if "const" in schema and not _json_equal(instance, schema["const"]):
        errors.append(f"{path}: expected const {schema['const']!r}, got {instance!r}")

    if "enum" in schema and not any(_json_equal(instance, item) for item in schema["enum"]):
        errors.append(f"{path}: {instance!r} not in enum {schema['enum']!r}")

    expected_type = schema.get("type")
    if isinstance(expected_type, str):
        if not _matches_json_type(instance, expected_type):
            errors.append(
                f"{path}: expected JSON type {expected_type!r}, got {type(instance).__name__}"
            )
            return errors
    elif isinstance(expected_type, list) and not any(
        _matches_json_type(instance, t) for t in expected_type
    ):
        errors.append(
            f"{path}: expected JSON type in {expected_type!r}, got {type(instance).__name__}"
        )
        return errors

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < int(schema["minLength"]):
            errors.append(f"{path}: string length {len(instance)} < minLength")
        if "maxLength" in schema and len(instance) > int(schema["maxLength"]):
            errors.append(f"{path}: string length {len(instance)} > maxLength")
        if "pattern" in schema and re.search(str(schema["pattern"]), instance) is None:
            errors.append(f"{path}: string {instance!r} failed pattern {schema['pattern']!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: {instance} < minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: {instance} > maximum {schema['maximum']}")
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: {instance} <= exclusiveMinimum {schema['exclusiveMinimum']}")
        if "exclusiveMaximum" in schema and instance >= schema["exclusiveMaximum"]:
            errors.append(f"{path}: {instance} >= exclusiveMaximum {schema['exclusiveMaximum']}")

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < int(schema["minItems"]):
            errors.append(f"{path}: array len {len(instance)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(instance) > int(schema["maxItems"]):
            errors.append(f"{path}: array len {len(instance)} > maxItems {schema['maxItems']}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(instance):
                errors.extend(
                    validate_against_json_schema(item, item_schema, root_schema, f"{path}[{idx}]")
                )

    if isinstance(instance, dict):
        required = schema.get("required", [])
        for req_key in required:
            if req_key not in instance:
                errors.append(f"{path}: missing required key {req_key!r}")

        props = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        for key, val in instance.items():
            if isinstance(props, dict) and key in props:
                errors.extend(
                    validate_against_json_schema(val, props[key], root_schema, f"{path}.{key}")
                )
            elif additional is False:
                errors.append(f"{path}: unexpected additional property {key!r}")
            elif isinstance(additional, dict):
                errors.extend(
                    validate_against_json_schema(val, additional, root_schema, f"{path}.{key}")
                )

    return errors


def _load_exported_schema(repo_root: Path) -> dict[str, Any]:
    schema_path = repo_root / "frontend" / "src" / "contracts" / "glassbox.v1.1.schema.json"
    parsed = json.loads(schema_path.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    return parsed


def _validate_fixture(
    path: Path,
    exported_schema: dict[str, Any],
) -> tuple[TraceBundleReceipt, list[Any], list[ArtifactEmittedPayload], list[dict[str, Any]]]:
    assert path.exists(), f"Missing fixture: {path}"
    raw_bytes = path.read_bytes()
    assert len(raw_bytes) <= MAX_BUNDLE_BYTES, f"{path.name} exceeds 2 MB cap"

    raw_text = raw_bytes.decode("utf-8")
    assert _HOST_USER_PATH_RE.search(raw_text) is None, f"Host path leak in {path.name}"
    assert _SECRET_RE.search(raw_text) is None, f"Secret leak in {path.name}"
    assert _BANNED_PORT_RE.search(raw_text) is None, f"Banned legacy port in {path.name}"

    lines = [ln for ln in raw_text.splitlines() if ln.strip()]
    assert len(lines) >= 5

    encoder = EventEncoder()
    parsed_events: list[Any] = []
    raw_events: list[dict[str, Any]] = []
    emitted_artifacts: list[ArtifactEmittedPayload] = []
    synthetic_verified = False
    artifact_types: set[ArtifactType] = set()

    metadata_schema = exported_schema["properties"]["metadata"]
    custom_payload_schema = exported_schema["properties"]["custom_event_payload"]

    for line_no, line in enumerate(lines, start=1):
        data = json.loads(line)
        assert isinstance(data, dict)
        raw_events.append(data)

        # Direct wire JSON Schema check against frontend/src/contracts/glassbox.v1.1.schema.json
        raw_meta = data.get("metadata")
        assert isinstance(raw_meta, dict) and "glassbox" in raw_meta, (
            f"{path.name}:{line_no} raw wire JSON missing metadata.glassbox"
        )
        meta_errs = validate_against_json_schema(
            raw_meta["glassbox"],
            metadata_schema,
            exported_schema,
            path=f"{path.name}:{line_no}.metadata.glassbox",
        )
        assert not meta_errs, "Wire metadata JSON Schema errors:\n" + "\n".join(meta_errs)

        if data.get("type") == EventType.CUSTOM.value:
            val_errs = validate_against_json_schema(
                data.get("value"),
                custom_payload_schema,
                exported_schema,
                path=f"{path.name}:{line_no}.value",
            )
            assert not val_errs, "Wire CUSTOM payload JSON Schema errors:\n" + "\n".join(val_errs)

        event = _AGUI_EVENT_ADAPTER.validate_python(data)
        # Verify EventEncoder round-trip preserves metadata.glassbox natively.
        sse = encoder.encode(event)
        assert sse.startswith("data: ") and '"glassbox"' in sse

        assert event.metadata is not None and "glassbox" in event.metadata, (
            f"{path.name}:{line_no} missing BaseEvent.metadata['glassbox']"
        )
        GlassboxMetadata.model_validate(event.metadata["glassbox"])

        if event.type == EventType.CUSTOM:
            custom_payload = _CUSTOM_PAYLOAD_ADAPTER.validate_python(event.value)
            assert custom_payload.event_name.value == event.name
            if isinstance(custom_payload, OriginManifestPayload):
                synthetic_verified = custom_payload.manifest.zero_phi_attestation.is_synthetic
            elif isinstance(custom_payload, ArtifactEmittedPayload):
                emitted_artifacts.append(custom_payload)
                artifact_types.add(custom_payload.artifact_type)

        parsed_events.append(event)

    receipt = TraceBundleReceipt(
        trace_path=path.name,
        event_count=len(parsed_events),
        byte_size=len(raw_bytes),
        within_2mb_budget=len(raw_bytes) <= MAX_BUNDLE_BYTES,
        is_synthetic_verified=synthetic_verified,
        zero_secret_violations=True,
        zero_host_path_leaks=True,
        passed=synthetic_verified and len(raw_bytes) <= MAX_BUNDLE_BYTES,
        artifact_types_present=sorted(artifact_types, key=lambda item: item.value),
    )
    assert receipt.passed is True
    return receipt, parsed_events, emitted_artifacts, raw_events


def test_golden_fixtures_validate_all_8_artifacts_and_determinism(
    repo_root: Path,
    prior_auth_fixture_path: Path,
    lakehouse_fixture_path: Path,
) -> None:
    exported_schema = _load_exported_schema(repo_root)
    pa_receipt, _, pa_artifacts, pa_raw_events = _validate_fixture(
        prior_auth_fixture_path, exported_schema
    )
    lh_receipt, _, lh_artifacts, _ = _validate_fixture(lakehouse_fixture_path, exported_schema)

    # Exact generator determinism check.
    assert prior_auth_fixture_path.read_text(encoding="utf-8") == render_ndjson(
        build_prior_auth_events()
    )
    assert lakehouse_fixture_path.read_text(encoding="utf-8") == render_ndjson(
        build_lakehouse_events()
    )

    combined_types = set(pa_receipt.artifact_types_present) | set(lh_receipt.artifact_types_present)
    assert combined_types == set(ArtifactType), (
        f"Expected all 8 artifact types across golden fixtures, missing: "
        f"{set(ArtifactType) - combined_types}"
    )

    # Prior Auth domain checks: syn-p-00412 amber ESCALATE_HUMAN, C4 grounding, RFC 6902 patch.
    pa_by_type = {a.artifact_type: a.payload for a in pa_artifacts}
    hitl = pa_by_type[ArtifactType.HITL_DECISION]
    assert isinstance(hitl, HitlDecisionArtifact)
    assert hitl.subject_id == "syn-p-00412"
    assert hitl.disposition == HitlDisposition.ESCALATE_HUMAN
    assert hitl.autonomous_denial_blocked is True
    assert hitl.resolution is None

    text_prov = pa_by_type[ArtifactType.TEXT_PROVENANCE]
    assert isinstance(text_prov, TextProvenanceArtifact)
    assert text_prov.grounding_verified is True
    assert text_prov.deterministic_rule_eval is not None
    assert text_prov.deterministic_rule_eval.computed_value == 21

    # Finding #7: Apply jsonpatch.JsonPatch DIRECTLY to raw wire patch_rfc6902 without re-dumping.
    raw_json_state_events = [
        ev
        for ev in pa_raw_events
        if ev.get("type") == EventType.CUSTOM.value
        and isinstance(ev.get("value"), dict)
        and ev["value"].get("artifact_type") == ArtifactType.JSON_STATE.value
    ]
    assert len(raw_json_state_events) == 1
    raw_json_state_payload = raw_json_state_events[0]["value"]["payload"]
    raw_patch_list = raw_json_state_payload["patch_rfc6902"]
    assert all("from_path" not in op for op in raw_patch_list)
    raw_applied = jsonpatch.JsonPatch(raw_patch_list).apply(
        raw_json_state_payload["before_state"], in_place=False
    )
    assert raw_applied["candidate_disposition"] == "ESCALATE_HUMAN"

    json_state = pa_by_type[ArtifactType.JSON_STATE]
    assert isinstance(json_state, JsonStateArtifact)
    assert json_state.before_state is not None
    patch_dicts = [op.model_dump(mode="json") for op in json_state.patch_rfc6902]
    applied = jsonpatch.JsonPatch(patch_dicts).apply(json_state.before_state, in_place=False)
    assert applied["candidate_disposition"] == "ESCALATE_HUMAN"

    # Lakehouse domain checks: $0.00 decimal_str parity, <10 suppression, 1.72x & 71.4%.
    lh_by_type = {a.artifact_type: a.payload for a in lh_artifacts}
    table_delta = lh_by_type[ArtifactType.TABLE_DELTA]
    assert isinstance(table_delta, TableDeltaArtifact)
    assert table_delta.parity_checksum.matched is True
    assert table_delta.suppressed_cells[0].display_value == "<10 (Suppressed)"

    metric = lh_by_type[ArtifactType.METRIC_COMPARE]
    assert isinstance(metric, MetricCompareArtifact)
    assert "1.72x" in metric.delta_badge
    assert "71.4%" in metric.delta_badge


def test_wire_json_schema_validator_rejects_from_path_and_extra_properties(
    repo_root: Path,
) -> None:
    """Prove the stdlib JSON Schema validator enforces additionalProperties: false."""
    exported_schema = _load_exported_schema(repo_root)
    bad_patch_op = {"op": "replace", "path": "/step", "value": 2, "from_path": None}
    errs = validate_against_json_schema(
        bad_patch_op,
        {"$ref": "#/$defs/JsonPatchOperation"},
        exported_schema,
    )
    assert any("additional property 'from_path'" in err for err in errs)


# ---------------------------------------------------------------------------
# Offline Unit Tests for .agents/hooks.json & .agents/hooks/*.py
# ---------------------------------------------------------------------------


def _run_hook(repo_root: Path, command: str, hook_input: dict[str, Any]) -> dict[str, Any]:
    agents_dir = repo_root / ".agents"
    proc = subprocess.run(
        shlex.split(command),
        cwd=agents_dir,
        input=json.dumps(hook_input),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Hook must exit 0 (got {proc.returncode}): {proc.stderr}"
    return json.loads(proc.stdout)


def _run_hook_raw(repo_root: Path, command: str, raw_stdin: bytes) -> dict[str, Any]:
    agents_dir = repo_root / ".agents"
    proc = subprocess.run(
        shlex.split(command),
        cwd=agents_dir,
        input=raw_stdin,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, f"Hook must exit 0 (got {proc.returncode}): {proc.stderr!r}"
    return json.loads(proc.stdout.decode("utf-8"))


def test_hooks_json_schema_and_offline_guard_enforcement(repo_root: Path) -> None:
    hooks_json_path = repo_root / ".agents" / "hooks.json"
    hooks_cfg = json.loads(hooks_json_path.read_text(encoding="utf-8"))

    for hook_name in ("shell-guard", "data-leakage-guard", "contract-immutability-guard"):
        assert hook_name in hooks_cfg
        assert hooks_cfg[hook_name]["enabled"] is True

    assert hooks_cfg["data-leakage-guard"]["PreToolUse"][0]["matcher"] == (
        "write_file|edit_file|run_command"
    )

    shell_cmd = hooks_cfg["shell-guard"]["PreToolUse"][0]["hooks"][0]["command"]
    leak_cmd = hooks_cfg["data-leakage-guard"]["PreToolUse"][0]["hooks"][0]["command"]
    immut_cmd = hooks_cfg["contract-immutability-guard"]["PreToolUse"][0]["hooks"][0]["command"]

    # 1. Shell guard tests
    for dangerous_cmd in (
        "sudo rm -rf /tmp/x",
        "sysctl -a",
        "docker restart mlflow",
        "echo x > ../databricks-hls-prior-auth-agent/README.md",
    ):
        res = _run_hook(
            repo_root,
            shell_cmd,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": dangerous_cmd}}},
        )
        assert res["decision"] == "deny", f"Expected deny for {dangerous_cmd!r}"

    for safe_cmd in (
        "uv run pytest -v",
        "git -C ~/Developer/databricks-hls-prior-auth-agent status --short",
    ):
        res = _run_hook(
            repo_root,
            shell_cmd,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": safe_cmd}}},
        )
        assert res["decision"] == "allow", f"Expected allow for {safe_cmd!r}"

    # 2. Data leakage guard tests (synthetic leak tokens assembled dynamically)
    fake_user_path = _HOST_HOME_PREFIX + "alice/private/file.txt"
    fake_pat = "dapi" + "0123456789abcdef01234567"
    fake_bearer = "Bearer " + "synthetic_secret_token_999999"
    fake_jwt = (
        "eyJhbGciOiJIUzI1NiJ9."
        + "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
        + "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    for bad_content in (fake_user_path, fake_pat, fake_bearer, fake_jwt):
        res = _run_hook(
            repo_root,
            leak_cmd,
            {
                "toolCall": {
                    "name": "write_file",
                    "args": {"Path": "notes.txt", "Content": bad_content},
                }
            },
        )
        assert res["decision"] == "deny"

    res = _run_hook(
        repo_root,
        leak_cmd,
        {
            "toolCall": {
                "name": "write_file",
                "args": {"Path": "notes.txt", "Content": "100% synthetic syn-p-00412"},
            }
        },
    )
    assert res["decision"] == "allow"

    # 3. Contract immutability guard tests (enforces by default without requiring git tag)
    for protected_target in (
        "src/contracts/schemas.py",
        ".importlinter",
        ".agents/hooks.json",
        ".agents/hooks/shell_guard.py",
    ):
        res = _run_hook(
            repo_root,
            immut_cmd,
            {
                "cwd": str(repo_root),
                "toolCall": {
                    "name": "edit_file",
                    "args": {"Path": str(repo_root / protected_target), "Replacement": "x"},
                },
            },
        )
        assert res["decision"] == "deny", f"Expected deny for {protected_target}"

    res = _run_hook(
        repo_root,
        immut_cmd,
        {
            "cwd": str(repo_root),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "sed -i '' 's/a/b/' src/contracts/schemas.py"},
            },
        },
    )
    assert res["decision"] == "deny"

    # Allowed edits outside frozen boundaries and read-only checks
    res = _run_hook(
        repo_root,
        immut_cmd,
        {
            "cwd": str(repo_root),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": str(repo_root / "src/sdk/emitter.py"), "Content": "# ok"},
            },
        },
    )
    assert res["decision"] == "allow"

    res = _run_hook(
        repo_root,
        immut_cmd,
        {
            "cwd": str(repo_root),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "uv run pytest -v tests/contracts/"},
            },
        },
    )
    assert res["decision"] == "allow"


@pytest.mark.parametrize(
    "bypass_cmd",
    [
        "echo x >>src/contracts/schemas.py",
        "echo x >.importlinter",
        "echo x >>.agents/hooks.json",
        "echo x >.agents/hooks/shell_guard.py",
        "dd if=/dev/null of=src/contracts/schemas.py",
        (
            "python3.12 -c "
            "\"from pathlib import Path; Path('src/contracts/schemas.py').write_text('')\""
        ),
        "uv run python -c \"import os; os.remove('src/contracts/schemas.py')\"",
        "python3.12 -c \"from pathlib import Path; Path('.importlinter').unlink()\"",
        "python3.12 -c \"import shutil; shutil.rmtree('.agents/hooks')\"",
        "python3.12 -c \"open('src/contracts/schemas.py', 'w').write('x')\"",
        "find src/contracts -delete",
        "git checkout -- src/contracts/schemas.py",
        "git restore src/contracts/schemas.py",
        "git rm src/contracts/schemas.py",
        "patch -p1 .importlinter",
        "install -m 644 /tmp/x .importlinter",
        "rsync -a /tmp/x src/contracts/",
        "perl -i -pe 's/a/b/' src/contracts/schemas.py",
        "tee src/contracts/schemas.py",
        "rm src/contracts/schemas.py",
        "mv .importlinter /tmp/x",
        "cp /tmp/x .importlinter",
        "chmod 777 .importlinter",
        "touch src/contracts/new.py",
        "truncate -s 0 .importlinter",
        "ls src/contracts && rm -rf /tmp/x",
        "cat .importlinter || true",
        "cat .importlinter; echo hi",
        "cat .importlinter\necho hi",
        "cat src/contracts/schemas.py > /tmp/leak",
        "uv run ruff format src scripts tests .agents/hooks",
        "uv run ruff check --fix src scripts tests .agents/hooks",
    ],
)
def test_regression_contract_immutability_guard_blocks_bypasses(
    repo_root: Path,
    bypass_cmd: str,
) -> None:
    """Finding #1: spaceless redirects, dd of=, scripting tools, chaining, and mutators."""
    hooks_cfg = json.loads((repo_root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    immut_cmd = hooks_cfg["contract-immutability-guard"]["PreToolUse"][0]["hooks"][0]["command"]
    res = _run_hook(
        repo_root,
        immut_cmd,
        {
            "cwd": str(repo_root),
            "toolCall": {"name": "run_command", "args": {"CommandLine": bypass_cmd}},
        },
    )
    assert res["decision"] == "deny", f"Expected deny for {bypass_cmd!r}"


@pytest.mark.parametrize(
    "readonly_cmd",
    [
        "uv run pytest -v tests/contracts/",
        "uv run ruff check src scripts tests .agents/hooks",
        "uv run ruff format --check src scripts tests .agents/hooks",
        "uv run basedpyright",
        "uv run lint-imports",
        "uv run python scripts/export_ts_contracts.py --check",
        "git status -- src/contracts/",
        "git diff src/contracts/schemas.py",
        "git log -n 3 -- src/contracts/schemas.py",
        "cat src/contracts/schemas.py",
        "head -n 10 .importlinter",
        "tail -n 10 .importlinter",
        "rg FiniteFloat src/contracts/",
        "grep FiniteFloat src/contracts/schemas.py",
        "ls -la .agents/hooks",
        "wc -l src/contracts/schemas.py",
    ],
)
def test_regression_contract_immutability_guard_allows_readonly_allowlist(
    repo_root: Path,
    readonly_cmd: str,
) -> None:
    """Finding #1: strict read-only allowlist permits legitimate inspection/lint/test commands."""
    hooks_cfg = json.loads((repo_root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    immut_cmd = hooks_cfg["contract-immutability-guard"]["PreToolUse"][0]["hooks"][0]["command"]
    res = _run_hook(
        repo_root,
        immut_cmd,
        {
            "cwd": str(repo_root),
            "toolCall": {"name": "run_command", "args": {"CommandLine": readonly_cmd}},
        },
    )
    assert res["decision"] == "allow", f"Expected allow for {readonly_cmd!r}"


@pytest.mark.parametrize(
    "dangerous_cmd",
    [
        "ls ../databricks-hls-prior-auth-agent && touch ../databricks-hls-prior-auth-agent/x",
        "ls ../lakehouse-pyspark-migration-kit || true",
        "ls ../databricks-local-platform-mirror; echo x",
        "ls ../ClinicalPrism | tee /tmp/out",
        "ls ../ClinicalFinanceAnalytics\necho x",
        "ls ../ClinicAtlas $(id)",
        "ls ../ClinicAtlas `id`",
        "cat ../ClinicalPrism/README.md > /tmp/out",
        "find ../databricks-hls-prior-auth-agent -delete",
        "find ../ClinicalPrism -exec rm {} +",
        "git -C ../databricks-hls-prior-auth-agent branch -D main",
        "git -C ../databricks-hls-prior-auth-agent branch -d feat",
        "git -C ../databricks-hls-prior-auth-agent branch -m old new",
        "git -C ../databricks-hls-prior-auth-agent branch -f main",
        "git -C ../databricks-hls-prior-auth-agent branch new-branch",
        "sed -i '' 's/a/b/' ../ClinicAtlas/README.md",
        "/usr/bin/sudo id",
        "/usr/sbin/sysctl -a",
        "/usr/bin/pip3 install requests",
        "python3.12 -m pip install requests",
        "/opt/homebrew/bin/python3.12 -m pip install requests",
        "uv pip install --system requests",
        "docker restart mlflow",
        "docker compose restart",
        "orb restart",
        "sh -c '/usr/bin/sudo id'",
    ],
)
def test_regression_shell_guard_blocks_bypasses(
    repo_root: Path,
    dangerous_cmd: str,
) -> None:
    """Finding #2: sibling repo chaining/destructive flags and path-qualified banned commands."""
    hooks_cfg = json.loads((repo_root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    shell_cmd = hooks_cfg["shell-guard"]["PreToolUse"][0]["hooks"][0]["command"]
    res = _run_hook(
        repo_root,
        shell_cmd,
        {"toolCall": {"name": "run_command", "args": {"CommandLine": dangerous_cmd}}},
    )
    assert res["decision"] == "deny", f"Expected deny for {dangerous_cmd!r}"


@pytest.mark.parametrize(
    "safe_sibling_cmd",
    [
        "git -C ~/Developer/databricks-hls-prior-auth-agent status --short",
        "git -C ~/Developer/lakehouse-pyspark-migration-kit diff --stat",
        "git -C ~/Developer/databricks-local-platform-mirror log -n 3",
        "git -C ~/Developer/ClinicalPrism rev-parse HEAD",
        "git -C ~/Developer/ClinicalFinanceAnalytics show HEAD:README.md",
        "git -C ~/Developer/ClinicAtlas branch --show-current",
        "git -C ~/Developer/ClinicAtlas branch --list",
        "ls -la ../ClinicalPrism",
        "cat ../ClinicAtlas/README.md",
        "head -n 5 ../ClinicalFinanceAnalytics/README.md",
        "tail -n 5 ../ClinicalPrism/README.md",
        "rg schema ../ClinicalPrism",
        "grep schema ../ClinicAtlas/README.md",
        "wc -l ../ClinicAtlas/README.md",
    ],
)
def test_regression_shell_guard_allows_single_readonly_sibling_commands(
    repo_root: Path,
    safe_sibling_cmd: str,
) -> None:
    """Finding #2: single unchained read-only sibling commands remain allowed."""
    hooks_cfg = json.loads((repo_root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    shell_cmd = hooks_cfg["shell-guard"]["PreToolUse"][0]["hooks"][0]["command"]
    res = _run_hook(
        repo_root,
        shell_cmd,
        {"toolCall": {"name": "run_command", "args": {"CommandLine": safe_sibling_cmd}}},
    )
    assert res["decision"] == "allow", f"Expected allow for {safe_sibling_cmd!r}"


def test_regression_data_leakage_guard_hardening_and_run_command_writes(
    repo_root: Path,
) -> None:
    """Finding #5: lowercase/Base64 Bearer, basic-auth URLs, bare host paths, and run_command."""
    hooks_cfg = json.loads((repo_root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    leak_cmd = hooks_cfg["data-leakage-guard"]["PreToolUse"][0]["hooks"][0]["command"]

    bare_home = "HOME=" + _HOST_HOME_PREFIX + "alice"
    lc_bearer = "bearer " + "dG9rZW4rMTIzNC81Njc4=="
    uc_bearer = "BEARER " + "AbCdEfGhIjKlMnOp+/=~.-"
    basic_auth = "https://svc:s3cr3tPass@db.internal.local/query"
    fake_pat = "dapi" + "0123456789abcdef01234567"

    for secret in (bare_home, lc_bearer, uc_bearer, basic_auth):
        res = _run_hook(
            repo_root,
            leak_cmd,
            {"toolCall": {"name": "write_file", "args": {"Path": "out.txt", "Content": secret}}},
        )
        assert res["decision"] == "deny", f"Expected deny on write_file for {secret!r}"

    # File-mutating run_command calls containing secrets or host paths must be denied.
    mutating_leak_cmds = [
        f'echo "{bare_home}" > notes.txt',
        f'echo "{lc_bearer}" >> notes.txt',
        f'echo "{basic_auth}" | tee notes.txt',
        f"python3.12 -c \"from pathlib import Path; Path('x').write_text('{fake_pat}')\"",
        f"python3.12 -c \"open('x', 'w').write('{bare_home}')\"",
        f"sed -i '' 's/a/{lc_bearer}/' notes.txt",
        f"perl -i -pe 's/a/{fake_pat}/' notes.txt",
        f"cat <<EOF\n{bare_home}\nEOF",
        f"cp {_HOST_HOME_PREFIX}alice/secret.txt ./notes.txt",
        f"mv {_HOST_HOME_PREFIX}alice/secret.txt ./notes.txt",
    ]
    for bad_cmd in mutating_leak_cmds:
        res = _run_hook(
            repo_root,
            leak_cmd,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": bad_cmd}}},
        )
        assert res["decision"] == "deny", f"Expected deny on run_command for {bad_cmd!r}"

    # Read-only CLI probes must NOT trigger false positives.
    readonly_probes = [
        f"ls -la {_HOST_HOME_PREFIX}alice/Developer/glassbox-flow",
        f"git -C {_HOST_HOME_PREFIX}alice/Developer/databricks-hls-prior-auth-agent status --short",
        f'rg -n "{fake_pat}" src/',
    ]
    for safe_probe in readonly_probes:
        res = _run_hook(
            repo_root,
            leak_cmd,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": safe_probe}}},
        )
        assert res["decision"] == "allow", f"Unexpected false positive for {safe_probe!r}"


def test_regression_all_hooks_fail_closed_on_nul_bytes_and_malformed_json(
    repo_root: Path,
) -> None:
    """Findings #1, #2, #5: NUL bytes and malformed JSON must exit 0 with decision='deny'."""
    hooks_cfg = json.loads((repo_root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    hook_cmds = [
        hooks_cfg["contract-immutability-guard"]["PreToolUse"][0]["hooks"][0]["command"],
        hooks_cfg["shell-guard"]["PreToolUse"][0]["hooks"][0]["command"],
        hooks_cfg["data-leakage-guard"]["PreToolUse"][0]["hooks"][0]["command"],
    ]

    nul_path_payload = json.dumps(
        {
            "cwd": str(repo_root),
            "toolCall": {
                "name": "write_file",
                "args": {"Path": "src/contracts/\x00schemas.py", "Content": "ok\x00"},
            },
        }
    ).encode("utf-8")
    nul_cmd_payload = json.dumps(
        {
            "cwd": str(repo_root),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "echo hi\x00"},
            },
        }
    ).encode("utf-8")

    for hook_cmd in hook_cmds:
        for raw_payload in (b"\x00{bad", b"{malformed json", b"[]"):
            res = _run_hook_raw(repo_root, hook_cmd, raw_payload)
            assert res["decision"] == "deny"

    # Specific NUL-byte tool payloads for each guard
    immut_res = _run_hook_raw(repo_root, hook_cmds[0], nul_path_payload)
    assert immut_res["decision"] == "deny"

    shell_res = _run_hook_raw(repo_root, hook_cmds[1], nul_cmd_payload)
    assert shell_res["decision"] == "deny"

    leak_res = _run_hook_raw(repo_root, hook_cmds[2], nul_path_payload)
    assert leak_res["decision"] == "deny"
