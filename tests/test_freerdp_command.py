"""How the launcher starts FreeRDP (stdlib unittest, headless)."""

import unittest

from support import launcher

FREERDP = "/usr/bin/sdl-freerdp3"
ARGS_FROM_ENV = "/args-from:env:FREERDP_ARGS"


class FreerdpCommandTest(unittest.TestCase):
    def test_stdbuf_makes_stdout_line_buffered(self):
        # Without -oL the Logon confirmation arrives only when FreeRDP exits (#32)
        self.assertEqual(launcher.freerdp_command(FREERDP, "/usr/bin/stdbuf"),
                         ("/usr/bin/stdbuf", ["-oL", FREERDP, ARGS_FROM_ENV]))

    def test_without_stdbuf_freerdp_starts_directly(self):
        self.assertEqual(launcher.freerdp_command(FREERDP, None), (FREERDP, [ARGS_FROM_ENV]))

    def test_arguments_come_only_from_the_environment(self):
        # The password never appears on a command line: FreeRDP reads it from FREERDP_ARGS
        for stdbuf in ("/usr/bin/stdbuf", None):
            with self.subTest(stdbuf=stdbuf):
                program, args = launcher.freerdp_command(FREERDP, stdbuf)
                self.assertEqual(args[-1], ARGS_FROM_ENV)
                self.assertFalse(any(a.startswith("/p:") for a in args))


if __name__ == "__main__":
    unittest.main()
