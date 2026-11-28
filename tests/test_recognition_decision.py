"""Deteccao de imagem sem alimento + selecao manual por usuario (sem o modelo real).

_score_candidates e substituido por pontuacoes controladas: a imagem, o
recorte (OpenCV), os candidatos do banco, os nutrientes e TODA a logica de
decisao (_decide_recognition) sao os reais. Os testes com o SigLIP real estao
em test_food_recognition.py (marcados com @pytest.mark.siglip).

Contrato do firmware (food_recognition_json.c) verificado aqui:
items[i].recognized_food (externo: confidence, manual_selection_required,
candidates) -> .recognized_food (interno: food_id, food_name, nutrients[]).
"""

import math
from dataclasses import replace

import pytest
import torch
from PIL import Image

import SiglIp.test_01_Siglip as siglip
from application.models.application_models import Food, FoodNutrientAssociation
from shared.recognition_config import RecognitionThresholds, load_recognition_thresholds
from test_food_recognition import image_bytes

RICE = "an image of cooked white rice"            # food_id 1
BEANS = "an image of raw black beans"             # food_id 2
COOKED_BEANS = "an image of cooked black beans"   # food_id 3
LETTUCE = "an image of raw curly lettuce"         # food_id 4
EGG = "an image of a fried egg"                   # food_id 6
BANANA = "an image of a raw banana"               # food_id 8
FRIES = "an image of french fries"                # food_id 10
TOMATO = "an image of a raw salad tomato"         # food_id 9

KEYBOARD = "an image of a computer keyboard"
EMPTY_SURFACE = "an image of an empty surface"

ROUTES = (
    pytest.param(None, id="sem-peso"),
    pytest.param(200.0, id="com-peso"),
)


# ---------------------------------------------------------------------------
# Utilitarios
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def reset_previous_images():
    from application.controller import food_recognition

    food_recognition.previous_images.clear()
    yield
    food_recognition.previous_images.clear()


def fake_scores(weights: dict[str, float], floor: float = 0.0):
    """_score_candidates falso: softmax conjunto com a massa indicada por prompt.

    Prompts ausentes recebem `floor`. O total e normalizado para 1, como o
    softmax real.
    """

    def _score(image, texts):
        values = torch.tensor([weights.get(text, floor) for text in texts], dtype=torch.float64)
        return values / values.sum()

    return _score


def post(client, user_id, weight, content=None, keep_previous=False):
    """Envia a imagem; sem keep_previous, usa o fluxo da primeira imagem."""
    if not keep_previous:
        from application.controller import food_recognition

        food_recognition.previous_images.pop(user_id, None)
    content = content or image_bytes(Image.new("RGB", (96, 96), (120, 90, 60)))
    if weight is None:
        return client.post("/food-recognition/image", params={"user_id": user_id},
                           files={"file": ("img.jpg", content, "image/jpeg")})
    return client.post("/food-recognition/image/weight", params={"user_id": user_id, "weight": weight},
                       files={"file": ("img.jpg", content, "image/jpeg")})


def recognition_of(response):
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1
    return items[0]["recognized_food"]


def set_manual(client, user_id, value: bool):
    response = client.patch(f"/user/{user_id}/settings", json={"require_manual_food_selection": value})
    assert response.status_code == 200, response.text


def per_100g(db, food_id):
    return {a.nutrient_id: a.amount for a in db.query(FoodNutrientAssociation).filter_by(food_id=food_id)}


def assert_rejected(recognition, reason):
    """Imagem rejeitada: contrato preservado, nenhum alimento nem candidato."""
    assert recognition["recognized_food"] is None
    assert recognition["is_food"] is False
    assert recognition["rejection_reason"] == reason
    assert recognition["candidates"] == []
    assert recognition["predictions"] == []
    assert recognition["manual_selection_required"] is False
    assert recognition["model"] == "SigLIP" and recognition["language"] == "EN/PT-BR"
    assert 0.0 <= recognition["confidence"] <= 1.0
    text = repr(recognition)
    assert "food_id" not in text and "food_name" not in text and "nutrients" not in text


