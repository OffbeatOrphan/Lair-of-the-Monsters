"""The notice of Power Test's switch itself (#885), which askallow.py shows too, with no stand-in for the program that shows it: on a message bus of its own,
with a made-up desktop that clicks, closes or refuses. Nothing here reaches the owner's screen.

On the Dell `notify-send` was kept from asking the desktop what it can do (Ubuntu's AppArmor), so no notice came; the stand-ins
of test_powerswitch.py could not show that (2026-12-12).

    python3 -I -m unittest discover -s tools/brain -p 'test_powerswitch_notice.py'
"""
import os
import select
import shutil
import subprocess
import threading
import time
import unittest
import unittest.mock

import askallow
import powerswitch

PYTHON = '/usr/bin/python3'
DESKTOP = '''
import sys
import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib
does, NAME, PATH = sys.argv[1], 'org.freedesktop.Notifications', '/org/freedesktop/Notifications'
NODE = Gio.DBusNodeInfo.new_for_xml("""<node><interface name="org.freedesktop.Notifications">
<method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="a{sv}" direction="in"/><arg type="i" direction="in"/>
<arg type="u" direction="out"/></method>
<method name="CloseNotification"><arg type="u" direction="in"/></method></interface></node>""")
def called(bus, sender, path, interface, method, given, reply):
    if method == 'CloseNotification':
        print('taken away', *given.unpack(), flush=True)
        reply.return_value(None)
        return
    if does == 'refuses':
        reply.return_dbus_error('org.freedesktop.DBus.Error.AccessDenied', 'this desktop shows no notices')
        return
    asked = given.unpack()
    print(asked[3], *asked[4].splitlines(), sep='|', flush=True)
    reply.return_value(GLib.Variant('(u)', (7,)))
    def say(signal, kind, what):
        bus.emit_signal(None, PATH, NAME, signal, GLib.Variant(kind, what))
    def answer():
        say('ActionInvoked', '(us)', (6, 'default'))  # another program's notice
        say('NotificationClosed', '(uu)', (6, 2))
        if does == 'away':
            return
        if does != 'closes':
            say('ActionInvoked', '(us)', (7, does))
        say('NotificationClosed', '(uu)', (7, 2))
    GLib.timeout_add(200, answer)
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
bus.register_object(PATH, NODE.interfaces[0], called, None, None)
Gio.bus_own_name_on_connection(bus, NAME, 0, lambda *_: print('ready', flush=True), None)
GLib.MainLoop().run()
'''


def has_a_bus():
    return bool(shutil.which('dbus-daemon')) and os.path.exists(PYTHON) and not subprocess.run(
        [PYTHON, '-I', '-c', "import gi; gi.require_version('Gio', '2.0'); from gi.repository import Gio"], capture_output=True,
        check=False).returncode


@unittest.skipUnless(has_a_bus(), "needs dbus-daemon and the gi module of the system's own python3")
class TheRealNoticeTest(unittest.TestCase):
    def started(self, *args):
        p = subprocess.Popen(args, stdout=subprocess.PIPE, bufsize=0)

        def end():
            p.terminate()
            p.wait(timeout=10)
            p.stdout.close()
        self.addCleanup(end)
        return p, p.stdout.readline().decode().strip()

    def desktop(self, does, seconds=10):
        _, address = self.started('dbus-daemon', '--session', '--nofork', '--print-address')
        for patch in (unittest.mock.patch.dict(os.environ, DBUS_SESSION_BUS_ADDRESS=address),
                      unittest.mock.patch.object(askallow, 'NOTICE_SECONDS', seconds),
                      unittest.mock.patch.object(powerswitch, 'NOTICE_SECONDS', seconds)):
            patch.start()
            self.addCleanup(patch.stop)
        shell, ready = self.started(PYTHON, '-I', '-c', DESKTOP, does)
        self.assertEqual(ready, 'ready')
        return shell

    def seen(self, shell):
        """The next thing the desktop was asked; it fails when nothing comes."""
        self.assertTrue(select.select([shell.stdout], [], [], 5)[0], 'the desktop was asked nothing')
        return shell.stdout.readline().decode()

    def notice(self):
        return powerswitch.notice('Turn Power Test off?', 'Ticket #900')

    def test_a_click_on_it_or_on_its_button_is_a_click(self):
        for click in 'default', 'open':
            with self.subTest(click):
                shell = self.desktop(click)
                self.assertIs(self.notice(), True)
                self.assertIn('Power Test: Turn Power Test off?|Ticket #900', self.seen(shell))

    def test_an_agents_request_for_a_command_shows_too(self):
        for does, clicked in ('default', True), ('closes', False):
            with self.subTest(does):
                shell = self.desktop(does)
                self.assertIs(askallow.notice({'name': 'lamp900', 'reason': 'It wants to clean the lamp'}), clicked)
                self.assertIn('An agent asks to run a command|lamp900: It wants to clean the lamp', self.seen(shell))

    def test_closed_without_a_click_is_none(self):
        self.desktop('closes')
        self.assertIs(self.notice(), False)

    def test_one_nobody_clicks_is_taken_away(self):
        shell = self.desktop('away', seconds=2)
        self.assertIs(self.notice(), False)
        self.seen(shell)
        self.assertEqual(self.seen(shell).strip(), 'taken away 7')

    def test_a_desktop_that_refuses_is_told_with_its_reason(self):
        self.desktop('refuses')
        with self.assertRaisesRegex(OSError, 'this desktop shows no notices'):
            self.notice()
        with self.assertRaisesRegex(OSError, 'this desktop shows no notices'):
            askallow.notice({'name': 'lamp900', 'reason': 'It wants to clean the lamp'})
        told = powerswitch.shown({'kind': 'off'})
        self.assertEqual(told['answer'], 'failed')
        self.assertIn('this desktop shows no notices', told['why'])
        self.assertNotIn('None', told['why'])

    def test_a_desktop_that_stops_takes_the_notice_with_it(self):
        shell = self.desktop('away', seconds=8)
        ends = threading.Timer(2, shell.terminate)
        ends.start()
        self.addCleanup(ends.cancel)
        began = time.monotonic()
        self.assertIs(self.notice(), False)  # the next desktop gives its numbers anew: a click on 7 would be another notice's
        self.assertLess(time.monotonic() - began, 7)


if __name__ == '__main__':
    unittest.main()
