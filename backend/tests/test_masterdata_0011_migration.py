"""masterdata 0011 adds product unit_of_measure with a safe default."""

from pathlib import Path


def test_masterdata_0011_adds_unit_of_measure_with_default():
    migration = (
        Path(__file__).resolve().parents[1]
        / "apps/masterdata/migrations"
        / "0011_product_unit_of_measure.py"
    )
    source = migration.read_text()
    assert "AddField" in source
    assert "unit_of_measure" in source
    assert 'default="pcs"' in source
    assert 'db_default="pcs"' in source
    assert "RemoveField" not in source
    assert "RunSQL" not in source
