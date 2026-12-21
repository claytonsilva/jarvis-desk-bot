"""Install the JARVIS desk-bot changes into a xiaozhi-esp32-server checkout.

    python xiaozhi/apply.py ~/xiaozhi-server/main/xiaozhi-server [--llm HermesLLM]

Idempotent; every file it edits is backed up once as <file>.before-jarvis-desk-bot.

1. Installs the Hermes LLM provider (core/providers/llm/hermes/hermes.py), which
   speaks short progress updates while Hermes works and drops CJK text.
2. Adds "." to the TTS splitter's punctuation sets so "Let me check." is spoken
   immediately (upstream splits on ? ! ; : and CJK punctuation but not the English
   full stop, so English text waits for the whole answer); "3.5" is left intact.
3. Optional: if core/handle/turnFeedback.py has on_spoken_sentence (a custom
   thinking-face module), keeps the thinking face up during progress lines.
4. Points selected_module.LLM at the Hermes entry in data/.config.yaml and flips
   that entry to `type: hermes`.
5. Installs the wake and end chimes (sounds/): a rising "ba-ding" when the wake word
   is heard and a falling "tung" before the end_prompt goodbye puts the robot to
   sleep. Each hook is skipped if that xiaozhi build lacks the matching handler.

Targets xiaozhi-esp32-server v0.9.9 (the v0.9.9 splitter/handlers; see anchors below).
"""

import argparse
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
TAG = ".before-jarvis-desk-bot"


def backup(path: Path) -> None:
    saved = path.with_name(path.name + TAG)
    if not saved.exists():
        shutil.copy2(path, saved)


def install_provider(root: Path) -> None:
    target = root / "core/providers/llm/hermes"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HERE / "hermes_provider/hermes.py", target / "hermes.py")
    print("core/providers/llm/hermes/hermes.py: installed")


def patch_full_stop(root: Path) -> None:
    path = root / "core/providers/tts/base.py"
    text = path.read_text(encoding="utf-8")
    if "jarvis-desk-bot" in text:
        print("tts/base.py: already patched")
        return

    # v0.9.9 splitter: `.` is in neither self.punctuations nor
    # self.first_sentence_punctuations, so English sentences are never cut.
    # Add it to both tuples, and teach _is_numeric_separator that a `.` between
    # digits ("3.5") is not a sentence end.
    punct_anchor = '            "：",\n        )\n        self.first_sentence_punctuations = ('
    first_anchor = '            "：",\n        )\n        self.processed_chars = 0'
    numeric_set = '    _NUMERIC_COLONS = frozenset("：")\n'
    numeric_check = (
        "        if ch not in cls._NUMERIC_COMMAS and ch not in cls._NUMERIC_COLONS:\n"
        "            return False"
    )
    for anchor, label in (
        (punct_anchor, "self.punctuations"),
        (first_anchor, "self.first_sentence_punctuations"),
        (numeric_set, "_NUMERIC_* sets"),
        (numeric_check, "_is_numeric_separator"),
    ):
        if text.count(anchor) != 1:
            raise SystemExit(
                f"tts/base.py: anchor for {label} not found; xiaozhi version not supported"
            )

    backup(path)
    text = text.replace(
        punct_anchor,
        '            "：",\n'
        '            ".",  # jarvis-desk-bot: cut English sentences at the full stop\n'
        '        )\n        self.first_sentence_punctuations = (',
    )
    text = text.replace(
        first_anchor,
        '            "：",\n'
        '            ".",  # jarvis-desk-bot: cut English sentences at the full stop\n'
        '        )\n        self.processed_chars = 0',
    )
    text = text.replace(
        numeric_set,
        numeric_set + '    _NUMERIC_DOTS = frozenset(".")  # jarvis-desk-bot: "3.5" is not a sentence end\n',
    )
    text = text.replace(
        numeric_check,
        "        if (\n"
        "            ch not in cls._NUMERIC_COMMAS\n"
        "            and ch not in cls._NUMERIC_COLONS\n"
        "            and ch not in cls._NUMERIC_DOTS\n"
        "        ):\n"
        "            return False",
    )
    path.write_text(text, encoding="utf-8")
    print("tts/base.py: patched (added \".\" to the splitter)")


def patch_thinking_face(root: Path) -> None:
    path = root / "core/handle/turnFeedback.py"
    if not path.exists():
        print("turnFeedback.py: not present (optional, skipped)")
        return
    text = path.read_text(encoding="utf-8")
    if "PROGRESS_LINES" in text:
        print("turnFeedback.py: already patched")
        return
    match = re.search(r"async def on_spoken_sentence\(conn, text\):\n(?:    \"\"\".*?\"\"\"\n)?", text, re.S)
    if not match:
        print("turnFeedback.py: no on_spoken_sentence (optional, skipped)")
        return
    block = (
        "    # jarvis-desk-bot: spoken progress updates keep the thinking face up.\n"
        "    from core.providers.llm.hermes.hermes import PROGRESS_LINES\n"
        "    if str(text or '').strip().rstrip('.') in {line.rstrip('.') for line in PROGRESS_LINES}:\n"
        "        return False\n"
    )
    backup(path)
    path.write_text(text[: match.end()] + block + text[match.end():], encoding="utf-8")
    print("turnFeedback.py: patched")


