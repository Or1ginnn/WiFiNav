"""Use a second, idle card for the final site while the primary is on an earlier site."""
import os
from pathlib import Path
import sqlite3
import sys


def guard(conn, previous, required, target, pin):
    # SQLite serializes writers. Once the previous map has committed its final
    # points, the main worker may have read the target, so reject late commits.
    conn.execute('CREATE TEMP TABLE boundary (prev TEXT, required INT, target TEXT, pin TEXT)')
    conn.execute('INSERT INTO boundary VALUES (?,?,?,?)',(previous,required,target,pin))
    conn.commit()
    conn.execute("""CREATE TEMP TRIGGER catchup BEFORE INSERT ON main.blocks
        BEGIN
          SELECT CASE WHEN NEW.name != (SELECT target FROM boundary)
                          OR NEW.pool != (SELECT pin FROM boundary)
                      THEN RAISE(ABORT,'unexpected target') END;
          SELECT CASE WHEN (SELECT coalesce(sum(json_extract(receipt,'$.points')),0)
                            FROM main.blocks WHERE name=(SELECT prev FROM boundary)
                            AND pool=(SELECT pin FROM boundary)) >= (SELECT required FROM boundary)
                      THEN RAISE(ABORT,'primary caught up') END;
        END""")


def run(root):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from wifinav_ap_floor48_run import h, shared, inputs, locked, fill, np
    assert __debug__ and root.parent==shared.ROOT and root.name.startswith('wifinav_ap_floor48_')
    assert os.environ['CUDA_VISIBLE_DEVICES'].startswith('GPU-') and ',' not in os.environ['CUDA_VISIBLE_DEVICES']
    p,_ = inputs(root)
    f = locked(root,p)
    cache = h.pool.Signals(root/'fine',f,rxdir=h.BASE/'grids')
    cache.grid = h.sources()[0]
    assert cache.pin=='ca50d398ca9ce2b8e38e611404faf8fea0f021bcdc8daa9de6b4c4d73454dc3d'
    first, prev, target = sorted(f['jobs'])
    assert prev.endswith('.14') and target.endswith('.44')
    guard(cache.conn,prev,f['jobs'][prev]['n'],target,cache.pin)
    try:
        if np.isfinite(cache.field(prev)[0]).all():
            return
        initialize()
        fill(cache,{target:np.arange(f['jobs'][target]['n'])},'fine')
        print('completed',target,flush=True)
    except sqlite3.IntegrityError as error:
        if str(error)!='primary caught up':
            raise
        print('primary worker taking over',target,flush=True)
    finally:
        cache.conn.close()


if __name__=='__main__':
    run(Path(sys.argv[1]).resolve())
