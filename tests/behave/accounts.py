"""Accounts that come and go while others log in."""
import threading, time

from rig import Server, eq, main


def test_logging_in_while_accounts_change():
    """Each thread creates an account, uses it and deletes it again. Nobody may be thrown out because of what the others do."""
    with Server("--threads", "4") as s:
        wrong, rounds, stop = [], [0], time.time() + 4

        def one(i):
            u = f"u{i}"
            while time.time() < stop and not wrong:
                step = "set up"
                try:
                    c = s.client()
                    eq(c.call("ACL", "SETUSER", u, "on", ">p", "allchannels", "allkeys", "+@all"), "OK")
                    step = "log in"; eq(c.call("AUTH", u, "p"), "OK")
                    step = "ask"; eq(c.call("ACL", "WHOAMI"), u.encode())
                    step = "delete itself"; eq(c.call("ACL", "DELUSER", u), 1)
                    c.close(); rounds[0] += 1
                except Exception as e:
                    wrong.append((step, repr(e)))

        ts = [threading.Thread(target=one, args=(i,)) for i in range(6)]
        [t.start() for t in ts]; [t.join() for t in ts]
        eq(wrong, []); assert rounds[0] > 100, rounds


main(globals())
