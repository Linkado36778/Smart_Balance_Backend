from transformers import AutoProcessor, AutoModel
import torch
from PIL import Image
from io import BytesIO
import base64
import binascii
import os
import cv2

import math
import struct
from dataclasses import dataclass, field

from application.controller.food_controller import get_food_nutrients_by_weight
from application.models.application_models import Food
from shared.database import build_model_label
from shared.recognition_config import RecognitionThresholds, load_recognition_thresholds
from sqlalchemy import or_
from sqlalchemy.orm import Session
from fastapi import HTTPException

# ----------------------------
# CONFIG
# ----------------------------

# DATASET_DIR = "images"
# OUTPUT_CSV = "test01_siglip_results.csv"


####NÃO ALTERAR AQUI####
# MODEL_NAME = "SigLIP"
# LABEL_LANGUAGE = "EN"

# VALID_EXTENSIONS = {
#     ".jpg",
#     ".jpeg",
#     ".png",
#     ".webp"
# }

# LABELS = [
#     "white rice",
#     "brown rice",
#     "fried rice",
#     "quinoa",
#     "couscous",
#     "mashed potatoes",
#     "french fries",

#     "spaghetti",
#     "linguine",
#     "fettuccine",
#     "penne pasta",
#     "macaroni",
#     "ramen noodles",

#     "grilled chicken",
#     "fried chicken",
#     "roasted chicken",
#     "turkey breast",
#     "pork chop",
#     "beef steak",

#     "green salad",
#     "lettuce",
#     "spinach",
#     "kale",
#     "arugula",

#     "tomato",
#     "red apple",
#     "red bell pepper",
#     "strawberry",
#     "cherry tomato",

#     "black beans",
#     "kidney beans",
#     "pinto beans",
#     "lentils",
#     "chickpeas",

#     "carrot",
#     "sweet potato",
#     "pumpkin",
#     "cantaloupe",

#     "mozzarella cheese",
#     "cheddar cheese",
#     "cottage cheese",
#     "yogurt",

#     "scrambled eggs",
#     "fried egg",
#     "boiled egg",
#     "omelet"
# ]
####não alterar acima####



MODEL_NAME = "SigLIP"
LABEL_LANGUAGE = "EN/PT-BR"

VALID_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp"
}

# Os prompts (labels) do SigLIP ficam no banco, na coluna Food.model_label (os
# curados dos alimentos globais sao semeados por
# shared.database.DEFAULT_FOOD_MODEL_LABELS). Alimento criado pelo usuario sem
# prompt recebe um gerado a partir do nome (shared.database.build_model_label).

# ----------------------------
# MODEL
# ----------------------------

device = "cuda" if torch.cuda.is_available() else "cpu"

# Pode ser um identificador do HuggingFace Hub ou o caminho absoluto de uma
# pasta local com o modelo ja baixado (configuravel via variavel de ambiente).
model_name = os.getenv("SIGLIP_MODEL_NAME", "google/siglip-base-patch16-224")

processor = None
model = None

# Cache de embeddings de texto (prompt -> vetor normalizado). Os prompts sao
# codificados uma unica vez; em cada requisicao so a imagem passa pelo modelo.
# Como a chave e o proprio texto, um prompt editado gera um embedding novo.
_text_embedding_cache: dict[str, torch.Tensor] = {}

# Limiares do reconhecimento (shared/recognition_config.py). Lidos e validados
# uma unica vez, na importacao deste modulo (startup da API): valor invalido
# interrompe a inicializacao.
RECOGNITION_THRESHOLDS: RecognitionThresholds = load_recognition_thresholds()

# Limite de candidatos da tela de selecao manual do firmware
# (FOOD_RECOGNITION_CANDIDATES_MAX).
MAX_MANUAL_CANDIDATES = 5