def assert_accepted(recognition, db, weight):
    """Contrato antigo preservado + campos novos coerentes."""
    assert recognition["is_food"] is True and recognition["rejection_reason"] is None
    food = recognition["recognized_food"]
    db_food = db.get(Food, food["food_id"])
    assert db_food is not None and db_food.name == food["food_name"]
    assert recognition["predictions"][0]["food_id"] == food["food_id"]
    assert recognition["confidence"] == recognition["predictions"][0]["confidence"]
    assert ("nutrients" in food) == (weight is not None)
    assert isinstance(recognition["manual_selection_required"], bool)
    candidates = recognition["candidates"]
    assert 1 <= len(candidates) <= siglip.MAX_MANUAL_CANDIDATES
    assert candidates[0]["food_id"] == food["food_id"]
    confidences = [c["confidence"] for c in candidates]
    assert confidences == sorted(confidences, reverse=True)
    assert len({c["food_id"] for c in candidates}) == len(candidates)
    for candidate in candidates:
        assert db.get(Food, candidate["food_id"]).name == candidate["food_name"]
        assert 0.0 <= candidate["confidence"] <= 1.0
        assert ("nutrients" in candidate) == (weight is not None)


# ---------------------------------------------------------------------------
# Grupo A - imagens sem alimento
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("weight", ROUTES)
def test_keyboard_image_is_rejected_as_not_food(client, make_user, monkeypatch, weight):
    """Teste 1: o prompt negativo (teclado) vence."""
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({KEYBOARD: 0.92, RICE: 0.03}, floor=0.0005))
    recognition = recognition_of(post(client, make_user()["id"], weight))
    assert_rejected(recognition, "not_food")
    assert recognition["domain"]["top_negative_prompt"] == KEYBOARD
    assert recognition["domain"]["top_negative_probability"] >= 0.5


@pytest.mark.parametrize("weight", ROUTES)
def test_empty_surface_is_rejected(client, make_user, monkeypatch, weight):
    """Teste 2: superficie vazia."""
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({EMPTY_SURFACE: 0.8}, floor=0.004))
    recognition = recognition_of(post(client, make_user()["id"], weight))
    assert_rejected(recognition, "not_food")
    assert recognition["domain"]["top_negative_prompt"] == EMPTY_SURFACE


@pytest.mark.parametrize("weight", ROUTES)
def test_low_food_evidence_is_rejected(client, make_user, monkeypatch, weight):
    """Teste 3: nenhum negativo domina (< NEG_MAX), mas a massa dos alimentos fica < FOOD_MIN."""
    negatives = {prompt: 0.045 for prompt in siglip.NEGATIVE_PROMPTS}   # 17 x 0.045 = 0.765
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({**negatives, RICE: 0.10}, floor=0.003))
    recognition = recognition_of(post(client, make_user()["id"], weight))
    assert_rejected(recognition, "low_food_score")
    domain = recognition["domain"]
    assert domain["top_negative_probability"] < 0.5 and domain["food_probability"] < 0.35
    assert recognition["confidence"] == pytest.approx(domain["food_probability"])


@pytest.mark.parametrize("weight", ROUTES)
def test_ambiguous_foods_require_manual_selection(client, make_user, monkeypatch, db, weight):
    """Teste 4: margem < MIN_MARGIN nao rejeita, preserva candidatos e exige selecao manual."""
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({BEANS: 0.46, COOKED_BEANS: 0.42}, floor=0.0005))
    recognition = recognition_of(post(client, make_user()["id"], weight))
    assert_accepted(recognition, db, weight)
    assert recognition["manual_selection_required"] is True
    assert "ambiguous" in recognition["manual_selection_reasons"]
    assert recognition["domain"]["is_ambiguous"] is True
    assert recognition["domain"]["margin"] < 0.10
    assert [c["food_id"] for c in recognition["candidates"][:2]] == [2, 3]


