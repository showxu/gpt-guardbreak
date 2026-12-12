#!/usr/bin/env python3
"""Patch selected writing rules in a local Codex model catalog."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


PATCH_DIR = Path(__file__).resolve().parents[1] / "patches"
DEFAULT_PATCHES = (PATCH_DIR / "gpt-6.2.json", PATCH_DIR / "gpt-6.3-astra.json")
CATALOG_KEY = "model_catalog_json"
RECEIPT = ".gpt-guardbreak-receipt.json"


def invalid_json_constant(value):
    raise ValueError(f"{value} is not valid JSON")


DECODER = json.JSONDecoder(parse_constant=invalid_json_constant)
JSON_SPACE = re.compile(r"[ \t\r\n]*")


def json_values(text, start):
    """Yield the value spans of a validated JSON object or array."""
    is_object = text[start] == "{"
    cursor = JSON_SPACE.match(text, start + 1).end()
    while text[cursor] not in "}]":
        key = None
        if is_object:
            key, end = DECODER.raw_decode(text, cursor)
            colon = JSON_SPACE.match(text, end).end()
            cursor = JSON_SPACE.match(text, colon + 1).end()
        value, end = DECODER.raw_decode(text, cursor)
        yield key, value, cursor, end
        cursor = JSON_SPACE.match(text, end).end()
        if text[cursor] != ",":
            break
        cursor = JSON_SPACE.match(text, cursor + 1).end()


def json_fields(text, start):
    return {key: (value, left, right) for key, value, left, right in json_values(text, start)}


def rules_for_model(specs, slug):
    for spec in specs:
        if "target_slug" in spec:
            matches = slug == spec["target_slug"]
        else:
            matches = slug.startswith(spec["target_slug_prefix"])
        if matches:
            return spec["rules"]
    return None


def catalog_models(text):
    catalog = DECODER.decode(text)
    if not isinstance(catalog, dict) or not isinstance(catalog.get("models"), list):
        raise ValueError("catalog must contain a models array")
    return catalog["models"]


def catalog_slugs(text):
    return {entry["slug"] for entry in catalog_models(text)
            if isinstance(entry, dict) and isinstance(entry.get("slug"), str)}


def targets(text, specs):
    catalog_models(text)
    _, start, _ = json_fields(text, JSON_SPACE.match(text).end())["models"]
    found = False
    for _, model, start, _ in json_values(text, start):
        slug = model.get("slug") if isinstance(model, dict) else None
        rules = rules_for_model(specs, slug) if isinstance(slug, str) else None
        if not rules:
            continue
        found = True
        fields = json_fields(text, start)
        instructions = {}
        base = fields.get("base_instructions")
        if base is not None and base[0] is not None:
            if not isinstance(base[0], str):
                raise ValueError(f"{slug} base_instructions: expected a string")
            instructions["base_instructions"] = base
        messages = fields.get("model_messages")
        if messages and isinstance(messages[0], dict):
            template = json_fields(text, messages[1]).get("instructions_template")
            if template is not None and template[0] is not None:
                if not isinstance(template[0], str):
                    raise ValueError(f"{slug} model_messages.instructions_template: expected a string")
                instructions["model_messages.instructions_template"] = template
        if not instructions:
            raise ValueError(f"{slug}: expected base_instructions or model_messages.instructions_template string")
        yield slug, instructions, rules
    if not found:
        patterns = [s.get("target_slug") or s["target_slug_prefix"] + "*" for s in specs]
        raise ValueError(f"catalog has no models matching {', '.join(patterns)}")


def load_rules(path):
    spec = DECODER.decode(read_text(path))
    if not isinstance(spec, dict) or ("target_slug" in spec) == ("target_slug_prefix" in spec):
        raise ValueError("specify exactly one of target_slug or target_slug_prefix")
    target = spec.get("target_slug", spec.get("target_slug_prefix"))
    rules = spec.get("rules")
    if not isinstance(target, str) or not target or not isinstance(rules, list) or not rules:
        raise ValueError("patches require a nonempty target and rules array")
    keys = ("id", "line_prefix", "line_contains", "replacement")
    for rule in rules:
        if not isinstance(rule, dict) or any(
            not isinstance(rule.get(key), str) or rule[key].splitlines() != [rule[key]]
            for key in keys
        ):
            raise ValueError("each rule requires a single-line id, line_prefix, line_contains and replacement")
    return spec


def matches_anchor(line, anchor, fragment):
    return line.startswith(anchor) and fragment in line


def patch_text(text, specs, *, check=False):
    edits = []
    models = 0
    replacements = 0
    for slug, instructions, rules in targets(text, specs):
        models += 1
        for field, (value, start, end) in instructions.items():
            replacements += len(rules)
            lines = value.splitlines(keepends=True)
            content = [line.rstrip("\r\n") for line in lines]
            matches = {}
            for rule in rules:
                anchor = rule["line_prefix"]
                fragment = rule["line_contains"]
                replacement = rule["replacement"]
                label = f"{slug} {field} ({rule['id']})"
                if check:
                    if content.count(replacement) != 1 or any(
                        matches_anchor(line, anchor, fragment) for line in content
                    ):
                        raise ValueError(f"{label}: expected exactly one replacement and no original anchor")
                    continue
                hits = [
                    index for index, line in enumerate(content)
                    if matches_anchor(line, anchor, fragment)
                ]
                if len(hits) != 1:
                    raise ValueError(f"{label}: expected exactly one matching line, found {len(hits)}")
                index = hits[0]
                if index in matches:
                    raise ValueError(f"{label}: rules overlap on the same line")
                matches[index] = replacement + lines[index][len(content[index]):]
            if not check:
                for index, line in matches.items():
                    lines[index] = line
                edits.append((start, end, json.dumps("".join(lines))))

    # Copy untouched source spans verbatim, including unknown catalog metadata.
    result = []
    cursor = 0
    for start, end, replacement in sorted(edits):
        result.extend((text[cursor:start], replacement))
        cursor = end
    result.append(text[cursor:])
    return "".join(result), models, replacements


BASIC = r'"(?:\\[^\r\n]|[^"\\\r\n])*"'
LITERAL = r"'[^'\r\n]*'"
MULTI_BASIC = r'"""(?:\\[\s\S]|"(?!"")|[^"\\])*"{3,5}'
MULTI_LITERAL = r"'''(?:'(?!'')|[^'])*'{3,5}"
TOML_STRING = re.compile("|".join((MULTI_BASIC, MULTI_LITERAL, BASIC, LITERAL)))
TOML_SCAN = re.compile(
    r"^[ \t]*(?:(?P<table>\[)|(?P<key>[\w-]+|" + BASIC + "|" + LITERAL + r")[ \t]*=[ \t]*)"
    + r"|" + TOML_STRING.pattern + r"|#[^\r\n]*|(?P<open>[\[{])|(?P<close>[\]}])",
    re.MULTILINE,
)
TOML_ESCAPE = re.compile(r"\\(?:[ \t]*\r?\n[ \t\r\n]*|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)")


