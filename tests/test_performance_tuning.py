from unittest.mock import MagicMock, patch

from app.config import PDF_MAP_REDUCE_THRESHOLD_CHARS
from app.database import BrainDatabase
from app.ingestion import IngestionPipeline
from app.llm_engine import LocalLLMEngine
from windows.win_launcher import build_llama_tuning_args, detect_hardware_profile


def test_map_reduce_threshold_raised():
    assert PDF_MAP_REDUCE_THRESHOLD_CHARS >= 18000


def test_detect_hardware_profile_nvidia_smi():
    with patch("windows.win_launcher.is_running_under_wine", return_value=False), patch(
        "windows.win_launcher.subprocess.check_output",
        return_value="NVIDIA GeForce RTX 4060, 8188, 7800\n",
    ):
        hw = detect_hardware_profile()
    assert hw["gpu_vendor"] == "nvidia"
    assert hw["gpu_name"] == "NVIDIA GeForce RTX 4060"
    assert hw["vram_total_mb"] == 8188
    assert hw["vram_free_mb"] == 7800


def test_build_llama_tuning_args_8gb_gpu():
    hw = {
        "cpu_threads_logical": 16,
        "cpu_threads_optimal": 8,
        "gpu_name": "NVIDIA GeForce RTX 4060",
        "gpu_vendor": "nvidia",
        "vram_total_mb": 8188,
        "vram_free_mb": 7800,
    }
    chat_args, chat_profile = build_llama_tuning_args(hw, "chat")
    embed_args, embed_profile = build_llama_tuning_args(hw, "embed")

    assert chat_profile == "GPU Full Offload"
    assert embed_profile == "GPU Full Offload"
    assert "--n-gpu-layers" in chat_args and chat_args[chat_args.index("--n-gpu-layers") + 1] == "99"
    assert "--flash-attn" in chat_args and chat_args[chat_args.index("--flash-attn") + 1] == "on"
    assert "--reasoning-budget" in chat_args and chat_args[chat_args.index("--reasoning-budget") + 1] == "0"
    assert "--n-gpu-layers" in embed_args and embed_args[embed_args.index("--n-gpu-layers") + 1] == "99"
    assert "--reasoning-budget" not in embed_args


def test_build_llama_tuning_args_low_vram_and_cpu():
    low_vram_hw = {
        "cpu_threads_logical": 8,
        "cpu_threads_optimal": 4,
        "gpu_name": "NVIDIA GTX 1650",
        "gpu_vendor": "nvidia",
        "vram_total_mb": 3072,
        "vram_free_mb": 2500,
    }
    chat_args, chat_profile = build_llama_tuning_args(low_vram_hw, "chat")
    embed_args, embed_profile = build_llama_tuning_args(low_vram_hw, "embed")
    assert chat_profile == "GPU Partial Offload"
    assert chat_args[chat_args.index("--n-gpu-layers") + 1] == "20"
    assert embed_profile == "CPU (risparmio VRAM)"
    assert embed_args[embed_args.index("--n-gpu-layers") + 1] == "0"

    cpu_hw = {
        "cpu_threads_logical": 8,
        "cpu_threads_optimal": 4,
        "gpu_name": None,
        "gpu_vendor": None,
        "vram_total_mb": 0,
        "vram_free_mb": 0,
    }
    cpu_args, cpu_profile = build_llama_tuning_args(cpu_hw, "chat")
    assert cpu_profile == "CPU Ottimizzato"
    assert cpu_args[cpu_args.index("--n-gpu-layers") + 1] == "0"
    assert "--reasoning-budget" in cpu_args


def test_get_embeddings_batch_preserves_order_and_normalizes():
    engine = LocalLLMEngine(server_url="http://127.0.0.1:9999", embed_url="http://127.0.0.1:9999")
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "data": [
            {"index": 1, "embedding": [0.0, 3.0, 4.0]},
            {"index": 0, "embedding": [3.0, 4.0, 0.0]},
        ]
    }
    mock_client = MagicMock()
    mock_client.__enter__.return_value.post.return_value = mock_resp

    with patch("app.llm_engine.httpx.Client", return_value=mock_client):
        res = engine.get_embeddings_batch(["primo testo", "", "secondo testo"])

    assert len(res) == 3
    assert abs(res[0][0] - 0.6) < 1e-5 and abs(res[0][1] - 0.8) < 1e-5
    assert res[1] == [0.0] * 384
    assert abs(res[2][1] - 0.6) < 1e-5 and abs(res[2][2] - 0.8) < 1e-5


def test_compute_chunk_embeddings_uses_batch(tmp_path):
    db = BrainDatabase(tmp_path / "test.db")
    llm = LocalLLMEngine(server_url="http://127.0.0.1:9999", embed_url="http://127.0.0.1:9999")
    llm.get_embeddings_batch = MagicMock(return_value=[[1.0, 0.0], [0.0, 1.0]])

    pipeline = IngestionPipeline(
        db=db,
        llm=llm,
        input_dir=tmp_path / "in",
        notes_dir=tmp_path / "notes",
        raw_dir=tmp_path / "raw",
        failed_dir=tmp_path / "failed",
    )
    chunks = [{"content": "chunk uno"}, {"content": "chunk due"}]
    pipeline._compute_chunk_embeddings(chunks)

    llm.get_embeddings_batch.assert_called_once_with(["chunk uno", "chunk due"])
    assert chunks[0]["embedding"] == [1.0, 0.0]
    assert chunks[1]["embedding"] == [0.0, 1.0]
