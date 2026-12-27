import app


def test_backend_is_installed_with_a_version() -> None:
    assert app.__version__
