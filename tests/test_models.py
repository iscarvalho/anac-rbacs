from anac_rbacs.models import Provision


def make_provision(**overrides: object) -> Provision:
    defaults: dict[str, object] = {
        "rbac": "121",
        "amendment": 25,
        "subpart": "G",
        "section": "121.135",
        "section_title": "Conteúdo do sistema de manuais",
        "path": ("a", "2"),
        "text": "ter uma composição que facilite revisões;",
        "page": 16,
    }
    return Provision.model_validate(defaults | overrides)


def test_citation_includes_paragraph_path() -> None:
    provision = make_provision(path=("a", "2"))

    assert provision.citation == "RBAC 121.135(a)(2)"


def test_citation_without_path_is_section_only() -> None:
    provision = make_provision(section="121.131", path=())

    assert provision.citation == "RBAC 121.131"


def test_appendix_citation_names_the_rbac() -> None:
    provision = make_provision(rbac="135", section="A135.1", path=("a",))

    assert provision.citation == "RBAC 135, A135.1(a)"
