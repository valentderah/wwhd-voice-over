"""Extract Wind Waker HD dialogue into voice-over scripts.

Reads the four main MSBT files from a permanent_2d_<Pack>.pack, splits every
message into text-box pages, classifies speakers, and flags spots that can't be
voiced literally (runtime variables, button icons, timers, choices).

    python tools/extract.py --game "<path to game root>" --pack UsEnglish --lang en
"""

import argparse
import collections
import csv
import os
import re
import struct

from lms import Msbp, Msbt
from wwformats import maybe_decompress, read_sarc

MESSAGE_FILES = ["message", "message2", "message3", "message4"]
LINES_PER_PAGE = 4
FPS = 30

# Speakers whose messages are UI, item, map or sign text.
SYSTEM_SPEAKERS = {
    "-", "GettingItems", "ItemName", "ItemExplanation", "MapScreen", "Options",
    "OptionExplanation", "GCNWarnings", "WarpMessage", "DungeonName", "Password",
    "Sign", "CabanaSign", "Poster", "Door", "CabanaDoor", "StoneTablet",
    "Pictograph", "WindWakerControls", "GeneralMessage", "JoyPedestal", "Postbox",
    "ZephosTablet", "CyclosTablet",
}
SYSTEM_BALLOONS = {
    "GettingItems", "QuestStatusScreen", "WindWaker", "Pictograph",
    "Sign-Wood-", "Sign-Stone-",
}
INSCRIPTION_SPEAKERS = {"Ganon-sTowerSign", "StoneStatue", "PearlStatue"}

CATEGORY_VOICE = {
    "dialogue": ("yes", 1),
    "narration": ("yes", 1),
    "inscription": ("optional", 2),
    "letter": ("optional", 2),
    "figurine": ("optional", 3),
    "unused": ("no", 4),
    "system": ("no", 0),
    "empty": ("no", 0),
}

BUTTON_ICONS = {
    "A", "B", "X", "Y", "L", "R", "ZL", "ZR", "Plus", "Minus", "LS", "RS",
    "LS-LeftRight", "LS-Right", "LS-Left", "LS-Up", "LS-Down", "LS-UpDown",
    "RS-UpDown", "A-Burst", "Juuji", "juujiRight",
}

# flag -> (kind, explanation, what to do)
FLAGS = {
    "player_name": ("rewrite", "Player name placeholder filled at runtime.",
                    "Voice without the name or use the default name."),
    "variable": ("rewrite", "Runtime number or word placeholder.",
                 "Rewrite voice_text without the value; screen text stays unchanged."),
    "button_icon": ("rewrite", "Controller button icon in text.",
                    "Read as 'button A' or omit from voice_text."),
    "icon": ("rewrite", "Non-text symbol (heart, arrow, note).",
             "Replace with a word or omit from voice_text."),
    "digits": ("rewrite", "Digits in text.",
               "Spell out numbers in the right grammatical form."),
    "latin": ("rewrite", "Foreign-script characters in text.",
              "Check pronunciation (titles, buttons, passwords)."),
    "mixed_script": ("rewrite", "Word mixes Latin and Cyrillic letters (translation typo).",
                     "Fix spelling so TTS and actors pronounce it properly."),
    "hero_name": ("info", "Hero name hardcoded in the translation.",
                  "Pronounce as written."),
    "choice": ("info", "Page ends with player choice options.",
               "Voice only the prompt; Link's choices are not voiced."),
    "autoclose": ("timing", "Window closes automatically after auto_close_s.",
                  "Keep audio length within the window timer or extend it."),
    "pause": ("acting", "Wait pause tag inside text.",
              "Keep a pause of roughly the same duration."),
    "attr_no_speedup": ("info", "DisplayStyle = NoSpeed-Up.",
                        "Verify in-game behavior if pacing text."),
    "attr_instant": ("info", "DisplayStyle = InstantDisplay.",
                     "Verify in-game behavior if pacing text."),
    "inline_se": ("timing", "Game sound effect plays mid-line.",
                  "Check that it does not mask the voice."),
    "loud": ("acting", "Larger font size.", "Loud or shouted delivery."),
    "quiet": ("acting", "Smaller font size.", "Quiet or whispered delivery."),
    "hylian": ("decide", "Hylian speech (deities).",
               "Decide whether to voice in target language or fictional Hylian."),
    "silent": ("decide", "No words (ellipsis or punctuation only).",
               "Use a sigh/pause or skip."),
    "very_short": ("acting", "Very short line.",
                   "Short interjection; flexible delivery."),
    "thought": ("acting", "Text in parentheses (internal thought).",
                "Deliver quietly as an inner voice."),
}