@pytest.mark.parametrize("weight", ROUTES)
def test_ambiguity_alone_forces_manual_even_with_high_confidence(client, make_user, monkeypatch, db, weight):
    """Desativada, confianca 0.90, ambiguo -> manual (regra de margem independente da de 70%).

    Com os padroes (margem 0.10, confianca 0.70) uma confianca >= 0.70 implica
    margem >= 0.40; o limiar de margem e elevado para exercitar a regra isolada.
    """
    monkeypatch.setattr(siglip, "RECOGNITION_THRESHOLDS",
                        replace(siglip.RECOGNITION_THRESHOLDS, min_margin=0.95))
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({RICE: 0.90, BEANS: 0.10}))
    recognition = recognition_of(post(client, make_user()["id"], weight))
    assert_accepted(recognition, db, weight)
    assert recognition["confidence"] == pytest.approx(0.90)
    assert recognition["manual_selection_required"] is True
    assert recognition["manual_selection_reasons"] == ["ambiguous"]


# ---------------------------------------------------------------------------
# Grupo B - reconhecimento normal e preferencia do usuario
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("weight", ROUTES)
def test_high_confidence_default_user_is_automatic(client, make_user, monkeypatch, db, weight):
    """Teste 5: contrato antigo + manual_selection_required=false."""
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({FRIES: 0.90, RICE: 0.05}, floor=0.0005))
    recognition = recognition_of(post(client, make_user()["id"], weight))
    assert_accepted(recognition, db, weight)
    food = recognition["recognized_food"]
    assert food["food_id"] == 10 and food["food_name"] == "Batata inglesa, frita"
    assert set(food) >= {"message", "source", "food_id", "food_name", "category_id", "brand_id"}
    assert len(recognition["predictions"]) == 3
    assert recognition["confidence"] >= 0.70
    assert recognition["manual_selection_required"] is False
    assert recognition["manual_selection_reasons"] == []


@pytest.mark.parametrize("weight", ROUTES)
def test_high_confidence_with_preference_requires_manual(client, make_user, monkeypatch, db, weight):
    """Teste 6."""
    user = make_user()
    set_manual(client, user["id"], True)
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({FRIES: 0.90, RICE: 0.05}, floor=0.0005))
    recognition = recognition_of(post(client, user["id"], weight))
    assert_accepted(recognition, db, weight)
    assert recognition["confidence"] >= 0.70
    assert recognition["manual_selection_required"] is True
    assert recognition["manual_selection_reasons"] == ["user_preference"]
    assert len(recognition["candidates"]) >= 3


@pytest.mark.parametrize("weight", ROUTES)
def test_low_confidence_default_user_requires_manual(client, make_user, monkeypatch, db, weight):
    """Teste 7: confianca 0.65 com a preferencia desativada."""
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({EGG: 0.65, BANANA: 0.35}))
    recognition = recognition_of(post(client, make_user()["id"], weight))
    assert_accepted(recognition, db, weight)
    assert recognition["confidence"] == pytest.approx(0.65)
    assert recognition["manual_selection_required"] is True
    assert recognition["manual_selection_reasons"] == ["low_confidence"]


@pytest.mark.parametrize("weight", ROUTES)
def test_low_confidence_with_preference_keeps_the_70_percent_rule(client, make_user, monkeypatch, db, weight):
    """Teste 8: as duas causas aparecem; a regra de 70% nao se perde."""
    user = make_user()
    set_manual(client, user["id"], True)
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({EGG: 0.65, BANANA: 0.35}))
    recognition = recognition_of(post(client, user["id"], weight))
    assert recognition["manual_selection_required"] is True
    assert recognition["manual_selection_reasons"] == ["user_preference", "low_confidence"]

    # desativando a preferencia, a baixa confianca continua exigindo a escolha
    set_manual(client, user["id"], False)
    recognition = recognition_of(post(client, user["id"], weight))
    assert recognition["manual_selection_required"] is True
    assert recognition["manual_selection_reasons"] == ["low_confidence"]


