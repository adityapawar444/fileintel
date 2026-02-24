from pathlib import Path

from fileintel.services.hash_service import HashService


def test_partial_and_full_hash_match_for_small_file(tmp_path: Path) -> None:
    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"hello fileintel")

    service = HashService(partial_bytes=1024 * 1024)
    assert service.partial_hash(sample) == service.full_hash(sample)
