import ast
from pathlib import Path

import yaml

from common.config import SERVICE_NAMES

ROOT = Path(__file__).resolve().parents[2]


def test_services_never_import_another_services_implementation():
    for service in SERVICE_NAMES:
        for source in (ROOT / "services" / service).glob("*.py"):
            tree = ast.parse(source.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("services."):
                    assert node.module.split(".")[1] == service, (source, node.module)


def test_compose_separates_nine_databases_and_has_ten_images():
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    databases = []
    for name in SERVICE_NAMES:
        dockerfile = ROOT / services[name]["build"]["dockerfile"]
        content = dockerfile.read_text(encoding="utf-8")
        assert f"COPY services/{name} /code/services/{name}" in content
        assert "COPY services /code/services" not in content
        assert "USER app" in content
        environment = services[name]["environment"]
        if name == "max_gateway":
            assert "DATABASE_URL" not in environment
        else:
            databases.append(environment["DATABASE_URL"].split("@")[1])
    assert len(set(databases)) == 9


def test_deploy_cannot_run_before_quality_and_build():
    workflow = yaml.safe_load((ROOT / ".github/workflows/microservices.yml").read_text(encoding="utf-8"))
    for job in ("dockerhub", "yandex"):
        assert workflow["jobs"][job]["needs"] == ["quality", "build"]
        assert "workflow_dispatch" in workflow["jobs"][job]["if"]
