import argparse
import json

from .data import prepare
from .models import baseline


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["init", "replay", "demo", "smoke", "controls", "natural", "audit"])
    args = parser.parse_args()
    if args.action == "init":
        from .events import init
        init()
        prepare()
        result = baseline()
    elif args.action == "natural":
        from .monitor import detect
        result = detect("natural")
    elif args.action == "smoke":
        from .checks import smoke
        result = smoke()
    elif args.action == "audit":
        from .checks import audit
        result = audit()
    elif args.action == "controls":
        from .checks import controls
        result = controls()
    else:
        from .replay import replay
        result = replay(demo=args.action == "demo")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
