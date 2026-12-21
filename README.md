# Verbatype

Hotkey dictation for Windows that pastes the speech model's transcript unedited. Hold or tap Ctrl+Space, speak, and the text is pasted into the window that has focus. There is no clean-up, rewriting or LLM step, so fillers and repetitions stay in. It can also read selected text aloud: select it and press Ctrl+Alt+Space.

Everything runs on your own NVIDIA GPU. Every recording and its transcript are kept in a local folder, so you can fine-tune the model on your own voice later.

It runs [Cohere Transcribe 2](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) (the full model, as a [Q8_0 GGUF file](https://huggingface.co/handy-computer/cohere-transcribe-2.0-gguf)) through [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp) 0.6.0 on CUDA. Text-to-speech uses [Phonon 13M](https://huggingface.co/gradium/phonon-13.3m-en) through the [ptts](https://pypi.org/project/ptts/) package, on the CPU. Verbatype is an independent project and is not affiliated with Cohere or Gradium.

## Use

- **Hold** Ctrl+Space for 0.4 s or longer and let go to stop, or **tap** it to start and press it again to stop.
- A beep and a thin glow around the edges of the primary screen show the state: rose while recording, indigo while transcribing, grey for 3 s if something failed. The start beep and the rose glow come once the microphone delivers audio, so wait for them before you speak; a Bluetooth headset takes about a second.
- The transcript is copied to the clipboard and pasted with Ctrl+V. This replaces whatever was on the clipboard. If you dictate again before the paste, it waits until you let go of Ctrl.
- If the model returns no text, `[no speech detected]` is pasted.
- A recording stops by itself after 10 minutes.
- **Correct a transcript:** fix the latest pasted transcript in place, select it and press Ctrl+Alt+C. It is saved to `data/corrections.jsonl` as the correction of your latest dictation; a beep and a green glow confirm it. Selecting the unchanged transcript and pressing it marks it as checked and correct. Correct before you dictate again: the hotkey always applies to the latest dictation.
- **Read aloud:** select text and press Ctrl+Alt+Space; press it again to stop. The glow is teal while it speaks, and grey for 3 s if nothing was selected. Speech starts about 20 to 50 ms after the text is copied. Starting a dictation also stops it.
- The selection is copied with Ctrl+Insert, not Ctrl+C, so pressing it in a terminal with nothing selected does not interrupt the running command. The previous clipboard text is put back afterwards, marked so that Windows keeps it out of the clipboard history; if the clipboard held something other than text, such as an image, the selected text replaces it.

## Requirements

- Windows 10 or 11, x64
- An NVIDIA GPU with about 2.5 GB of free VRAM and a current driver. The CUDA 12 libraries themselves are installed by `uv sync`.
- A microphone set as the default Windows input device
- [uv](https://docs.astral.sh/uv/), which also installs Python 3.14
- About 3.8 GB of disk: 2.35 GB for the speech-to-text model, 64 MB for the text-to-speech model and voices, and 1.3 GB for the Python environment
- A Hugging Face account that has accepted the terms on the [Phonon 13M page](https://huggingface.co/gradium/phonon-13.3m-en), for its download

## Setup

```powershell
git clone https://github.com/Raghav-Kochhar/verbatype.git
cd verbatype
uv sync
uvx --from huggingface_hub hf download handy-computer/cohere-transcribe-2.0-gguf cohere-transcribe-2.0-Q8_0.gguf --local-dir models
uvx --from huggingface_hub hf auth login
uvx --from huggingface_hub hf download gradium/phonon-13.3m-en config.json tokenizer.json model.q8.gguf default-voice.safetensors --local-dir models/phonon-13.3m-en
uvx --from huggingface_hub hf download gradium/phonon-voices --include voices.jsonl --include "voices/*" --local-dir models/phonon-voices
uv run dictate.py
```

The console stays empty unless startup fails. Loading takes 2 to 4 s; the service is ready when `dictate.log` shows a line starting with `ready`. Press Ctrl+C to stop it.

Options:

```
dictate.py [--hotkey ctrl+space] [--correct-hotkey ctrl+alt+c] [--speak-hotkey ctrl+alt+space] [--voice Easton]
           [--model models/<file>.gguf] [--tts-model models/phonon-13.3m-en] [--language en]
```

- `--hotkey`: any of `ctrl`, `alt`, `shift`, `win` joined by `+` with one key: a letter, a digit, `space`, `enter`, `tab`, `pause`, `scrolllock` or `f1` to `f24`. Example: `ctrl+alt+d`. While the service runs, no other program receives this combination, so Ctrl+Space stops working as "trigger suggestion" in editors such as VS Code.
- `--correct-hotkey`, `--speak-hotkey`: the correction and read-aloud hotkeys, in the same format.
- `--voice`: a Phonon voice name, such as `Easton` or `Zoey` (US) or `Reuben` or `Freya` (UK). The [voice catalog](https://huggingface.co/gradium/phonon-voices) lists them all.
- `--tts-model`: folder of the Phonon model. The default, Phonon 13M, is licensed for non-commercial use only (CC-BY-NC). For commercial use, download [Phonon 31M](https://huggingface.co/gradium/phonon-31m-en) (Apache-2.0, no sign-in needed) the same way into `models/phonon-31m-en` and pass that folder; Gradium rates it slightly lower and it is about 2.7 times slower here.
- `--model`: path to the GGUF file. Default: `models/cohere-transcribe-2.0-Q8_0.gguf`.
- `--language`: one of the model's 14 language codes: `ar`, `de`, `el`, `en`, `es`, `fr`, `it`, `ja`, `ko`, `nl`, `pl`, `pt`, `vi`, `zh`.

## Start at login

Run this once in PowerShell from the repo folder. It starts the service at login without a console window, and starts it now:

```powershell
$dir = (Get-Location).Path
$action = New-ScheduledTaskAction -Execute "$dir\.venv\Scripts\pythonw.exe" -Argument "`"$dir\dictate.py`"" -WorkingDirectory $dir
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName Verbatype -Action $action -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME) -Settings $settings
Start-ScheduledTask -TaskName Verbatype
```

To pass options, add them after the script path in `-Argument`.

## Stop and uninstall

```powershell
Stop-ScheduledTask -TaskName Verbatype                          # stop until the next login
Unregister-ScheduledTask -TaskName Verbatype -Confirm:$false    # do not start at login any more
```

To uninstall, remove the task and delete the folder. The folder contains your recordings in `data/`; copy them out first if you want to keep them.

## Your data

- Each dictation is saved as `data/<id>.wav` (16 kHz, 16-bit, mono; about 1.9 MB per minute) plus one line in `data/transcripts.jsonl`:

```json
{"id": "20261220-170610-976", "created": "2026-12-20T17:06:10.976", "audio": "20261220-170610-976.wav", "audio_s": 2.794, "text": "...", "model": "cohere-transcribe-2.0-Q8_0.gguf", "language": "en", "inference_ms": 81}
```

- Each correction is one line in `data/corrections.jsonl`; `transcripts.jsonl` is never edited, so it stays the model's own output. If a recording is corrected twice, the later line wins.

```json
{"id": "20261220-170610-976", "audio": "20261220-170610-976.wav", "text": "the corrected text", "original": "the model's text", "corrected": "2026-12-20T17:08:02.114"}
```

- Verbatype uploads nothing, and nothing is downloaded after setup: both models and the voices load from `models/`, so the service also starts without a network. Text you have read aloud is not saved.
- Nothing is deleted either. `data/` grows until you clean it, and it holds everything you dictated, including anything private you said aloud. It is in `.gitignore`; keep it out of any fork you publish.
- Each transcript also goes through the Windows clipboard. If clipboard history (Win+V) is on, it is listed there, and if you have turned on clipboard sync across devices, Windows uploads it to your Microsoft account.
- `dictate.log` gets one line per dictation (length and timing, not the text) and any errors.
- The audio is saved before transcription and the transcript before the paste, so a failure in a later step does not lose the earlier ones.

## Performance

Measured on an RTX 3060 Laptop GPU (6 GB).

| Recording length | Transcription time in normal use |
|---|---|
| 2 to 6 s | 0.22 to 0.37 s |
| 14 to 25 s | 0.37 to 0.45 s |
| 32 to 35 s | about 0.7 s |
| 68 s | about 1.05 s |

- These are the times from 18 real dictations, each made after the GPU had been idle for a few seconds. An idle GPU drops to a low-power state, which adds about 275 ms. Without that, a 3 s recording takes about 70 ms.
- Read-aloud runs on the CPU (4 threads) and does not use the GPU. Speech starts 16 to 54 ms after the text is copied and is generated about 15 times faster than real time, so it never waits on itself.
- While idle, the service holds about 2.4 GB of VRAM and uses about 0.5% of one CPU core. Windows keeps about 10 to 30 MB of it in RAM but counts about 3.5 GB as committed memory.
- Q8_0 is the default because the 4-bit files were never faster on this GPU and changed up to 24% of the words. CUDA was faster than Vulkan and CPU for every file tested.

## Limits

- **Recognition errors:** "verbatim" means the model's output is not edited afterwards. The model still mishears words.
- **Silence:** a recording of about 1 s or less with no speech can come back as an invented phrase such as "Thank you." or "I'm gonna go.". There is no voice-activity filter.
- **Admin windows:** Windows does not let a normal program paste into a window that runs as administrator. The text stays on the clipboard; press Ctrl+V yourself.
- **Screens:** the glow is drawn on the primary screen only.
- **Long recordings:** the model splits audio longer than 35 s at quiet points internally.
- **GPU only:** there is no CPU or non-NVIDIA fallback for dictation.
- **Read-aloud:** an app that does not copy on Ctrl+Insert gets the grey glow. Phonon reads long text sentence by sentence, so intonation does not carry across sentences.

## Troubleshooting

- **It exits at once with `could not register ctrl+space`:** the hotkey is already registered, usually because another copy is running (for example the scheduled task). Stop that copy or pass another `--hotkey`.
- **Nothing happens on the hotkey:** check the last lines of `dictate.log`. Without a `ready` line, the model did not load: check that the file is in `models/` and that the GPU has 2.5 GB of free VRAM.
- **Grey glow:** something failed; the error is in `dictate.log`. If it was a transcription, the recording is still in `data/`. If the microphone could not be opened, nothing was recorded.

## License

The code is MIT licensed; see [LICENSE](LICENSE). The model weights are not included. Cohere publishes them under Apache-2.0; see the [model page](https://huggingface.co/CohereLabs/cohere-transcribe-2.0). Phonon 13M is CC-BY-NC (non-commercial use only); Phonon 31M and the voice catalog are Apache-2.0.