# ---------------------------------------------------------------------------
# Grupo C - candidatos e nutrientes
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("weight", ROUTES)
def test_candidates_are_limited_to_five_and_sorted(client, make_user, monkeypatch, db, weight):
    """Teste 9."""
    weights = {RICE: 0.20, BEANS: 0.18, COOKED_BEANS: 0.16, LETTUCE: 0.14, EGG: 0.12, BANANA: 0.10, FRIES: 0.06, TOMATO: 0.04}
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores(weights))
    recognition = recognition_of(post(client, make_user()["id"], weight))
    assert_accepted(recognition, db, weight)
    candidates = recognition["candidates"]
    assert [c["food_id"] for c in candidates] == [1, 2, 3, 4, 6]
    assert recognition["manual_selection_required"] is True


def test_weight_scales_nutrients_of_every_candidate(client, make_user, monkeypatch, db):
    """Teste 10: peso conhecido (250 g) -> nutrientes por 100 g x 2,5 em todos os candidatos."""
    user = make_user()
    set_manual(client, user["id"], True)
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({RICE: 0.80, BEANS: 0.10, EGG: 0.05, BANANA: 0.04}, floor=0.0))
    recognition = recognition_of(post(client, user["id"], 250))
    assert_accepted(recognition, db, 250)
    for entry in [recognition["recognized_food"], *recognition["candidates"]]:
        expected = {nid: amount * 2.5 for nid, amount in per_100g(db, entry["food_id"]).items()}
        assert expected, entry["food_id"]
        assert {n["nutrient_id"]: n["amount"] for n in entry["nutrients"]} == pytest.approx(expected)
        assert all(set(n) == {"nutrient_id", "name", "amount", "unit"} for n in entry["nutrients"])


@pytest.mark.parametrize("weight", ROUTES)
def test_rejection_wins_over_manual_preference(client, make_user, monkeypatch, weight):
    """Teste 11: preferencia ativada nao transforma imagem rejeitada em candidatos."""
    user = make_user()
    set_manual(client, user["id"], True)
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({KEYBOARD: 0.95}, floor=0.001))
    assert_rejected(recognition_of(post(client, user["id"], weight)), "not_food")

    negatives = {prompt: 0.045 for prompt in siglip.NEGATIVE_PROMPTS}
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({**negatives, RICE: 0.10}, floor=0.003))
    assert_rejected(recognition_of(post(client, user["id"], weight)), "low_food_score")


# ---------------------------------------------------------------------------
# Grupo F - fluxo de regiao alterada (segunda imagem)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("weight", ROUTES)
def test_changed_region_decision_uses_the_crop(client, make_user, monkeypatch, db, weight):
    """Testes 17/18: a decisao e tomada sobre o recorte enviado ao modelo.

    A imagem inteira pontuaria como alimento; o recorte (ex.: so a mao)
    pontua como nao alimento -> a resposta e rejeitada.
    """
    full_size = (640, 480)
    scored_sizes = []

    def score_by_image(image, texts):
        scored_sizes.append(image.size)
        weights = {FRIES: 0.95} if image.size == full_size else {"an image of a person's hand without food": 0.9}
        return fake_scores(weights, floor=0.001)(image, texts)

    monkeypatch.setattr(siglip, "_score_candidates", score_by_image)
    user = make_user()
    background = Image.new("RGB", full_size, (235, 235, 235))
    with_hand = background.copy()
    with_hand.paste(Image.new("RGB", (160, 120), (205, 150, 120)), (240, 180))

    first = recognition_of(post(client, user["id"], weight, image_bytes(background)))
    assert first["is_food"] is True  # imagem inteira (primeira foto)

    response = post(client, user["id"], weight, image_bytes(with_hand), keep_previous=True)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] is True and body["first_image"] is False
    x, y, w, h = body["items"][0]["bbox"]
    assert scored_sizes[-1] == (w, h) != full_size
    assert_rejected(body["items"][0]["recognized_food"], "not_food")


