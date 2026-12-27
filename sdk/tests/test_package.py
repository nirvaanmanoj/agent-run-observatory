import agent_run_observatory


def test_sdk_is_installed_with_a_version() -> None:
    assert agent_run_observatory.__version__
