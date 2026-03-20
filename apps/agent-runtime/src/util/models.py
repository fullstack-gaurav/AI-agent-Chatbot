from typing import Optional, Tuple
from config.constant import ALLOWED_MODELS, DEFAULT_MODEL_TYPE


def resolve_model(model_type: Optional[str], model_name: Optional[str]) -> Tuple[str, str]:
    model_type = model_type or DEFAULT_MODEL_TYPE
    allowed = ALLOWED_MODELS.get(model_type)
    if not allowed:
        raise ValueError(f"Unsupported model_type '{model_type}'. Allowed: {list(ALLOWED_MODELS)}")

    model_name = model_name or allowed[0]
    if model_name not in allowed:
        raise ValueError(f"Model '{model_name}' not allowed for '{model_type}'. Allowed: {allowed}")

    return model_type, model_name
