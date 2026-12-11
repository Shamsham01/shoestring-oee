"""masterdata 0010 is a label-only migration for assembly areas."""

from pathlib import Path


def test_masterdata_0010_does_not_remove_or_add_links():
    migration = (
        Path(__file__).resolve().parents[1]
        / "apps/masterdata/migrations"
        / "0010_alter_assemblycell_options_alter_department_options_and_more.py"
    )
    source = migration.read_text()
    assert "AlterModelOptions" in source
    assert "AlterField" in source
    assert "RemoveField" not in source
    assert "RunSQL" not in source
