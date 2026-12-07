import pytest

from inventory_agent.stage3_colab import _validate_project_binding


EXTENSION_REF = "uaipjupgerdppzwhlgjo"


def test_project_binding_accepts_only_the_pinned_extension_target(monkeypatch):
    monkeypatch.setenv("SUPABASE_EXPECTED_PROJECT_REF", EXTENSION_REF)
    _validate_project_binding(f"https://{EXTENSION_REF}.supabase.co", EXTENSION_REF)
    with pytest.raises(RuntimeError, match="pinned for this runtime"):
        _validate_project_binding("https://wdzedqbsglllnzigsvie.supabase.co", "wdzedqbsglllnzigsvie")


def test_project_binding_rejects_mismatched_url_and_reference(monkeypatch):
    monkeypatch.delenv("SUPABASE_EXPECTED_PROJECT_REF", raising=False)
    with pytest.raises(RuntimeError, match="identify the same project"):
        _validate_project_binding("https://wdzedqbsglllnzigsvie.supabase.co", EXTENSION_REF)