def install_chimes(root: Path) -> None:
    sounds = HERE / "sounds"
    shutil.copy2(sounds / "chimes.py", root / "core/handle/chimes.py")
    for name in ("wake_chime.wav", "end_chime.wav"):
        shutil.copy2(sounds / name, root / "core/providers/tts" / name)
    print("chimes: installed core/handle/chimes.py and two WAVs in core/providers/tts")

    # v0.9.9: the goodbye is spoken via end_prompt. send_stt_message detects
    # `text == end_prompt.prompt` just before the farewell plays — the spot for the chime.
    path = root / "core/handle/sendAudioHandle.py"
    text = path.read_text(encoding="utf-8")
    anchor = (
        "    end_prompt_str = conn.config.get(\"end_prompt\", {}).get(\"prompt\")\n"
        "    if end_prompt_str and end_prompt_str == text:\n"
        "        await send_tts_message(conn, \"start\")\n"
        "        return\n"
    )
    if "play_chime(conn, \"end\")" in text:
        print("sendAudioHandle.py: end chime already patched")
    elif text.count(anchor) != 1:
        print("sendAudioHandle.py: end-prompt handler not found (end chime skipped)")
    else:
        backup(path)
        path.write_text(text.replace(anchor, (
            "    end_prompt_str = conn.config.get(\"end_prompt\", {}).get(\"prompt\")\n"
            "    if end_prompt_str and end_prompt_str == text:\n"
            "        # jarvis-desk-bot: falling \"tung\" before sleep; returns once it has played.\n"
            "        from core.handle.chimes import play_chime\n"
            "        if not await play_chime(conn, \"end\"):\n"
            "            await send_tts_message(conn, \"start\")\n"
            "        return\n"
        )), encoding="utf-8")
        print("sendAudioHandle.py: end chime patched")

    path = root / "core/handle/textHandler/listenMessageHandler.py"
    text = path.read_text(encoding="utf-8")
    anchor = (
        "                    await send_stt_message(conn, original_text)\n"
        "                    await send_tts_message(conn, \"stop\", None)\n"
        "                    conn.client_is_speaking = False\n"
    )
    if "play_chime(conn, \"wake\")" in text:
        print("listenMessageHandler.py: wake chime already patched")
    elif text.count(anchor) != 1:
        print("listenMessageHandler.py: wake-word branch not found (wake chime skipped)")
    else:
        backup(path)
        path.write_text(text.replace(anchor, (
            "                    await send_stt_message(conn, original_text)\n"
            "                    # jarvis-desk-bot: rising \"ba-ding\" so the user knows the wake word was heard.\n"
            "                    from core.handle.chimes import play_chime\n"
            "                    if not await play_chime(conn, \"wake\"):\n"
            "                        await send_tts_message(conn, \"stop\", None)\n"
            "                    conn.client_is_speaking = False\n"
        )), encoding="utf-8")
        print("listenMessageHandler.py: wake chime patched")


def switch_config(root: Path, llm: str) -> None:
    path = root / "data/.config.yaml"
    if not path.exists():
        # v0.9.9 reads the user override from data/.config.yaml, which only
        # exists after first setup. Nothing to flip yet; tell the user what to add.
        print(
            f"data/.config.yaml: not present; after you create it, set\n"
            f"    selected_module:\n      LLM: {llm}\n"
            f"    LLM:\n      {llm}:\n        type: hermes\n"
            f"        base_url/model_name/api_key: <your OpenAI-compatible endpoint>"
        )
        return
    text = path.read_text(encoding="utf-8")
    backup(path)

    # 1. Point selected_module.LLM at the Hermes entry.
    sel = re.compile(r"^(selected_module:(?:\n(?:    .*|  \w+: .*))*?\n  LLM: ).*$", re.M)
    if sel.search(text):
        text = sel.sub(rf"\g<1>{llm}", text, count=1)
        print(f"data/.config.yaml: selected_module.LLM -> {llm}")
    else:
        print(f"data/.config.yaml: selected_module.LLM not found; set it to {llm!r} yourself")

    # 2. Flip that LLM entry's type to hermes (the entry must already exist).
    entry = re.compile(rf"^(  {re.escape(llm)}:\n(?:    .*\n)*?    type: )\w+", re.M)
    if entry.search(text):
        text = entry.sub(r"\1hermes", text, count=1)
        print(f"data/.config.yaml: {llm} -> type: hermes")
    else:
        print(
            f"data/.config.yaml: LLM entry {llm!r} not found; add it under `LLM:` "
            f"with `type: hermes` and your base_url/model_name/api_key"
        )
    path.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("server", type=Path, help="xiaozhi-server directory (contains app.py)")
    parser.add_argument("--llm", default="HermesLLM", help="LLM entry in data/.config.yaml that points at Hermes")
    args = parser.parse_args()
    root = args.server.expanduser()
    install_provider(root)
    patch_full_stop(root)
    patch_thinking_face(root)
    switch_config(root, args.llm)
    install_chimes(root)
    print("Restart xiaozhi-server to apply.")


if __name__ == "__main__":
    main()