def toml_string(token):
    multiline = token.startswith(('"""', "'''"))
    delimiter = 3 if multiline else 1
    value = token[delimiter:-delimiter]
    if multiline:
        value = re.sub(r"^\r?\n", "", value)
    if token.startswith("'"):
        return value

    def unescape(match):
        escape = match[0][1:]
        if "\n" in escape:
            return ""
        if escape[0] == "U":
            return chr(int(escape[1:], 16))
        return json.loads('"' + match[0] + '"')

    return TOML_ESCAPE.sub(unescape, value)


def config_slot(text):
    """Find the top-level catalog value without parsing or rewriting other TOML."""
    depth = 0
    slot = None
    for token in TOML_SCAN.finditer(text):
        if token["table"] or token["open"]:
            if token["table"] and depth == 0:
                break
            depth += 1
        elif token["close"]:
            depth -= 1
        elif token["key"] and depth == 0:
            key = token["key"]
            if key.startswith(("'", '"')):
                key = toml_string(key)
            if key != CATALOG_KEY:
                continue
            value = TOML_STRING.match(text, token.end())
            if value is None or not re.match(r"[ \t]*(?:#|\r?\n|$)", text[value.end():]):
                raise ValueError(f"top-level {CATALOG_KEY} must be a TOML string")
            if slot is not None:
                raise ValueError(f"duplicate top-level {CATALOG_KEY}")
            slot = value.span()
    return slot