# ----------------------------
# PROMPTS NEGATIVOS (deteccao de imagem sem alimento)
# ----------------------------
# Mesmo padrao linguistico dos prompts positivos ("an image of ...", ver
# shared.database.DEFAULT_FOOD_MODEL_LABELS). Cobrem situacoes variadas em que
# nao ha alimento: objetos, superficies e ambientes, maos e utensilios vazios.
# Sao codificados pelo MESMO modelo e entram no _text_embedding_cache na
# primeira requisicao (as seguintes so reutilizam os vetores).
NEGATIVE_PROMPTS: tuple[str, ...] = (
    "an image of an object that is not food",
    "an image of a non-edible object",
    "an image of an empty plate",
    "an image of an empty bowl",
    "an image of a table with no food",
    "an image of an empty surface",
    "an image of a wall or furniture",
    "an image of a computer keyboard",
    "an image of an electronic device",
    "an image of a person's hand without food",
    "an image of kitchen utensils without food",
    "an image of an empty kitchen scale",
    "an image of a room interior",
    "an image of a landscape",
    "an image of plastic packaging",
    "an image of paper or documents",
    "a blurry image with nothing recognizable",
)

# ----------------------------
# IMAGE RECOGNITION
# ----------------------------

# ---------------------------------------------------------------------------
# Etapa 1 — OpenCV
# ---------------------------------------------------------------------------

