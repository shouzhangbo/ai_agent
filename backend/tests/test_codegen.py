import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from contracts.codegen import generate  # noqa: E402


def test_generated_files_are_current():
    rendered = generate.render_all()
    for rel_path, content in rendered.items():
        assert (ROOT / rel_path).read_text() == content


def test_generated_python_validates_fixture():
    path = ROOT / generate.OUT_PY
    spec = importlib.util.spec_from_file_location("payloads_generated", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    fixture = json.loads((ROOT / "contracts/fixtures/tool_call.json").read_text())
    module.ToolCallPayload.model_validate(fixture["payload"])
