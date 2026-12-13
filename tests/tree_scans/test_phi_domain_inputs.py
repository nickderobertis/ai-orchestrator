"""The documented host command selects the journeys that execute it."""

import pytest
from nx_inputs import covers, target_input_globs

from orchestrator.root import REPO_ROOT

pytestmark = pytest.mark.reads_docs


@pytest.mark.parametrize("target", ["test", "test-host"])
def test_only_the_phi_document_selects_the_phi_journeys(target: str) -> None:
    inputs = target_input_globs("tests/phi_domain", target)
    assert covers(inputs, "docs/phi-domain.md")
    others = [
        str(path.relative_to(REPO_ROOT))
        for path in (REPO_ROOT / "docs").rglob("*")
        if path.is_file() and path.name != "phi-domain.md"
    ]
    assert others
    assert not [path for path in others if covers(inputs, path)]