def find_changed_region(
    prev_path,
    curr_path,
    output_dir="output",
    min_area=800,
    thresh_value=25,
    kernel_size=5,
    morph_iterations=2,
    padding=10,
    merge_boxes=False,
):
    """
    Compara a imagem anterior e a imagem atual e encontra a região
    que sofreu alteração.

    A comparação é feita em escala de cinza.

    IMPORTANTE:
        A escala de cinza NÃO é enviada ao SigLIP.

        Depois que a região alterada é encontrada, o recorte é feito
        diretamente sobre a imagem atual colorida.

    Retorna:
        crop_path
        bbox = (x, y, width, height)
    """

    os.makedirs(output_dir, exist_ok=True)

    # -----------------------------------------------------------------------
    # Carrega as imagens
    # -----------------------------------------------------------------------

    prev_color = cv2.imread(prev_path)
    curr_color = cv2.imread(curr_path)

    if prev_color is None:
        raise FileNotFoundError(
            f"Não foi possível abrir a imagem anterior: {prev_path}"
        )

    if curr_color is None:
        raise FileNotFoundError(
            f"Não foi possível abrir a imagem atual: {curr_path}"
        )

    print("\n--- Imagens carregadas ---")
    print(f"Anterior: {prev_path}")
    print(f"Atual:    {curr_path}")

    # -----------------------------------------------------------------------
    # Garante que as imagens tenham o mesmo tamanho
    # -----------------------------------------------------------------------

    if prev_color.shape != curr_color.shape:

        print(
            "\nAs imagens possuem tamanhos diferentes."
            "\nRedimensionando a imagem anterior para o tamanho da atual..."
        )

        prev_color = cv2.resize(
            prev_color,
            (curr_color.shape[1], curr_color.shape[0])
        )

    # -----------------------------------------------------------------------
    # Escala de cinza
    #
    # A escala de cinza é usada APENAS para comparação.
    # -----------------------------------------------------------------------

    prev_gray = cv2.cvtColor(
        prev_color,
        cv2.COLOR_BGR2GRAY
    )

    curr_gray = cv2.cvtColor(
        curr_color,
        cv2.COLOR_BGR2GRAY
    )

    # -----------------------------------------------------------------------
    # Suavização
    #
    # Reduz pequenas diferenças causadas por ruído da câmera.
    # -----------------------------------------------------------------------

    prev_gray = cv2.GaussianBlur(
        prev_gray,
        (5, 5),
        0
    )

    curr_gray = cv2.GaussianBlur(
        curr_gray,
        (5, 5),
        0
    )

    # -----------------------------------------------------------------------
    # Diferença absoluta
    # -----------------------------------------------------------------------

    diff = cv2.absdiff(
        prev_gray,
        curr_gray
    )

    # -----------------------------------------------------------------------
    # Threshold
    #
    # Pixels cuja diferença é maior que thresh_value tornam-se brancos.
    # -----------------------------------------------------------------------

    _, mask = cv2.threshold(
        diff,
        thresh_value,
        255,
        cv2.THRESH_BINARY
    )

    # -----------------------------------------------------------------------
    # Operações morfológicas
    #
    # OPEN:
    #     Remove pequenos pontos isolados.
    #
    # CLOSE:
    #     Une regiões próximas que pertencem à mesma alteração.
    # -----------------------------------------------------------------------

    kernel = cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE,
        (kernel_size, kernel_size)
    )

    mask = cv2.morphologyEx(
        mask,
        cv2.MORPH_OPEN,
        kernel,
        iterations=morph_iterations
    )

    mask = cv2.morphologyEx(
        mask,
        cv2.MORPH_CLOSE,
        kernel,
        iterations=morph_iterations
    )

    # -----------------------------------------------------------------------
    # Encontra os contornos das regiões alteradas
    # -----------------------------------------------------------------------

    contours, _ = cv2.findContours(
        mask,
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE
    )

    if not contours:
        raise ValueError(
            "\nNenhuma região de diferença foi encontrada.\n"
            "Verifique se as imagens realmente representam estados "
            "diferentes da balança ou reduza --thresh."
        )

    # -----------------------------------------------------------------------
    # Filtra contornos muito pequenos
    # -----------------------------------------------------------------------

    valid_boxes = []

    for contour in contours:

        area = cv2.contourArea(contour)

        if area >= min_area:

            x, y, w, h = cv2.boundingRect(contour)

            valid_boxes.append(
                (x, y, w, h)
            )

    if not valid_boxes:

        raise ValueError(
            f"\nNenhum contorno com área >= {min_area}px foi encontrado.\n"
            "Tente reduzir --min-area ou examine mask.png."
        )

    # -----------------------------------------------------------------------
    # Seleção das bounding boxes
    # -----------------------------------------------------------------------

    if merge_boxes:

        # Une todas as regiões válidas em uma única bounding box.

        xs = [
            x
            for x, y, w, h in valid_boxes
        ]

        ys = [
            y
            for x, y, w, h in valid_boxes
        ]

        x2s = [
            x + w
            for x, y, w, h in valid_boxes
        ]

        y2s = [
            y + h
            for x, y, w, h in valid_boxes
        ]

        x = min(xs)
        y = min(ys)

        x2 = max(x2s)
        y2 = max(y2s)

        w = x2 - x
        h = y2 - y

    else:

        # Seleciona somente a maior região.

        x, y, w, h = max(
            valid_boxes,
            key=lambda box: box[2] * box[3]
        )

    # -----------------------------------------------------------------------
    # Padding
    #
    # Adiciona uma pequena margem ao redor da região detectada.
    # -----------------------------------------------------------------------

    img_h, img_w = curr_color.shape[:2]

    x0 = max(
        0,
        x - padding
    )

    y0 = max(
        0,
        y - padding
    )

    x1 = min(
        img_w,
        x + w + padding
    )

    y1 = min(
        img_h,
        y + h + padding
    )

    # -----------------------------------------------------------------------
    # Recorte
    #
    # IMPORTANTE:
    # O recorte é feito na imagem ATUAL COLORIDA.
    # -----------------------------------------------------------------------

    crop_color = curr_color[
        y0:y1,
        x0:x1
    ]

    # -----------------------------------------------------------------------
    # Caminhos dos artefatos
    # -----------------------------------------------------------------------

    diff_path = os.path.join(
        output_dir,
        "diff.png"
    )

    mask_path = os.path.join(
        output_dir,
        "mask.png"
    )

    mask_overlay_path = os.path.join(
        output_dir,
        "mask_overlay.png"
    )

    crop_path = os.path.join(
        output_dir,
        "crop.png"
    )

    overlay_path = os.path.join(
        output_dir,
        "boxes_overlay.png"
    )

    # -----------------------------------------------------------------------
    # Salva diferença
    # -----------------------------------------------------------------------

    cv2.imwrite(
        diff_path,
        diff
    )

    # -----------------------------------------------------------------------
    # Salva máscara
    # -----------------------------------------------------------------------

    cv2.imwrite(
        mask_path,
        mask
    )

    # -----------------------------------------------------------------------
    # Salva somente a região detectada pela máscara
    #
    # Isso ajuda a verificar visualmente o que o OpenCV realmente detectou.
    # -----------------------------------------------------------------------

    mask_overlay = curr_color.copy()

    mask_overlay[
        mask == 0
    ] = 0

    cv2.imwrite(
        mask_overlay_path,
        mask_overlay
    )

    # -----------------------------------------------------------------------
    # Salva recorte colorido
    # -----------------------------------------------------------------------

    cv2.imwrite(
        crop_path,
        crop_color
    )

    # -----------------------------------------------------------------------
    # Desenha bounding box sobre a imagem atual
    # -----------------------------------------------------------------------

    overlay = curr_color.copy()

    cv2.rectangle(
        overlay,
        (x0, y0),
        (x1, y1),
        (0, 255, 0),
        2
    )

    cv2.imwrite(
        overlay_path,
        overlay
    )

    # -----------------------------------------------------------------------
    # Informações
    # -----------------------------------------------------------------------

    print("\n--- Detecção de região alterada (OpenCV) ---")

    print(f"Diff salvo em:          {diff_path}")
    print(f"Máscara salva em:       {mask_path}")
    print(f"Mask overlay salvo em:  {mask_overlay_path}")
    print(f"Recorte salvo em:       {crop_path}")
    print(f"Overlay salvo em:       {overlay_path}")

    print(
        f"\nBounding box:"
        f" x={x0},"
        f" y={y0},"
        f" w={x1 - x0},"
        f" h={y1 - y0}"
    )

    return crop_path, (
        x0,
        y0,
        x1 - x0,
        y1 - y0
    )