def load_language(game_root, pack):
    path = os.path.join(game_root, "content", "Common", "Pack", "permanent_2d_%s.pack" % pack)
    with open(path, "rb") as f:
        files = read_sarc(f.read())
    msbp = Msbp(next(iter(read_sarc(maybe_decompress(files["CKing_msbp.szs"])).values())))
    messages = []
    for name in MESSAGE_FILES:
        msbt = Msbt(next(iter(read_sarc(maybe_decompress(files[name + "_msbt.szs"])).values())))
        for m in msbt.messages:
            m["file"] = name
            m["attrs"] = decode_attrs(msbp, m["attr"])
            messages.append(m)
    return msbp, messages


def decode_attrs(msbp, raw):
    fmt = {0: "B", 1: "H", 2: "I", 3: "b", 4: "h", 5: "i", 6: "f"}
    out = {}
    for name, atype, off, list_idx in msbp.attributes:
        if atype == 9:
            if off < len(raw):
                items = msbp.attribute_lists[list_idx]
                out[name] = items[raw[off]] if raw[off] < len(items) else raw[off]
        elif atype in fmt:
            size = struct.calcsize(fmt[atype])
            if off + size <= len(raw):
                out[name], = struct.unpack_from(">" + fmt[atype], raw, off)
    return out


def u16(params, i=0):
    return struct.unpack_from(">H", params, i * 2)[0] if len(params) >= i * 2 + 2 else 0


def render(msbp, tokens):
    """Tokens -> markup string. Tags look like {name} or {name:value}."""
    out = []
    for t in tokens:
        if t[0] == "text":
            out.append(t[1].replace("{", "(").replace("}", ")"))
            continue
        if t[0] == "end":
            out.append("{/%s}" % msbp.tag_name(t[1], t[2]))
            continue
        _, group, type_id, params = t
        full = msbp.tag_name(group, type_id)
        gname, tname = full.split(".", 1)
        if full == "System.Color":
            out.append("{c:%d}" % u16(params) if u16(params) not in (0, 0xFFFF) else "{/c}")
        elif full == "System.Size":
            out.append("{size:%d}" % u16(params))
        elif full == "System.PageBreak":
            out.append("{page}")
        elif gname == "ControlTags":
            if tname in ("Wait", "Close", "End", "Return", "Step"):
                out.append("{%s:%d}" % (tname.lower(), u16(params)))
            elif tname == "InstanceDispStart":
                out.append("{instant}")
            elif tname == "InstanceDispEnd":
                out.append("{/instant}")
            elif "Choices" in tname:
                out.append("{choices:%s}" % tname)
            else:
                out.append("{%s}" % tname)
        elif gname == "ReplaceTags":
            out.append("{var:%s}" % tname)
        elif gname == "PictureFontTags":
            out.append("{icon:%s}" % tname)
        elif gname == "SoundTags":
            out.append("{se:%s}" % tname[2:])
        elif gname == "Camera":
            out.append("{cam:%s}" % tname)
        elif gname == "Action":
            out.append("{act:%s}" % tname)
        else:
            out.append("{%s:%s}" % (full, params.hex()))
    return "".join(out)


TAG_RE = re.compile(r"\{[^{}]*\}")


def is_caption(markup):
    """A lot or bidder name: a few words with no sentence punctuation."""
    text = TAG_RE.sub("", markup).strip()
    return len(text.split()) <= 3 and not re.search(r"[.!?…]", text)


def category_of(speaker, balloon, markup):
    if not TAG_RE.sub("", markup).strip():
        return "empty"
    if speaker == "GBAconnection":
        return "unused"
    if speaker in SYSTEM_SPEAKERS or balloon in SYSTEM_BALLOONS:
        return "system"
    if speaker == "AuctionEvent" and is_caption(markup):
        return "system"
    if speaker == "Narration":
        return "narration"
    if speaker == "Figurine":
        return "figurine"
    if speaker == "Letter" or balloon == "Sign-Paper-":
        return "letter"
    if speaker in INSCRIPTION_SPEAKERS:
        return "inscription"
    return "dialogue"


