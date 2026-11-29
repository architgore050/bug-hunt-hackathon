from app.paths import normalize_virtual_path


def test_virtual_paths_use_slashes_on_every_platform():
    assert normalize_virtual_path(r"src\logic.py") == "src/logic.py"
    assert normalize_virtual_path("src//logic.py") == "src/logic.py"


def test_virtual_paths_reject_absolute_and_traversal_paths():
    for path in ("../secret", "src/../../secret", "/etc/passwd", r"C:\secret.py", r"\\server\share"):
        assert normalize_virtual_path(path) is None