def recognize_changed_foods(
    prev_path: str,
    curr_path: str,
    db: Session,
    weight: float | None = None,
    user_id: int | None = None,
    require_manual_selection: bool = False,
):
    crop_path, bbox = find_changed_region(prev_path, curr_path)

    with open(crop_path, "rb") as crop_file:
        crop_bytes = crop_file.read()

    # A decisao (alimento / rejeicao / selecao manual) e tomada sobre o RECORTE
    # efetivamente reconhecido: uma regiao alterada contendo so a mao, o fundo
    # ou um objeto e rejeitada mesmo que outra parte da imagem tenha alimento.
    recognition = image_recognition_endpoint(
        crop_bytes,
        db,
        weight=weight,
        user_id=user_id,
        require_manual_selection=require_manual_selection,
    )

    return {
        "changed": True,
        "first_image": False,
        "items": [
            {
                "bbox": bbox,
                "recognized_food": recognition,
            }
        ],
    }

# ---------------------------------------------------------------------------
# Etapa 2 - SigLIP
# ---------------------------------------------------------------------------

def _normalize_image_bytes(image_data: bytes | str) -> bytes:
    if isinstance(image_data, str):
        if "," in image_data:
            image_data = image_data.split(",", 1)[1]

        try:
            return base64.b64decode(image_data, validate=True)
        except binascii.Error:
            return image_data.encode("utf-8")

    return image_data


def _get_model():
    global processor, model

    if processor is None or model is None:
        print(f"Using device: {device}")

        # Numero de threads do PyTorch durante a inferencia (opcional).
        num_threads = os.getenv("TORCH_NUM_THREADS")
        if num_threads:
            torch.set_num_threads(int(num_threads))

        processor = AutoProcessor.from_pretrained(model_name)
        model = AutoModel.from_pretrained(model_name).to(device)
        model.eval()
        _text_embedding_cache.clear()

    return processor, model


# ---------------------------------------------------------------------------
# Candidatos ao reconhecimento
# ---------------------------------------------------------------------------

