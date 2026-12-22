"""Where the add-on keeps its downloads and its on/off switch. No network, no models."""
import json
import os

# name -> (folder or file it becomes, download address, SHA-256, about how many bytes)
FILES = {
    "speech engine": ("engines/parakeet", "https://github.com/mudler/parakeet.cpp/releases/download/v0.6.1/"
                      "parakeet-v0.6.1-bin-win-vulkan-x64.zip",
                      "1b9adfb041394ebd016865a15699614a3c095876e07e7c3d67669d5a00cdda86", 36_194_416),
    "text engine": ("engines/llama", "https://github.com/ggml-org/llama.cpp/releases/download/b13580/"
                    "llama-b13580-bin-win-vulkan-x64.zip",
                    "e2bae246029461e57577ca994cb8f97f0c28fbd65d27d6bfa61439826c809e8f", 31_120_339),
    "speech model": ("models/tdt-0.6b-v3-f16.gguf", "https://huggingface.co/mudler/parakeet-cpp-gguf/resolve/main/"
                     "tdt-0.6b-v3-f16.gguf",
                     "8ba47343e1e919895aca90e099150a01ed203ee0942d8ed31e27295efc5abb22", 1_441_000_000),
    "qwen": ("models/Qwen_Qwen3.5-9B-Q6_K.gguf", "https://huggingface.co/bartowski/Qwen_Qwen3.5-9B-GGUF/resolve/main/"
             "Qwen_Qwen3.5-9B-Q6_K.gguf",
             "073a9275e65d9c8cd2819cf5f77b99fbaa6e87ba591da6bbaa86ec073a64bfef", 7_960_000_000),
    "inkling": ("models/Inkling-2-Mini-IQ3_XXS.gguf", "https://huggingface.co/InterpreticAI/Inkling-2-Mini-IQ3_XXS-GGUF/"
                "resolve/main/Inkling-2-Mini-IQ3_XXS.gguf",
                "32fcaba1b08f3d23c646d4c628441125adfe5953a99c70572214d98ae3fef8f7", 11_700_000_000),
}
MODELS = {"qwen": "Qwen3.5-9B (main)", "inkling": "Inkling 2 Mini (backup)"}


def data_dir():
    """CROWTREATS_AI_DIR if set, else %LOCALAPPDATA%\\CrowTreatsAI (kept when the app is updated or removed)."""
    return os.environ.get("CROWTREATS_AI_DIR") or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "CrowTreatsAI")


def settings():
    got = {"on": False, "model": "qwen"}
    try:
        with open(os.path.join(data_dir(), "settings.json"), encoding="utf-8") as f:
            got.update(json.load(f))
    except (OSError, ValueError, TypeError):
        pass
    if got["model"] not in MODELS:
        got["model"] = "qwen"
    return got


def save(**change):
    os.makedirs(data_dir(), exist_ok=True)
    with open(os.path.join(data_dir(), "settings.json"), "w", encoding="utf-8") as f:
        json.dump(dict(settings(), **change), f, indent=1)


def needed(model=None):
    return ["speech engine", "text engine", "speech model", model or settings()["model"]]


def path_of(name):
    return os.path.join(data_dir(), *FILES[name][0].split("/"))


def have(name):
    """A download is there once it has passed its check (only then does it get its real name)."""
    return os.path.exists(path_of(name))


def missing(model=None):
    return [n for n in needed(model) if not have(n)]


def ready():
    return settings()["on"] and not missing()
