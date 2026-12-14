# Optional AI add-on for the client's PC: staged model roadmap

Research only, written 2026-12-14. Nothing here is built, installed or downloaded. The clip tool stays **no-AI** by default;
every stage below is an optional add-on that is off until switched on, and nothing is loaded or sent anywhere while it is off.

**The box** (from Othos main's "Proposal 3", Rebecca's paste of Dec 3): Threadripper 1950X (16 cores, Zen 1), 64 GB RAM,
Radeon VII 16 GB (gfx906). Engine: **llama.cpp on Vulkan** (ROCm no longer officially supports this card). Strata does not
support it. All speeds are **estimates from other hardware, not measured on this box**; the first build step measures.

Two facts shape every stage: the 1950X is slow at reading long prompts and is built from two separate chips with their own
memory (NUMA), so try `--numa distribute` if speed disappoints; and the Radeon VII has no matrix units, so GPU prompt
reading is weaker than on a modern card, though its 16 GB of fast memory is generous.

## Stage 1: AI that supports what the tool does today
Today: fetch (yt-dlp), measure sound and picture, suggest clips, cut, reframe to 9:16, burn captions from existing subtitles.

| Job | Model / tool | Size | Licence | Expected speed on this box |
|---|---|---|---|---|
| Captions when there is no subtitle file | **Whisper large-v3-turbo** in **whisper.cpp** (Vulkan build) | about 1.6 GB (f16), smaller quantised | MIT (model and whisper.cpp) | On the card: a guess of several times real time. CPU only: slower than real time. Fallback: Whisper small on CPU, about real time |
| Word times for caption timing | whisper.cpp word timestamps | none extra | MIT | same as above |
| Better "why this clip" picks | One MoE text model reading the transcript: **Qwen3.6-35B-A3B Q4_K_M** | 22.6 GB | check the model card (not confirmed here) | 8 to 15 tokens/s decode by estimate; reading a 60-100K-token transcript takes many minutes, so chunk it and run it in the background |
| Lighter alternative | Inkling-2-Mini IQ3_S (fits the card) or a 4B-8B dense model | 11.4 GB / 3-5 GB | check each card | fast, fewer good picks |

How it is wired: the tool's existing "measure" step still shortlists candidate windows. The model only re-ranks and writes the
"why" line from transcript segments and returns **segment numbers, never times**; a script maps them to the real word times
and checks them. Tools: yt-dlp (Unlicense), ffmpeg, whisper.cpp, `llama-server` (MIT) with `--n-cpu-moe` for the MoE model.
LM Studio can be used to try models before wiring anything in.

## Stage 2: transcript-based editing, silence and filler removal
- **Silence and dead air:** **auto-editor** (Unlicense; written in Nim; cuts by loudness or motion; exports to Premiere,
  Resolve, Final Cut, Kdenlive, EDL). No model, no GPU. Windows install steps unchecked.
- **Speech detection to tighten cuts:** **Silero VAD** (MIT, about 2 MB, runs on CPU in a fraction of real time).
- **Filler words ("um", "uh"):** found from Stage 1's word-timed transcript; cut with ffmpeg. Whisper often drops fillers, so
  expect some misses; a prompt of example fillers helps (untested here).
- **Cut by editing text:** a model reads the transcript and returns segment numbers to keep or drop (same segment-number rule).
  Same Qwen3.6 model as Stage 1; no new download.
- Speed: dominated by Whisper and by transcript reading; a one-hour stream is a background job (tens of minutes to hours).

## Stage 3: scenes, tagging, B-roll, camera choice
- **Scene changes:** **PySceneDetect** (BSD 3-Clause). CPU only, fast.
- **Visual tagging and search ("find the shot of the dog"):** **SigLIP 2 base** (Apache-2.0; an ONNX export runs on CPU).
  Sample one frame every few seconds, embed once, search by text. Cheap on this box.
- **Describe a frame or judge it:** **Qwen3-VL-4B or 8B** GGUF (Apache-2.0; 8B Q4_K_M is 5.0 GB plus a vision file). Fits the card
  with room to spare. It reads single frames, not video files; a few seconds per frame by estimate. Use it on shortlisted
  frames only, not every frame.
- **Multicam or scene selection:** pick the angle by who is speaking (Stage 4 diarization) plus Qwen3-VL on a few frames to
  judge framing; scripts do the cutting. Unproven; needs the client's real footage.

## Stage 4: full editing of raw video
- **Who is speaking:** speaker diarization. **pyannote** is the usual tool but its models are gated on Hugging Face (account
  and terms needed) and the library is built for PyTorch/CUDA; on this box expect CPU, slowly. Not checked in detail: look at
  ONNX alternatives before committing.
- **Auto-reframe to 9:16:** **Google AutoFlip** (part of MediaPipe, CPU, shot-aware smoothed crop path; licence not confirmed
  here, MediaPipe itself is Apache-2.0) or a plain face detector (MediaPipe) with a smoothed crop in ffmpeg. Avoid YOLO
  through Ultralytics in a shipped product: it is AGPL-3.0 unless you buy a licence. AutoFlip's upkeep is unclear (2020 post).
- **Assemble an edit:** the model outputs an edit list (segment numbers and cut types); a script validates it and exports to
  auto-editor's formats (EDL, Kdenlive, Resolve) or renders with ffmpeg. The client can then open the project in a normal
  editor, which keeps the human in charge.
- **Reality check:** the "interesting" judgement is the weak part. Measuring finds loud and lively, not interesting; the
  model reading the transcript is the lever and it is unproven here.

## Existing open-source projects to read (not installed or run)
From Othos main's Dec 6 findings: **clippy** (MIT; can point at any OpenAI-compatible server, so our `llama-server`),
**Clips Kitty** (Apache-2.0; Ollama only, alpha, 74 open issues), **BaoCut** (source-available, not open-source). Reading their
code for ideas is free; adopting one needs a licence and a security look.

## Engines
| Engine | Fit for this box |
|---|---|
| llama.cpp `llama-server`, Vulkan, `--n-cpu-moe` | **Use this.** Works with gfx906 through Vulkan; experts in RAM, rest on the card |
| LM Studio (0.3.23+ has the MoE slider) | Good for trying models; closed-source app, bundling terms unchecked |
| Strata, ktransformers, ik_llama.cpp, gfx906 forks | Not suited (card unsupported, Linux/ROCm-only, or unmaintained on Vulkan) |
| whisper.cpp Vulkan | Captions engine. Discrete-card path on a Radeon VII is untested here |

## Order and what to measure first
1. Measure on the box: RAM speed, whisper.cpp Vulkan speed, Qwen3.6 with `--n-cpu-moe`. Nothing before the client agrees.
2. Stage 1 (captions, then re-ranked picks). 3. Stage 2 (auto-editor, filler cuts). 4. Stage 3, then Stage 4 only if Stage 1-3
land well on his real footage.

## Not checked
Licences for the Qwen text models (confirmed Apache-2.0 only for Qwen3-VL); AutoFlip's licence and upkeep; auto-editor's
Windows install; pyannote alternatives; PowerInfer (not researched); all speeds. Licence terms must be re-read before shipping.