def get_recognition_candidates(db: Session, user_id: int | None = None) -> list[dict]:
    """Monta os candidatos do reconhecimento para um usuario.

    - Alimentos globais (Food.user_id NULL) que possuem model_label preenchido.
    - Alimentos criados SOMENTE pelo proprio usuario (Food.user_id == user_id);
      os de outros usuarios nunca entram.

    "source" indica a origem ("food" = global, "created_food" = do usuario);
    "food_id" e sempre o id da tabela Food.
    """
    global_foods = (Food.user_id.is_(None)) & Food.model_label.isnot(None) & (Food.model_label != "")
    condition = or_(global_foods, Food.user_id == user_id) if user_id is not None else global_foods

    foods = (
        db.query(Food)
        .filter(condition)
        .order_by(Food.user_id.is_not(None), Food.id)
        .all()
    )

    return [
        {
            "source": "food" if food.user_id is None else "created_food",
            "food_id": food.id,
            "name": food.name,
            "model_label": build_model_label(food.name, food.model_label),
            "category_id": food.category_id,
            "brand_id": food.brand_id,
        }
        for food in foods
    ]


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------

def _pooled_features(output) -> torch.Tensor:
    # transformers >= 5 devolve BaseModelOutputWithPooling; versoes antigas, o tensor
    return output.pooler_output if hasattr(output, "pooler_output") else output


def _get_text_embeddings(texts: list[str]) -> torch.Tensor:
    """Embeddings normalizados dos prompts, codificando apenas os ainda nao cacheados."""
    missing = [text for text in dict.fromkeys(texts) if text not in _text_embedding_cache]

    if missing:
        processor, model = _get_model()

        inputs = processor(
            text=missing,
            return_tensors="pt",
            padding="max_length"  # o SigLIP foi treinado com max_length
        )
        inputs = {k: v.to(device) for k, v in inputs.items()}

        with torch.no_grad():
            features = _pooled_features(model.get_text_features(**inputs))
            features = features / features.norm(p=2, dim=-1, keepdim=True)

        for text, feature in zip(missing, features):
            _text_embedding_cache[text] = feature

    return torch.stack([_text_embedding_cache[text] for text in texts])


def _get_image_embedding(image: Image.Image) -> torch.Tensor:
    processor, model = _get_model()

    inputs = processor(images=image, return_tensors="pt")
    inputs = {k: v.to(device) for k, v in inputs.items()}

    with torch.no_grad():
        features = _pooled_features(model.get_image_features(**inputs))
        features = features / features.norm(p=2, dim=-1, keepdim=True)

    return features[0]


def _score_candidates(image: Image.Image, texts: list[str]) -> torch.Tensor:
    """Probabilidade (softmax) de cada prompt; equivale a model(...).logits_per_image."""
    image_embedding = _get_image_embedding(image)
    text_embeddings = _get_text_embeddings(texts)
    _, model = _get_model()

    with torch.no_grad():
        logits = text_embeddings @ image_embedding
        logits = logits * model.logit_scale.exp() + model.logit_bias
        return torch.softmax(logits, dim=-1)


# ---------------------------------------------------------------------------
# Decisao do reconhecimento (logica central, usada pelos dois endpoints)
# ---------------------------------------------------------------------------
#
# Uma unica passada do SigLIP pontua, com os MESMOS logits e a MESMA escala
# (logit_scale/logit_bias), os prompts positivos (alimentos candidatos) e os
# prompts negativos (NEGATIVE_PROMPTS). Dessa passada saem DUAS metricas que
# nao se misturam:
#
#   A. Probabilidade de dominio - softmax CONJUNTO (alimentos + negativos).
#      Decide se a imagem tem evidencia de alimento:
#        - top_negative_probability: prompt negativo mais provavel (regra 1);
#        - food_probability: massa somada de todos os alimentos (regra 2).
#      A soma (e nao o maximo) dos alimentos e usada porque alimentos parecidos
#      (ex.: os varios cortes de frango) dividem a probabilidade entre si.
#
#   B. Confianca de reconhecimento - softmax RESTRITO aos alimentos. E o
#      significado historico do campo "confidence" (o mesmo usado pelo limite
#      de 70% do firmware). Renormalizar o softmax conjunto somente sobre os
#      alimentos (p_i / soma dos alimentos) e matematicamente identico ao
#      softmax calculado apenas com os alimentos, entao a confianca nao muda
#      com a inclusao dos prompts negativos.
#
# Hierarquia (a primeira que se aplica decide):
#   1. top_negative_probability >= RECOGNITION_NEG_MAX  -> rejeita (not_food)
#   2. food_probability < RECOGNITION_FOOD_MIN          -> rejeita (low_food_score)
#   3. preferencia do usuario (require_manual_food_selection) -> selecao manual
#   4. confianca < RECOGNITION_MIN_AUTO_CONFIDENCE      -> selecao manual
#   5. margem top1-top2 < RECOGNITION_MIN_MARGIN        -> ambiguo, selecao manual
#   6. nenhuma das anteriores                           -> reconhecimento automatico
# Uma imagem rejeitada nunca gera alimento nem candidatos, qualquer que seja a
# preferencia do usuario. Com um unico candidato nao existe segundo colocado:
# a margem fica None e a regra 5 nao se aplica (nao se inventa margem); as
# regras de dominio e de confianca continuam valendo.

