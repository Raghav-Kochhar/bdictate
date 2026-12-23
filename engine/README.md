# transcribe

The speech engine of [bdictate](../README.md), and a command-line program to use and check it by itself.

Speech to text with [Cohere Transcribe 2 Nano](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano), on the CPU, written entirely in [Blood](https://github.com/anomalyco/blood). It uses no Python, no machine-learning library and no C math library.

## Use

You need Blood 0.0.21, a CPU with AVX2, and `model.safetensors`, `tokenizer.json`, `samples.json` and `audio/` from the model page in one folder.

```sh
BLOOD_CPU=native blood build transcribe.main -o transcribe.exe
./transcribe.exe MODEL_DIR en clip.wav more.wav
./transcribe.exe --clean MODEL_DIR auto clip.wav
```

The text goes to standard output, one line for each file; timings go to standard error. WAV files of any sample rate work. Audio longer than 35 seconds is cut at quiet places.

`BLOOD_CPU=native` uses everything the building computer's CPU has, so the program may not start on an older one. Without it, the program runs on any CPU with AVX2 and takes about 28% longer on the one measured below.

`BLOOD_THREADS=6` limits how many threads it uses.

The engine rounds the model's weights to 8 bits when it loads them. To do that once, and get a file of 473 MB instead of 912 MB that loads faster (0.20 s instead of 0.28 s, with CPU boost on), save the result and use its folder as `MODEL_DIR`:

```sh
./transcribe.exe tool shrink MODEL_DIR SMALL_MODEL_DIR
```

It gives the same text. The file is still a `.safetensors` file: each rounded matrix `NAME` is `I8`, and `NAME.steps` holds what one step of each of its rows is worth.

## Check

```sh
blood test                                # small tests, no model needed
./transcribe.exe tool verify MODEL_DIR    # 28 official clips, both modes, against the published text
./transcribe.exe tool time MODEL_DIR clip.wav
```

`tools.blood` lists the other tools.

`verify` prints every difference and fails if more than 1 character in 1000 differs. Expect 52 of 56 transcripts to match, with 4 of 10194 characters different: 8-bit weights tip a few near-ties the other way.

## Speed and accuracy

Measured on 2026-12-23 on an i5-11400H (6 cores, 2.7 GHz with boost off), against [transcribe.cpp](https://pypi.org/project/transcribe-cpp/) 0.6.0 running the same model on the CPU.

| | 25.7 s clip | Loading | Errors on 599 clips |
|---|---|---|---|
| This | 0.72 s | 0.38 s | 883 |
| transcribe.cpp, 4-bit (Q4_K_M), 6 threads | 1.59 s | 0.11 s | 894 |
| transcribe.cpp, 8-bit (Q8_0), 8 threads | 2.34 s | 0.11 s | 882 |

Times are medians: 3 runs of this, and 3 runs of transcribe.cpp with 3 repeats in each. Errors are wrong words, or characters for Japanese, out of 16736 in FLEURS test clips in English, German, Japanese and Arabic. The same engine with exact 16-bit weights also makes 883.

Many clips at once go faster, because the decoder works on 16 at a time: 48 clips, 449 s of audio, took 12 to 15 s. Peak memory is about 0.5 GB.

With CPU boost on (3.5 to 3.9 GHz), the 25.7 s clip takes 0.54 s and the 48 clips 7.9 s. transcribe.cpp takes about 1.2 s (4-bit) and 1.7 s (8-bit) for the clip.

transcribe.cpp loads faster because its weights are converted beforehand; this converts the original file every time it starts.

## Files

| File | What it does |
|---|---|
| `features.blood` | Audio to log-mel features, and cutting up long audio |
| `encoder.blood`, `decoder.blood` | The two halves of the model |
| `nn.blood` | Layers |
| `quant.blood` | Matrix multiply by the model's weights, in 8 bits |
| `matmul.blood` | Matrix multiply in `f32`, for the encoder's attention |
| `weights.blood`, `tokenizer.blood` | Reading the model's files |
| `engine.blood`, `main.blood` | The whole path, and the command line |

## Differences from the official code

- The official Python code adds a little random noise ("dither") to the audio. This does not, like NVIDIA NeMo, so `verify` compares with NeMo's published transcripts.
- Chunks of pure digital silence are skipped. Without the added noise, the model makes up words for them.
- Word timestamps are not implemented.
