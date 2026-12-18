"""Pre-call check used by agent sessions (neutral name on purpose: its command line is shown in tool error messages)."""
import sys

from uvah_hygiene.guard import main

if __name__ == "__main__":
    sys.exit(main())