REJECTION_NOT_FOOD = "not_food"
REJECTION_LOW_FOOD_SCORE = "low_food_score"

MANUAL_REASON_USER_PREFERENCE = "user_preference"
MANUAL_REASON_LOW_CONFIDENCE = "low_confidence"
MANUAL_REASON_AMBIGUOUS = "ambiguous"


def _float32(value: float) -> float:
    """Arredonda para float32: o firmware compara (float)confidence < 0.70f.

    Sem isso, 0.70 exato (float32 0.69999999) seria "abaixo do limite" no
    backend e "automatico" no firmware.
    """
    return struct.unpack("f", struct.pack("f", value))[0]


@dataclass
class RecognitionDecision:
    """Resultado de _decide_recognition (indices referem-se a lista de candidatos)."""

    is_food: bool
    rejection_reason: str | None
    food_probability: float
    non_food_probability: float
    top_negative_prompt: str | None
    top_negative_probability: float
    confidences: list[float] = field(default_factory=list)
    ranking: list[int] = field(default_factory=list)
    confidence: float | None = None
    margin: float | None = None
    is_ambiguous: bool = False
    manual_selection_required: bool = False
    manual_selection_reasons: list[str] = field(default_factory=list)


def _decide_recognition(
    probabilities: list[float],
    positive_count: int,
    negative_prompts: tuple[str, ...] | list[str] = NEGATIVE_PROMPTS,
    require_manual_selection: bool = False,
    thresholds: RecognitionThresholds | None = None,
) -> RecognitionDecision:
    """Aplica as regras de rejeicao, ambiguidade e selecao manual.

    probabilities: softmax conjunto na ordem [alimentos..., negativos...]
    (saida de _score_candidates para positive_texts + NEGATIVE_PROMPTS).
    """
    thresholds = thresholds or RECOGNITION_THRESHOLDS
    negative_count = len(negative_prompts)

    if positive_count <= 0:
        raise ValueError("Ao menos um alimento candidato e necessario para o reconhecimento.")
    if len(probabilities) != positive_count + negative_count:
        raise RuntimeError(
            f"Pontuacoes inconsistentes: {len(probabilities)} recebidas, "
            f"{positive_count + negative_count} esperadas."
        )
    # Falha numerica do modelo e erro de infraestrutura, nunca "imagem sem alimento".
    if any(not math.isfinite(p) or p < 0.0 for p in probabilities):
        raise RuntimeError("O modelo devolveu pontuacoes invalidas (NaN, infinito ou negativas).")

    positives = probabilities[:positive_count]
    negatives = probabilities[positive_count:]
    total = sum(probabilities)
    if total <= 0.0:
        raise RuntimeError("O modelo devolveu pontuacoes nulas para todos os prompts.")

    # Metrica A: probabilidade de dominio (softmax conjunto)
    food_probability = sum(positives) / total
    top_negative_index = max(range(negative_count), key=lambda i: negatives[i]) if negatives else None
    top_negative_probability = negatives[top_negative_index] / total if negatives else 0.0

    decision = RecognitionDecision(
        is_food=True,
        rejection_reason=None,
        food_probability=food_probability,
        non_food_probability=max(0.0, 1.0 - food_probability),
        top_negative_prompt=negative_prompts[top_negative_index] if negatives else None,
        top_negative_probability=top_negative_probability,
    )

    if negatives and top_negative_probability >= thresholds.neg_max:
        decision.is_food = False
        decision.rejection_reason = REJECTION_NOT_FOOD
        return decision
    if food_probability < thresholds.food_min:
        decision.is_food = False
        decision.rejection_reason = REJECTION_LOW_FOOD_SCORE
        return decision

    # Metrica B: confianca de reconhecimento (softmax restrito aos alimentos)
    positive_total = sum(positives)
    decision.confidences = [p / positive_total for p in positives]
    # ordem decrescente de confianca; empate mantem a ordem dos candidatos
    decision.ranking = sorted(range(positive_count), key=lambda i: -decision.confidences[i])
    decision.confidence = decision.confidences[decision.ranking[0]]

    if positive_count >= 2:
        decision.margin = decision.confidence - decision.confidences[decision.ranking[1]]
        decision.is_ambiguous = decision.margin < thresholds.min_margin

    reasons = []
    if require_manual_selection:
        reasons.append(MANUAL_REASON_USER_PREFERENCE)
    if _float32(decision.confidence) < _float32(thresholds.min_auto_confidence):
        reasons.append(MANUAL_REASON_LOW_CONFIDENCE)
    if decision.is_ambiguous:
        reasons.append(MANUAL_REASON_AMBIGUOUS)

    decision.manual_selection_reasons = reasons
    decision.manual_selection_required = bool(reasons)
    return decision


