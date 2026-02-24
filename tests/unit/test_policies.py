from pathlib import Path

from fileintel.domain.policies import category_for_extension, choose_retention_recommendation


def test_category_for_extension_defaults_to_other() -> None:
    assert category_for_extension(".unknown") == "Other"


def test_choose_retention_respects_folder_priority(file_record_factory) -> None:
    preferred = Path("/tmp/preferred")
    records = [
        file_record_factory(path=Path("/tmp/other/a.txt")),
        file_record_factory(path=Path("/tmp/preferred/a.txt")),
    ]
    recommendation = choose_retention_recommendation(records, folder_priority=[preferred])
    assert recommendation.retain_path == Path("/tmp/preferred/a.txt")
    assert recommendation.delete_candidates == [Path("/tmp/other/a.txt")]
