"""TEMPORARY (#571): one of N equal parts of gui_smoke(), so that they can run side by side."""
import sys

import listen_to_me.selftest as S

part, of = int(sys.argv[1]), int(sys.argv[2])
S._LIGHT_CHECKS[:] = S._LIGHT_CHECKS[part - 1 :: of]
print(len(S._LIGHT_CHECKS), "checks", flush=True)
sys.exit(S.gui_smoke())
