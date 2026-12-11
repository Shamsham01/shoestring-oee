"""masterdata 0012 widens product family code and name to unbounded text."""

from pathlib import Path


def test_masterdata_0012_alters_product_family_code_and_name():
    migration = (
        Path(__file__).resolve().parents[1]
        / "apps/masterdata/migrations/0012_product_family_text_fields.py"
    )
    source = migration.read_text(encoding="utf-8")
    assert "model_name=\"productfamily\"" in source.replace("'", '"')
    assert "TextField" in source
    assert source.count("AlterField") == 2