def _domain_metadata(decision: RecognitionDecision, thresholds: RecognitionThresholds | None = None) -> dict:
    """Diagnostico da decisao (nao contem nome nem id de alimento)."""
    thresholds = thresholds or RECOGNITION_THRESHOLDS
    return {
        "food_probability": decision.food_probability,
        "non_food_probability": decision.non_food_probability,
        "top_negative_prompt": decision.top_negative_prompt,
        "top_negative_probability": decision.top_negative_probability,
        "margin": decision.margin,
        "is_ambiguous": decision.is_ambiguous,
        "thresholds": {
            "neg_max": thresholds.neg_max,
            "food_min": thresholds.food_min,
            "min_margin": thresholds.min_margin,
            "min_auto_confidence": thresholds.min_auto_confidence,
        },
    }


# ---------------------------------------------------------------------------
# Reconhecimento
# ---------------------------------------------------------------------------

def image_recognition_endpoint(
    image_data: bytes | str,
    db: Session,
    top_k: int = 3,
    weight: float | None = None,
    user_id: int | None = None,
    require_manual_selection: bool = False,
):
    image_bytes = _normalize_image_bytes(image_data)

    try:
        image = Image.open(BytesIO(image_bytes)).convert("RGB")
    except Exception as exc:
        raise ValueError("Invalid image data. Send a valid JPG, PNG or WEBP image.") from exc

    candidates = get_recognition_candidates(db, user_id)

    if not candidates:
        raise HTTPException(status_code=404, detail="No foods available for recognition.")

    positive_texts = [candidate["model_label"] for candidate in candidates]
    probabilities = _score_candidates(image, positive_texts + list(NEGATIVE_PROMPTS))
    decision = _decide_recognition(
        probabilities.detach().cpu().tolist(),
        len(candidates),
        require_manual_selection=require_manual_selection,
    )

    if not decision.is_food:
        return build_rejected_recognition(decision)

    nutrients_cache: dict[int, list] = {}

    predictions = [
        {
            "label": candidates[index]["name"],
            "model_label": candidates[index]["model_label"],
            "source": candidates[index]["source"],
            "food_id": candidates[index]["food_id"],
            "confidence": decision.confidences[index],
        }
        for index in decision.ranking[: min(top_k, len(candidates))]
    ]

    best = candidates[decision.ranking[0]]
    recognized_food = build_recognized_food(db, best, weight, nutrients_cache)

    return {
        "model": MODEL_NAME,
        "language": LABEL_LANGUAGE,
        "recognized_food": recognized_food,
        "confidence": decision.confidence,
        "predictions": predictions,
        "is_food": True,
        "rejection_reason": None,
        "manual_selection_required": decision.manual_selection_required,
        "manual_selection_reasons": decision.manual_selection_reasons,
        "candidates": build_manual_candidates(db, candidates, decision, weight, nutrients_cache),
        "domain": _domain_metadata(decision),
    }


