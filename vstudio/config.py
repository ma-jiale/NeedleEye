import os
from pathlib import Path
from pydantic import BaseModel

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent

class Config(BaseModel):
    # Studio Web API config
    studio_host: str = os.getenv("VSTUDIO_HOST", "0.0.0.0")
    studio_port: int = int(os.getenv("VSTUDIO_PORT", "7860"))

    # Backend inference engine config
    engine_host: str = os.getenv("ENGINE_HOST", "127.0.0.1")
    engine_port: int = int(os.getenv("ENGINE_PORT", "30010"))
    engine_mode: str = os.getenv("ENGINE_MODE", "server")  # 'server' or 'job'
    mock_mode: bool = os.getenv("VSTUDIO_MOCK_MODE", "0") in ("1", "true", "True")

    # Release the resident model after 30 minutes without work.
    idle_timeout_seconds: int = int(os.getenv("IDLE_TIMEOUT_SECONDS", "1800"))
    model_start_timeout_seconds: int = 5400
    generation_timeout_seconds: int = 3600

    # Paths and environment
    h3_env: str = os.getenv("H3_ENV", "/mnt/data/majiale/conda-envs/h3-sglang")
    h3_root: str = os.getenv("H3_ROOT", "/mnt/data/majiale/MiniMax-H3")
    data_root: str = os.getenv("DATA_ROOT", "/mnt/data/majiale/v-studio-data")
    cache_dir: str = os.getenv("CACHE_DIR", "/mnt/data/majiale/v-studio-data/cache")
    outputs_dir: str = os.getenv("OUTPUTS_DIR", str(WORKSPACE_ROOT / "outputs"))

    # Generation defaults
    default_short_edge: int = 768
    default_aspect_ratio: str = "16:9"
    default_duration_seconds: int = 4
    default_num_inference_steps: int = 50
    default_seed: int = 42

settings = Config()