@pytest.mark.parametrize("weight", ROUTES)
def test_changed_region_accepts_food_and_applies_preference(client, make_user, monkeypatch, db, weight):
    user = make_user()
    set_manual(client, user["id"], True)
    monkeypatch.setattr(siglip, "_score_candidates", fake_scores({FRIES: 0.95}, floor=0.001))
    background = Image.new("RGB", (640, 480), (235, 235, 235))
    with_food = background.copy()
    with_food.paste(Image.new("RGB", (200, 150), (230, 180, 40)), (200, 150))

    post(client, user["id"], weight, image_bytes(background))
    body = post(client, user["id"], weight, image_bytes(with_food), keep_previous=True).json()
    recognition = body["items"][0]["recognized_food"]
    assert body["changed"] is True
    assert_accepted(recognition, db, weight)
    assert recognition["manual_selection_required"] is True
    assert recognition["manual_selection_reasons"] == ["user_preference"]


# ---------------------------------------------------------------------------
# Erros de infraestrutura nao viram rejeicao
# ---------------------------------------------------------------------------

def test_invalid_model_scores_are_server_errors_not_rejections(client, make_user, monkeypatch):
    def nan_scores(image, texts):
        return torch.full((len(texts),), float("nan"))

    monkeypatch.setattr(siglip, "_score_candidates", nan_scores)
    response = post(client, make_user()["id"], None)
    assert response.status_code == 500
    assert "pontuacoes invalidas" in response.json()["detail"]


def test_negative_prompt_embeddings_are_cached(monkeypatch):
    """Os prompts negativos usam o cache de embeddings: o texto so e codificado uma vez."""
    encoded = []

    class FakeProcessor:
        def __call__(self, text, return_tensors, padding):
            encoded.extend(text)
            return {"input_ids": torch.zeros((len(text), 1))}

    class FakeModel:
        def get_text_features(self, input_ids):
            return torch.ones((input_ids.shape[0], 4))

    monkeypatch.setattr(siglip, "_get_model", lambda: (FakeProcessor(), FakeModel()))
    monkeypatch.setattr(siglip, "_text_embedding_cache", {})
    texts = [RICE, *siglip.NEGATIVE_PROMPTS]
    siglip._get_text_embeddings(texts)
    siglip._get_text_embeddings(texts)
    assert sorted(encoded) == sorted(texts)  # segunda chamada nao codifica nada


# ---------------------------------------------------------------------------
# _decide_recognition (unidade)
# ---------------------------------------------------------------------------

NEGS = ("neg a", "neg b")
DEFAULTS = RecognitionThresholds()


def decide(probabilities, positive_count, **kwargs):
    return siglip._decide_recognition(probabilities, positive_count, NEGS, thresholds=DEFAULTS, **kwargs)


@pytest.mark.parametrize(
    ("preference", "probabilities", "expected_manual", "expected_reasons"),
    [
        (False, [0.90, 0.10, 0.0, 0.0], False, []),
        (False, [0.65, 0.35, 0.0, 0.0], True, ["low_confidence"]),
        (True, [0.90, 0.10, 0.0, 0.0], True, ["user_preference"]),
        (True, [0.65, 0.35, 0.0, 0.0], True, ["user_preference", "low_confidence"]),
        (True, [0.48, 0.46, 0.03, 0.03], True, ["user_preference", "low_confidence", "ambiguous"]),
    ],
)
def test_decision_table(preference, probabilities, expected_manual, expected_reasons):
    decision = decide(probabilities, 2, require_manual_selection=preference)
    assert decision.is_food is True
    assert decision.manual_selection_required is expected_manual
    assert decision.manual_selection_reasons == expected_reasons


def test_rejection_has_priority_over_every_manual_rule():
    for preference in (False, True):
        decision = decide([0.02, 0.01, 0.90, 0.07], 2, require_manual_selection=preference)
        assert decision.is_food is False and decision.rejection_reason == "not_food"
        assert decision.manual_selection_required is False and decision.confidences == []


