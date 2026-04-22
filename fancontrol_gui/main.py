try:
    from .cli import main
except ImportError:  # Support running as a plain script from this directory.
    from cli import main


if __name__ == "__main__":
    raise SystemExit(main())
