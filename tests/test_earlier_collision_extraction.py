import importlib.util
from pathlib import Path

import pandas as pd
import pytest


def extraction_module():
    path = Path(__file__).resolve().parents[1] / "scripts/19_extract_earlier_collisions.py"
    spec = importlib.util.spec_from_file_location("earlier_collisions", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_chunked_selection_conserves_rows_and_preserves_string_identifiers(tmp_path):
    module = extraction_module()
    source = tmp_path / "source.csv"
    source.write_text("collision_year,collision_index,local_authority_ons_district\n"
                      "2020,0001,E09000001\n2021,0002,E09000001\n"
                      "2020,0003,E06000001\n", encoding="utf-8")
    output = tmp_path / "output"
    paths, counts, london, archive = module.extract_years(
        source, output, [2020], first_year=2020, last_year=2021, chunksize=1)
    assert counts == {2020: 2} and london == {2020: 1}
    assert archive == {2020: 2, 2021: 1}
    actual = pd.read_csv(paths[2020], dtype="string")
    assert actual.collision_index.tolist() == ["0001", "0003"]
    assert not list(output.glob("*.csv"))  # Publication follows full-stream validation.


@pytest.mark.parametrize("rows,match", [
    ("2020,0001,E09000001\n", "missing years"),
    ("2020,0001,E09000001\n2021,0002,E09\n2020,0001,E09\n", "Duplicate"),
    ("2020,0001,E09000001\n2022,0002,E09\n", "Unexpected year"),
    ("2020,,E09000001\n2021,0002,E09\n", "Blank identifier"),
])
def test_invalid_archive_never_publishes_a_year(tmp_path, rows, match):
    module = extraction_module()
    source = tmp_path / "source.csv"
    source.write_text("collision_year,collision_index,local_authority_ons_district\n" + rows, encoding="utf-8")
    output = tmp_path / "output"
    with pytest.raises(ValueError, match=match):
        module.extract_years(source, output, [2020], first_year=2020, last_year=2021, chunksize=1)
    assert not list(output.glob("*.csv"))