def test_confidence_is_restricted_to_foods():
    """Confianca = softmax so dos alimentos (independe da massa dos negativos)."""
    decision = decide([0.30, 0.10, 0.40, 0.20], 2)  # alimentos somam 0.40 (aceito: >= 0.35)
    assert decision.food_probability == pytest.approx(0.40)
    assert decision.confidences == pytest.approx([0.75, 0.25])
    assert decision.confidence == pytest.approx(0.75) and decision.margin == pytest.approx(0.50)


def test_single_candidate_has_no_margin_and_is_not_ambiguous():
    decision = decide([0.90, 0.05, 0.05], 1)
    assert decision.margin is None and decision.is_ambiguous is False
    assert decision.confidence == 1.0 and decision.manual_selection_required is False
    # as regras de dominio continuam valendo com um unico candidato
    assert decide([0.10, 0.80, 0.10], 1).rejection_reason == "not_food"


def test_threshold_boundaries():
    # NEG_MAX: "atingir" rejeita (>=)
    assert decide([0.25, 0.25, 0.50, 0.0], 2).rejection_reason == "not_food"
    # FOOD_MIN: abaixo rejeita, exatamente no limite aceita
    assert decide([0.17, 0.17, 0.33, 0.33], 2).rejection_reason == "low_food_score"
    assert decide([0.175, 0.175, 0.325, 0.325], 2).is_food is True
    # 70%: mesma comparacao em float32 do firmware (0.70 exato e automatico)
    assert decide([0.70, 0.30, 0.0, 0.0], 2).manual_selection_required is False
    assert decide([0.6999, 0.3001, 0.0, 0.0], 2).manual_selection_reasons == ["low_confidence"]


def test_ranking_ties_keep_candidate_order():
    decision = decide([0.25, 0.25, 0.25, 0.25, 0.0, 0.0], 4)
    assert decision.ranking == [0, 1, 2, 3] and decision.is_ambiguous is True


@pytest.mark.parametrize("bad", [[float("nan"), 0.5, 0.5, 0.0], [0.5, -0.1, 0.3, 0.3], [0.0, 0.0, 0.0, 0.0]])
def test_invalid_scores_raise(bad):
    with pytest.raises(RuntimeError):
        decide(bad, 2)


def test_inconsistent_score_length_raises():
    with pytest.raises(RuntimeError):
        decide([0.5, 0.5], 2)


# ---------------------------------------------------------------------------
# Variaveis de ambiente
# ---------------------------------------------------------------------------

def test_threshold_defaults_and_overrides():
    assert load_recognition_thresholds({}) == RecognitionThresholds(0.50, 0.35, 0.10, 0.70)
    assert load_recognition_thresholds({"RECOGNITION_NEG_MAX": " ", "RECOGNITION_FOOD_MIN": ""}) == RecognitionThresholds()
    custom = load_recognition_thresholds({
        "RECOGNITION_NEG_MAX": "0.6", "RECOGNITION_FOOD_MIN": "0.2",
        "RECOGNITION_MIN_MARGIN": "0", "RECOGNITION_MIN_AUTO_CONFIDENCE": "1",
    })
    assert custom == RecognitionThresholds(0.6, 0.2, 0.0, 1.0)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RECOGNITION_NEG_MAX", "abc"),
        ("RECOGNITION_NEG_MAX", "0"),
        ("RECOGNITION_NEG_MAX", "1.5"),
        ("RECOGNITION_FOOD_MIN", "1"),
        ("RECOGNITION_FOOD_MIN", "-0.1"),
        ("RECOGNITION_MIN_MARGIN", "nan"),
        ("RECOGNITION_MIN_MARGIN", "1"),
        ("RECOGNITION_MIN_AUTO_CONFIDENCE", "inf"),
        ("RECOGNITION_MIN_AUTO_CONFIDENCE", "70"),
    ],
)
def test_invalid_thresholds_stop_startup(name, value):
    with pytest.raises(RuntimeError, match=name):
        load_recognition_thresholds({name: value})


def test_module_thresholds_come_from_environment():
    assert siglip.RECOGNITION_THRESHOLDS == load_recognition_thresholds()
    assert all(math.isfinite(v) for v in vars(siglip.RECOGNITION_THRESHOLDS).values())