def split_pages(markup, balloon):
    """Markup -> list of page markups. Scroll letters are one page."""
    lines = markup.split("\n")
    per_page = len(lines) if balloon == "Sign-Paper-" else LINES_PER_PAGE
    pages = []
    for i in range(0, len(lines), per_page):
        chunk = lines[i:i + per_page]
        while chunk and not TAG_RE.sub("", chunk[-1]).strip() and "{" not in chunk[-1]:
            chunk.pop()
        if any(TAG_RE.sub("", l).strip() or "{" in l for l in chunk):
            pages.append("\n".join(chunk))
    return pages


def split_choices(page):
    """Return (question markup, [choice options])."""
    m = re.search(r"\{choices:[^}]*\}", page)
    if not m:
        return page, []
    question = page[:m.start()].rstrip("\n")
    options = [o for o in page[m.end():].split("\n") if o.strip()]
    return question, options


def to_voice(markup):
    """Markup -> plain text an actor reads. Keeps {var:..} and {icon:..} visible."""
    s = re.sub(r"\{(?!var:|icon:)[^{}]*\}", "", markup)
    s = re.sub(r"\{var:([^}]*)\}", r"[\1]", s)
    s = re.sub(r"\{icon:([^}]*)\}", r"<\1>", s)
    s = re.sub(r"\s*\n\s*", " ", s)
    s = re.sub(r" {2,}", " ", s)
    return s.strip()


MIXED_RE = re.compile(r"\b(?=\w*[A-Za-z])(?=\w*[Ѐ-ӿ])\w+\b")


def foreign_script_re(messages):
    """Latin is foreign only for a language written mostly in another script."""
    text = "".join(t[1] for m in messages for t in m["tokens"] if t[0] == "text")
    latin = len(re.findall(r"[A-Za-z]", text))
    return re.compile(r"[A-Za-z]") if latin * 2 < len(re.findall(r"[^\W\d_]", text)) else None


def page_flags(page_markup, voice, attrs, hero_re, foreign_re):
    flags = []
    tags = TAG_RE.findall(page_markup)
    names = [t.strip("{}").split(":", 1) for t in tags]
    vars_ = [n[1] for n in names if n[0] == "var"]
    if "PlayerName" in vars_:
        flags.append("player_name")
    if any(v != "PlayerName" for v in vars_):
        flags.append("variable")
    icons = [n[1] for n in names if n[0] == "icon"]
    if any(i in BUTTON_ICONS for i in icons):
        flags.append("button_icon")
    if any(i not in BUTTON_ICONS for i in icons):
        flags.append("icon")
    plain = re.sub(r"\[[^\]]*\]|<[^>]*>", "", voice)
    if re.search(r"\d", plain):
        flags.append("digits")
    if foreign_re and foreign_re.search(plain):
        flags.append("latin")
    if MIXED_RE.search(plain):
        flags.append("mixed_script")
    if hero_re and hero_re.search(plain):
        flags.append("hero_name")
    if any(n[0] == "choices" for n in names):
        flags.append("choice")
    if any(n[0] in ("close", "end") and len(n) > 1 and int(n[1]) > 0 for n in names):
        flags.append("autoclose")
    if any(n[0] == "wait" for n in names):
        flags.append("pause")
    if attrs.get("DisplayStyle") == "NoSpeed-Up":
        flags.append("attr_no_speedup")
    if attrs.get("DisplayStyle") == "InstantDisplay":
        flags.append("attr_instant")
    if any(n[0] == "se" for n in names):
        flags.append("inline_se")
    sizes = [int(n[1]) for n in names if n[0] == "size"]
    if any(s > 100 for s in sizes):
        flags.append("loud")
    if any(s < 100 for s in sizes):
        flags.append("quiet")
    if attrs.get("BalloonType") == "Text-Hylian-":
        flags.append("hylian")
    letters = re.sub(r"[^\w]", "", plain)
    if not letters:
        flags.append("silent")
    elif len(letters) <= 8:
        flags.append("very_short")
    if re.fullmatch(r"\(.*\)", plain.strip()):
        flags.append("thought")
    return flags