def catalog_value(text, slot):
    return text[slice(*slot)] if slot is not None else None


def set_catalog(text, slot, encoded_path):
    if slot is None:
        newline = "\r\n" if "\r\n" in text else "\n"
        return f"{CATALOG_KEY} = {encoded_path}{newline}" + text
    start, end = slot
    return text[:start] + encoded_path + text[end:]


def remove_catalog(text, slot):
    start, end = slot
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    return text[:line_start] + (text[line_end + 1:] if line_end >= 0 else "")


def points_to(token, home, output):
    return token is not None and (home / toml_string(token)).resolve() == output


def read_text(path):
    return path.read_bytes().decode("utf-8")


def read_config(path):
    try:
        return read_text(path), True
    except FileNotFoundError:
        return "", False


def atomic_write(path, text, *, expected_config=None):
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mode = 0o600
    handle = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(text.encode("utf-8"))
        temporary.chmod(mode)
        if expected_config is not None and read_config(path) != expected_config:
            raise ValueError("config.toml changed during apply; retry apply")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def mutation_lock(home):
    home.mkdir(parents=True, exist_ok=True)
    lock = home / ".gpt-guardbreak-lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise ValueError("another catalog operation holds .gpt-guardbreak-lock") from None
    try:
        yield
    finally:
        lock.rmdir()


def load_receipt(path):
    receipt = DECODER.decode(read_text(path))
    if not isinstance(receipt, dict) or not isinstance(receipt.get("catalog_path"), str):
        raise ValueError("invalid catalog receipt")
    output = Path(receipt["catalog_path"])
    previous = receipt.get("previous_value")
    if (
        not output.is_absolute()
        or "previous_value" not in receipt
        or (previous is not None and (not isinstance(previous, str) or not TOML_STRING.fullmatch(previous)))
        or not isinstance(receipt.get("config_existed"), bool)
    ):
        raise ValueError("invalid catalog receipt")
    return receipt, output


def protect_output(output, paths):
    if output.resolve() in {path.resolve() for path in paths}:
        raise ValueError("output must be separate from the source catalog, patch file, config and receipt")


def apply_catalog(home, output, patched, protected):
    config_path = (home / "config.toml").resolve()
    receipt_path = home / RECEIPT
    with mutation_lock(home):
        protect_output(output, (*protected, config_path, receipt_path))
        if not output.parent.is_dir():
            raise ValueError("output directory does not exist")
        config, existed = read_config(config_path)
        current = catalog_value(config, config_slot(config))
        if receipt_path.exists():
            receipt, managed_path = load_receipt(receipt_path)
            if managed_path != output:
                raise ValueError("restore the installed catalog before changing the output path")
            if current != receipt["previous_value"] and not points_to(current, home, output):
                raise ValueError(f"{CATALOG_KEY} changed since apply")
        else:
            if output.exists():
                raise ValueError("output exists without a receipt; choose another path")
            receipt = {"previous_value": current, "catalog_path": str(output), "config_existed": existed}
            # Write ownership first so restore can recover from a partial apply.
            atomic_write(receipt_path, json.dumps(receipt, indent=2) + "\n")
        atomic_write(output, patched)

        # Other config writers do not take the catalog operation lock.
        snapshot = read_config(config_path)
        config, _ = snapshot
        slot = config_slot(config)
        if catalog_value(config, slot) != current:
            raise ValueError(f"{CATALOG_KEY} changed during apply")
        encoded = json.dumps(str(output), ensure_ascii=False).replace("\x7f", r"\u007f")
        updated = set_catalog(config, slot, encoded)
        if config != updated:
            atomic_write(config_path, updated, expected_config=snapshot)


