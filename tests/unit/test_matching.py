"""Testes da validacao de correspondencia busca->resultado (app/utils/matching.py).

Os exemplos usados aqui reproduzem casos reais observados durante o
desenvolvimento e a auditoria: um match legitimo (CPF pesquisado batendo
por substring com o CPF real de "Jean Carlos Monteiro") e o bug relatado
pelo usuario (resultado generico "A AI PIRAHA" devolvido para qualquer
termo, sem nenhuma relacao com o que foi buscado).
"""

from __future__ import annotations

import pytest

from app.models.domain import PersonOverview, SearchType
from app.utils.matching import (
    masked_identifier_matches,
    name_matches,
    result_matches_query,
)

# CPF de teste usado nos scripts/README (digito verificador valido).
SEARCHED_CPF_DIGITS = "11144477735"


class TestNameMatches:
    def test_matches_when_term_is_substring_of_full_name(self) -> None:
        assert name_matches("Silva", "GISLAINE SILVA DA SILVA E SILVA") is True

    def test_matches_case_insensitively(self) -> None:
        assert name_matches("souza", "ALINE SOUZA DE SOUZA E SOUZA") is True

    def test_matches_ignoring_accents(self) -> None:
        assert name_matches("Sao", "JOSE SAO PEDRO DA SILVA") is True
        assert name_matches("São", "JOSE SAO PEDRO DA SILVA") is True

    def test_rejects_unrelated_name(self) -> None:
        """Caso real do bug relatado: nome devolvido nao tem nenhuma relacao com a busca."""
        assert name_matches("Silva", "A AI PIRAHA") is False
        assert name_matches("Souza", "A AI PIRAHA") is False

    def test_rejects_when_person_name_is_none(self) -> None:
        assert name_matches("Silva", None) is False

    def test_rejects_blank_search_term(self) -> None:
        assert name_matches("   ", "QUALQUER NOME") is False

    def test_strips_surrounding_whitespace(self) -> None:
        assert name_matches("  Silva  ", "FULANO SILVA DA SILVA") is True


class TestMaskedIdentifierMatches:
    def test_matches_when_revealed_digits_correspond_to_search(self) -> None:
        """Caso real: CPF buscado 111.444.777-35 -> Jean Carlos Monteiro, CPF real ***.444.777-**."""
        assert masked_identifier_matches(SEARCHED_CPF_DIGITS, "***.444.777-**") is True

    def test_rejects_when_revealed_digits_differ(self) -> None:
        """Caso real do bug: CPF buscado 111.444.777-35, mas devolveu ***.569.542-** (A AI PIRAHA)."""
        assert masked_identifier_matches(SEARCHED_CPF_DIGITS, "***.569.542-**") is False

    def test_rejects_when_length_mismatches(self) -> None:
        assert masked_identifier_matches("123", "***.444.777-**") is False

    def test_rejects_empty_search_digits(self) -> None:
        assert masked_identifier_matches("", "***.444.777-**") is False

    def test_matches_fully_revealed_value(self) -> None:
        assert masked_identifier_matches(SEARCHED_CPF_DIGITS, "111.444.777-35") is True


class TestResultMatchesQuery:
    def test_nome_search_accepts_matching_person(self) -> None:
        overview = PersonOverview(nome="GISLAINE SILVA DA SILVA E SILVA")
        assert result_matches_query(SearchType.NOME, "Silva", overview) is True

    def test_nome_search_rejects_unrelated_person(self) -> None:
        overview = PersonOverview(nome="A AI PIRAHA")
        assert result_matches_query(SearchType.NOME, "Silva", overview) is False

    def test_cpf_search_accepts_matching_identifier(self) -> None:
        overview = PersonOverview(
            nome="JEAN CARLOS MONTEIRO",
            identificadores={"CPF": "***.444.777-**"},
        )
        assert result_matches_query(SearchType.CPF, SEARCHED_CPF_DIGITS, overview) is True

    def test_cpf_search_rejects_unrelated_identifier(self) -> None:
        """Reproduz o bug relatado: CPF buscado, mas o registro aberto e de outra pessoa."""
        overview = PersonOverview(
            nome="A AI PIRAHA",
            identificadores={"Nome": "A AI PIRAHA", "CPF": "***.569.542-**"},
        )
        assert result_matches_query(SearchType.CPF, SEARCHED_CPF_DIGITS, overview) is False

    def test_cpf_search_rejects_when_no_identifier_present(self) -> None:
        overview = PersonOverview(nome="ALGUEM", identificadores={})
        assert result_matches_query(SearchType.CPF, SEARCHED_CPF_DIGITS, overview) is False

    @pytest.mark.parametrize("label", ["CPF", "Cpf", "NIS"])
    def test_cpf_or_nis_label_variants_are_recognized(self, label: str) -> None:
        overview = PersonOverview(identificadores={label: "***.444.777-**"})
        assert result_matches_query(SearchType.CPF, SEARCHED_CPF_DIGITS, overview) is True