def frames_of(markup, tag):
    return sum(int(v) for v in re.findall(r"\{%s:(\d+)\}" % tag, markup))


def estimate_seconds(voice, markup, cps):
    spoken = len(re.sub(r"\[[^\]]*\]|<[^>]*>", "", voice))
    return round(spoken / cps + frames_of(markup, "wait") / FPS + 0.3, 1)


def actor_notes(flags, markup):
    notes = []
    if "loud" in flags:
        notes.append("loud")
    if "quiet" in flags:
        notes.append("quiet")
    waits = re.findall(r"\{wait:(\d+)\}", markup)
    if waits:
        notes.append("pauses: " + ", ".join("%.1fs" % (int(w) / FPS) for w in waits))
    if "inline_se" in flags:
        notes.append("inline game sound")
    if "hylian" in flags:
        notes.append("Hylian speech")
    if "thought" in flags:
        notes.append("internal thought")
    return "; ".join(notes)


def write_csv(path, rows, fields):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def safe_name(s):
    return re.sub(r"[^\w\-]+", "_", s).strip("_") or "unknown"


def extract(game_root, pack, out_dir, cps, hero_name):
    msbp, messages = load_language(game_root, pack)
    hero_re = re.compile(hero_name) if hero_name else None
    foreign_re = foreign_script_re(messages)
    label_count = collections.Counter(m["label"] for m in messages)

    msg_rows, line_rows, review_rows = [], [], []
    for m in messages:
        a = m["attrs"]
        speaker = str(a.get("CharacterName", ""))
        balloon = str(a.get("BalloonType", ""))
        markup = render(msbp, m["tokens"])
        category = category_of(speaker, balloon, markup)
        voice_mode, priority = CATEGORY_VOICE[category]
        key = m["label"] if label_count[m["label"]] == 1 else "%s-%s" % (m["label"], m["file"])
        pages = split_pages(markup, balloon) if category != "empty" else []
        msg_rows.append({
            "label": key, "file": m["file"], "index": m["index"], "speaker": speaker,
            "balloon": balloon, "display_style": a.get("DisplayStyle", ""),
            "placement": a.get("BalloonPlacement", ""), "next_no": a.get("NextNo", ""),
            "initial_se": a.get("SE", ""), "camera": a.get("Camera", ""),
            "animation": a.get("Animation", ""), "category": category, "voice": voice_mode,
            "pages": len(pages), "text": markup,
        })
        for pi, page in enumerate(pages, 1):
            question, options = split_choices(page)
            voice = to_voice(question)
            flags = page_flags(page, voice, a, hero_re, foreign_re)
            auto_close = frames_of(page, "close") + frames_of(page, "end")
            line_id = "%s_%02d" % (key, pi)
            # A page holding only choice options (or only tags) has nothing to say.
            page_voice = voice_mode if voice else "no"
            row = {
                "line_id": line_id, "label": key, "page": pi, "pages_total": len(pages),
                "speaker": speaker, "category": category, "voice": page_voice,
                "priority": priority, "screen_text": page, "voice_text": voice,
                "choices": " | ".join(to_voice(o) for o in options),
                "flags": " ".join(flags), "actor_notes": actor_notes(flags, page),
                "est_seconds": estimate_seconds(voice, page, cps) if voice else 0,
                "auto_close_s": round(auto_close / FPS, 1) if auto_close else "",
                "display_style": a.get("DisplayStyle", ""), "balloon": balloon,
            }
            line_rows.append(row)
            if page_voice == "no":
                continue
            for fl in flags:
                kind, why, todo = FLAGS[fl]
                if kind in ("rewrite", "timing", "decide"):
                    review_rows.append({
                        "line_id": line_id, "speaker": speaker, "category": category,
                        "kind": kind, "flag": fl, "why": why, "what_to_do": todo,
                        "screen_text": page, "voice_text": voice,
                        "auto_close_s": row["auto_close_s"], "est_seconds": row["est_seconds"],
                    })

    line_fields = ["line_id", "label", "page", "pages_total", "speaker", "category", "voice",
                   "priority", "voice_text", "choices", "flags", "actor_notes", "est_seconds",
                   "auto_close_s", "display_style", "balloon", "screen_text"]
    write_csv(os.path.join(out_dir, "messages.csv"), msg_rows, list(msg_rows[0].keys()))
    write_csv(os.path.join(out_dir, "voice_lines.csv"), line_rows, line_fields)
    kind_order = {"rewrite": 0, "decide": 1, "timing": 2}
    review_rows.sort(key=lambda r: (kind_order[r["kind"]], r["flag"], r["line_id"]))
    write_csv(os.path.join(out_dir, "needs_review.csv"), review_rows,
              ["line_id", "speaker", "category", "kind", "flag", "why", "what_to_do",
               "voice_text", "screen_text", "auto_close_s", "est_seconds"])

    voiced = [r for r in line_rows if r["voice"] != "no"]
    by_speaker = collections.defaultdict(list)
    for r in voiced:
        by_speaker[r["speaker"]].append(r)
    script_fields = ["line_id", "voice_text", "actor_notes", "est_seconds", "auto_close_s",
                     "flags", "choices", "screen_text"]
    speaker_rows = []
    for sp, rows in sorted(by_speaker.items(), key=lambda kv: -len(kv[1])):
        write_csv(os.path.join(out_dir, "by_speaker", safe_name(sp) + ".csv"), rows, script_fields)
        speaker_rows.append({
            "speaker": sp, "category": rows[0]["category"], "voice": rows[0]["voice"],
            "lines": len(rows), "messages": len({r["label"] for r in rows}),
            "chars": sum(len(r["voice_text"]) for r in rows),
            "est_minutes": round(sum(r["est_seconds"] for r in rows) / 60, 1),
            "sample": rows[0]["voice_text"][:120],
        })
    write_csv(os.path.join(out_dir, "speakers.csv"), speaker_rows, list(speaker_rows[0].keys()))
    return msg_rows, line_rows, review_rows, speaker_rows


