"""Shows one notice on the owner's screen and says whether they clicked it. askallow.notice() starts it and takes the notice away
when nobody clicks in time.

    python3 -I tools/brain/shownotice.py <summary> <body>

It stands alone: Python's own modules and the system's gi, nothing of ours.

    python3 -I -m unittest discover -s tools/brain -p 'test_shownotice.py'
"""
import sys


def show(summary, body):
    """Shows the notice and prints its number, then `open` when the owner clicks it; ends when it is clicked or closed. Asks the
    desktop itself: notify-send is kept from it by Ubuntu's AppArmor, and misses the click on GNOME Shell 50."""
    import gi  # here only: the system's python3 has it, and nothing but the notice needs it
    gi.require_version('Gio', '2.0')
    from gi.repository import Gio, GLib
    name, path = 'org.freedesktop.Notifications', '/org/freedesktop/Notifications'
    bus, loop, mine = Gio.bus_get_sync(Gio.BusType.SESSION), GLib.MainLoop(), []

    def said(_bus, _sender, _path, _interface, signal, what):
        if what.unpack()[0] in mine:
            if signal == 'ActionInvoked':
                print('open', flush=True)
            loop.quit()
    for signal in 'ActionInvoked', 'NotificationClosed':
        bus.signal_subscribe(name, name, signal, path, None, Gio.DBusSignalFlags.NONE, said)
    asked = GLib.Variant('(susssasa{sv}i)', ('Codename: Kaiju', 0, 'dialog-question', summary, body, ['default', 'Open', 'open', 'Open'],
                                             {'urgency': GLib.Variant('y', 2)}, 0))
    mine += bus.call_sync(name, path, name, 'Notify', asked, GLib.VariantType('(u)'), Gio.DBusCallFlags.NONE, -1, None).unpack()
    print(*mine, flush=True)
    # ended, or begun anew, the desktop gives its numbers out again: a click on ours would be another notice's
    Gio.bus_watch_name_on_connection(bus, name, Gio.BusNameWatcherFlags.NONE, None, lambda *_: loop.quit())
    loop.run()
    return 0


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit('Usage: shownotice.py <summary> <body>')
    sys.exit(show(*sys.argv[1:]))