def build_rejected_recognition(decision: RecognitionDecision) -> dict:
    """Imagem sem alimento: mesmo contrato (items[].recognized_food), sem alimento.

    O objeto interno recognized_food e null e nao ha food_id, food_name,
    nutrientes nem candidatos. "confidence" traz a probabilidade de dominio de
    alimento (food_probability), pois nao existe alimento reconhecido cuja
    confianca relativa pudesse ser informada. manual_selection_required e
    false porque nao ha alimento valido para escolher; a rejeicao prevalece
    sobre a preferencia de selecao manual do usuario.
    """
    return {
        "model": MODEL_NAME,
        "language": LABEL_LANGUAGE,
        "recognized_food": None,
        "confidence": decision.food_probability,
        "predictions": [],
        "is_food": False,
        "rejection_reason": decision.rejection_reason,
        "manual_selection_required": False,
        "manual_selection_reasons": [],
        "candidates": [],
        "domain": _domain_metadata(decision),
    }


def _nutrients_for(db: Session, food_id: int, weight: float, cache: dict[int, list] | None) -> list:
    if cache is not None and food_id in cache:
        return cache[food_id]
    nutrients = get_food_nutrients_by_weight(db, food_id, weight)["nutrients"]
    if cache is not None:
        cache[food_id] = nutrients
    return nutrients


def build_manual_candidates(
    db: Session,
    candidates: list[dict],
    decision: RecognitionDecision,
    weight: float | None = None,
    nutrients_cache: dict[int, list] | None = None,
) -> list[dict]:
    """Melhores alimentos (ate MAX_MANUAL_CANDIDATES) para a selecao manual.

    Somente alimentos reais do banco, em ordem decrescente de confianca, sem
    repetir food_id. Com peso, os nutrientes de cada candidato sao escalados
    por get_food_nutrients_by_weight (mesmo formato do alimento reconhecido);
    sem peso, segue o padrao do alimento reconhecido (sem "nutrients").
    """
    selected = []
    seen_ids = set()
    for index in decision.ranking:
        candidate = candidates[index]
        if candidate["food_id"] in seen_ids:
            continue
        seen_ids.add(candidate["food_id"])

        entry = {
            "food_id": candidate["food_id"],
            "food_name": candidate["name"],
            "source": candidate["source"],
            "category_id": candidate["category_id"],
            "brand_id": candidate["brand_id"],
            "confidence": decision.confidences[index],
        }
        if weight is not None:
            entry["nutrients"] = _nutrients_for(db, candidate["food_id"], weight, nutrients_cache)
        selected.append(entry)

        if len(selected) >= MAX_MANUAL_CANDIDATES:
            break
    return selected


def build_recognized_food(
    db: Session,
    candidate: dict,
    weight: float | None = None,
    nutrients_cache: dict[int, list] | None = None,
):
    """Monta o alimento reconhecido; com peso, inclui os nutrientes ajustados."""
    recognized_food = {
        "message": "Food found in the database.",
        "source": candidate["source"],
        "food_id": candidate["food_id"],
        "food_name": candidate["name"],
        "category_id": candidate["category_id"],
        "brand_id": candidate["brand_id"],
    }

    if weight is not None:
        recognized_food["nutrients"] = _nutrients_for(db, candidate["food_id"], weight, nutrients_cache)

    return recognized_food
