import anac_rbacs


def test_package_exposes_entrypoint() -> None:
    assert callable(anac_rbacs.main)