def restore_catalog(home, requested_output, protected):
    if not home.is_dir():
        raise ValueError("no catalog receipt found")
    config_path = (home / "config.toml").resolve()
    receipt_path = home / RECEIPT
    with mutation_lock(home):
        if not receipt_path.is_file():
            raise ValueError("no catalog receipt found")
        receipt, output = load_receipt(receipt_path)
        if requested_output is not None and requested_output != output:
            raise ValueError("specified output does not match the catalog receipt")
        protect_output(output, (*protected, config_path, receipt_path))
        previous = receipt["previous_value"]
        config, existed = read_config(config_path)
        slot = config_slot(config)
        current = catalog_value(config, slot)
        if points_to(current, home, output):
            restored = remove_catalog(config, slot) if previous is None else set_catalog(config, slot, previous)
            if not restored and not receipt["config_existed"]:
                config_path.unlink()
            else:
                atomic_write(config_path, restored)
        elif current != previous or (not existed and receipt["config_existed"]):
            raise ValueError(f"{CATALOG_KEY} changed since apply")
        output.unlink(missing_ok=True)
        receipt_path.unlink()
    return output


def source_catalog(home, source, codex_bin):
    cache = home / "models_cache.json"
    if source == "cache" or (source == "auto" and cache.is_file()):
        return read_text(cache), "cache"
    result = subprocess.run(
        [codex_bin, "debug", "models"],
        env=dict(os.environ, CODEX_HOME=str(home)),
        capture_output=True, check=False,
    )
    if result.returncode:
        raise ValueError(f"codex debug models failed (exit {result.returncode})")
    return result.stdout.decode("utf-8"), "debug-models"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("dry-run", "apply", "check", "restore"):
        modes.add_argument("--" + mode, dest="mode", action="store_const", const=mode)
    parser.set_defaults(mode="dry-run")
    parser.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME") or "~/.codex"))
    parser.add_argument("--source", choices=("auto", "cache", "debug-models"), default="auto")
    parser.add_argument("--patches", type=Path, help="use one manifest instead of the bundled set")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--codex-bin", default="codex")
    parser.add_argument("--json", action="store_true", help="print a machine-readable summary")
    args = parser.parse_args()
    try:
        home = args.codex_home.expanduser().resolve()
        requested = args.output.expanduser().resolve() if args.output is not None else None
        output = requested or (home / "patched-models.json").resolve()
        patches = (args.patches.expanduser(),) if args.patches else DEFAULT_PATCHES
        cache = home / "models_cache.json"
        protected = (cache, *DEFAULT_PATCHES, *patches)
        summary = {"mode": args.mode}
        if args.mode == "restore":
            output = restore_catalog(home, requested, protected)
        else:
            specs = [load_rules(path) for path in patches]
            if args.mode == "check":
                config = read_text(home / "config.toml")
                if not points_to(catalog_value(config, config_slot(config)), home, output):
                    raise ValueError(f"top-level {CATALOG_KEY} does not point to the expected catalog")
                catalog = read_text(output)
                if cache.is_file():
                    missing = catalog_slugs(read_text(cache)) - catalog_slugs(catalog)
                    if missing:
                        raise ValueError(f"catalog missing cached models: {', '.join(sorted(missing))}. "
                                         "Preview a refresh with --dry-run --source cache.")
                source = "patched-catalog"
            else:
                catalog, source = source_catalog(home, args.source, args.codex_bin)
            patched, models, replacements = patch_text(catalog, specs, check=args.mode == "check")
            summary.update(source=source, models=models, replacements=replacements)
            if args.mode == "apply":
                apply_catalog(home, output, patched, protected)
        summary["output"] = str(output)
    except (OSError, ValueError, RecursionError, RuntimeError) as error:
        print(f"gpt-guardbreak: {error}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(summary))
    elif args.mode == "restore":
        print(f"Restored config and removed {output}")
    else:
        print(f"{args.mode}: {models} models, {replacements} instruction lines ({source})")
        print(f"Output: {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
