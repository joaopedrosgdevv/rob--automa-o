"""Confirma que o registro aberto no Portal realmente corresponde ao termo pesquisado.

Bug real encontrado em producao: sob carga (ex.: consultas concorrentes), o
Portal por vezes devolve `#countResultados` > 0 e uma lista de resultados
aparentemente valida, mas que na pratica e uma listagem generica/default
(nao filtrada pelo termo pesquisado) - sem sinalizar erro algum (sem WAF
challenge, sem timeout). O sintoma observado: consultas por "Silva", "Souza"
e um CPF especifico, executadas ao mesmo tempo, todas abriram o MESMO
registro de uma pessoa sem nenhuma relacao com nenhum dos termos.

Este modulo garante que isso nunca vire um "sucesso" silencioso: depois de
abrir o primeiro resultado, comparamos os dados realmente extraidos contra o
termo pesquisado antes de aceitar a consulta como valida.
"""

from __future__ import annotations

import unicodedata

from app.models.domain import PersonOverview, SearchType


def _strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    return "".join(char for char in normalized if not unicodedata.combining(char))


def name_matches(search_term: str, person_name: str | None) -> bool:
    """True se `search_term` aparecer (sem acento, case-insensitive) dentro do nome da pessoa."""
    if not person_name or not search_term.strip():
        return False
    normalized_term = _strip_accents(search_term).upper().strip()
    normalized_name = _strip_accents(person_name).upper()
    return normalized_term in normalized_name


def masked_identifier_matches(search_digits: str, masked_value: str) -> bool:
    """Compara os digitos VISIVEIS de uma mascara (`***.444.777-**`) contra o valor buscado.

    O Portal mascara CPF/NIS revelando alguns digitos e ocultando outros com
    `*`. Digitos ocultos sao ignorados na comparacao (o Portal pode fazer
    correspondencia por substring/proximidade nos digitos ocultos - isso e
    esperado); o que precisa necessariamente bater sao os digitos que o
    Portal efetivamente REVELA, posicao a posicao.
    """
    mask_chars = [c for c in masked_value if c.isdigit() or c == "*"]
    if len(mask_chars) != len(search_digits) or not search_digits:
        return False
    return all(
        mask_char == "*" or mask_char == digit
        for mask_char, digit in zip(mask_chars, search_digits, strict=True)
    )


def result_matches_query(
    search_type: SearchType, search_value: str, overview: PersonOverview
) -> bool:
    """Confirma que a `PersonOverview` extraida corresponde ao que foi realmente pesquisado."""
    if search_type == SearchType.NOME:
        return name_matches(search_value, overview.nome)

    # CPF ou NIS: procura QUALQUER identificador mascarado (rotulado "CPF" ou
    # "NIS") cujos digitos visiveis batam com o valor buscado.
    for label, value in overview.identificadores.items():
        label_upper = label.upper()
        if ("CPF" in label_upper or "NIS" in label_upper) and masked_identifier_matches(
            search_value, value
        ):
            return True
    return False
