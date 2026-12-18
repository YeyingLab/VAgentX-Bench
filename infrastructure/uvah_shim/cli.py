"""Tiny CLI: python -m uvah_shim.cli --prompt-file p.txt [--image a.png] [--schema-file s.json]"""
import argparse
import json
import sys

from . import llm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt-file", required=True)
    ap.add_argument("--image", action="append", default=[])
    ap.add_argument("--schema-file")
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument("--tag")
    a = ap.parse_args()
    prompt = open(a.prompt_file, encoding="utf-8").read()
    schema = json.load(open(a.schema_file, encoding="utf-8")) if a.schema_file else None
    r = llm(prompt, images=a.image, json_schema=schema, max_tokens=a.max_tokens, tag=a.tag)
    sys.stdout.write(json.dumps(r.to_dict(), ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
