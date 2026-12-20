"""Append-only signal jobs. Byte-range locks release automatically if a GPU worker exits."""
from contextlib import contextmanager
import fcntl
from pathlib import Path
import sqlite3


@contextmanager
def claim(lock, index):
    try:
        fcntl.lockf(lock,fcntl.LOCK_EX|fcntl.LOCK_NB,1,index)
    except BlockingIOError:
        yield False
        return
    try:
        yield True
    finally:
        fcntl.lockf(lock,fcntl.LOCK_UN,1,index)


def execute(root, stage, pin, units, action, *, verify=False):
    """All workers use the same immutable ordered list within a phase."""
    assert len(set(units))==len(units)
    conn = sqlite3.connect(str(root/'progress.sqlite'),timeout=90)
    with conn:
        conn.execute('CREATE TABLE IF NOT EXISTS done(stage TEXT, unit TEXT, pin TEXT, PRIMARY KEY(stage,unit))')
    def complete():
        rows = conn.execute('SELECT unit,pin FROM done WHERE stage=?',(stage,)).fetchall()
        assert all(h==pin and n in units for n,h in rows)
        return {n for n,_ in rows}
    try:
        done = complete()
        if verify:
            assert done==set(units),(stage,sorted(set(units)-done)[:6])
            print('verified',stage,len(done),flush=True)
            return
        with (root/(stage+'.lock')).open('a+b') as lock:
            for i,key in enumerate(units):
                if key in done:
                    continue
                with claim(lock,i) as ours:
                    if not ours or key in complete():
                        continue
                    print('start',stage,key,flush=True)
                    action(key)
                    with conn:
                        conn.execute('INSERT INTO done VALUES (?,?,?)',(stage,key,pin))
                    print('done',stage,key,flush=True)
            # Some peers can finish later, including peers relaunched during an
            # earlier attempt. Do not cross the stage barrier while they own work.
            if stage=='line':
                from time import sleep
                for _ in range(360):
                    pending = set(units)-complete()
                    if not pending:
                        break
                    busy = False
                    for i,key in enumerate(units):
                        if key in pending:
                            with claim(lock,i) as free:
                                busy |= not free
                    if not busy:
                        break
                    sleep(5)
    finally:
        conn.close()
