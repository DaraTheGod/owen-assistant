# Training the "Hey Owen" wake word

Owen listens for a custom openWakeWord model at `models/hey_owen.onnx`
(change it with `voice.wake_model` in config.yaml or in the Control Center).
Until the file exists, Owen still works: press **Ctrl+Alt+O** to talk.

## Steps (about 1 hour, free, no audio recording needed)

1. Open the official openWakeWord training notebook in Google Colab:
   https://github.com/dscripka/openWakeWord → "Training New Models" →
   `automatic_model_training.ipynb` → "Open in Colab".
2. In Colab choose **Runtime → Change runtime type → T4 GPU**.
3. In the first settings cell set:
   - `target_word = "hey owen"` (lowercase, as spoken)
   - `model_name = "hey_owen"`
   - keep the default number of examples (more = better but slower)
4. Run all cells (**Runtime → Run all**). The notebook generates thousands of
   synthetic "hey owen" clips with Piper TTS, mixes them with noise and
   negative speech, and trains a small model. Wait for it to finish.
5. Download `hey_owen.onnx` from the Colab file panel (left side, folder icon).
6. Copy it to this project: `models/hey_owen.onnx`.
7. Run `python main.py --setup` — step 2 should say the wake model is ok.
8. Start Owen and say "Hey Owen".

## Tuning

- Owen ignores you → lower `voice.wake_threshold` (e.g. 0.4).
- Owen wakes up on its own → raise it (e.g. 0.6–0.7).
- Still poor? Re-train with more examples, or record 20–50 real clips of your
  own voice and add them as positive examples in the notebook.

The `.onnx` file is git-ignored (`models/*.onnx`), so each machine keeps its own.