def write_languages_table(game_root, packs, out_path):
    """One row per message label, one text column per language, for cross-checking."""
    texts, order = {}, []
    for pack, lang in packs:
        msbp, messages = load_language(game_root, pack)
        for m in messages:
            key = (m["label"], m["file"])
            if key not in texts:
                texts[key] = {"label": m["label"], "file": m["file"],
                              "speaker": m["attrs"].get("CharacterName", "")}
                order.append(key)
            texts[key][lang] = render(msbp, m["tokens"])
    write_csv(out_path, [texts[k] for k in order],
              ["label", "file", "speaker"] + [lang for _, lang in packs])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game", required=True, help="game root with content/ inside")
    ap.add_argument("--pack", default="UsEnglish", help="pack language suffix, e.g. UsEnglish, EuEnglish, EuGerman, JpJapanese")
    ap.add_argument("--lang", default="en", help="output folder name")
    ap.add_argument("--out", default="dialogue", help="output root directory")
    ap.add_argument("--cps", type=float, default=14.0, help="speech rate, characters per second")
    ap.add_argument("--hero-name", default=r"\bLink\b",
                    help="regex for a hero name hardcoded in the text")
    ap.add_argument("--languages-table", nargs="*", metavar="PACK=LANG",
                    help="also write all_languages.csv for these packs")
    args = ap.parse_args()

    out_dir = os.path.join(args.out, args.lang)
    msgs, lines, review, speakers = extract(args.game, args.pack, out_dir, args.cps, args.hero_name)
    voiced = [l for l in lines if l["voice"] == "yes"]
    optional = [l for l in lines if l["voice"] == "optional"]
    print("%s: %d messages, %d pages, %d voiced pages (%.1f h), %d optional (%.1f h), %d review rows"
          % (args.lang, len(msgs), len(lines), len(voiced), sum(l["est_seconds"] for l in voiced) / 3600,
             len(optional), sum(l["est_seconds"] for l in optional) / 3600, len(review)))
    if args.languages_table:
        packs = [p.split("=", 1) for p in args.languages_table]
        write_languages_table(args.game, packs, os.path.join(args.out, "all_languages.csv"))


if __name__ == "__main__":
    main()
