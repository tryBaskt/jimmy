"""Shows a prompt's live version, or publishes a new one. services/README.md says how."""

import argparse
import os
import sys
from pathlib import Path

from api.prompts import store


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m api.prompts.publish", description=__doc__)
    parser.add_argument("environment", help="such as dev2")
    parser.add_argument("prompt", choices=store.PLACEHOLDERS)
    parser.add_argument("file", nargs="?", type=Path, help="the new text. Without it, the live version is printed.")
    parser.add_argument("--note", help="what changed, and why")
    options = parser.parse_args()
    os.environ["PROMPTS_TABLE"] = f"jimmy-{options.environment}-prompts"

    if not options.file:
        live = store.load(options.prompt)
        print(f"Version {live.version}", file=sys.stderr)  # so that only the text goes into a file
        print(live.text)
        return
    if not options.note:
        parser.error("--note is needed with a new version")
    try:
        version = store.publish(options.prompt, options.file.read_text(), options.note)
    except store.NotPublished as error:
        parser.error(str(error))
    print(f"Published {options.prompt} version {version}. It's live within a minute.")


if __name__ == "__main__":
    main()
