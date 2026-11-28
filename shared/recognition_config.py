"""Limiares do reconhecimento de alimentos (deteccao de imagem nao alimentar e
selecao manual), lidos das variaveis de ambiente.

Os valores sao lidos UMA vez, na importacao do modulo do SigLIP (portanto no
startup da API, antes de qualquer requisicao), e validados: configuracao
invalida interrompe a inicializacao com RuntimeError em vez de produzir um
reconhecimento silenciosamente incorreto. Alterar uma variavel exige reiniciar
a API; todas as requisicoes usam o mesmo conjunto de valores.

Os padroes sao pontos de partida ajustaveis, calibrados com as imagens do
projeto (images/alimentos e SiglIp/images) - nao sao garantia de acuracia.

Variavel                          Padrao  Faixa aceita  Finalidade
RECOGNITION_NEG_MAX               0.50    (0, 1]        rejeita (not_food) se o prompt negativo
                                                         mais provavel atingir este valor
RECOGNITION_FOOD_MIN              0.35    [0, 1)        rejeita (low_food_score) se a massa
                                                         somada dos alimentos ficar abaixo
RECOGNITION_MIN_MARGIN            0.10    [0, 1)        diferenca minima entre os 2 melhores
                                                         alimentos; abaixo = ambiguo (manual)
RECOGNITION_MIN_AUTO_CONFIDENCE   0.70    [0, 1]        confianca minima para o reconhecimento
                                                         automatico (mesmo limite do firmware)
"""

import math
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class RecognitionThresholds:
    """Limiares validados usados por SiglIp.test_01_Siglip._decide_recognition."""

    neg_max: float = 0.50
    food_min: float = 0.35
    min_margin: float = 0.10
    min_auto_confidence: float = 0.70


# nome da variavel -> (atributo, minimo, minimo_incluso, maximo, maximo_incluso)
_ENV_SPECS = {
    "RECOGNITION_NEG_MAX": ("neg_max", 0.0, False, 1.0, True),
    "RECOGNITION_FOOD_MIN": ("food_min", 0.0, True, 1.0, False),
    "RECOGNITION_MIN_MARGIN": ("min_margin", 0.0, True, 1.0, False),
    "RECOGNITION_MIN_AUTO_CONFIDENCE": ("min_auto_confidence", 0.0, True, 1.0, True),
}


def _parse_threshold(name: str, raw: str, low: float, low_inclusive: bool,
                     high: float, high_inclusive: bool) -> float:
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name}='{raw}' invalido: informe um numero (ex.: 0.50).") from exc

    if not math.isfinite(value):
        raise RuntimeError(f"{name}='{raw}' invalido: o valor precisa ser finito.")

    above_low = value >= low if low_inclusive else value > low
    below_high = value <= high if high_inclusive else value < high
    if not (above_low and below_high):
        interval = f"{'[' if low_inclusive else '('}{low:g}, {high:g}{']' if high_inclusive else ')'}"
        raise RuntimeError(f"{name}={value:g} fora da faixa aceita {interval}.")
    return value


def load_recognition_thresholds(environ=None) -> RecognitionThresholds:
    """Le e valida os limiares; variavel ausente ou vazia usa o padrao."""
    environ = os.environ if environ is None else environ
    defaults = RecognitionThresholds()
    values = {}

    for name, (attribute, low, low_inclusive, high, high_inclusive) in _ENV_SPECS.items():
        raw = environ.get(name)
        if raw is None or not raw.strip():
            values[attribute] = getattr(defaults, attribute)
            continue
        values[attribute] = _parse_threshold(name, raw.strip(), low, low_inclusive, high, high_inclusive)

    return RecognitionThresholds(**values)
